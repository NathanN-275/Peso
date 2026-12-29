"""Wholly synthetic receipts; never evidence of a hosted window or owner approval."""
from copy import deepcopy
from datetime import timedelta
import unittest
from unittest.mock import patch

from check_staging_activation import CONFIG, HOLDING, PROOFS, check, read, unique, utc

NOW = utc("2032-04-01T12:05:00Z")


def fixture():
    binding = read(CONFIG / "staging-web-release-binding.json")
    window = dict(start_utc="2032-04-01T12:00:00Z", end_utc="2032-04-01T13:00:00Z",
                  duration_minutes=60, ceiling_cents=75)
    plan = dict(source_sha="f"*40, window=window, rollback=dict(holding_deploy=HOLDING))
    receipt = dict(phase="held", target_sha=plan["source_sha"], window=deepcopy(window),
                   observed_utc="2032-04-01T12:03:00Z", api_origin=binding["api_url"],
                   web=dict(site_id=binding["site_id"], origin=binding["site_origin"], deploy_id=HOLDING),
                   services={}, queue=dict(queued=0, processing=0, retry_wait=0, all_producers_fenced=True),
                   proofs=dict.fromkeys(PROOFS, True), runtime=None)
    for role, token in (("api", "a"), ("worker", "b")):
        baseline = dict(source_sha="c"*40, deploy_id="dep-"+token*20)
        plan["rollback"][role] = dict(baseline, pre_deploy_command="")
        receipt["services"][role] = dict(baseline, service_id=binding[role+"_service_id"],
            database_url=binding["supabase_url"], credential_project_ref=binding["supabase_url"].split("/")[2].split(".")[0],
            auto_deploy=False, state="suspended", pre_deploy_command="",
            docker_command=("python -m uvicorn app.staging_origin:create_staging_api --factory "
                            "--host 0.0.0.0 --port 10000 --no-proxy-headers" if role == "api"
                            else "python -m app.jobs.analysis_worker"),
            upload_reservations_enabled=role == "worker", analysis_intake_enabled=False, private_media_enabled=False)
    receipt["services"]["api"]["health_check_path"] = "/health"
    plan["rollback"]["api"].update(docker_command=receipt["services"]["api"]["docker_command"],
                                   health_check_path="/health")
    receipt["budget"] = dict(providers={name: dict(month="2032-04", observed_utc="2032-04-01T11:59:00Z",
            actual_cents=100, projected_cents=500) for name in ("render", "netlify", "supabase")},
        other_monthly_cents=20, reserve_cents=50, incremental_max_cents=60)
    return plan, receipt


def running(held):
    receipt = deepcopy(held)
    receipt.update(phase="running", observed_utc="2032-04-01T12:04:00Z",
                   runtime=dict(owner_api_allowed=True, anonymous_api_denied=True,
                                wrong_owner_denied=True, direct_origin_protection_verified=True))
    for role, token in (("api", "d"), ("worker", "e")):
        receipt["services"][role].update(state="running", source_sha=receipt["target_sha"], deploy_id="dep-"+token*20)
    return receipt


def assert_deploy_trigger_evidence(case, receipt, verify):
    # Field names intentionally independent of the validator: old receipts omit both.
    keys = ("blueprint_sync_fenced", "deploy_hooks_fenced")
    valid = deepcopy(receipt)
    valid["proofs"].update(dict.fromkeys(keys, True))
    case.assertFalse(verify(valid)["authorization_granted"])
    legacy = deepcopy(valid)
    for key in keys:
        del legacy["proofs"][key]
    with case.assertRaisesRegex(ValueError, "Missing"):
        verify(legacy)
    for key in keys:
        for invalid, diagnostic in ((None, "unknown"), (1, "unknown"), (False, "not fenced"), ("omit", "Missing")):
            with case.subTest(phase=receipt["phase"], proof=key, invalid=invalid):
                sample = deepcopy(valid)
                if invalid == "omit":
                    del sample["proofs"][key]
                else:
                    sample["proofs"][key] = invalid
                with case.assertRaisesRegex(ValueError, diagnostic):
                    verify(sample)


