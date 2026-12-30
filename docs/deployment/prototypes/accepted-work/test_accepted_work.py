"""Synthetic behavior at the acceptance, completion and authorization seams."""
from dataclasses import replace
import unittest

import accepted_work as aw
from accepted_work import Key, Ledger, Limits, accept_work, open_intake, stop_intake


def limits(**changes):
    # Arbitrary fixture dimensions, not real production limits or prices.
    return replace(Limits(max_acceptances=3, max_attempts=2, tail_seconds=100,
                          reservation_seconds=10, attempt_seconds=20, max_archive_members=2,
                          intake_end=50, envelope_verified=True), **changes)


def open_ledger(**changes):
    ledger = Ledger(limits(**changes))
    ledger, code = open_intake(ledger, 0, 1, owner_authorized=True, permit_verified=True)
    assert code == "opened"
    return ledger


class AcceptanceTest(unittest.TestCase):
    def test_acceptance_stop_race_and_lost_ack(self):
        opened = open_ledger()
        key = Key("alice", "reservation-1", opened.generation)
        accepted, code = accept_work(opened, key, "upload", 2, checks_verified=True, permit_verified=True)
        self.assertEqual(code, "accepted")
        self.assertEqual(len(accepted.records), 1)
        stopped, code = stop_intake(accepted, accepted.generation, 3, authorized=True)
        self.assertEqual(code, "stopped")
        self.assertEqual(accept_work(stopped, key, "upload", 4, checks_verified=True),
                         (stopped, "existing_receipt"))
        # Stop wins: stale or current closed generation cannot mint a receipt.
        stopped_first, _ = stop_intake(opened, opened.generation, 2, authorized=True)
        for candidate in (key, replace(key, generation=stopped_first.generation)):
            self.assertNotEqual(accept_work(stopped_first, candidate, "upload", 3,
                                            checks_verified=True)[1], "accepted")
        self.assertEqual(len(stopped_first.records), 0)

    def test_verified_video_binding_and_first_job_after_stop(self):
        opened = open_ledger()
        key = Key("alice", "reservation-1", opened.generation)
        accepted, _ = accept_work(opened, key, "upload", 2, checks_verified=True, permit_verified=True)
        stopped, _ = stop_intake(accepted, accepted.generation, 3, authorized=True)
        self.assertEqual(aw.verify_upload(stopped, key, "video-1", 30, 4,
                                          checks_verified=False), (stopped, "denied"))
        self.assertEqual(aw.verify_upload(stopped, replace(key, owner="bob"), "video-1", 30, 4,
                                          checks_verified=True), (stopped, "denied"))
        self.assertEqual(aw.verify_upload(stopped, replace(key, generation=stopped.generation), "video-1", 30, 4,
                                          checks_verified=True), (stopped, "denied"))
        verified, code = aw.verify_upload(stopped, key, "video-1", 30, 4, checks_verified=True)
        self.assertEqual(code, "verified")
        self.assertEqual(aw.verify_upload(verified, key, "video-2", 30, 5, checks_verified=True),
                         (verified, "denied"))
        # The reservation expires at tick 12, but verified source remains valid.
        self.assertEqual(aw.verify_upload(verified, key, "video-1", 30, 13, checks_verified=True),
                         (verified, "existing_receipt"))
        self.assertEqual(aw.queue_initial(verified, key, "video-1", "job-1", 13,
                                          checks_verified=True, capacity_available=False),
                         (verified, "queue_full"))
        queued, code = aw.queue_initial(verified, key, "video-1", "job-1", 13,
                                       checks_verified=True, capacity_available=True)
        self.assertEqual(code, "queued")
        self.assertEqual(len(queued.records), 1)
        self.assertEqual(aw.queue_initial(queued, key, "video-1", "job-1", 14,
                                          checks_verified=True, capacity_available=False),
                         (queued, "existing_receipt"))
        self.assertEqual(aw.queue_initial(queued, key, "video-1", "job-2", 14,
                                          checks_verified=True, capacity_available=True),
                         (queued, "denied"))
        self.assertEqual(aw.queue_initial(verified, key, "video-1", "job-1", 30,
                                          checks_verified=True, capacity_available=True),
                         (verified, "denied"))
        self.assertEqual(aw.verify_upload(stopped, key, "video-1", 30, 12, checks_verified=True),
                         (stopped, "denied"))
        missing, _ = stop_intake(opened, opened.generation, 3, authorized=True)
        self.assertEqual(aw.verify_upload(missing, key, "video-1", 30, 4, checks_verified=True),
                         (missing, "denied"))

    def test_optional_work_is_new_admission_and_archive_snapshot_is_exact(self):
        opened = open_ledger()
        key = Key("alice", "archive-receipt", opened.generation)
        members = (("video-1", "analysis-1"), ("video-2", "analysis-2"))
        request = dict(checks_verified=True, permit_verified=True, source_until=90,
                       members=members, job_id="archive-job")
        accepted, code = accept_work(opened, key, "archive", 2, **request)
        self.assertEqual(code, "accepted")
        stopped, _ = stop_intake(accepted, accepted.generation, 3, authorized=True)
        self.assertEqual(accept_work(stopped, key, "archive", 4, **dict(request, permit_verified=False)),
                         (stopped, "existing_receipt"))
        for bad in (dict(request, members=(("video-1", "other-analysis"),)),
                    dict(request, members=list(members)), dict(request, job_id="new-job"),
                    dict(request, source_until=91)):
            self.assertEqual(accept_work(stopped, key, "archive", 4, **bad), (stopped, "denied"))
        self.assertEqual(accept_work(stopped, replace(key, owner="bob"), "archive", 4, **request),
                         (stopped, "denied"))
        for kind, fields in (("archive", request), ("reanalysis", dict(checks_verified=True,
              permit_verified=True, video_id="video-1", source_until=90, job_id="other-job"))):
            new = Key("alice", "fresh-receipt", stopped.generation)
            self.assertEqual(accept_work(stopped, new, kind, 4, **fields), (stopped, "denied"))
        reopened, code = open_intake(stopped, stopped.generation, 4, owner_authorized=True, permit_verified=True)
        self.assertEqual(code, "opened")
        new = Key("alice", "reanalysis-receipt", reopened.generation)
        fields = dict(checks_verified=True, video_id="video-1", source_until=90, job_id="reanalysis-job")
        self.assertEqual(accept_work(reopened, new, "reanalysis", 5, permit_verified=False, **fields),
                         (reopened, "denied"))
        self.assertEqual(accept_work(reopened, new, "reanalysis", 5, permit_verified=True, **fields)[1], "accepted")
        # Old archive generation is valid only for its exact prior receipt, not
        # an unaccepted request with a new receipt or colliding job ID.
        self.assertEqual(accept_work(reopened, replace(new, generation=key.generation), "reanalysis", 5,
                                     permit_verified=True, **fields), (reopened, "denied"))
        self.assertEqual(accept_work(reopened, new, "reanalysis", 5, permit_verified=True,
                                     **dict(fields, job_id="archive-job")), (reopened, "denied"))

    def test_same_job_retry_is_bounded_and_old_lease_cannot_publish(self):
        opened = open_ledger()
        key = Key("alice", "reservation", opened.generation)
        accepted, _ = accept_work(opened, key, "upload", 2, checks_verified=True, permit_verified=True)
        verified, _ = aw.verify_upload(accepted, key, "video", 200, 3, checks_verified=True)
        queued, _ = aw.queue_initial(verified, key, "video", "job", 4,
                                     checks_verified=True, capacity_available=True)
        stopped, _ = stop_intake(queued, queued.generation, 5, authorized=True)
        job = dict(key=key, job_id="job", video_id="video", checks_verified=True)
        running, code = aw.claim_attempt(stopped, **job, worker_id="worker-a", attempt=1, now=6)
        self.assertEqual(code, "claimed")
        self.assertEqual(running.records[0].lease_until, 26)
        self.assertEqual(aw.claim_attempt(running, **job, worker_id="worker-a", attempt=1, now=7),
                         (running, "denied"))
        self.assertEqual(aw.claim_attempt(running, **job, worker_id="worker-b", attempt=2, now=25,
                                          prior_stopped=True), (running, "denied"))
        # At exact expiry no old worker can publish; reclaim requires verified
        # non-overlap/containment of the expired attempt.
        self.assertEqual(aw.settle_attempt(running, **job, worker_id="worker-a", attempt=1, now=26,
                                           outcome="completed"), (running, "denied"))
        self.assertEqual(aw.claim_attempt(running, **job, worker_id="worker-b", attempt=2, now=26),
                         (running, "denied"))
        recovered, code = aw.claim_attempt(running, **job, worker_id="worker-b", attempt=2, now=26,
                                            prior_stopped=True)
        self.assertEqual(code, "claimed")
        self.assertEqual(aw.settle_attempt(recovered, **job, worker_id="worker-a", attempt=1, now=27,
                                           outcome="completed"), (recovered, "denied"))
        self.assertEqual(aw.settle_attempt(recovered, **dict(job, checks_verified=False),
                                           worker_id="worker-b", attempt=2, now=27, outcome="completed"),
                         (recovered, "denied"))
        complete, code = aw.settle_attempt(recovered, **job, worker_id="worker-b", attempt=2, now=27,
                                            outcome="completed")
        self.assertEqual(code, "completed")
        self.assertEqual(aw.claim_attempt(complete, **job, worker_id="worker-c", attempt=3, now=28),
                         (complete, "denied"))
        self.assertEqual(aw.queue_initial(complete, key, "video", "new-job", 28,
                                           checks_verified=True, capacity_available=True), (complete, "denied"))
        self.assertEqual(aw.queue_initial(complete, key, "video", "job", 28,
                                           checks_verified=True, capacity_available=True),
                         (complete, "existing_receipt"))

    def test_retryable_failure_exhaustion_and_absolute_tail(self):
        opened = open_ledger()
        key = Key("alice", "optional-receipt", opened.generation)
        queued, _ = accept_work(opened, key, "reanalysis", 2, checks_verified=True, permit_verified=True,
                                video_id="video", source_until=200, job_id="job")
        stopped, _ = stop_intake(queued, queued.generation, 3, authorized=True)
        job = dict(key=key, job_id="job", video_id="video", checks_verified=True)
        active, _ = aw.claim_attempt(stopped, **job, worker_id="worker-a", attempt=1, now=4)
        retry, code = aw.settle_attempt(active, **job, worker_id="worker-a", attempt=1, now=5,
                                        outcome="retryable")
        self.assertEqual(code, "retry_wait")
        self.assertEqual(aw.claim_attempt(retry, **dict(job, job_id="fresh-job"), worker_id="worker-b",
                                          attempt=2, now=6), (retry, "denied"))
        self.assertEqual(aw.claim_attempt(retry, **job, worker_id="worker-b", attempt=2, now=102),
                         (retry, "denied"))
        active, code = aw.claim_attempt(retry, **job, worker_id="worker-b", attempt=2, now=101)
        self.assertEqual(code, "claimed")
        self.assertEqual(active.records[0].lease_until, 102)
        self.assertEqual(aw.settle_attempt(active, **job, worker_id="worker-b", attempt=2, now=102,
                                           outcome="completed"), (active, "denied"))
        # A fixture with time remaining still cannot exceed attempts.
        second, _ = aw.claim_attempt(retry, **job, worker_id="worker-b", attempt=2, now=6)
        failed, code = aw.settle_attempt(second, **job, worker_id="worker-b", attempt=2, now=7,
                                         outcome="retryable")
        self.assertEqual(code, "failed")
        self.assertEqual(aw.claim_attempt(failed, **job, worker_id="worker-c", attempt=3, now=8),
                         (failed, "denied"))

    def test_accepted_archive_finishes_and_only_own_published_artifact_downloads(self):
        opened = open_ledger()
        key = Key("alice", "archive-receipt", opened.generation)
        members = (("video-1", "analysis-1"), ("video-2", "analysis-2"))
        accepted, _ = accept_work(opened, key, "archive", 2, checks_verified=True, permit_verified=True,
                                  source_until=200, members=members, job_id="archive-job")
        stopped, _ = stop_intake(accepted, accepted.generation, 3, authorized=True)
        action = dict(key=key, job_id="archive-job", worker_id="worker", attempt=1,
                      checks_verified=True, members=members)
        self.assertEqual(aw.claim_attempt(stopped, **dict(action, members=members[:1]), now=4),
                         (stopped, "denied"))
        running, code = aw.claim_attempt(stopped, **action, now=4)
        self.assertEqual(code, "claimed")
        self.assertFalse(aw.can_read_archive(running, key, "archive-job", "artifact", 4, checks_verified=True))
        self.assertEqual(aw.settle_attempt(running, **action, now=5, outcome="completed"), (running, "denied"))
        self.assertEqual(aw.settle_attempt(running, **dict(action, members=members[::-1]), now=5,
                                          outcome="completed", artifact_id="artifact", artifact_until=150),
                         (running, "denied"))
        completed, code = aw.settle_attempt(running, **action, now=5, outcome="completed",
                                            artifact_id="artifact", artifact_until=150)
        self.assertEqual(code, "completed")
        # Existing artifact retrieval can outlive compute tail; no new work.
        self.assertTrue(aw.can_read_archive(completed, key, "archive-job", "artifact", 110, checks_verified=True))
        self.assertFalse(aw.can_read_archive(completed, key, "archive-job", "artifact", 150, checks_verified=True))
        self.assertFalse(aw.can_read_archive(completed, key, "archive-job", "artifact", 6, checks_verified=False))
        self.assertFalse(aw.can_read_archive(completed, replace(key, owner="bob"), "archive-job", "artifact", 6,
                                             checks_verified=True))
        self.assertFalse(aw.can_read_archive(completed, key, "archive-job", "other-artifact", 6, checks_verified=True))
        self.assertFalse(aw.can_read_archive(completed, key, "other-job", "artifact", 6, checks_verified=True))
        for changes in ({"artifact_id": None}, {"artifact_until": None}, {"artifact_until": 5},
                        {"artifact_until": True}, {"settled_at": None}, {"settled_at": 6},
                        {"phase": "queued"}):
            with self.subTest(completed=changes):
                malformed = replace(completed, records=(replace(completed.records[0], **changes),))
                self.assertFalse(aw.can_read_archive(malformed, key, "archive-job", "artifact", 6,
                                                     checks_verified=True))

    def test_total_campaign_cap_is_not_refilled_by_completion_or_reopen(self):
        state = open_ledger(max_acceptances=2)
        key = Key("alice", "first", state.generation)
        state, code = accept_work(state, key, "reanalysis", 2, checks_verified=True, permit_verified=True,
                                  video_id="video", source_until=200, job_id="job")
        self.assertEqual(code, "accepted")
        state, _ = aw.claim_attempt(state, key, "job", worker_id="worker", attempt=1, now=3,
                                    checks_verified=True, video_id="video")
        state, _ = aw.settle_attempt(state, key, "job", worker_id="worker", attempt=1, now=4,
                                     checks_verified=True, video_id="video", outcome="completed")
        stopped, _ = stop_intake(state, state.generation, 5, authorized=True)
        reopened, code = open_intake(stopped, stopped.generation, 6, owner_authorized=True, permit_verified=True)
        self.assertEqual(code, "opened")
        second, code = accept_work(reopened, Key("bob", "second", reopened.generation), "upload", 7,
                                   checks_verified=True, permit_verified=True)
        self.assertEqual(code, "accepted")
        self.assertEqual(len(second.records), 2)
        self.assertEqual(accept_work(second, Key("alice", "third", second.generation), "upload", 8,
                                     checks_verified=True, permit_verified=True), (second, "denied"))
        stopped, _ = stop_intake(second, second.generation, 9, authorized=True)
        self.assertEqual(open_intake(stopped, stopped.generation, 10, owner_authorized=True, permit_verified=True),
                         (stopped, "denied"))

    def test_independent_rights_do_not_become_new_optional_work(self):
        state = open_ledger()
        key = Key("alice", "reservation", state.generation)
        state, _ = accept_work(state, key, "upload", 2, checks_verified=True, permit_verified=True)
        stopped, _ = stop_intake(state, state.generation, 3, authorized=True)
        self.assertTrue(aw.may_continue_reservation(stopped, key, 4, checks_verified=True))
        self.assertFalse(aw.may_continue_reservation(stopped, key, 12, checks_verified=True))
        self.assertFalse(aw.may_continue_reservation(stopped, replace(key, owner="bob"), 4, checks_verified=True))
        self.assertFalse(aw.may_continue_reservation(stopped, key, 4, checks_verified=False))
        for action in ("existing_read", "existing_download", "privacy_request", "deletion", "support", "cleanup"):
            self.assertTrue(aw.independent_access(action, checks_verified=True))
            self.assertFalse(aw.independent_access(action, checks_verified=False))
            self.assertFalse(aw.independent_access(action, checks_verified=1))
        for action in ("archive", "reanalysis", "upload", "generate_privacy_export", "unknown"):
            self.assertFalse(aw.independent_access(action, checks_verified=True))

    def test_invalid_limits_missing_permit_and_stale_generation_deny(self):
        for patch in ({"max_acceptances": 0}, {"max_acceptances": True}, {"max_attempts": 1.0},
                      {"max_attempts": -1}, {"tail_seconds": 0}, {"tail_seconds": float("inf")},
                      {"reservation_seconds": 101}, {"attempt_seconds": 101},
                      {"max_archive_members": 0}, {"intake_end": 0}, {"envelope_verified": False},
                      {"envelope_verified": 1}):
            with self.subTest(patch=patch):
                state = Ledger(limits(**patch))
                self.assertEqual(open_intake(state, 0, 1, owner_authorized=True, permit_verified=True),
                                 (state, "denied"))
        state = Ledger(limits())
        for flag in (False, 1, None):
            self.assertEqual(open_intake(state, 0, 1, owner_authorized=flag, permit_verified=True),
                             (state, "denied"))
        opened = open_ledger()
        key = Key("alice", "reservation", opened.generation)
        for candidate in (replace(key, generation=True), replace(key, generation=0),
                          replace(key, owner=""), replace(key, receipt_id=" padded ")):
            self.assertEqual(accept_work(opened, candidate, "upload", 2, checks_verified=True,
                                         permit_verified=True), (opened, "denied"))
        self.assertEqual(accept_work(opened, key, "upload", 2, checks_verified=1, permit_verified=True),
                         (opened, "denied"))
        self.assertEqual(accept_work(opened, key, "upload", 2, checks_verified=True, permit_verified=False),
                         (opened, "denied"))
        self.assertEqual(accept_work(opened, key, "upload", 50, checks_verified=True, permit_verified=True),
                         (opened, "denied"))
        self.assertEqual(accept_work(opened, key, "upload", 0, checks_verified=True, permit_verified=True),
                         (opened, "denied"))
        stopped, _ = stop_intake(opened, opened.generation, 2, authorized=True)
        reopened, _ = open_intake(stopped, stopped.generation, 3, owner_authorized=True, permit_verified=True)
        self.assertEqual(stop_intake(reopened, opened.generation, 4, authorized=True), (reopened, "denied"))
        self.assertEqual(accept_work(reopened, key, "upload", 4, checks_verified=True, permit_verified=True),
                         (reopened, "denied"))

    def test_cross_owner_video_job_and_receipt_reuse_denied(self):
        opened = open_ledger()
        key = Key("alice", "reservation", opened.generation)
        state, _ = accept_work(opened, key, "upload", 2, checks_verified=True, permit_verified=True)
        state, _ = aw.verify_upload(state, key, "video", 200, 3, checks_verified=True)
        state, _ = aw.queue_initial(state, key, "video", "job", 4, checks_verified=True, capacity_available=True)
        for candidate, kind, fields in (
            (replace(key, owner="bob"), "upload", {}),
            (key, "reanalysis", {"video_id": "video", "source_until": 200, "job_id": "fresh-job"}),
            (Key("alice", "job", state.generation), "upload", {}),
            (Key("alice", "new", state.generation), "reanalysis", {"video_id": "video", "source_until": 200, "job_id": "job"}),
            (Key("bob", "new", state.generation), "reanalysis", {"video_id": "video", "source_until": 200, "job_id": "fresh-job"}),
            (Key("bob", "new", state.generation), "archive", {"members": (("video", "analysis"),), "source_until": 200, "job_id": "fresh-job"}),
            (Key("alice", "new", state.generation), "archive", {"members": (("a", "x"), ("a", "y")), "source_until": 200, "job_id": "fresh-job"}),
            (Key("alice", "new", state.generation), "archive", {"members": (("a", "x"), ("b", "x")), "source_until": 200, "job_id": "fresh-job"}),
            (Key("alice", "new", state.generation), "archive", {"members": (("a", "x"), ("b", "y"), ("c", "z")), "source_until": 200, "job_id": "fresh-job"}),
        ):
            with self.subTest(candidate=candidate, kind=kind, fields=fields):
                self.assertEqual(accept_work(state, candidate, kind, 5, checks_verified=True,
                                             permit_verified=True, **fields), (state, "denied"))
        for records in (state.records * 2, list(state.records)):
            ambiguous = replace(state, records=records)
            self.assertFalse(aw.may_continue_reservation(ambiguous, key, 5, checks_verified=True))
            self.assertEqual(aw.claim_attempt(ambiguous, key, "job", worker_id="worker", attempt=1,
                                             now=5, checks_verified=True, video_id="video"),
                             (ambiguous, "denied"))

    def test_accepted_generation_survives_reopen_but_bounds_and_source_fences_do_not_move(self):
        opened = open_ledger()
        key = Key("alice", "reservation", opened.generation)
        accepted, _ = accept_work(opened, key, "upload", 2, checks_verified=True, permit_verified=True)
        verified, _ = aw.verify_upload(accepted, key, "video", 15, 3, checks_verified=True)
        stopped, _ = stop_intake(verified, verified.generation, 4, authorized=True)
        state, _ = open_intake(stopped, stopped.generation, 5, owner_authorized=True, permit_verified=True)
        # Old receipt alone is not a new-generation authority.
        self.assertEqual(aw.queue_initial(state, replace(key, generation=state.generation), "video", "job", 6,
                                          checks_verified=True, capacity_available=True), (state, "denied"))
        queued, code = aw.queue_initial(state, key, "video", "job", 6,
                                       checks_verified=True, capacity_available=True)
        self.assertEqual(code, "queued")
        self.assertEqual(queued.records[0].tail_until, 102)
        self.assertEqual(queued.records[0].max_attempts, 2)
        job = dict(key=key, job_id="job", video_id="video", checks_verified=True)
        self.assertEqual(aw.claim_attempt(queued, **job, worker_id="worker", attempt=1, now=15),
                         (queued, "denied"))
        running, code = aw.claim_attempt(queued, **job, worker_id="worker", attempt=1, now=14)
        self.assertEqual(code, "claimed")
        self.assertEqual(running.records[0].lease_until, 15)
        self.assertEqual(aw.settle_attempt(running, **job, worker_id="worker", attempt=1, now=15,
                                           outcome="completed"), (running, "denied"))
        self.assertEqual(aw.settle_attempt(running, **dict(job, checks_verified=False),
                                           worker_id="worker", attempt=1, now=14, outcome="completed"),
                         (running, "denied"))

    def test_old_accepted_obligation_can_claim_after_campaign_admission_end(self):
        state = open_ledger(intake_end=3)
        key = Key("alice", "archive", state.generation)
        members = (("video", "analysis"),)
        state, code = accept_work(state, key, "archive", 2, checks_verified=True, permit_verified=True,
                                  source_until=150, members=members, job_id="job")
        self.assertEqual(code, "accepted")
        self.assertEqual(accept_work(state, Key("alice", "new", state.generation), "upload", 3,
                                     checks_verified=True, permit_verified=True), (state, "denied"))
        _, code = aw.claim_attempt(state, key, "job", worker_id="worker", attempt=1, now=4,
                                   checks_verified=True, members=members)
        self.assertEqual(code, "claimed")

    def test_malformed_stored_bounds_and_phase_never_expand_accepted_work(self):
        state = open_ledger()
        key = Key("alice", "reservation", state.generation)
        reserved, _ = accept_work(state, key, "upload", 2, checks_verified=True, permit_verified=True)
        broken_reservation = replace(reserved, records=(replace(reserved.records[0], reservation_until=None),))
        self.assertFalse(aw.may_continue_reservation(broken_reservation, key, 3, checks_verified=True))
        self.assertEqual(aw.verify_upload(broken_reservation, key, "video", 200, 3, checks_verified=True),
                         (broken_reservation, "denied"))
        verified, _ = aw.verify_upload(reserved, key, "video", 200, 3, checks_verified=True)
        for changes in ({"source_until": None}, {"source_until": True}, {"phase": "unknown"},
                        {"reservation_until": 100}, {"video_id": None}, {"attempts": 1},
                        {"job_id": "uncommitted-job"}, {"max_attempts": 3}):
            with self.subTest(verified=changes):
                malformed = replace(verified, records=(replace(verified.records[0], **changes),))
                self.assertEqual(aw.queue_initial(malformed, key, "video", "job", 4, checks_verified=True,
                                                  capacity_available=True), (malformed, "denied"))
        queued, _ = aw.queue_initial(verified, key, "video", "job", 4, checks_verified=True,
                                     capacity_available=True)
        job = dict(key=key, job_id="job", video_id="video", checks_verified=True)
        for changes in ({"max_attempts": 3}, {"max_attempts": True}, {"attempt_seconds": 21},
                        {"tail_until": 103}, {"accepted_at": True}, {"phase": "verified"},
                        {"lease_owner": "uncommitted-worker"}, {"lease_until": 20},
                        {"artifact_id": "uncommitted-artifact"}, {"attempts": -1}):
            with self.subTest(queued=changes):
                malformed = replace(queued, records=(replace(queued.records[0], **changes),))
                self.assertEqual(aw.claim_attempt(malformed, **job, worker_id="worker", attempt=1, now=5),
                                 (malformed, "denied"))
        extended_tail = replace(queued, records=(replace(queued.records[0], tail_until=201),))
        self.assertEqual(aw.claim_attempt(extended_tail, **job, worker_id="worker", attempt=1, now=110),
                         (extended_tail, "denied"))
        bool_attempts = replace(queued, records=(replace(queued.records[0], attempts=True),))
        self.assertEqual(aw.claim_attempt(bool_attempts, **job, worker_id="worker", attempt=2, now=5),
                         (bool_attempts, "denied"))
        running, _ = aw.claim_attempt(queued, **job, worker_id="worker", attempt=1, now=5)
        for changes in ({"lease_until": 26}, {"lease_owner": None}, {"lease_until": None},
                        {"lease_started_at": None}, {"lease_started_at": 7},
                        {"source_until": None}, {"attempts": 0}, {"max_attempts": 3}):
            with self.subTest(running=changes):
                malformed = replace(running, records=(replace(running.records[0], **changes),))
                self.assertEqual(aw.settle_attempt(malformed, **job, worker_id="worker", attempt=1, now=6,
                                                   outcome="completed"), (malformed, "denied"))

    def test_immutable_analysis_identity_cannot_switch_video_or_owner(self):
        opened = open_ledger()
        key = Key("alice", "archive-1", opened.generation)
        state, code = accept_work(opened, key, "archive", 2, checks_verified=True, permit_verified=True,
                                  source_until=200, members=(("video-a", "analysis-a"),), job_id="job-1")
        self.assertEqual(code, "accepted")
        for owner, video in (("bob", "video-b"), ("alice", "video-b"), ("bob", "video-a")):
            with self.subTest(owner=owner, video=video):
                result, code = accept_work(state, Key(owner, "archive-2", state.generation), "archive", 3,
                                           checks_verified=True, permit_verified=True, source_until=200,
                                           members=((video, "analysis-a"),), job_id="job-2")
                self.assertEqual((result, code), (state, "denied"))
        # An independently eligible new archive may contain the same exact member.
        repeated, code = accept_work(state, Key("alice", "archive-2", state.generation), "archive", 3,
                                     checks_verified=True, permit_verified=True, source_until=200,
                                     members=(("video-a", "analysis-a"),), job_id="job-2")
        self.assertEqual(code, "accepted")
        malformed = replace(repeated, records=(repeated.records[0], replace(repeated.records[1],
                            members=(("video-b", "analysis-a"),))))
        self.assertEqual(aw.claim_attempt(malformed, key, "job-1", worker_id="worker", attempt=1, now=4,
                                         checks_verified=True, members=(("video-a", "analysis-a"),)),
                         (malformed, "denied"))


if __name__ == "__main__":
    unittest.main()
