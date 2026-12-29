from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from budget_permit import Bill, Evidence, Gate, REQUIRED, TTL, admit, finish_previously_accepted, stop, transition

NOW = datetime(2026, 12, 20, 17, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)


def measured(now=NOW, *, budget_cents=800):
    return Evidence(tuple(Bill(source, now, now.strftime("%Y-%m"), 100, budget_cents)
                          for source in sorted(REQUIRED)), now, True)


def measured_projection(projected, now):
    evidence = measured(now)
    first, *rest = evidence.bills
    return replace(evidence, bills=(replace(first, forecast_cents=projected - sum(b.forecast_cents for b in rest)), *rest))


class BudgetPermitTest(unittest.TestCase):
    def setUp(self):
        self.closed = Gate(NOW + timedelta(days=3), reserve_cents=200)
        self.open, outcome = transition(self.closed, measured(), NOW, 0, owner_open=True)
        self.assertEqual(outcome, "opened")

    def renew(self, evidence, *, now=NOW + 10 * MIN, gate=None):
        return transition(self.open if gate is None else gate, evidence, now, 1)

    def test_initial_or_missing_singleton_does_not_admit(self):
        self.assertFalse(admit(self.closed, NOW))
        self.assertFalse(admit(self.open, NOW, db_reachable=False))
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

    def test_oldest_actual_provider_observation_limits_renewal(self):
        fresh = measured(NOW + 60 * MIN)
        fresh = replace(fresh, bills=(fresh.bills[0], replace(fresh.bills[1], observed_at=NOW + MIN), *fresh.bills[2:]))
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
        self.assertEqual(gate, self.open)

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
                    self.assertEqual(opened, self.closed)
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
        gate, code = transition(replace(self.closed, campaign_end=end + TTL), measured(now), now, 0, owner_open=True)
        self.assertEqual((gate.permit_until, code), (end, "opened"))
        self.assertFalse(admit(gate, end))
        self.assertEqual(transition(gate, measured(end), end, 1)[1], "owner_open_required")

    def test_no_extension_still_remembers_newer_observations(self):
        fresh = measured(NOW + MIN)
        fresh = replace(fresh, storage_at=NOW)
        gate, code = self.renew(fresh)
        self.assertEqual(code, "no_extension")
        self.assertEqual(self.renew(measured(), gate=gate)[1], "stopped_invalid_evidence")

    def test_same_timestamp_changed_cost_is_not_new_evidence(self):
        self.assertEqual(self.renew(measured(budget_cents=700))[1], "stopped_invalid_evidence")

    def test_accepted_completion_is_not_tied_to_permit(self):
        stopped = stop(self.open, NOW + MIN)
        self.assertFalse(admit(stopped, NOW + MIN))
        self.assertTrue(finish_previously_accepted(acceptance_exists=True))
        self.assertFalse(finish_previously_accepted(acceptance_exists=False))

if __name__ == "__main__":
    unittest.main()
