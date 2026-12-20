# Separate the reservation stop from the legacy cutover

## Verified reservation behavior

At application/database revision `3bba28c65c3f4968dc1c45100aeb651db56f4c03`, the normal reservation-capable API already has the right control for its own lifecycle. **Leave `UPLOAD_RESERVATIONS_ENABLED=true` on that API** and close the durable `upload_admission_control` row through the authorized stop path. The stop serializes with reservation issuance. It denies new reservations (HTTP 503 / SQLSTATE P0002), while previously issued, owner-bound reservations can still send bytes and finish before their existing expiry. Switching the environment flag off instead returns 404 on the Supabase content PUT. The database stop also blocks new avatar-write admissions, so it is not a video-only switch.

The existing `AvatarWritesPostgresTest.test_intake_stop_preserves_accepted_source_analysis_and_archive_publication` passed on a fresh disposable PostgreSQL 17 fixture. It loads the production migrations and exercises reserve, close, deny, source-write admission and success observation, verification, and continuing analysis and archive transitions. The test checks database contracts: provider bytes, API behavior under a real transfer, and managed staging behavior were not covered. Docker used a cached image, no container networking or published ports, and a temporary loopback-only relay. Fixture cleanup was verified. No application source or workflow changed.

## Next proof: an isolated reservation-only test

Keep the health-only private pilot unchanged. Use a separate disposable environment with no shared buckets, database/quota, or client direct-write grant. Use two synthetic identities, normal reservation API, real Storage and the unmodified TTL. Never repurpose the incumbent staging service for this.

1. Reserve two synthetic clips while open. Leave A issued but untransferred; store B without completing it. Confirm source and object identities. Establish owner isolation and expected avatar behavior.
2. Close database admission in the fixture and independently read it back. An unrelated new reservation must return 503 and leave no reservation, source receipt, object, video or job. Fresh avatar admission is denied; do not expect the switch to leave new avatar uploads enabled.
3. PUT A after closure and complete both. Check exact bytes via SHA-256, an independently observed source receipt for each transfer, and exactly one durable video per reservation despite completion replay. Foreign caller, wrong-path, overwrite, and expired requests must not produce a write or publication. Do not enqueue or start a worker for this rehearsal.
4. Restore the fixture baseline, verify a fresh reservation/upload, and remove only the synthetic fixture. On missing evidence, premature expiration, cleanup ambiguity or shared-resource contact, stop instead of relaxing the controls.

## Legacy stays a separate no-go

The incumbent legacy client writes straight to Storage, then calls `POST /videos`. The new production-mode API returns 410 on that registration path, so switching APIs while legacy uploads are pending is not safe. The [real local Storage control](staging-upload-drain-disposable.md) reproduced a failure of policy-only closure: a request admitted before cutoff was denied on completion. A successful reservation-only test cannot retire legacy or clear the production drain.

Keep legacy Storage and its matching API available until an enforceable boundary blocks a truly new request without disrupting an accepted request, or independent evidence establishes that every legacy-capable submitter has retired and all outstanding work is terminal. A UI pause, rollout percentage, idle queue, or no recent logs is not proof. Verify a server-admitted paused upload and an already-stored clip each register exactly once; reconcile uncertain responses rather than letting the old app blindly retry or delete. If that cannot be proven, only a separately approved maintenance decision may accept interruption; no change here authorizes it. Signed, resumable, S3/multipart, privileged writers and finalizers still need their own proof.

No approval to dispatch a hosted rehearsal, modify a database, merge #60, or deploy is implied by this record.
