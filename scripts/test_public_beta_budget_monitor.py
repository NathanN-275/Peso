import json
import os
import ssl
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import patch
from urllib.request import Request
from uuid import UUID

from run_public_beta_budget_monitor import (
    ORIGIN_BY_ENVIRONMENT,
    SupabaseBudgetRpc,
    gmail_sender,
    main,
    parse_overhead,
    parse_provider,
    process,
)


NOW = datetime(2026, 9, 23, 20, 0, tzinfo=timezone.utc)


def entry(actual="0.00", projected="0.00", checked_at=NOW, month="2026-09"):
    return json.dumps({
        "month": month,
        "period_start": f"{month}-01",
        "period_end_exclusive": "2026-10-01" if month == "2026-09" else "2026-09-01",
        "checked_at": checked_at.isoformat(),
        "source_reference": "Provider dashboard calendar-month detail, checked by Nathan",
        "actual_usd": actual,
        "projected_usd": projected,
    })


class FakeRpc:
    def __init__(self):
        self.calls = []
        self.claimed = set()

    def __call__(self, name, values):
        self.calls.append((name, values))
        if name == "claim_budget_alert":
            key = (values["p_month_start"], values["p_threshold_usd"])
            if key in self.claimed:
                return False
            self.claimed.add(key)
            return True
        if name in ("complete_budget_alert", "release_budget_alert"):
            if name == "release_budget_alert":
                self.claimed.discard((values["p_month_start"], values["p_threshold_usd"]))
            return True
        return None


