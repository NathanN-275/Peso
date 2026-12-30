"""Synthetic transaction-seam tests. No application or provider imports."""
import unittest
from dataclasses import replace
from failed_upload_cleanup import (
    Binding, Snapshot, acknowledge_abandonment, read_cleanup_status,
)

OWNER = "11111111-1111-4111-8111-111111111111"
VIDEO = "22222222-2222-4222-8222-222222222222"
RESERVATION = "33333333-3333-4333-8333-333333333333"
JOB = "44444444-4444-4444-8444-444444444444"
OBS1 = "55555555-5555-4555-8555-555555555555"
OBS2 = "66666666-6666-4666-8666-666666666666"
PROOF = "77777777-7777-4777-8777-777777777777"
SOURCE = f"{OWNER}/source/{RESERVATION}.mp4"
KEY = Binding(OWNER, VIDEO, RESERVATION, 1, "supabase", "videos", SOURCE)


def fresh(**changes):
    return replace(Snapshot(KEY, KEY, "uploaded", "pending", False, False,
                            "verified", (SOURCE,), (), False, True, 1), **changes)


class CleanupContractTest(unittest.TestCase):
    def test_abandonment_commits_pending_receipt_not_deletion(self):
        original = fresh()
        state, code = acknowledge_abandonment(original, KEY, checks_verified=True, abandonment_authorized=True)
        self.assertEqual(code, "cleanup_recorded")
        self.assertEqual(state.video_status, "failed")
        self.assertTrue(state.discarded)
        self.assertEqual(state.reservation_state, "verified")
        self.assertEqual(state.pending_write_records, 1)
        self.assertEqual(state.video_paths, (SOURCE,))
        self.assertEqual(read_cleanup_status(state, KEY, checks_verified=True),
                         {"access_revoked": True, "cleanup_state": "pending",
                          "storage_observation": "not_observed",
                          "source_cleanup_verified": False,
                          "charge_release_authorized": False})

    def test_queue_and_cleanup_are_mutually_exclusive_and_replay_is_readback(self):
        from failed_upload_cleanup import accept_initial_analysis
        initial = fresh()
        queued, code = accept_initial_analysis(initial, KEY, JOB,
                                                checks_verified=True, capacity_available=True)
        self.assertEqual(code, "analysis_accepted")
        self.assertEqual(queued.accepted_jobs, (JOB,))
        self.assertEqual(queued.reservation_state, "consumed")
        self.assertEqual(acknowledge_abandonment(queued, KEY, checks_verified=True, abandonment_authorized=True),
                         (queued, "denied"))
        self.assertEqual(accept_initial_analysis(queued, KEY, JOB,
                                                 checks_verified=True, capacity_available=False),
                         (queued, "existing_job"))
        self.assertEqual(acknowledge_abandonment(replace(queued, video_status="failed"), KEY,
                                                 checks_verified=True, abandonment_authorized=True)[1], "denied")

        abandoned, _ = acknowledge_abandonment(initial, KEY, checks_verified=True, abandonment_authorized=True)
        self.assertEqual(accept_initial_analysis(abandoned, KEY, JOB,
                                                 checks_verified=True, capacity_available=True),
                         (abandoned, "denied"))
        self.assertEqual(acknowledge_abandonment(abandoned, KEY, checks_verified=True, abandonment_authorized=True),
                         (abandoned, "existing_receipt"))
        self.assertEqual(accept_initial_analysis(initial, KEY, JOB,
                                                 checks_verified=True, capacity_available=False),
                         (initial, "queue_full"))

    def test_failed_and_lost_remove_ack_are_observations_only(self):
        from failed_upload_cleanup import Observation, record_storage_observation
        abandoned, _ = acknowledge_abandonment(fresh(), KEY, checks_verified=True, abandonment_authorized=True)
        for outcome in ("failed", "unknown", "remove_acknowledged"):
            with self.subTest(outcome=outcome):
                observation = Observation(KEY, OBS1, outcome)
                pending, code = record_storage_observation(abandoned, KEY, observation,
                                                           checks_verified=True)
                self.assertEqual(code, "observation_recorded")
                self.assertEqual(read_cleanup_status(pending, KEY, checks_verified=True),
                                 {"access_revoked": True, "cleanup_state": "pending",
                                  "storage_observation": outcome, "source_cleanup_verified": False,
                                  "charge_release_authorized": False})
                self.assertEqual(record_storage_observation(pending, KEY, observation,
                                                            checks_verified=True),
                                 (pending, "existing_observation"))
                changed = replace(observation, outcome="unknown" if outcome != "unknown" else "failed")
                self.assertEqual(record_storage_observation(pending, KEY, changed,
                                                            checks_verified=True), (pending, "denied"))

    def test_independent_exact_completion_and_existing_fences_both_required(self):
        from failed_upload_cleanup import CompletionProof, Observation, record_storage_observation, settle_exact_source
        held, _ = acknowledge_abandonment(fresh(), KEY, checks_verified=True, abandonment_authorized=True)
        held, _ = record_storage_observation(held, KEY, Observation(KEY, OBS1, "remove_acknowledged"),
                                              checks_verified=True)
        proof = CompletionProof(KEY, (OBS1,), PROOF, True, True)
        self.assertEqual(settle_exact_source(held, KEY, proof, checks_verified=True),
                         (held, "denied"))
        self.assertFalse(read_cleanup_status(held, KEY, checks_verified=True)["source_cleanup_verified"])
        self.assertEqual(held.pending_write_records, 1)

        # An independent synthetic snapshot with no existing pending-write fence.
        # The prototype has no action that clears those records or their charge.
        pending, _ = acknowledge_abandonment(fresh(pending_write_records=0), KEY, checks_verified=True, abandonment_authorized=True)
        pending, _ = record_storage_observation(pending, KEY, Observation(KEY, OBS1, "failed"),
                                                 checks_verified=True)
        for changed in (replace(proof, provider_absence_verified=False),
                        replace(proof, existing_fences_clear_verified=False),
                        replace(proof, provider_absence_verified=1),
                        replace(proof, evidence_id=OBS1),
                        replace(proof, binding=replace(KEY, video_id=JOB))):
            self.assertEqual(settle_exact_source(pending, KEY, changed, checks_verified=True),
                             (pending, "denied"))
        self.assertEqual(settle_exact_source(pending, KEY, proof, checks_verified=False),
                         (pending, "denied"))
        later, _ = record_storage_observation(pending, KEY, Observation(KEY, OBS2, "unknown"),
                                              checks_verified=True)
        self.assertEqual(settle_exact_source(later, KEY, proof, checks_verified=True),
                         (later, "denied"))  # A stale proof cannot settle a later observation.
        current = replace(proof, observation_ids=(OBS1, OBS2))
        settled, code = settle_exact_source(later, KEY, current, checks_verified=True)
        self.assertEqual(code, "source_verified")
        self.assertEqual(read_cleanup_status(settled, KEY, checks_verified=True),
                         {"access_revoked": True, "cleanup_state": "source_verified",
                          "storage_observation": "unknown", "source_cleanup_verified": True,
                          "charge_release_authorized": False})
        self.assertEqual(settle_exact_source(settled, KEY, current, checks_verified=True),
                         (settled, "existing_settlement"))
        self.assertIsNone(read_cleanup_status(settled, KEY, checks_verified=False))
        self.assertEqual(record_storage_observation(settled, KEY, Observation(KEY, JOB, "failed"),
                                                    checks_verified=True), (settled, "denied"))

    def test_ineligible_or_malformed_snapshot_does_not_create_receipt(self):
        # No broad orphan sweep: old discarded/failed/consumed or ambiguous records
        # cannot be inferred to be unaccepted abandonment.
        from failed_upload_cleanup import accept_initial_analysis
        for changes in (
            {"video_status": "failed"}, {"video_status": "completed"},
            {"video_status": "queued"}, {"is_saved": True}, {"save_state": "saved"},
            {"discarded": True}, {"reservation_state": "consumed"},
            {"accepted_jobs": (JOB,)}, {"other_dependencies": True},
            {"owner_active": False}, {"pending_write_records": True},
            {"video_paths": ()}, {"video_paths": [SOURCE]},
            {"video_paths": (SOURCE, SOURCE)}, {"video_paths": (SOURCE, f"{OWNER}/playback/{VIDEO}.mp4")},
            {"video_paths": (f"{JOB}/source/{RESERVATION}.mp4",)},
            {"reservation": replace(KEY, video_id=JOB)}, {"reservation": replace(KEY, source_path=SOURCE + ".extra")},
            {"video": replace(KEY, provider="azure")}, {"is_saved": 0},
            {"accepted_jobs": (JOB, JOB)}, {"accepted_jobs": [JOB]},
        ):
            with self.subTest(changes=changes):
                rejected = fresh(**changes)
                self.assertEqual(acknowledge_abandonment(rejected, KEY, checks_verified=True, abandonment_authorized=True),
                                 (rejected, "denied"))
                self.assertIsNone(read_cleanup_status(rejected, KEY, checks_verified=True))
                self.assertEqual(accept_initial_analysis(rejected, KEY, JOB, checks_verified=True,
                                                         capacity_available=True), (rejected, "denied"))

    def test_request_identity_and_explicit_abandonment_not_inferred(self):
        initial = fresh()
        for binding in (replace(KEY, owner_id=JOB), replace(KEY, video_id=JOB),
                        replace(KEY, reservation_id=JOB), replace(KEY, bucket="profile-avatars"),
                        replace(KEY, source_path=SOURCE + "/../x"), replace(KEY, owner_id=OWNER.upper() + " ")):
            with self.subTest(binding=binding):
                self.assertEqual(acknowledge_abandonment(initial, binding, checks_verified=True, abandonment_authorized=True),
                                 (initial, "denied"))
        for flag in (False, 1, None):
            self.assertEqual(acknowledge_abandonment(initial, KEY, checks_verified=True,
                                                     abandonment_authorized=flag), (initial, "denied"))
        self.assertEqual(acknowledge_abandonment(initial, KEY, checks_verified=False,
                                                 abandonment_authorized=True), (initial, "denied"))

    def test_malformed_or_cross_owner_receipts_and_observations_fail_closed(self):
        from failed_upload_cleanup import CompletionProof, Observation, record_storage_observation, settle_exact_source
        state, _ = acknowledge_abandonment(fresh(pending_write_records=0), KEY,
                                          checks_verified=True, abandonment_authorized=True)
        for observation in (Observation(KEY, OBS1, "deleted_verified"),
                            Observation(replace(KEY, owner_id=JOB), OBS1, "failed"),
                            Observation(replace(KEY, bucket="saved-lift-exports"), OBS1, "failed"),
                            Observation(KEY, "", "failed")):
            self.assertEqual(record_storage_observation(state, KEY, observation, checks_verified=True),
                             (state, "denied"))
        valid = Observation(KEY, OBS1, "remove_acknowledged")
        self.assertEqual(record_storage_observation(state, KEY, valid, checks_verified=False),
                         (state, "denied"))
        self.assertIsNone(read_cleanup_status(state, replace(KEY, video_id=JOB), checks_verified=True))
        self.assertIsNone(read_cleanup_status(state, KEY, checks_verified=False))
        for receipt in (replace(state.receipt, observations=[valid]),
                        replace(state.receipt, observations=(valid, valid)),
                        replace(state.receipt, binding=replace(KEY, video_id=JOB)),
                        replace(state.receipt, proof=CompletionProof(KEY, (OBS1,), PROOF, True, True))):
            broken = replace(state, receipt=receipt)
            self.assertIsNone(read_cleanup_status(broken, KEY, checks_verified=True))
            self.assertEqual(acknowledge_abandonment(broken, KEY, checks_verified=True,
                                                     abandonment_authorized=True), (broken, "denied"))
        valid_absence = CompletionProof(KEY, (), PROOF, True, True)
        settled, code = settle_exact_source(state, KEY, valid_absence, checks_verified=True)
        self.assertEqual(code, "source_verified")  # A lost/missing DELETE ack is not required evidence.
        self.assertIsNone(read_cleanup_status(replace(settled, pending_write_records=1), KEY,
                                              checks_verified=True))
        self.assertIsNone(read_cleanup_status(replace(settled, discarded=False), KEY, checks_verified=True))
        self.assertIsNone(read_cleanup_status(replace(settled, accepted_jobs=(JOB,)), KEY, checks_verified=True))

    def test_original_acceptance_generation_fences_every_receipt(self):
        from failed_upload_cleanup import CompletionProof, Observation, accept_initial_analysis, record_storage_observation, settle_exact_source
        initial = fresh(pending_write_records=0)
        wrong = replace(KEY, acceptance_generation=2)
        for candidate in (wrong, replace(KEY, acceptance_generation=0),
                          replace(KEY, acceptance_generation=True), replace(KEY, acceptance_generation=1.0)):
            self.assertEqual(acknowledge_abandonment(initial, candidate, checks_verified=True,
                                                     abandonment_authorized=True), (initial, "denied"))
            self.assertEqual(accept_initial_analysis(initial, candidate, JOB, checks_verified=True,
                                                     capacity_available=True), (initial, "denied"))
        mismatch = replace(initial, reservation=wrong)
        self.assertEqual(acknowledge_abandonment(mismatch, KEY, checks_verified=True,
                                                 abandonment_authorized=True), (mismatch, "denied"))
        # Advancing some unrelated current gate does not restamp this original
        # acceptance. The bound generation, not the newer generation, must match.
        queued, _ = accept_initial_analysis(initial, KEY, JOB, checks_verified=True, capacity_available=True)
        self.assertEqual(accept_initial_analysis(queued, wrong, JOB, checks_verified=True,
                                                 capacity_available=True), (queued, "denied"))
        self.assertEqual(accept_initial_analysis(queued, KEY, JOB, checks_verified=True,
                                                 capacity_available=True), (queued, "existing_job"))
        pending, _ = acknowledge_abandonment(initial, KEY, checks_verified=True,
                                            abandonment_authorized=True)
        self.assertEqual(acknowledge_abandonment(pending, wrong, checks_verified=True,
                                                 abandonment_authorized=True), (pending, "denied"))
        self.assertEqual(acknowledge_abandonment(pending, KEY, checks_verified=True,
                                                 abandonment_authorized=True), (pending, "existing_receipt"))
        self.assertIsNone(read_cleanup_status(pending, wrong, checks_verified=True))
        self.assertEqual(record_storage_observation(pending, KEY, Observation(wrong, OBS1, "failed"),
                                                    checks_verified=True), (pending, "denied"))
        self.assertEqual(settle_exact_source(pending, KEY, CompletionProof(wrong, (), PROOF, True, True),
                                             checks_verified=True), (pending, "denied"))
        settled, code = settle_exact_source(pending, KEY, CompletionProof(KEY, (), PROOF, True, True),
                                            checks_verified=True)
        self.assertEqual(code, "source_verified")
        self.assertIsNone(read_cleanup_status(settled, wrong, checks_verified=True))


if __name__ == "__main__":
    unittest.main()
