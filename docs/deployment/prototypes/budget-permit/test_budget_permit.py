from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from budget_permit import Bill, Evidence, Gate, REQUIRED, TTL, admit, finish_previously_accepted, stop, transition

NOW = datetime(2026, 12, 20, 17, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)


def measured(now=NOW, *, budget_cents=350):
    # All times, amounts, and attestations in this fixture are synthetic.
    bills = tuple(Bill(source, now, now.strftime("%Y-%m"), 100, budget_cents,
                       retrieved_at=now, data_through=now,
                       evidence_valid_until=now + 6 * TTL, bound_valid_until=now + 6 * TTL,
                       lag_cap_cents=0, revision=f"{source}:{now.isoformat()}:{budget_cents}",
                       currency="USD", coverage_verified=True, bound_verified=True)
                  for source in sorted(REQUIRED))
    return Evidence(bills, now, True, completed_at=now, run_sequence=int(now.timestamp()),
                    run_verified=True, costs_disjoint=True)


def closed_gate(now=NOW, *, reserve_cents=200):
    return Gate(now + timedelta(days=3), reserve_cents=reserve_cents,
                reserve_verified=True, reserve_valid_until=now + timedelta(days=3))


def measured_projection(projected, now):
    evidence = measured(now)
    first, *rest = evidence.bills
    return replace(evidence, bills=(replace(first, forecast_cents=projected - sum(b.forecast_cents for b in rest)), *rest))