class MonitorTests(unittest.TestCase):
    def run_charge_tokens(self, actual_token, projected_token):
        # Preserve literal JSON lexemes; Python float would discard the evidence under test.
        row = entry().replace('"actual_usd": "0.00"', '"actual_usd": '+actual_token)
        row = row.replace('"projected_usd": "0.00"', '"projected_usd": '+projected_token)
        rpc = FakeRpc()
        state, _ = process({"render":row, "supabase":entry(), "netlify":entry()},
                           rpc, lambda *_: None, now=NOW)
        return state, rpc.calls

    def test_unquoted_exact_cent_padding_never_pauses_healthy_intake(self):
        for token in ("1.230","0.000","1.23000000000000000000000000000000",
                      "1230e-3","12.300e-1","100e-4","-0.000","0e-400","1","1.23"):
            with self.subTest(token=token):
                self.assertEqual(self.run_charge_tokens(token,token), ("measured", []))
        near, calls = self.run_charge_tokens("0.000","44.9900")
        self.assertEqual((near,calls), ("measured",[]))
        at, calls = self.run_charge_tokens("0.000","45.000")
        self.assertEqual((at,calls), ("paused_projected_budget",[("disable_video_upload_admission",{})]))

    def test_nonzero_subcent_is_never_rounded_and_quoted_cents_keep_existing_scale_rule(self):
        for token in ("1.2301", "1e-400", "49.999999999999999999999999999999999999",
                      '"1.230"', '"0.000"', "-0.001", "true", "NaN","Infinity"):
            with self.subTest(token=token):
                self.assertEqual(self.run_charge_tokens("0",token),
                                 ("paused_missing_cost_data",[("disable_video_upload_admission",{})]))

    def test_outsized_monetary_tokens_fail_closed_without_formatting_giant_exponents(self):
        for token in ("1e100000", '"1e100000"', "1e-99999999", "9"*180,
                      '"'+("9"*180)+'"', "1e"+("9"*180)):
            with self.subTest(token=token[:24]):
                self.assertEqual(self.run_charge_tokens("0",token),
                                 ("paused_missing_cost_data",[("disable_video_upload_admission",{})]))

    def test_delivery_check_sends_one_synthetic_message_without_reading_billing_or_calling_rpc(self):
        email = "operator@example.invalid"
        password = "fixture-email-password"
        settings = {"PESO_BUDGET_EMAIL_ADDRESS": email, "PESO_BUDGET_GMAIL_APP_PASSWORD": password}
        output = StringIO()
        with (
            patch("run_public_beta_budget_monitor.os.getenv", side_effect=lambda key, _: settings[key]),
            patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
            patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp_ssl,
            redirect_stdout(output),
        ):
            self.assertEqual(main(["--check-email-delivery"]), 0)

        rpc.assert_not_called()
        smtp_ssl.assert_called_once()
        self.assertEqual(smtp_ssl.call_args.args, ("smtp.gmail.com", 465))
        self.assertEqual(smtp_ssl.call_args.kwargs["timeout"], 20)
        tls = smtp_ssl.call_args.kwargs["context"]
        self.assertTrue(tls.check_hostname)
        self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
        smtp = smtp_ssl.return_value.__enter__.return_value
        smtp.login.assert_called_once_with(email, password)
        smtp.send_message.assert_called_once()
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["From"].addresses[0].addr_spec, email)
        self.assertEqual(message["To"].addresses[0].addr_spec, email)
        self.assertEqual(len(message["To"].addresses), 1)
        subject = str(message["Subject"])
        prefix = "[TEST] Peso budget email delivery check "
        self.assertTrue(subject.startswith(prefix))
        self.assertEqual(UUID(subject.removeprefix(prefix)).version, 4)
        self.assertEqual(message.get_content(),
                         "This is a synthetic email delivery check. It does not report spending or change upload intake.\n")
        self.assertIn(f"accepted by SMTP. Check ID {subject.removeprefix(prefix)}.", output.getvalue())
        self.assertNotIn(email, output.getvalue())
        self.assertNotIn(password, output.getvalue())

    def test_delivery_check_sanitizes_smtp_failure(self):
        output = StringIO()
        with (
            patch.dict(os.environ, {"PESO_BUDGET_EMAIL_ADDRESS": "operator@example.invalid",
                                    "PESO_BUDGET_GMAIL_APP_PASSWORD": "fixture-password"}, clear=True),
            patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
            patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL", side_effect=OSError("private detail")),
            redirect_stderr(output),
        ):
            self.assertEqual(main(["--check-email-delivery"]), 1)
        rpc.assert_not_called()
        self.assertNotIn("private detail", output.getvalue())
        self.assertIn("Budget email check failed.", output.getvalue())

    def test_unknown_arguments_fail_before_reading_credentials_or_calling_services(self):
        invalid_invocations = (
            ["--check-email-deliver"],
            ["--dry"],
            ["--env", "staging"],
            ["--env=staging"],
            ["-e", "staging"],
            ["--dry-run", "--check-email-delivery"],
            ["--check-email-delivery", "--dry-run"],
            ["--check-email-delivery", "--environment", "production"],
            ["--check-email-delivery", "--environment", "staging"],
            ["--check-email-delivery", "--environment=staging"],
            ["--dry-run", "--dry-run"],
            ["--check-email-delivery", "--check-email-delivery"],
            ["--check-freshness-dry-run", "--check-freshness-dry-run"],
            ["--check-freshness-dry-run", "--check-freshness"],
            ["--check-freshness", "--check-freshness-dry-run"],
            ["--check-freshness-dry-run", "--dry-run"],
            ["--check-freshness-dry-run", "--check-email-delivery"],
            ["--check-freshness-dry"],
            ["--check-freshness-dry-run=true"],
            ["--environment", "production", "--environment", "staging"],
            ["--environment=production", "--environment=staging"],
            ["--environment", "staging", "--environment=staging"],
            ["--environment", "student"],
            ["--environment", "prod"],
            ["--environment", ""],
            ["--environment="],
            ["--environment", "https://evil.example"],
            ["--environment"],
            ["--environment", "--dry-run"],
            ["--dry-run", "extra"],
            ["--environment", "staging", "extra"],
            ["--dry-run=true"],
            ["--unknown"],
            ["--"],
            ["--", "--dry-run"],
        )
        for argv in invalid_invocations:
            with self.subTest(argv=argv):
                with (
                    patch("run_public_beta_budget_monitor.os.getenv") as getenv,
                    patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                    patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp_ssl,
                    redirect_stderr(StringIO()),
                ):
                    self.assertEqual(main(argv), 2)
                getenv.assert_not_called()
                rpc.assert_not_called()
                smtp_ssl.assert_not_called()

    def test_environment_pins_match_production_and_staging_origins(self):
        self.assertEqual(ORIGIN_BY_ENVIRONMENT, {
            "production": "https://jfgiydtrskpqxyorvvbc.supabase.co",
            "staging": "https://iseqgaewjpjcxrndibep.supabase.co",
        })
        for invalid in ("student", "prod", "", None, "https://evil.example"):
            with self.subTest(environment=invalid), self.assertRaisesRegex(ValueError, "environment"):
                SupabaseBudgetRpc("fixture-key", environment=invalid)

    def test_budget_rpc_targets_pinned_environment_origin(self):
        class DummyResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _limit):
                return b"true"

        for kwargs, expected_origin in (
            ({}, ORIGIN_BY_ENVIRONMENT["production"]),
            ({"environment": "production"}, ORIGIN_BY_ENVIRONMENT["production"]),
            ({"environment": "staging"}, ORIGIN_BY_ENVIRONMENT["staging"]),
        ):
            with self.subTest(kwargs=kwargs):
                with patch("run_public_beta_budget_monitor.build_opener") as build_opener:
                    opener = build_opener.return_value
                    opener.open.return_value = DummyResponse()
                    rpc = SupabaseBudgetRpc("fixture-key", **kwargs)
                    self.assertTrue(rpc("claim_budget_alert", {"p_threshold_usd": 15}))
                request = opener.open.call_args.args[0]
                self.assertEqual(request.full_url, f"{expected_origin}/rest/v1/rpc/claim_budget_alert")

    def test_live_environment_flag_routes_rpc_and_defaults_to_production(self):
        for argv, expected_env in (
            ([], "production"),
            (["--environment", "production"], "production"),
            (["--environment=production"], "production"),
            (["--environment", "staging"], "staging"),
            (["--environment=staging"], "staging"),
        ):
            with self.subTest(argv=argv):
                rpc = FakeRpc()
                settings = {
                    "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY": "production-fixture",
                    "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY": "staging-fixture",
                    "PESO_BUDGET_EMAIL_ADDRESS": "operator+alerts@example.invalid",
                    "PESO_BUDGET_GMAIL_APP_PASSWORD": "fixture-password",
                    "PESO_RENDER_BILLING_JSON": entry("1.00", "2.00"),
                    "PESO_SUPABASE_BILLING_JSON": entry("1.00", "2.00"),
                    "PESO_NETLIFY_BILLING_JSON": entry("1.00", "2.00"),
                    "PESO_OVERHEAD_COSTS_JSON": "",
                }
                with (
                    patch("run_public_beta_budget_monitor.os.getenv", side_effect=lambda key, _: settings[key]),
                    patch("run_public_beta_budget_monitor.SupabaseBudgetRpc", return_value=rpc) as rpc_cls,
                    patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                    redirect_stdout(StringIO()),
                ):
                    mock_dt.now.return_value = NOW
                    mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                    self.assertEqual(main(argv), 0)
                rpc_cls.assert_called_once_with(f"{expected_env}-fixture", environment=expected_env)
                self.assertEqual(rpc.calls, [])

    def test_live_targets_never_fall_back_to_the_other_service_key(self):
        for target, other_key in (
            ("staging", "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY"),
            ("production", "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY"),
        ):
            with (
                self.subTest(target=target),
                patch.dict(os.environ, {other_key: "other-project-fixture"}, clear=True),
                patch("run_public_beta_budget_monitor.build_opener") as opener,
                patch("run_public_beta_budget_monitor._send_gmail_message") as send,
                redirect_stderr(StringIO()),
            ):
                self.assertEqual(main(["--environment", target]), 1)
                opener.assert_not_called()
                send.assert_not_called()

    def test_only_staging_alerts_have_staging_subject_prefix(self):
        from types import SimpleNamespace
        decision = SimpleNamespace(actual_usd=15, projected_usd=20)
        for target, prefix in (("staging", "[STAGING] "), ("production", "")):
            with self.subTest(target=target), patch("run_public_beta_budget_monitor._send_gmail_message") as send:
                gmail_sender("operator@example.invalid", "fixture", environment=target)(15, "2026-09", decision)
                self.assertEqual(send.call_args.args[2], f"{prefix}Peso budget: $15 actual spending reached in 2026-09")

    def test_dry_run_accepts_optional_environment_without_network_calls(self):
        settings = {
            "PESO_RENDER_BILLING_JSON": entry("4.00", "12.00"),
            "PESO_SUPABASE_BILLING_JSON": entry("3.50", "10.00"),
            "PESO_NETLIFY_BILLING_JSON": entry("1.25", "5.50"),
        }
        for argv in (
            ["--dry-run", "--environment", "production"],
            ["--environment=production", "--dry-run"],
            ["--dry-run", "--environment", "staging"],
            ["--environment=staging", "--dry-run"],
        ):
            with self.subTest(argv=argv):
                output = StringIO()
                with (
                    patch("run_public_beta_budget_monitor.os.getenv", side_effect=lambda key, default="": settings.get(key, default)) as getenv,
                    patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                    patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp_ssl,
                    patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                    redirect_stdout(output),
                ):
                    mock_dt.now.return_value = NOW
                    mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                    self.assertEqual(main(argv), 0)
                self.assertEqual([call.args[0] for call in getenv.call_args_list], [*settings, "PESO_OVERHEAD_COSTS_JSON"])
                rpc.assert_not_called()
                smtp_ssl.assert_not_called()
                self.assertEqual(json.loads(output.getvalue())["mode"], "dry-run")

    def test_dry_run_healthy_snapshots_reports_verdict_without_secrets_or_io(self):
        settings = {
            "PESO_RENDER_BILLING_JSON": entry("4.00", "12.00"),
            "PESO_SUPABASE_BILLING_JSON": entry("3.50", "10.00"),
            "PESO_NETLIFY_BILLING_JSON": entry("1.25", "5.50"),
            "PESO_OVERHEAD_COSTS_JSON": "",
        }
        output = StringIO()
        with (
            patch("run_public_beta_budget_monitor.os.getenv", side_effect=lambda key, _: settings[key]) as getenv,
            patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
            patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp_ssl,
            patch("run_public_beta_budget_monitor.datetime") as mock_dt,
            redirect_stdout(output),
        ):
            mock_dt.now.return_value = NOW
            mock_dt.fromisoformat.side_effect = datetime.fromisoformat
            self.assertEqual(main(["--dry-run"]), 0)

        self.assertEqual([call.args[0] for call in getenv.call_args_list], list(settings))
        rpc.assert_not_called()
        smtp_ssl.assert_not_called()
        raw_out = output.getvalue()
        self.assertNotIn("source_reference", raw_out)
        self.assertNotIn("checked by Nathan", raw_out)
        self.assertEqual(json.loads(raw_out), {
            "mode": "dry-run",
            "month": "2026-09",
            "actual_total_usd": "8.75",
            "projected_total_usd": "27.50",
            "would_stop": False,
            "reached_milestones": [],
            "stop_reason": None,
        })

    def test_dry_run_projected_stop_exits_zero_with_stop_verdict_and_no_io(self):
        settings = {
            "PESO_RENDER_BILLING_JSON": entry("20.00", "25.00"),
            "PESO_SUPABASE_BILLING_JSON": entry("10.00", "15.00"),
            "PESO_NETLIFY_BILLING_JSON": entry("5.00", "10.00"),
            "PESO_OVERHEAD_COSTS_JSON": "",
        }
        output = StringIO()
        with (
            patch("run_public_beta_budget_monitor.os.getenv", side_effect=lambda key, _: settings[key]) as getenv,
            patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
            patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp_ssl,
            patch("run_public_beta_budget_monitor.datetime") as mock_dt,
            redirect_stdout(output),
        ):
            mock_dt.now.return_value = NOW
            mock_dt.fromisoformat.side_effect = datetime.fromisoformat
            self.assertEqual(main(["--dry-run"]), 0)

        self.assertEqual([call.args[0] for call in getenv.call_args_list], list(settings))
        rpc.assert_not_called()
        smtp_ssl.assert_not_called()
        self.assertEqual(json.loads(output.getvalue()), {
            "mode": "dry-run",
            "month": "2026-09",
            "actual_total_usd": "35.00",
            "projected_total_usd": "50.00",
            "would_stop": True,
            "reached_milestones": [15, 25, 35],
            "stop_reason": "paused_projected_budget",
        })

    def test_dry_run_invalid_missing_stale_or_cross_month_exits_one_sanitized(self):
        secret_marker = "private-source-note-or-bad-input"
        malformed_entry = json.loads(entry())
        malformed_entry["checked_at"] = secret_marker
        cases = {
            "missing": {
                "PESO_RENDER_BILLING_JSON": entry(),
                "PESO_SUPABASE_BILLING_JSON": entry(),
                "PESO_NETLIFY_BILLING_JSON": "",
            },
            "stale": {
                "PESO_RENDER_BILLING_JSON": entry(checked_at=NOW - timedelta(days=1, seconds=1)),
                "PESO_SUPABASE_BILLING_JSON": entry(),
                "PESO_NETLIFY_BILLING_JSON": entry(),
            },
            "cross_month": {
                "PESO_RENDER_BILLING_JSON": entry(),
                "PESO_SUPABASE_BILLING_JSON": entry(month="2026-08"),
                "PESO_NETLIFY_BILLING_JSON": entry(),
            },
            "duplicate_projection": {
                "PESO_RENDER_BILLING_JSON": '{"projected_usd": "50.00", ' + entry()[1:],
                "PESO_SUPABASE_BILLING_JSON": entry(),
                "PESO_NETLIFY_BILLING_JSON": entry(),
            },
            "malformed": {
                "PESO_RENDER_BILLING_JSON": json.dumps(malformed_entry),
                "PESO_SUPABASE_BILLING_JSON": entry(),
                "PESO_NETLIFY_BILLING_JSON": entry(),
            },
        }
        for label, settings in cases.items():
            with self.subTest(case=label):
                output = StringIO()
                with (
                    patch("run_public_beta_budget_monitor.os.getenv", side_effect=lambda key, default="": settings.get(key, default)) as getenv,
                    patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                    patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp_ssl,
                    patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                    redirect_stdout(output),
                ):
                    mock_dt.now.return_value = NOW
                    mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                    self.assertEqual(main(["--dry-run"]), 1)

                self.assertEqual([call.args[0] for call in getenv.call_args_list], [*settings, "PESO_OVERHEAD_COSTS_JSON"])
                rpc.assert_not_called()
                smtp_ssl.assert_not_called()
                raw_out = output.getvalue()
                self.assertNotIn(secret_marker, raw_out)
                self.assertNotIn("checked by Nathan", raw_out)
                payload = json.loads(raw_out)
                self.assertEqual(payload["mode"], "dry-run")
                self.assertIsNone(payload["month"])
                self.assertIsNone(payload["actual_total_usd"])
                self.assertIsNone(payload["projected_total_usd"])
                self.assertTrue(payload["would_stop"])
                self.assertEqual(payload["reached_milestones"], [])
                self.assertEqual(payload["stop_reason"], "paused_missing_cost_data")
                self.assertTrue(payload["error"])
                if label == "missing":
                    self.assertIn("PESO_NETLIFY_BILLING_JSON", payload["error"])

    def test_dry_run_failure_uses_only_fixed_public_billing_labels(self):
        # Diagnostic labels must not be copied from the input lookup mapping.
        # Canary names stand for private configuration, not real credentials.
        labels = {
            "render": "PESO_RENDER_BILLING_JSON",
            "supabase": "PESO_SUPABASE_BILLING_JSON",
            "netlify": "PESO_NETLIFY_BILLING_JSON",
        }
        marker = "private-diagnostic-canary"
        input_names = {provider: f"{marker}-{provider}" for provider in labels}
        cases = []
        for mask in range(1, 1 << len(labels)):
            missing = [provider for index, provider in enumerate(labels) if mask & (1 << index)]
            cases.append((missing, ""))
        cases.append(([], marker))
        for missing, overhead in cases:
            with self.subTest(missing=missing, invalid_overhead=bool(overhead)):
                settings = {
                    name: "  " if provider in missing else entry()
                    for provider, name in input_names.items()
                }
                settings["PESO_OVERHEAD_COSTS_JSON"] = overhead
                output, errors = StringIO(), StringIO()
                with (
                    patch("run_public_beta_budget_monitor.SECRET_NAMES", input_names),
                    patch.dict(os.environ, settings, clear=True),
                    patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                    patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp,
                    patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                    redirect_stdout(output), redirect_stderr(errors),
                ):
                    mock_dt.now.return_value = NOW
                    mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                    self.assertEqual(main(["--dry-run"]), 1)
                rpc.assert_not_called()
                smtp.assert_not_called()
                self.assertNotIn(marker, output.getvalue() + errors.getvalue())
                expected_error = (
                    "Missing billing env vars: " + ", ".join(labels[provider] for provider in missing) + "."
                    if missing else "Billing entries are stale, misaligned, or invalid."
                )
                self.assertEqual(json.loads(output.getvalue()), {
                    "mode": "dry-run",
                    "month": None,
                    "actual_total_usd": None,
                    "projected_total_usd": None,
                    "would_stop": True,
                    "reached_milestones": [],
                    "stop_reason": "paused_missing_cost_data",
                    "error": expected_error,
                })

    def test_combined_projection_stops_before_first_alert_and_never_auto_reopens(self):
        rpc = FakeRpc()
        entries = {"render": entry("5.00", "10.00"), "supabase": entry("5.00", "15.00"),
                   "netlify": entry("4.99", "19.99")}

        def measure():
            return process(entries, rpc, lambda *_: self.fail("Actual spend is below $15"), now=NOW)

        self.assertEqual(measure(), ("measured", ()))
        self.assertEqual(rpc.calls, [])
        entries["netlify"] = entry("4.99", "20.00")
        self.assertEqual(measure(), ("paused_projected_budget", ()))
        self.assertEqual(rpc.calls, [("disable_video_upload_admission", {})])
        entries["netlify"] = entry("4.99", "19.99")
        self.assertEqual(measure(), ("measured", ()))
        self.assertEqual(rpc.calls, [("disable_video_upload_admission", {})])

    def test_one_provider_past_24_hours_stops_intake_even_with_two_fresh_readings(self):
        rpc = FakeRpc()
        entries = {"render": entry(), "supabase": entry(),
                   "netlify": entry(checked_at=NOW - timedelta(hours=24))}
        self.assertEqual(process(entries, rpc, lambda *_: self.fail("email sent"), now=NOW),
                         ("measured", ()))
        self.assertEqual(rpc.calls, [])
        self.assertEqual(process(entries, rpc, lambda *_: self.fail("email sent"),
                                 now=NOW + timedelta(seconds=1)), ("paused_missing_cost_data", ()))
        self.assertEqual(rpc.calls, [("disable_video_upload_admission", {})])

    def test_exact_budget_stop_and_multiple_alerts_are_deduplicated(self):
        rpc = FakeRpc()
        sent = []
        entries = {"render": entry("50.00", "50.00"),
                   "supabase": entry(), "netlify": entry()}
        first = process(entries, rpc, lambda threshold, month, decision: sent.append(threshold), now=NOW)
        second = process(entries, rpc, lambda threshold, month, decision: sent.append(threshold), now=NOW)
        self.assertEqual(first, ("paused_projected_budget", (15, 25, 35, 50)))
        self.assertEqual(second, ("paused_projected_budget", ()))
        self.assertEqual(sent, [15, 25, 35, 50])
        self.assertEqual(sum(name == "disable_video_upload_admission" for name, _ in rpc.calls), 2)

    def test_missing_stale_or_cross_cycle_figures_stop_intake_before_email(self):
        for entries in (
            {"render": entry(), "supabase": entry()},
            {"render": '{"projected_usd": "50.00", ' + entry()[1:], "supabase": entry(), "netlify": entry()},
            {"render": '{"checked_at": "2026-09-01T00:00:00Z", ' + entry()[1:],
             "supabase": entry(), "netlify": entry()},
            {"render": entry().replace('"projected_usd": "0.00"', '"projected_usd": 1e-400'),
             "supabase": entry(), "netlify": entry()},
            {"render": entry(checked_at=NOW - timedelta(days=1, seconds=1)),
             "supabase": entry(), "netlify": entry()},
            {"render": entry(), "supabase": entry(month="2026-08"), "netlify": entry()},
        ):
            with self.subTest(entries=entries):
                rpc = FakeRpc()
                sent = []
                self.assertEqual(process(entries, rpc, lambda *args: sent.append(args), now=NOW),
                                 ("paused_missing_cost_data", ()))
                self.assertEqual([name for name, _ in rpc.calls], ["disable_video_upload_admission"])
                self.assertEqual(sent, [])

    def test_failed_email_releases_claim_for_retry(self):
        rpc = FakeRpc()
        entries = {"render": entry("15.00", "20.00"),
                   "supabase": entry(), "netlify": entry()}
        with self.assertRaisesRegex(RuntimeError, "email delivery failed"):
            process(entries, rpc, lambda *args: (_ for _ in ()).throw(OSError("SMTP down")), now=NOW)
        sent = []
        self.assertEqual(process(entries, rpc, lambda amount, *_: sent.append(amount), now=NOW),
                         ("measured", (15,)))
        self.assertEqual(sent, [15])

    def test_failed_milestone_does_not_delay_other_crossed_milestones(self):
        rpc = FakeRpc()
        entries = {"render": entry("50.00", "50.00"),
                   "supabase": entry(), "netlify": entry()}
        sent = []

        def send(threshold, *_):
            if threshold == 15:
                raise OSError("SMTP rejected one alert")
            sent.append(threshold)

        with self.assertRaisesRegex(RuntimeError, "email delivery failed"):
            process(entries, rpc, send, now=NOW)
        self.assertEqual(sent, [25, 35, 50])
        self.assertEqual(rpc.calls[0][0], "disable_video_upload_admission")
        self.assertEqual(process(entries, rpc, lambda threshold, *_: sent.append(threshold), now=NOW),
                         ("paused_projected_budget", (15,)))
        self.assertEqual(sent, [25, 35, 50, 15])

    def test_unexpected_claim_response_is_a_failure(self):
        entries = {"render": entry("15.00", "20.00"),
                   "supabase": entry(), "netlify": entry()}
        with self.assertRaisesRegex(RuntimeError, "claim"):
            process(entries, lambda *_: None, lambda *_: self.fail("email sent"), now=NOW)

    def test_invalid_billing_stops_intake_even_on_arithmetic_or_parsing_limits(self):
        for raw in (entry("1e1000000", "1e1000000"), "[" * 2000 + "0" + "]" * 2000):
            with self.subTest(kind="decimal" if raw.startswith("{") else "nested JSON"):
                rpc = FakeRpc()
                entries = {"render": raw, "supabase": entry(), "netlify": entry()}
                self.assertEqual(process(entries, rpc, lambda *_: self.fail("email sent"), now=NOW),
                                 ("paused_missing_cost_data", ()))
                self.assertEqual([name for name, _ in rpc.calls], ["disable_video_upload_admission"])

    def test_budget_rpc_opener_rejects_redirects(self):
        with patch("run_public_beta_budget_monitor.build_opener") as build_opener:
            SupabaseBudgetRpc("fixture-key")
        handlers = build_opener.call_args.args
        self.assertEqual(len(handlers), 1)
        request = Request("https://provider.example.invalid/rpc")
        self.assertIsNone(handlers[0].redirect_request(
            request, None, 302, "Found", {}, "https://other.example.invalid/rpc",
        ))

    def test_entry_rejects_billing_cycle_total_as_calendar_month(self):
        value = json.loads(entry())
        value["period_start"] = "2026-09-04"
        with self.assertRaisesRegex(ValueError, "calendar month"):
            parse_provider("netlify", json.dumps(value))

    def test_malformed_entries_fail_closed(self):
        for replacement in ({"month": "2026-09-32"}, {"checked_at": None}, {"actual_usd": "not a price"}):
            with self.subTest(replacement=replacement):
                bad = json.loads(entry())
                bad.update(replacement)
                rpc = FakeRpc()
                entries = {provider: entry() for provider in ("render", "supabase", "netlify")}
                entries["render"] = json.dumps(bad)
                self.assertEqual(process(entries, rpc, lambda *args: self.fail("email sent"), now=NOW),
                                 ("paused_missing_cost_data", ()))
                self.assertEqual([name for name, _ in rpc.calls], ["disable_video_upload_admission"])

    def test_invalid_email_configuration_stops_intake(self):
        rpc = FakeRpc()
        with patch.dict(os.environ, {
            "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY": "test-service-key",
            "PESO_BUDGET_EMAIL_ADDRESS": "invalid-address",
            "PESO_BUDGET_GMAIL_APP_PASSWORD": "test-app-password",
        }), patch("run_public_beta_budget_monitor.SupabaseBudgetRpc", return_value=rpc):
            self.assertEqual(main(), 1)
        self.assertEqual([name for name, _ in rpc.calls], ["disable_video_upload_admission"])

    def test_unusable_sender_config_stops_even_below_first_alert(self):
        # No milestone is due: validate local configuration before reporting a
        # healthy measurement, not only when SMTP eventually needs the sender.
        for environment in ("staging", "production"):
            for address, password in (
                ("operator@@example.invalid", "fixture-password"),
                ("operator@", "fixture-password"),
                ("operator+alerts@example.invalid", "   "),
            ):
                with self.subTest(environment=environment, address=address):
                    rpc = FakeRpc()
                    settings = {
                        "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY": "production-fixture",
                        "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY": "staging-fixture",
                        "PESO_BUDGET_EMAIL_ADDRESS": address,
                        "PESO_BUDGET_GMAIL_APP_PASSWORD": password,
                        "PESO_RENDER_BILLING_JSON": entry("1.00", "2.00"),
                        "PESO_SUPABASE_BILLING_JSON": entry("1.00", "2.00"),
                        "PESO_NETLIFY_BILLING_JSON": entry("1.00", "2.00"),
                    }
                    out, err = StringIO(), StringIO()
                    with (
                        patch.dict(os.environ, settings, clear=True),
                        patch("run_public_beta_budget_monitor.SupabaseBudgetRpc", return_value=rpc) as rpc_cls,
                        patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp,
                        patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                        redirect_stdout(out), redirect_stderr(err),
                    ):
                        mock_dt.now.return_value = NOW
                        mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                        self.assertEqual(main(["--environment", environment]), 1)
                    rpc_cls.assert_called_once_with(f"{environment}-fixture", environment=environment)
                    self.assertEqual(rpc.calls, [("disable_video_upload_admission", {})])
                    smtp.assert_not_called()
                    self.assertNotIn("measured", out.getvalue())
                    self.assertIn("Budget monitor failed", err.getvalue())
                    self.assertNotIn(address, err.getvalue())
                    self.assertNotIn("fixture-password", err.getvalue())

    def test_overhead_costs_trigger_stop_and_reject_bad_items(self):
        rpc = FakeRpc()
        entries = {"render": entry("10.00", "45.00"), "supabase": entry(), "netlify": entry()}
        overhead = json.dumps({"cloudflare": {"actual_usd": "1.00", "projected_usd": "2.00"},
                               "tax_buffer": {"actual_usd": "2.00", "projected_usd": "3.00"}})
        state, delivered = process(entries, rpc, lambda *_: None, overhead_raw=overhead, now=NOW)
        self.assertEqual(state, "paused_projected_budget")
        self.assertEqual(delivered, ())
        self.assertEqual([name for name, _ in rpc.calls], ["disable_video_upload_admission"])

        for bad in (
            '{"other": {"actual_usd": "1.00", "projected_usd": "1.00"}}',
            '{"domain": {"actual_usd": "-1.00", "projected_usd": "1.00"}}',
            '{"email": {"actual_usd": "1.00"}}',
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_overhead(bad)

    def test_freshness_boundary_and_invalid_heartbeat_use_only_the_selected_target(self):
        keys = {
            "staging": "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
            "production": "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
        }
        cases = (
            ((NOW - timedelta(hours=2)).isoformat(), True, 7200),
            ((NOW + timedelta(seconds=30)).isoformat(), True, -30),
            ((NOW - timedelta(hours=2, seconds=1)).isoformat(), False, 7201),
            ((NOW + timedelta(seconds=31)).isoformat(), False, -31),
            (None, False, None),
            ("", False, None),
            ("not-a-timestamp", False, None),
            (NOW.replace(tzinfo=None).isoformat(), False, None),
        )
        for environment, key in keys.items():
            for heartbeat, fresh, age in cases:
                with self.subTest(environment=environment, heartbeat=heartbeat):
                    out, err = StringIO(), StringIO()
                    settings = {name: f"fixture-{target}-key" for target, name in keys.items()}
                    if heartbeat is not None:
                        settings["PESO_BUDGET_LAST_RUN_AT"] = heartbeat
                    with (
                        patch.dict(os.environ, settings, clear=True),
                        patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                        patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                        patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp,
                        redirect_stdout(out),
                        redirect_stderr(err),
                    ):
                        mock_dt.now.return_value = NOW
                        mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                        result = main(["--environment", environment, "--check-freshness"])
                    self.assertEqual(result, 0 if fresh else 1)
                    report = {"mode": "check-freshness", "environment": environment,
                              "fresh": fresh, "age_seconds": age}
                    if fresh:
                        rpc.assert_not_called()
                    else:
                        rpc.assert_called_once_with(settings[key], environment=environment)
                        rpc.return_value.assert_called_once_with("disable_video_upload_admission", {})
                        report.update(shutdown_attempted=True, shutdown_called=True,
                                      shutdown_acknowledged=True)
                    smtp.assert_not_called()
                    self.assertEqual(json.loads(out.getvalue()), report)
                    self.assertEqual(err.getvalue(), "")

    def test_freshness_dry_run_reads_only_heartbeat_and_never_calls_services(self):
        cases = (
            ((NOW - timedelta(hours=2)).isoformat(), True, 7200),
            ((NOW - timedelta(hours=2, seconds=1)).isoformat(), False, 7201),
            ((NOW + timedelta(seconds=30)).isoformat(), True, -30),
            ((NOW + timedelta(seconds=31)).isoformat(), False, -31),
            ("", False, None),
            (None, False, None),
            ("private-invalid-heartbeat-canary", False, None),
            (NOW.replace(tzinfo=None).isoformat(), False, None),
        )
        for environment in ("production", "staging"):
            for heartbeat, fresh, age in cases:
                with self.subTest(environment=environment, heartbeat=heartbeat):
                    out, err = StringIO(), StringIO()
                    settings = {
                        "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY": "production-key-canary",
                        "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY": "staging-key-canary",
                        "PESO_BUDGET_GMAIL_APP_PASSWORD": "gmail-password-canary",
                    }

                    if heartbeat is not None:
                        settings["PESO_BUDGET_LAST_RUN_AT"] = heartbeat

                    def read_heartbeat(name, default):
                        self.assertEqual(name, "PESO_BUDGET_LAST_RUN_AT")
                        return settings.get(name, default)

                    with (
                        patch.dict(os.environ, settings, clear=True),
                        patch("run_public_beta_budget_monitor.os.getenv", side_effect=read_heartbeat) as getenv,
                        patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                        patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                        patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp,
                        redirect_stdout(out),
                        redirect_stderr(err),
                    ):
                        mock_dt.now.return_value = NOW
                        mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                        result = main(["--environment", environment, "--check-freshness-dry-run"])
                    self.assertEqual(result, 0 if fresh else 1)
                    getenv.assert_called_once_with("PESO_BUDGET_LAST_RUN_AT", "")
                    rpc.assert_not_called()
                    smtp.assert_not_called()
                    self.assertEqual(json.loads(out.getvalue()), {
                        "mode": "check-freshness-dry-run",
                        "environment": environment,
                        "fresh": fresh,
                        "age_seconds": age,
                        "would_stop": not fresh,
                        "shutdown_attempted": False,
                        "shutdown_called": False,
                        "shutdown_acknowledged": False,
                    })
                    self.assertEqual(err.getvalue(), "")
                    self.assertNotIn("canary", out.getvalue() + err.getvalue())

    def test_freshness_missing_target_key_never_falls_back_to_other_environment(self):
        keys = {
            "staging": "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
            "production": "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
        }
        for environment in keys:
            with self.subTest(environment=environment):
                out, err = StringIO(), StringIO()
                settings = {
                    name: "fixture-opposite-key" for target, name in keys.items()
                    if target != environment
                }
                with (
                    patch.dict(os.environ, settings, clear=True),
                    patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                    patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp,
                    redirect_stdout(out),
                    redirect_stderr(err),
                ):
                    result = main(["--environment", environment, "--check-freshness"])
                self.assertEqual(result, 1)
                rpc.assert_not_called()
                smtp.assert_not_called()
                self.assertEqual(json.loads(out.getvalue()), {
                    "mode": "check-freshness",
                    "environment": environment,
                    "fresh": False,
                    "age_seconds": None,
                    "shutdown_attempted": False,
                    "shutdown_called": False,
                    "shutdown_acknowledged": False,
                })
                self.assertIn("could not confirm intake shutdown", err.getvalue())
                self.assertNotIn("fixture-opposite-key", out.getvalue() + err.getvalue())

    def test_freshness_shutdown_error_is_redacted_and_unconfirmed(self):
        keys = {
            "staging": "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
            "production": "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
        }
        cases = (
            ((NOW - timedelta(hours=3)).isoformat(), 10800),
            (None, None),
            ("not-a-timestamp", None),
        )
        for environment, key in keys.items():
            for heartbeat, age in cases:
                for error_at in ("client_setup", "request"):
                    with self.subTest(environment=environment, heartbeat=heartbeat, error_at=error_at):
                        out, err = StringIO(), StringIO()
                        settings = {name: f"fixture-{target}-key" for target, name in keys.items()}
                        if heartbeat is not None:
                            settings["PESO_BUDGET_LAST_RUN_AT"] = heartbeat
                        with (
                            patch.dict(os.environ, settings, clear=True),
                            patch("run_public_beta_budget_monitor.SupabaseBudgetRpc") as rpc,
                            patch("run_public_beta_budget_monitor.datetime") as mock_dt,
                            patch("run_public_beta_budget_monitor.smtplib.SMTP_SSL") as smtp,
                            redirect_stdout(out),
                            redirect_stderr(err),
                        ):
                            mock_dt.now.return_value = NOW
                            mock_dt.fromisoformat.side_effect = datetime.fromisoformat
                            # An error may occur before sending, or after a remote
                            # commit whose response was lost. Neither confirms stop.
                            failing = rpc if error_at == "client_setup" else rpc.return_value
                            failing.side_effect = RuntimeError("private provider detail")
                            result = main(["--environment", environment, "--check-freshness"])
                        self.assertEqual(result, 1)
                        rpc.assert_called_once_with(settings[key], environment=environment)
                        if error_at == "request":
                            rpc.return_value.assert_called_once_with("disable_video_upload_admission", {})
                        else:
                            rpc.return_value.assert_not_called()
                        smtp.assert_not_called()
                        self.assertEqual(json.loads(out.getvalue()), {
                            "mode": "check-freshness",
                            "environment": environment,
                            "fresh": False,
                            "age_seconds": age,
                            "shutdown_attempted": True,
                            "shutdown_called": None,
                            "shutdown_acknowledged": False,
                        })
                        self.assertIn("could not confirm intake shutdown", err.getvalue())
                        for private in ("private provider detail", *settings.values()):
                            self.assertNotIn(private, out.getvalue() + err.getvalue())

    def test_staging_budget_workflow_targets_staging_environment(self):
        from pathlib import Path
        wf = Path(__file__).resolve().parent.parent / ".github/workflows/public-beta-budget-staging.yml"
        text = wf.read_text()
        self.assertIn("PESO_STAGING_BUDGET_MONITOR_ENABLED == 'true'", text)
        self.assertIn("PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY", text)
        self.assertIn("--environment staging", text)
        self.assertIn("PESO_OVERHEAD_COSTS_JSON", text)


if __name__ == "__main__":
    unittest.main()