class StagingActivationTests(unittest.TestCase):
    def setUp(self):
        deny_network = patch("socket.socket", side_effect=AssertionError("network forbidden"))
        deny_network.start()
        self.addCleanup(deny_network.stop)
        self.plan, self.held = fixture()

    def verify(self, receipt, **kw):
        if receipt["phase"] == "restored":
            kw.setdefault("running", running(self.held))
        return check(self.plan, receipt, now=kw.pop("now", NOW), **kw)

    def blocked_changes(self, receipt, changes, **kw):
        for path, bad in changes:
            with self.subTest(path=path, bad=bad), self.assertRaises(ValueError):
                sample = deepcopy(receipt)
                parent = sample
                keys = path.split(".")
                for key in keys[:-1]:
                    parent = parent[key]
                parent[keys[-1]] = bad
                self.verify(sample, **kw)

    def test_saved_settings_cannot_substitute_for_rollback_settings(self):
        for field, value in (("health_check_path", "/health/ready"), ("docker_command", ""),
                             ("pre_deploy_command", "migrate"), ("pre_deploy_command", None)):
            plan = deepcopy(self.plan)
            plan["rollback"]["api"][field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "rollback command|Rollback pre-deploy"):
                check(plan, self.held, now=NOW)
        del self.plan["rollback"]["api"]["health_check_path"]
        with self.assertRaises(ValueError):
            self.verify(self.held)

    def test_worker_rollback_cannot_run_a_hook(self):
        self.plan["rollback"]["worker"]["pre_deploy_command"] = "migrate"
        with self.assertRaisesRegex(ValueError, "pre-deploy"):
            self.verify(self.held)

    def test_only_api_has_a_public_liveness_probe(self):
        for role in ("api", "worker"):
            sample = deepcopy(self.held)
            if role == "api":
                del sample["services"][role]["health_check_path"]
            else:
                sample["services"][role]["health_check_path"] = "/health"
            with self.subTest(role=role), self.assertRaises(ValueError):
                self.verify(sample)
        self.blocked_changes(self.held, [("services.api.health_check_path", path)
                                         for path in (None, "", "/health/ready", "/health/")])

    def test_held_needs_no_future_deploy_or_runtime_proof(self):
        result = self.verify(self.held)
        self.assertEqual(result, dict(receipt_phase="held", all_in_bound_usd="16.45", provider_verified=False,
                                      authorization_granted=False, upload_or_analysis_proven=False))

    def test_valid_running_and_restored_sequences(self):
        self.assertEqual(self.verify(running(self.held), held=self.held)["receipt_phase"], "running")
        self.assertEqual(self.verify(dict(self.held, phase="restored", observed_utc="2032-04-01T12:05:00Z"), held=self.held)["receipt_phase"], "restored")

    def test_compute_window_requires_fenced_empty_queue_in_every_phase(self):
        for phase, receipt in (("held", self.held), ("running", running(self.held)),
                               ("restored", dict(self.held, phase="restored", observed_utc="2032-04-01T12:05:00Z"))):
            prior = {} if phase == "held" else {"held": self.held}
            missing = deepcopy(receipt)
            missing.pop("queue", None)
            with self.subTest(phase=phase, case="missing"), self.assertRaises(ValueError):
                self.verify(missing, **prior)
            for path, value in (("queued", 1), ("processing", 1), ("retry_wait", 1),
                                ("queued", False), ("processing", 0.0), ("retry_wait", -1),
                                ("all_producers_fenced", False), ("all_producers_fenced", 1)):
                with self.subTest(phase=phase, field=path, value=value):
                    self.blocked_changes(receipt, [("queue." + path, value)], **prior)

    def test_compute_only_service_settings_required_in_every_phase(self):
        for phase, receipt in (("held", self.held), ("running", running(self.held)),
                               ("restored", dict(self.held, phase="restored", observed_utc="2032-04-01T12:05:00Z"))):
            prior = {} if phase == "held" else {"held": self.held}
            for role in ("api", "worker"):
                for key, bad_values in (
                    ("docker_command", ("", "python -m uvicorn app.main:app", None)),
                    ("pre_deploy_command", ("migrate", " ", None, False)),
                    ("upload_reservations_enabled", (role == "api", int(role == "worker"))),
                    ("analysis_intake_enabled", (True, 0, "false")),
                    ("private_media_enabled", (True, 0, "false")),
                ):
                    path = f"services.{role}.{key}"
                    missing = deepcopy(receipt)
                    missing["services"][role].pop(key, None)
                    with self.subTest(phase=phase, missing=path), self.assertRaises(ValueError):
                        self.verify(missing, **prior)
                    self.blocked_changes(receipt, [(path, value) for value in bad_values], **prior)

    def test_binding_and_credential_substitution(self):
        old = read(CONFIG / "combined-web-release-binding.json")
        prod = read(CONFIG / "public-beta-owner-preferences.json")["supabase_project_ref"]
        changes = [("api_origin", "https://usepeso.com"), ("web.origin", "https://usepeso.com"),
                   ("web.site_id", None), ("web.deploy_id", "0"*24)]
        for role in ("api", "worker"):
            changes.extend([("services."+role+"."+k, v) for k,v in (
                ("service_id", old[role+"_service_id"]), ("credential_project_ref", prod),
                ("database_url", "https://"+prod+".supabase.co"), ("auto_deploy", True),
                ("auto_deploy", 0), ("state", "running"), ("source_sha", "e"*40))])
        self.blocked_changes(self.held, changes)

    def test_approvals_exact_and_clock_fresh(self):
        self.blocked_changes(self.held, [("target_sha", "e"*40), ("window.ceiling_cents", 76),
            ("window.duration_minutes", 59), ("window.start_utc", "2032-04-01T11:59:00Z"),
            ("observed_utc", "2032-04-01T12:06:00Z"), ("observed_utc", "2032-04-01T11:59:59Z")])
        for dt in (-6, 16, 46, 55):
            with self.subTest(dt=dt), self.assertRaises(ValueError):
                self.verify(self.held, now=NOW+timedelta(minutes=dt))

    def test_deploy_trigger_evidence_each_phase(self):
        active = running(self.held)
        restored = dict(self.held, phase="restored", observed_utc="2032-04-01T12:05:00Z")
        for receipt, prior in ((self.held, {}), (active, {"held": self.held}),
                               (restored, {"held": self.held, "running": active})):
            assert_deploy_trigger_evidence(self, receipt, lambda r: self.verify(r, **prior))

    def test_shutdown_margin_even_with_fresh_readbacks(self):
        now = utc("2032-04-01T12:50:00Z")
        self.held["observed_utc"] = "2032-04-01T12:49:00Z"
        with self.assertRaises(ValueError):
            self.verify(self.held, now=now)

    def test_types_and_all_isolation_controls(self):
        self.blocked_changes(self.held, [("proofs."+k, 1) for k in PROOFS] +
                             [("proofs", {}), ("runtime", {}), ("unexpected", "forbidden")])
        with self.assertRaises(ValueError):
            unique([("x", 1), ("x", 1)])

    def test_running_requires_prior_held_and_its_baseline(self):
        live = running(self.held)
        for held in (None, live, dict(self.held, observed_utc="2032-04-01T12:06:00Z"),
                     dict(self.held, target_sha="e"*40)):
            with self.assertRaises(ValueError):
                self.verify(live, held=held)
        self.blocked_changes(live, [("services.worker.source_sha", "e"*40), ("services.api.deploy_id", None),
            ("services.worker.deploy_id", live["services"]["api"]["deploy_id"]),
            ("services.api.deploy_id", self.held["services"]["api"]["deploy_id"]),
            ("services.api.deploy_id", self.held["services"]["worker"]["deploy_id"]), ("runtime", {}),
            ("runtime.wrong_owner_denied", False), ("runtime.direct_origin_protection_verified", 1)], held=self.held)

    def test_restored_requires_exact_retained_ids_and_suspension(self):
        self.blocked_changes(dict(self.held, phase="restored", observed_utc="2032-04-01T12:05:00Z"), [
            ("services.worker.deploy_id", "dep-"+"e"*20), ("services.api.state", "running"),
            ("web.deploy_id", "c"*24)], held=self.held)

    def test_new_rollback_deployment_requires_positive_provider_lineage(self):
        receipt = dict(deepcopy(self.held), phase="restored", observed_utc="2032-04-01T12:05:00Z")
        baseline = self.plan["rollback"]["worker"]["deploy_id"]
        receipt["services"]["worker"].update(deploy_id="dep-"+"g"*20, rollback_lineage=dict(
            target_deploy_id=baseline, provider_artifact_identity_matched=True, effective_settings_restored=True))
        self.assertEqual(self.verify(receipt, held=self.held)["receipt_phase"], "restored")
        self.blocked_changes(receipt, [("services.worker.rollback_lineage.target_deploy_id", "dep-"+"c"*20),
            ("services.worker.rollback_lineage.provider_artifact_identity_matched", False),
            ("services.worker.rollback_lineage.effective_settings_restored", 1),
            ("services.worker.source_sha", "e"*40)], held=self.held)

    def test_restoration_rejects_reuse_of_either_running_deployment(self):
        live = running(self.held)
        for role in ("api", "worker"):
            for service in live["services"].values():
                restored = dict(deepcopy(self.held), phase="restored", observed_utc="2032-04-01T12:05:00Z")
                target = restored["services"][role]
                target.update(deploy_id=service["deploy_id"], rollback_lineage=dict(
                    target_deploy_id=target["deploy_id"], provider_artifact_identity_matched=True,
                    effective_settings_restored=True))
                with self.subTest(role=role, deployment=service["deploy_id"]), self.assertRaisesRegex(
                        ValueError, "cannot prove rollback"):
                    self.verify(restored, held=self.held, running=live)

    def test_all_includes_full_approved_ceiling_other_costs_and_positive_reserve(self):
        budget = self.held["budget"]
        budget["other_monthly_cents"] = 3374
        self.assertEqual(self.verify(self.held)["all_in_bound_usd"], "49.99")
        self.blocked_changes(self.held, [("budget.other_monthly_cents", 3375),
            ("budget.incremental_max_cents", 76), ("budget.reserve_cents", 0),
            ("budget.incremental_max_cents", -1), ("budget.reserve_cents", True),
            ("budget.providers", {}), ("budget.providers.render.month", "2032-03"),
            ("budget.providers.render.projected_cents", 0),
            ("budget.providers.netlify.observed_utc", "2032-03-31T00:00:00Z")])

    def test_no_approval_oversized_duration_or_cross_month(self):
        for edits in (dict(duration_minutes=61), dict(end_utc="2032-05-01T13:00:00Z"),
                      dict(start_utc="2032-04-01T12:00:00+00:00")):
            plan, receipt = fixture()
            plan["window"].update(edits)
            receipt["window"].update(edits)
            with self.assertRaises(ValueError):
                check(plan, receipt, now=NOW)


if __name__ == "__main__":
    unittest.main()