class BudgetPermitTest(unittest.TestCase):
    def setUp(self):
        self.closed = closed_gate()
        self.open, outcome = transition(self.closed, measured(), NOW, 0, owner_open=True)
        self.assertEqual(outcome, "opened")

    def renew(self, evidence, *, now=NOW + 10 * MIN, gate=None):
        return transition(self.open if gate is None else gate, evidence, now, 1)

    def test_initial_or_missing_singleton_does_not_admit(self):
        self.assertFalse(admit(self.closed, NOW))
        self.assertFalse(admit(self.open, NOW, db_reachable=False))
        self.assertFalse(admit(replace(self.open, evidence=None), NOW))
        self.assertFalse(admit(replace(self.open, reserve_verified=False), NOW))
        self.assertFalse(admit(replace(self.open, reserve_cents=-1), NOW))
        self.assertFalse(admit(replace(self.open, reserve_valid_until=NOW), NOW))
        self.assertEqual(transition(self.closed, measured(), NOW, 0)[1], "owner_open_required")

    def test_database_wall_clock_exact_expiry_and_missed_heartbeat(self):
        self.assertTrue(admit(self.open, NOW + TTL - MIN))
        self.assertFalse(admit(self.open, NOW + TTL))
        gate, code = self.renew(measured(NOW + TTL), now=NOW + TTL)
        self.assertEqual(code, "owner_open_required")
        self.assertEqual(gate, self.open)

    def test_all_sources_refresh_allow_bounded_renewal(self):
        now = NOW + 60 * MIN
        gate, code = self.renew(measured(now), now=now)
        self.assertEqual(code, "renewed")
        self.assertEqual(gate.permit_until, now + TTL)

    def test_earliest_independent_provider_evidence_expiry_limits_renewal(self):
        fresh = measured(NOW + 60 * MIN)
        older = measured(NOW + MIN).bills[1]
        older = replace(older, evidence_valid_until=NOW + TTL + MIN)
        fresh = replace(fresh, bills=(fresh.bills[0], older, *fresh.bills[2:]))
        gate, code = self.renew(fresh, now=NOW + 60 * MIN)
        self.assertEqual(code, "renewed")
        self.assertEqual(gate.permit_until, NOW + TTL + MIN)

    def test_old_storage_measurement_limits_otherwise_fresh_billing(self):
        signed = replace(measured(NOW + 60 * MIN), storage_at=NOW + 2 * MIN)
        gate, code = self.renew(signed, now=NOW + 60 * MIN)
        self.assertEqual(code, "renewed")
        self.assertEqual(gate.permit_until, NOW + TTL + 2 * MIN)

    def test_heartbeat_replay_cannot_extend_the_same_evidence(self):
        gate, code = self.renew(measured())
        self.assertEqual(code, "no_extension")
        self.assertEqual(gate.permit_until, self.open.permit_until)
        self.assertEqual(gate.evidence, self.open.evidence)
        self.assertEqual(gate.generation, self.open.generation)

    def test_incomplete_duplicate_future_or_wrong_cycle_evidence_stops(self):
        fresh = measured(NOW + MIN)
        for bad in (replace(fresh, bills=fresh.bills[:-1]),
                    replace(fresh, bills=(fresh.bills[0], *fresh.bills[:-1])),
                    replace(fresh, bills=(replace(fresh.bills[0], observed_at=NOW + 11 * MIN), *fresh.bills[1:])),
                    replace(fresh, bills=(replace(fresh.bills[0], month="2026-11"), *fresh.bills[1:])),
                    replace(fresh, storage_has_headroom=False)):
            with self.subTest(evidence=bad):
                gate, code = self.renew(bad)
                self.assertEqual(code, "stopped_invalid_evidence")
                self.assertFalse(admit(gate, NOW + 10 * MIN))

    def test_stale_observations_disallow_manual_open(self):
        result, code = transition(self.closed, measured(), NOW + TTL, 0, owner_open=True)
        self.assertEqual(result, self.closed)
        self.assertEqual(code, "invalid_open")

    def test_projected_stop_independent_of_reserve(self):
        # With the fixture's $2 reserve, all three totals plus reserve are below $50.
        for projected, allowed in ((4_499, True), (4_500, False), (4_501, False)):
            with self.subTest(projected=projected):
                now = NOW + MIN
                evidence = measured_projection(projected, now)
                opened, code = transition(self.closed, evidence, now, 0, owner_open=True)
                self.assertEqual(code, "opened" if allowed else "invalid_open")
                self.assertEqual(admit(opened, now), allowed)
                if not allowed:
                    self.assertIsNone(opened.permit_until)
                    self.assertEqual(opened.generation, self.closed.generation)
                    self.assertEqual(opened.evidence, evidence)
                renewed, code = self.renew(evidence, now=now)
                self.assertEqual(code, "renewed" if allowed else "stopped_invalid_evidence")
                self.assertEqual(admit(renewed, now), allowed)
                if not allowed:
                    self.assertEqual(renewed.generation, self.open.generation + 1)
                    self.assertEqual(transition(renewed, measured(now), now, renewed.generation)[1],
                                     "owner_open_required")

    def test_exact_reserve_cap_below_projected_stop(self):
        # A synthetic $6 reserve makes $43.99/$44.00/$44.01 project to
        # $49.99/$50.00/$50.01 with reserve; all are below the $45 stop.
        closed = replace(self.closed, reserve_cents=600)
        active, code = transition(closed, measured(), NOW, 0, owner_open=True)
        self.assertEqual(code, "opened")
        for projected, allowed in ((4_399, True), (4_400, False), (4_401, False)):
            with self.subTest(projected=projected):
                now = NOW + MIN
                evidence = measured_projection(projected, now)
                opened, code = transition(closed, evidence, now, 0, owner_open=True)
                self.assertEqual(code, "opened" if allowed else "invalid_open")
                self.assertEqual(admit(opened, now), allowed)
                renewed, code = self.renew(evidence, now=now, gate=active)
                self.assertEqual(code, "renewed" if allowed else "stopped_invalid_evidence")
                self.assertEqual(admit(renewed, now), allowed)
                if not allowed:
                    self.assertEqual(opened.evidence, evidence)
                    self.assertEqual(renewed.evidence, evidence)
                    self.assertIsNone(opened.permit_until)
                    self.assertIsNone(renewed.permit_until)

    def test_malformed_costs_and_missing_reserve_cannot_open(self):
        fresh = measured()
        for costs in (True, -1, 99, 100.0, "100"):
            bad = replace(fresh, bills=(replace(fresh.bills[0], forecast_cents=costs), *fresh.bills[1:]))
            self.assertEqual(transition(self.closed, bad, NOW, 0, owner_open=True)[1], "invalid_open")
        self.assertEqual(transition(replace(self.closed, reserve_cents=0), fresh, NOW, 0, owner_open=True)[1], "invalid_open")

    def test_manual_stop_fences_concurrent_or_stale_heartbeat_in_both_orders(self):
        evidence = measured(NOW + MIN)
        renewed, _ = self.renew(evidence, now=NOW + MIN)
        stopped = stop(renewed, NOW + MIN)
        self.assertFalse(admit(stopped, NOW + MIN))
        self.assertEqual(self.renew(evidence, now=NOW + MIN, gate=stop(self.open, NOW + MIN))[1], "stale_generation")
        self.assertEqual(transition(stopped, evidence, NOW + MIN, stopped.generation)[1], "owner_open_required")

    def test_new_owner_open_requires_fresh_post_close_measurements_and_fences_old_work(self):
        stopped = stop(self.open, NOW + MIN)
        self.assertEqual(transition(stopped, measured(), NOW + 2 * MIN, 2, owner_open=True)[1], "invalid_open")
        reopened, code = transition(stopped, measured(NOW + 2 * MIN), NOW + 2 * MIN, 2, owner_open=True)
        self.assertEqual(code, "opened")
        self.assertEqual(transition(reopened, measured(), NOW + 2 * MIN, 2)[1], "stale_generation")
        self.assertTrue(admit(reopened, NOW + 2 * MIN))

    def test_campaign_end_and_utc_month_end_bound_permit(self):
        end = NOW + 5 * MIN
        gate, code = transition(replace(self.closed, campaign_end=end), measured(), NOW, 0, owner_open=True)
        self.assertEqual((gate.permit_until, code), (end, "opened"))
        self.assertFalse(admit(gate, end))
        end = datetime(2027, 1, 1, tzinfo=timezone.utc)
        now = end - MIN
        gate, code = transition(replace(self.closed, campaign_end=end + TTL,
                                        reserve_valid_until=end + TTL), measured(now), now, 0, owner_open=True)
        self.assertEqual((gate.permit_until, code), (end, "opened"))
        self.assertFalse(admit(gate, end))
        self.assertEqual(transition(gate, measured(end), end, 1)[1], "owner_open_required")

    def test_utc_month_not_local_offset_bounds_cost_evidence(self):
        # Jan 1 locally is still December in UTC.
        utc_now = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
        local_now = utc_now.astimezone(timezone(timedelta(hours=1)))
        closed = closed_gate(utc_now)
        good = measured(utc_now)
        gate, code = transition(closed, good, local_now, 0, owner_open=True)
        end = datetime(2027, 1, 1, tzinfo=timezone.utc)
        self.assertEqual((code, gate.permit_until), ("opened", end))
        self.assertFalse(admit(gate, end))
        wrong = replace(good, bills=(replace(good.bills[0], month="2027-01"), *good.bills[1:]))
        self.assertEqual(transition(closed, wrong, local_now, 0, owner_open=True)[1], "invalid_open")

    def test_no_extension_still_remembers_newer_observations(self):
        fresh = measured(NOW + MIN)
        fresh = replace(fresh, storage_at=NOW)
        gate, code = self.renew(fresh)
        self.assertEqual(code, "no_extension")
        self.assertEqual(self.renew(measured(), gate=gate)[1], "stopped_invalid_evidence")

    def test_same_timestamp_changed_cost_is_not_new_evidence(self):
        self.assertEqual(self.renew(measured(budget_cents=700))[1], "stopped_invalid_evidence")

    def test_daily_billing_baseline_and_distinct_operational_run_use_separate_clocks(self):
        evidence = measured()
        # A genuine earlier complete-through can support a bounded later lease;
        # retrieval alone is not a fresh provider observation.
        daily = replace(evidence.bills[0], data_through=NOW - timedelta(days=1),
                        lag_cap_cents=50, bound_valid_until=NOW + 120 * MIN)
        evidence = replace(evidence, bills=(daily, *evidence.bills[1:]))
        active, code = transition(self.closed, evidence, NOW, 0, owner_open=True)
        self.assertEqual((code, active.permit_until), ("opened", NOW + TTL))

        later = NOW + 60 * MIN
        rechecked = replace(measured(later), bills=tuple(
            replace(bill, retrieved_at=later) for bill in evidence.bills))
        renewed, code = self.renew(rechecked, now=later, gate=active)
        self.assertEqual((code, renewed.permit_until), ("renewed", NOW + 120 * MIN))
        self.assertEqual(renewed.evidence.bills[0].data_through, daily.data_through)
        self.assertEqual(renewed.evidence.bills[0].bound_valid_until, daily.bound_valid_until)
        self.assertFalse(admit(renewed, NOW + 120 * MIN))

    def test_new_earlier_validity_shortens_an_active_permit(self):
        now = NOW + 10 * MIN
        fresh = measured(now)
        for field in ("evidence_valid_until", "bound_valid_until"):
            with self.subTest(field=field):
                bounded = replace(fresh, bills=(replace(fresh.bills[0], **{field: NOW + 30 * MIN}),
                                                *fresh.bills[1:]))
                gate, code = self.renew(bounded, now=now)
                self.assertEqual((code, gate.permit_until), ("no_extension", NOW + 30 * MIN))
                self.assertTrue(admit(gate, NOW + 29 * MIN))
                self.assertFalse(admit(gate, NOW + 30 * MIN))

    def test_source_coverage_and_money_contract_fails_closed(self):
        self.assertEqual(REQUIRED, {"render", "supabase", "netlify", "cloudflare", "resend",
                                    "azure", "github", "domain", "other_email", "tax_fees", "other"})
        now = NOW + MIN
        fresh = measured(now)
        for patch in ({"coverage_verified": False}, {"coverage_verified": 1},
                      {"bound_verified": False}, {"bound_verified": 1},
                      {"data_through": None, "lag_cap_cents": None},
                      {"data_through": None, "lag_cap_cents": 0, "bound_verified": False},
                      {"currency": "EUR"}, {"revision": ""}, {"revision": " invalid "},
                      {"retrieved_at": now + MIN}, {"retrieved_at": NOW},
                      {"data_through": now + MIN}, {"data_through": datetime(2026, 11, 30, tzinfo=timezone.utc)},
                      {"data_through": now.replace(tzinfo=None)},
                      {"evidence_valid_until": None}, {"evidence_valid_until": now},
                      {"bound_valid_until": None}, {"bound_valid_until": now},
                      {"lag_cap_cents": -1}, {"lag_cap_cents": False}, {"lag_cap_cents": 0.0},
                      {"actual_cents": True}, {"forecast_cents": 350.0}):
            with self.subTest(patch=patch):
                bad = replace(fresh, bills=(replace(fresh.bills[0], **patch), *fresh.bills[1:]))
                self.assertEqual(transition(self.closed, bad, now, 0, owner_open=True)[1], "invalid_open")
                stopped, code = self.renew(bad, now=now)
                self.assertEqual(code, "stopped_invalid_evidence")
                self.assertFalse(admit(stopped, now))
        for bad in (replace(fresh, costs_disjoint=False), replace(fresh, costs_disjoint=1),
                    replace(fresh, run_verified=False), replace(fresh, run_verified=1),
                    replace(fresh, run_sequence=True), replace(fresh, run_sequence=1.0),
                    replace(fresh, run_sequence=0), replace(fresh, completed_at=None),
                    replace(fresh, completed_at=now + MIN), replace(fresh, storage_at=now + MIN)):
            with self.subTest(evidence=bad):
                self.assertEqual(transition(self.closed, bad, now, 0, owner_open=True)[1], "invalid_open")
        for missing in REQUIRED:
            bad = replace(fresh, bills=tuple(bill for bill in fresh.bills if bill.source != missing))
            self.assertEqual(transition(self.closed, bad, now, 0, owner_open=True)[1], "invalid_open")

    def test_no_complete_through_requires_explicit_independently_bounded_ceiling(self):
        fresh = measured()
        for ceiling in (0, 50):
            with self.subTest(ceiling=ceiling):
                bounded = replace(fresh, bills=(replace(fresh.bills[0], data_through=None,
                                                        lag_cap_cents=ceiling, bound_verified=True,
                                                        bound_valid_until=NOW + 30 * MIN),
                                                *fresh.bills[1:]))
                gate, code = transition(self.closed, bounded, NOW, 0, owner_open=True)
                self.assertEqual((code, gate.permit_until), ("opened", NOW + 30 * MIN))
        # A new unverifiable watermark cannot replace a previously verified one.
        later = NOW + MIN
        fresh = measured(later)
        regressed = replace(fresh, bills=(replace(fresh.bills[0], data_through=None), *fresh.bills[1:]))
        self.assertEqual(self.renew(regressed, now=later)[1], "stopped_invalid_evidence")

    def test_revision_and_operational_replay_cannot_restamp_or_extend(self):
        later = NOW + 10 * MIN
        fresh = measured(later)
        old = self.open.evidence.bills[0]
        for changed in (replace(old, retrieved_at=later, observed_at=later),
                        replace(old, retrieved_at=later, evidence_valid_until=later + 6 * TTL),
                        replace(old, retrieved_at=later, bound_valid_until=later + 6 * TTL)):
            with self.subTest(changed=changed):
                bad = replace(fresh, bills=(changed, *fresh.bills[1:]))
                self.assertEqual(self.renew(bad, now=later)[1], "stopped_invalid_evidence")
        for bad in (replace(fresh, run_sequence=self.open.evidence.run_sequence),
                    replace(self.open.evidence, run_sequence=fresh.run_sequence),
                    replace(fresh, run_sequence=self.open.evidence.run_sequence - 1)):
            with self.subTest(run=bad):
                self.assertEqual(self.renew(bad, now=later)[1], "stopped_invalid_evidence")
        # A new source revision still cannot lower a same-month bound or regress completeness.
        for fields in ({"forecast_cents": 349}, {"actual_cents": 99},
                       {"data_through": NOW - MIN}):
            bad = replace(fresh, bills=(replace(fresh.bills[0], **fields), *fresh.bills[1:]))
            self.assertEqual(self.renew(bad, now=later)[1], "stopped_invalid_evidence")

    def test_superseded_source_revision_cannot_reappear_with_new_timestamps(self):
        # Same complete-through is plausible when an independent cap is reviewed.
        # Once revision B supersedes A, later arrival must not resurrect A.
        older = self.open.evidence.bills[0]
        first_time = NOW + 10 * MIN
        fresh = measured(first_time)
        second = replace(fresh.bills[0], data_through=older.data_through)
        active, code = self.renew(replace(fresh, bills=(second, *fresh.bills[1:])), now=first_time)
        self.assertEqual(code, "renewed")

        later = first_time + MIN
        fresh = measured(later)
        forged = replace(older, observed_at=later, retrieved_at=later,
                         evidence_valid_until=later + 6 * TTL, bound_valid_until=later + 6 * TTL)
        stopped, code = self.renew(replace(fresh, bills=(forged, *fresh.bills[1:])), now=later, gate=active)
        self.assertEqual(code, "stopped_invalid_evidence")
        self.assertFalse(admit(stopped, later))

    def test_lag_ceiling_counts_without_double_counting_actual(self):
        now = NOW + MIN
        for lag, allowed in ((0, True), (1, False), (2, False)):
            rowset = measured_projection(4_499, now)
            evidence = replace(rowset, bills=(replace(rowset.bills[0], lag_cap_cents=lag), *rowset.bills[1:]))
            gate, code = transition(self.closed, evidence, now, 0, owner_open=True)
            self.assertEqual(code, "opened" if allowed else "invalid_open")
            self.assertEqual(admit(gate, now), allowed)
            self.assertEqual(self.renew(evidence, now=now)[1], "renewed" if allowed else "stopped_invalid_evidence")

        # Eleven forecasts of 400 plus one 50-cent lag = 4450, not 5550.
        # Each forecast already includes its 100-cent actual.
        fresh = measured(now, budget_cents=400)
        evidence = replace(fresh, bills=(replace(fresh.bills[0], lag_cap_cents=50), *fresh.bills[1:]))
        gate, code = transition(self.closed, evidence, now, 0, owner_open=True)
        self.assertEqual(code, "opened")
        self.assertTrue(admit(gate, now))

    def test_measured_reserve_and_lag_combined_cap_and_validity(self):
        now = NOW + MIN
        closed = replace(self.closed, reserve_cents=600)
        for forecast, allowed in ((4_398, True), (4_399, False), (4_400, False)):
            rowset = measured_projection(forecast, now)
            evidence = replace(rowset, bills=(replace(rowset.bills[0], lag_cap_cents=1), *rowset.bills[1:]))
            gate, code = transition(closed, evidence, now, 0, owner_open=True)
            self.assertEqual(code, "opened" if allowed else "invalid_open")
        for bad in (replace(self.closed, reserve_verified=False),
                    replace(self.closed, reserve_verified=1),
                    replace(self.closed, reserve_cents=True),
                    replace(self.closed, reserve_cents=200.0),
                    replace(self.closed, reserve_valid_until=None),
                    replace(self.closed, reserve_valid_until=NOW)):
            self.assertEqual(transition(bad, measured(), NOW, 0, owner_open=True)[1], "invalid_open")
        short = replace(self.closed, reserve_valid_until=NOW + 30 * MIN)
        gate, code = transition(short, measured(), NOW, 0, owner_open=True)
        self.assertEqual((code, gate.permit_until), ("opened", NOW + 30 * MIN))
        self.assertFalse(admit(gate, NOW + 30 * MIN))

    def test_stop_preserves_high_water_and_clock_regression_closes(self):
        later = NOW + 10 * MIN
        stopped = stop(self.open, later)
        self.assertEqual(stopped.evidence, self.open.evidence)
        forged = replace(measured(later + MIN), bills=tuple(
            replace(bill, observed_at=later + MIN, retrieved_at=later + MIN)
            for bill in self.open.evidence.bills))
        self.assertEqual(transition(stopped, forged, later + MIN, stopped.generation, owner_open=True),
                         (stopped, "invalid_open"))
        self.assertEqual(transition(stopped, forged, NOW, self.open.generation),
                         (stopped, "stale_generation"))

        renewed, code = self.renew(measured(later), now=later)
        self.assertEqual(code, "renewed")
        self.assertFalse(admit(renewed, later - MIN))
        regressed, code = transition(renewed, measured(later), later - MIN, renewed.generation)
        self.assertEqual(code, "stopped_invalid_evidence")
        self.assertFalse(admit(regressed, later))
        self.assertEqual(regressed.stopped_at, later)
        self.assertTrue(finish_previously_accepted(acceptance_exists=True))

    def test_untrusted_clock_or_owner_flag_never_opens_or_leaves_active_lease(self):
        naive = NOW.replace(tzinfo=None)
        self.assertEqual(transition(self.closed, measured(), naive, 0, owner_open=True)[1], "invalid_open")
        stopped, code = transition(self.open, measured(), naive, self.open.generation)
        self.assertEqual(code, "stopped_invalid_evidence")
        self.assertFalse(admit(stopped, NOW))
        for flag in (1, "true", None):
            gate, code = transition(self.closed, measured(), NOW, 0, owner_open=flag)
            self.assertEqual(code, "stopped_invalid_evidence")
            self.assertFalse(admit(gate, NOW))
        self.assertEqual(transition(self.open, measured(), naive, 0),
                         (self.open, "stale_generation"))

    def test_verified_cost_veto_retains_high_water_initial_and_renewal(self):
        first = NOW + MIN
        later = first + MIN
        costly = measured_projection(4_500, first)
        lower = measured_projection(4_000, later)
        for starting, owner_open in ((self.closed, True), (self.open, False)):
            with self.subTest(owner_open=owner_open):
                closed, code = transition(starting, costly, first, starting.generation, owner_open=owner_open)
                self.assertEqual(code, "invalid_open" if owner_open else "stopped_invalid_evidence")
                self.assertFalse(admit(closed, first))
                self.assertEqual(closed.evidence, costly)
                self.assertTrue(all((b.source, b.revision) in closed.seen_revisions for b in costly.bills))
                reopened, code = transition(closed, lower, later, closed.generation, owner_open=True)
                self.assertEqual(code, "invalid_open")
                self.assertFalse(admit(reopened, later))
                self.assertEqual(reopened.evidence, costly)

    def test_verified_storage_veto_still_remembers_cost_high_water(self):
        first = NOW + MIN
        later = first + MIN
        costly = replace(measured_projection(4_500, first), storage_has_headroom=False)
        lower = measured_projection(4_000, later)
        for starting, owner_open in ((self.closed, True), (self.open, False)):
            with self.subTest(owner_open=owner_open):
                closed, code = transition(starting, costly, first, starting.generation, owner_open=owner_open)
                self.assertEqual(code, "invalid_open" if owner_open else "stopped_invalid_evidence")
                self.assertFalse(admit(closed, first))
                self.assertEqual(closed.evidence, costly)
                reopened, code = transition(closed, lower, later, closed.generation, owner_open=True)
                self.assertEqual(code, "invalid_open")
                self.assertFalse(admit(reopened, later))
                self.assertEqual(reopened.evidence, costly)
        # Low cost cannot permit intake when a verified storage check denies headroom.
        no_storage = replace(measured(first), storage_has_headroom=False)
        closed, code = self.renew(no_storage, now=first)
        self.assertEqual(code, "stopped_invalid_evidence")
        self.assertFalse(admit(closed, first))
        self.assertEqual(closed.evidence, no_storage)

    def test_malformed_storage_flag_and_mutable_evidence_shape_rejected(self):
        class MutableBill(Bill):
            pass

        class MutableEvidence(Evidence):
            pass

        now = NOW + MIN
        fresh = measured_projection(4_499, now)
        mutable = list(fresh.bills)
        for bad in (replace(fresh, storage_has_headroom=1),
                    replace(fresh, storage_has_headroom=None),
                    replace(fresh, bills=mutable),
                    replace(fresh, bills=(MutableBill(**vars(fresh.bills[0])), *fresh.bills[1:])),
                    MutableEvidence(**vars(fresh))):
            with self.subTest(evidence=bad):
                opened, code = transition(self.closed, bad, now, 0, owner_open=True)
                self.assertEqual((opened, code), (self.closed, "invalid_open"))
                stopped, code = self.renew(bad, now=now)
                self.assertEqual(code, "stopped_invalid_evidence")
                self.assertFalse(admit(stopped, now))
                self.assertEqual(stopped.evidence, self.open.evidence)
                self.assertEqual(stopped.seen_revisions, self.open.seen_revisions)
        # Revalidation also rejects a malformed stored pointer even if a caller
        # reconstructs the grant binding around that same pointer.
        evidence = replace(self.open.evidence, bills=list(self.open.evidence.bills))
        corrupted = replace(self.open, evidence=evidence)
        from budget_permit import _grant_binding
        self.assertFalse(admit(replace(corrupted, grant_binding=_grant_binding(corrupted)), NOW))

    def test_untrusted_cost_claim_does_not_poison_verified_high_water(self):
        first = NOW + MIN
        claimed = measured_projection(4_900, first)
        malformed = replace(claimed, bills=(replace(claimed.bills[0], coverage_verified=False),
                                            *claimed.bills[1:]))
        stopped, code = self.renew(malformed, now=first)
        self.assertEqual(code, "stopped_invalid_evidence")
        self.assertEqual(stopped.evidence, self.open.evidence)
        self.assertEqual(stopped.seen_revisions, self.open.seen_revisions)
        later = first + MIN
        reopened, code = transition(stopped, measured_projection(4_000, later), later,
                                    stopped.generation, owner_open=True)
        self.assertEqual(code, "opened")
        self.assertTrue(admit(reopened, later))

    def test_admission_rechecks_current_reserve_and_stored_evidence(self):
        self.assertFalse(admit(replace(self.open, reserve_cents=2_000), NOW))
        self.assertFalse(admit(replace(self.open, evidence=Evidence((), NOW, False)), NOW))
        # Even a seemingly valid policy replacement cannot reuse an issued grant.
        changed = replace(self.open, reserve_cents=201)
        self.assertFalse(admit(changed, NOW))
        now = NOW + MIN
        self.assertEqual(transition(changed, measured(now), now, changed.generation)[1], "owner_open_required")
        stopped = stop(changed, now)
        reopened, code = transition(stopped, measured(now + MIN), now + MIN,
                                    stopped.generation, owner_open=True)
        self.assertEqual(code, "opened")
        self.assertTrue(admit(reopened, now + MIN))
        self.assertFalse(admit(replace(self.open, seen_revisions=frozenset()), NOW))
        altered = measured(budget_cents=349)
        self.assertFalse(admit(replace(self.open, evidence=altered), NOW))

    def test_admission_rechecks_evidence_derived_deadline_not_scalar(self):
        sample = measured()
        sample = replace(sample, bills=(replace(sample.bills[0], bound_valid_until=NOW + 30 * MIN),
                                        *sample.bills[1:]))
        gate, code = transition(self.closed, sample, NOW, 0, owner_open=True)
        self.assertEqual((code, gate.permit_until), ("opened", NOW + 30 * MIN))
        corrupted = replace(gate, permit_until=NOW + TTL)
        self.assertFalse(admit(corrupted, NOW + 31 * MIN))
        end = datetime(2027, 1, 1, tzinfo=timezone.utc)
        now = end - MIN
        gate, code = transition(closed_gate(now), measured(now), now, 0, owner_open=True)
        self.assertEqual((code, gate.permit_until), ("opened", end))
        self.assertFalse(admit(replace(gate, permit_until=end + TTL), end))

    def test_accepted_completion_is_not_tied_to_permit(self):
        stopped = stop(self.open, NOW + MIN)
        self.assertFalse(admit(stopped, NOW + MIN))
        self.assertTrue(finish_previously_accepted(acceptance_exists=True))
        self.assertFalse(finish_previously_accepted(acceptance_exists=False))

class EvidenceContractTest(unittest.TestCase):
    def test_old_observation_only_evidence_cannot_open(self):
        # A caller-supplied current observation timestamp is not proof of
        # provider completeness, an independently bounded lag, or reserve.
        legacy = Evidence(tuple(Bill(source, NOW, "2026-12", 100, 100)
                                for source in sorted(REQUIRED)), NOW, True)
        gate = closed_gate()  # Reserve is valid; the old cost evidence is not.
        result, code = transition(gate, legacy, NOW, 0, owner_open=True)
        self.assertEqual((result, code), (gate, "invalid_open"))
        self.assertFalse(admit(result, NOW))


if __name__ == "__main__":
    unittest.main()
