from copy import deepcopy
import unittest
from unittest.mock import patch
import check_staging_activation as api_only
from test_check_staging_activation import fixture, running, NOW, assert_deploy_trigger_evidence
from check_staging_activation import check

class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.plan, self.held = fixture()
        self.plan.update(scope="api-only")
        self.enterContext(patch.object(api_only, "REVIEWED_REHEARSAL_SHA", self.plan["source_sha"]))
        self.enterContext(patch.object(api_only, "REVIEWED_REHEARSAL_API_HOST", None))
        self.enterContext(patch.object(api_only, "REVIEWED_REHEARSAL_API_SERVICE_ID", None))
        self.pin_recovery()
        self.held["services"]["api"]["docker_command"] = api_only.REHEARSAL_COMMAND
        self.plan["rollback"]["api"]["docker_command"] = api_only.REHEARSAL_COMMAND
        self.held["target_sha"] = self.plan["source_sha"]
        self.held["budget"]["reserve_cents"] = 500
        self.held["proofs"].update(owner_mfa_verified=True, accepted_work_preserved=True,
            worker_continuously_suspended=True, no_retained_image_started=True, geo_current=True)
        self.active = running(self.held)
        self.active["runtime"].update(foreign_origin_denied=True, owner_product_routes_denied=True)
        self.active["services"]["worker"] = deepcopy(self.held["services"]["worker"])
        self.active["observed_utc"] = "2032-04-01T12:04:00Z"
        self.restored = dict(deepcopy(self.held), phase="restored", observed_utc="2032-04-01T12:05:00Z")

    def pin_recovery(self):
        api = self.plan["rollback"]["api"]
        self.enterContext(patch.object(api_only, "REVIEWED_API_RECOVERY",
                                       (api["source_sha"], api["deploy_id"])))

    def verify(self, r):
        return check(self.plan, r, now=NOW, held=None if r["phase"]=="held" else self.held,
                     running=self.active if r["phase"]=="restored" else None)

    def test_sequence(self):
        for r in (self.held, self.active, self.restored):
            outcome = self.verify(r)
            self.assertFalse(outcome["authorization_granted"])
            self.assertEqual(outcome["scope"], "api-only")

    def test_deploy_trigger_evidence_each_phase(self):
        for receipt in (self.held, self.active, self.restored):
            assert_deploy_trigger_evidence(self, receipt, self.verify)

    def test_legacy_predecessor_cannot_support_a_new_readback(self):
        for phase, predecessor in ((self.active, self.held), (self.restored, self.active)):
            with self.subTest(phase=phase["phase"]), patch.dict(predecessor["proofs"], clear=False):
                del predecessor["proofs"]["deploy_hooks_fenced"]
                with self.assertRaisesRegex(ValueError, "Missing"):
                    self.verify(phase)

    def test_reject_drift(self):
        for r in (self.held, self.active, self.restored):
            for path, value in [
                ("services.worker.state","running"), ("services.worker.deploy_id","dep-"+"9"*20),
                ("services.worker.source_sha","a"*40), ("services.api.analysis_intake_enabled",True),
                ("services.api.upload_reservations_enabled",True), ("services.api.private_media_enabled",0),
                ("services.api.health_check_path", "/health/ready"),
                ("services.api.pre_deploy_command", "migrate"),
                ("services.worker.pre_deploy_command", None),
                ("queue.queued",1), ("queue.all_producers_fenced",False),
                ("budget.reserve_cents",499), ("budget.other_monthly_cents",2925),
                *[("proofs."+key,False) for key in r["proofs"]]]:
                with self.subTest(phase=r["phase"],path=path), self.assertRaises(ValueError):
                    copy=deepcopy(r)
                    obj=copy
                    *keys,last=path.split(".")
                    for k in keys:
                        obj=obj[k]
                    obj[last]=value
                    self.verify(copy)

    def test_require_actual_owner_and_denials(self):
        for key in self.active["runtime"]:
            r=deepcopy(self.active)
            r["runtime"][key]=False
            with self.assertRaises(ValueError):
                self.verify(r)

    def test_pair_is_not_api_only(self):
        with self.assertRaises(ValueError):
            self.verify(running(self.held))
        self.plan.pop("scope")
        with self.assertRaises(ValueError):
            self.verify(self.held)

    def test_missing_recovery_review_blocks_each_phase(self):
        with patch.object(api_only, "REVIEWED_API_RECOVERY", None):
            for receipt in (self.held, self.active, self.restored):
                with self.subTest(phase=receipt["phase"]), self.assertRaisesRegex(ValueError, "recovery pin"):
                    self.verify(receipt)

    def test_plan_and_receipt_cannot_select_an_unreviewed_recovery(self):
        for field, value in (("source_sha", "95b2a90f7b2a4a7a50c03fc07c946194272cc5b6"),
                             ("deploy_id", "dep-" + "7" * 20)):
            plan, held = deepcopy(self.plan), deepcopy(self.held)
            plan["rollback"]["api"][field] = held["services"]["api"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "recovery pin"):
                check(plan, held, now=NOW)

    def test_product_rollback_is_incompatible_with_health_only(self):
        self.plan["rollback"]["api"]["docker_command"] = api_only.COMMANDS["api"]
        with self.assertRaisesRegex(ValueError, "rollback command"):
            self.verify(self.held)

    def test_prior_api_without_staging_module(self):
        old = "b586bbedc45cf0b57568ccbce97059988d71f8b3"
        self.plan["rollback"]["api"]["source_sha"] = old
        self.held["services"]["api"]["source_sha"] = old
        with self.assertRaisesRegex(ValueError, "lacks app.staging_origin"):
            self.verify(self.held)

    def test_retained_api_missing_factory(self):
        old = "3fde3b4a5723fdccad958c7dc31ba374a665f314"
        self.plan["rollback"]["api"]["source_sha"]=old
        self.held["services"]["api"]["source_sha"]=old
        with self.assertRaisesRegex(ValueError,"lacks app.staging_origin"):
            self.verify(self.held)

    def test_unsupported_sources_and_product_command(self):
        with patch.object(api_only, "REVIEWED_REHEARSAL_SHA", None), self.assertRaisesRegex(ValueError,"pin"):
            self.verify(self.held)
        with patch.object(api_only, "REVIEWED_REHEARSAL_SHA", "a"*40), self.assertRaisesRegex(ValueError,"pin"):
            self.verify(self.held)
        for receipt in (self.held, self.active, self.restored):
            sample = deepcopy(receipt)
            api = sample["services"]["api"]
            api["docker_command"] = api["docker_command"].replace("create_staging_rehearsal", "create_staging_api")
            with self.assertRaisesRegex(ValueError, "command mismatch"):
                self.verify(sample)

    def replacement(self, deploy_id):
        result = deepcopy(self.restored)
        api = result["services"]["api"]
        api["rollback_lineage"] = dict(target_deploy_id=api["deploy_id"],
            provider_artifact_identity_matched=True, effective_settings_restored=True)
        api["deploy_id"] = deploy_id
        return result

    def test_running_id_never_proves_restore_even_with_lineage(self):
        for same_source in (False, True):
            if same_source:
                for baseline in (self.plan["rollback"], self.held["services"]):
                    baseline["api"]["source_sha"] = self.plan["source_sha"]
                self.restored["services"]["api"]["source_sha"] = self.plan["source_sha"]
                self.pin_recovery()
            with self.subTest(same_source=same_source), self.assertRaisesRegex(ValueError, "cannot prove rollback"):
                self.verify(self.replacement(self.active["services"]["api"]["deploy_id"]))

    def test_distinct_replacement_needs_matching_lineage(self):
        result = self.replacement("dep-"+"7"*20)
        self.assertEqual(self.verify(result)["receipt_phase"], "restored")
        result["services"]["api"]["rollback_lineage"]["target_deploy_id"] = self.active["services"]["api"]["deploy_id"]
        with self.assertRaises(ValueError):
            self.verify(result)

    def test_restore_revalidates_original_running_receipt(self):
        for sample in (None, self.held, self.restored, dict(self.active, target_sha="0"*40),
                       dict(self.active, runtime={}), dict(self.active, queue={})):
            with self.assertRaises(ValueError):
                check(self.plan,self.restored,now=NOW,held=self.held,running=sample)

    def test_running_must_be_strictly_between_held_and_restored(self):
        for minute in ("02","03","05","06"):
            self.active["observed_utc"] = f"2032-04-01T12:{minute}:00Z"
            with self.subTest(minute=minute), self.assertRaises(ValueError):
                self.verify(self.restored)

    def test_option_a_isolated_host_and_service_pins(self):
        alt_host = "api-staging-rehearsal.usepeso.com"
        alt_service = "srv-" + "z" * 20
        with patch.object(api_only, "REVIEWED_REHEARSAL_API_HOST", alt_host), \
             patch.object(api_only, "REVIEWED_REHEARSAL_API_SERVICE_ID", alt_service):
            # Default receipts still fail when Option A pins are set.
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                self.verify(self.held)
            held = deepcopy(self.held)
            active = deepcopy(self.active)
            restored = deepcopy(self.restored)
            for item in (held, active, restored):
                item["api_origin"] = f"https://{alt_host}"
                item["services"]["api"]["service_id"] = alt_service
            self.assertEqual(check(self.plan, held, now=NOW)["scope"], "api-only")
            self.assertEqual(check(self.plan, active, now=NOW, held=held)["receipt_phase"], "running")
            self.assertEqual(check(self.plan, restored, now=NOW, held=held, running=active)["receipt_phase"], "restored")
        for bad_host in ("*.usepeso.com", "https://api-staging.usepeso.com", "foo.onrender.com", "localhost"):
            with self.subTest(bad_host=bad_host), \
                 patch.object(api_only, "REVIEWED_REHEARSAL_API_HOST", bad_host), \
                 self.assertRaisesRegex(ValueError, "host pin"):
                self.verify(self.held)
        for bad_srv in ("bad-id", self.held["services"]["worker"]["service_id"]):
            with self.subTest(bad_srv=bad_srv), \
                 patch.object(api_only, "REVIEWED_REHEARSAL_API_SERVICE_ID", bad_srv), \
                 self.assertRaisesRegex(ValueError, "service pin"):
                self.verify(self.held)
