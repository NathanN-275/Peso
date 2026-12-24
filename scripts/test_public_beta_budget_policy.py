import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from public_beta_budget_policy import (
    ChargeSample,
    INTAKE_STOP_AT,
    OverheadCost,
    STOP_AT,
    check_monitor_freshness,
    evaluate,
    undelivered_milestones,
)


NOW = datetime(2026, 9, 23, 20, 0, tzinfo=timezone.utc)


def samples(actual="0.00", projected="0.00", month="2026-09"):
    return [ChargeSample(provider, month, NOW, Decimal(actual), Decimal(projected))
            for provider in ("render", "supabase", "netlify")]


class BudgetPolicyTests(unittest.TestCase):
    def test_exact_projected_stop_preserves_separate_actual_alerts(self):
        self.assertEqual(INTAKE_STOP_AT, Decimal("45.00"))
        self.assertEqual(STOP_AT, Decimal("50.00"))
        below = samples("0.00", "0.00")
        below[0] = replace(below[0], actual_usd=Decimal("14.99"), projected_usd=Decimal("44.99"))
        self.assertFalse(evaluate(below, now=NOW).stop_new_uploads)
        readings = samples("0.00", "0.00")
        readings[0] = replace(readings[0], actual_usd=Decimal("14.99"), projected_usd=Decimal("45.00"))
        decision = evaluate(readings, now=NOW)
        self.assertTrue(decision.stop_new_uploads)
        self.assertEqual(decision.reached_milestones, ())

    def test_crossed_thresholds_and_monthly_delivery_keys(self):
        readings = samples()
        readings[0] = replace(readings[0], actual_usd=Decimal("35.00"), projected_usd=Decimal("36.00"))
        decision = evaluate(readings, now=NOW)
        self.assertEqual(undelivered_milestones(decision, {("2026-09", 15), ("2026-08", 25)}), (25, 35))
        self.assertFalse(decision.stop_new_uploads)

    def test_rejects_missing_stale_or_misaligned_provider_data(self):
        for invalid in (
            samples()[:2],
            [replace(item, observed_at=NOW - timedelta(days=1, seconds=1)) for item in samples()],
            samples(month="2026-08"),
            [replace(item, projected_usd=Decimal("NaN")) for item in samples()],
            [replace(item, actual_usd=Decimal("1.001"), projected_usd=Decimal("2")) for item in samples()],
            [replace(item, actual_usd=None) for item in samples()],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evaluate(invalid, now=NOW)

    def test_observation_must_fall_within_the_declared_utc_month(self):
        october = datetime(2026, 10, 1, 0, 1, tzinfo=timezone.utc)
        previous = october - timedelta(minutes=5)
        readings = [replace(item, month="2026-10", observed_at=previous) for item in samples()]
        with self.assertRaisesRegex(ValueError, "observation.*UTC"):
            evaluate(readings, now=october)
        same_month = october.astimezone(timezone(timedelta(hours=-4)))
        readings = [replace(item, observed_at=same_month) for item in readings]
        self.assertEqual(evaluate(readings, now=october).month, "2026-10")

    def test_month_rollover_requires_new_calendar_entries_and_resets_alert_keys(self):
        october = datetime(2026, 10, 1, 0, 1, tzinfo=timezone.utc)
        readings = [replace(item, month="2026-10", observed_at=october) for item in samples()]
        readings[0] = replace(readings[0], actual_usd=Decimal("15.00"),
                              projected_usd=Decimal("20.00"))
        decision = evaluate(readings, now=october)
        self.assertEqual(undelivered_milestones(decision, {("2026-09", 15)}), (15,))

    def test_overhead_costs_are_included_and_validated(self):
        overhead = [
            OverheadCost("cloudflare", Decimal("1.00"), Decimal("2.00")),
            OverheadCost("domain", Decimal("1.25"), Decimal("1.25")),
            OverheadCost("email", Decimal("0.00"), Decimal("0.50")),
            OverheadCost("tax_buffer", Decimal("2.00"), Decimal("3.00")),
        ]
        decision = evaluate(samples("10.00", "12.50"), overhead=overhead, now=NOW)
        self.assertEqual(decision.actual_usd, Decimal("34.25"))
        self.assertEqual(decision.projected_usd, Decimal("44.25"))
        self.assertFalse(decision.stop_new_uploads)

        stopping = evaluate(samples("10.00", "12.75"), overhead=overhead, now=NOW)
        self.assertEqual(stopping.projected_usd, Decimal("45.00"))
        self.assertTrue(stopping.stop_new_uploads)

        for invalid in (
            [OverheadCost("unknown_vendor", Decimal("1.00"), Decimal("1.00"))],
            [OverheadCost("domain", Decimal("1.00"), Decimal("1.00")),
             OverheadCost("domain", Decimal("1.00"), Decimal("1.00"))],
            [OverheadCost("tax_buffer", Decimal("3.00"), Decimal("2.00"))],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evaluate(samples(), overhead=invalid, now=NOW)

    def test_monitor_freshness_dead_mans_switch(self):
        self.assertEqual(check_monitor_freshness(NOW - timedelta(hours=1), now=NOW)[0], True)
        self.assertEqual(check_monitor_freshness(NOW - timedelta(hours=2), now=NOW)[0], True)
        self.assertEqual(check_monitor_freshness(NOW - timedelta(hours=2, seconds=1), now=NOW)[0], False)
        self.assertEqual(check_monitor_freshness(NOW + timedelta(seconds=31), now=NOW)[0], False)
        self.assertEqual(check_monitor_freshness(None, now=NOW), (False, None))
        self.assertEqual(check_monitor_freshness(NOW.replace(tzinfo=None), now=NOW), (False, None))


if __name__ == "__main__":
    unittest.main()
