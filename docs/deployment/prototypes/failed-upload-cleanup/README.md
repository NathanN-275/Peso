# Failed Upload cleanup reconciliation | offline design only

This is an inactive, synthetic reference model approved for **offline cleanup
reconciliation design**. It does not change the API, database, retention,
permissions, application, provider, scheduler, or spending. No object is
deleted, listed or claimed by the model; no existing ledger or charge is
cleared. Do not activate or deploy it.

Exact reviewed starting source: main `597bb5bc5a91f30743eae26eb207d4542c3684f9`
(tree `de2d22adbf1022fe3c3a938f2dc63a894fb75cc5`, #141). The user-facing
unconfirmed-cleanup copy in #141 remains unchanged.

## Why this is needed

`backend/app/routes/videos.py` `mark_upload_failed` currently attempts direct
Storage deletion before updating the video, ignores each helper's false
result (including a foreign-path skip or provider error), and writes failed,
discarded, pending, unsaved and `expires_at=NULL`. The response's
`status="failed"` describes the video row; it is not deletion or retry proof.
The ordinary expiry query selects pending rows with an expiry before now
(NULL excluded), and
the outbox processor only consumes an existing outbox snapshot. Orphan
cleanup excludes paths referenced by video metadata, even discarded rows.
Thus the failed receipt and a surviving object can be left without an
ordinary retry candidate. The separate broader cleanup-candidate query is
not used by that service and is not authorization to sweep failed rows.

The reservation expiry RPC includes expired/rejected reservations, prior
blob-deletion observations, or verified/consumed reservations with no video.
A verified/consumed row retaining its video and no blob-deletion observation
does not automatically become a cleanup candidate. Existing Supabase
`delete_storage_path` does not record blob deletion on that reservation
(the Azure branch has different behavior). Source/generated write evidence
and existing outbox completion predicates must remain intact; a provider
remove acknowledgement, timeout, empty list or generic absence/error
response is not independent settlement. Neither the old `status=failed`
nor an API acknowledgement proves cleanup queued, final erasure or free
capacity. Account-deletion reconciliation is separately owner-fenced and
isn't an ordinary failed-upload ledger.

The current endpoint is also not an atomic abandonment decision: a queue
acceptance may have committed even when a client lost the acknowledgement.
Blindly replacing it with the existing general discard action would be
unsafe. `revoke_video_media` can cancel accepted jobs, expire archives and
snapshot additional generated/export paths. An Upload Reservation accepted
before a budget stop retains its legitimate initial-analysis entitlement;
a failed HTTP response, queue-capacity message, closed permit, timeout or
missing client job ID is not itself permission to abandon it.

## Small proposed seam

The model deliberately covers **one** current Supabase-reserved Verified
Upload with just its original source object, not legacy storage, optional
reanalysis, saved/previously analyzed lifts, generated files, archives,
other pending deletion scopes, or historical orphan repair.

- The caller's independently authorized explicit abandonment and fresh
  exact owner/video/reservation/source plus the original acceptance
  generation must be established. The source is the exact current
  reserved object key in the `videos` bucket,
  not a prefix or arbitrary path. Match both authoritative rows and the
  deduplicated video path snapshot, require uploaded / pending / unsaved /
  not discarded / verified reservation, active owner and **no accepted job
  of any status**, including terminal job history. A consumed reservation,
  unclear state or extra/unsafe path fails closed. Absence of a job alone
  does not prove eligibility. Ordinary expiry, locks, authorization,
  identity and existing security checks are part of the trusted current
  check, not inferred from a client flag. The bound positive acceptance
  generation is immutable across both rows, the job/cleanup decision,
  replay, every observation and completion proof. A later current gate
  generation does not restamp or invalidate the original obligation.
  Matching the newer gate alone cannot authorize abandonment. This model
  does not manufacture generation evidence when real rows lack it.
- Under a single conceptual transaction, compete with the initial
  `enqueue_video_analysis_job` acceptance. If analysis wins, no abandonment
  receipt or deletion is authorized by this seam; the original exact job
  identity remains readable, not a new claim. If abandonment wins, record
  the exact single-video/source pending receipt and failed/discarded
  tombstone together before any future Storage operation; no new initial
  job may win afterward. Queue-full/failure before commit leaves the
  entitlement unconsumed. Replay/lost ACK returns only the existing exact
  receipt or job; different identity, prior discarded state without this
  receipt, and uncertain readback do not mint new work.
- A separately observed exact Storage outcome is recorded as
  `remove_acknowledged`, `failed`, or `unknown`. It leaves a pending
  receipt even if the remove API succeeded. The immutable observation
  identity cannot be reused with a changed outcome. The prototype has no
  dispatch, retry scheduling, provider call or global scan. A future
  worker may read the exact existing pending receipt using approved,
  current provider checks in a separate scope.
- Exact source absence and existing completion-fence clearance require
  independently verified, current, binding-specific evidence. The proof
  is pinned to the exact observation history; a later/uncertain
  observation invalidates old proof for this transition. The synthetic
  existing pending-write count must be zero as well as the evidence
  flags being true. In current SQL the write-pending predicates check
  retained source/generated records, including observed successes; this
  model does not remove those records, treat `settled_at` as bypass, or
  grant a way to clear the count. Even a normal reserved upload may stay
  pending under current fences. A zero-count fixture is a synthetic
  positive case, not proof those real fences have cleared. A separately
  verified exact source settlement does not mean full video/account
  erasure or authorize releasing charges. The modeled status continues
  to report the observed storage outcome separately; it never authorizes
  charge release. A positive receipt is a bounded historical proof, not
  continuous object absence. A new contradictory observation after proof
  is not a new-retry capability: hold the current readback (no verified
  status from uncertain data) and require a separately reviewed
  reconciliation decision. The authoritative current-check flag must not
  be true for a disputed proof. The model has no automatic reopening or
  provider dispatch path.

## Transaction/verification contract before real integration

The two operations in this pure model serialize over the latest trusted
snapshot. There is no actual lock or database transaction. In a future
separately reviewed test fixture:

1. Reuse the exact existing owner/video/queue/reservation constraints.
   Analysis admission currently holds `peso:analysis-admission`, the
   video row and owner fence; consuming the reservation has separate lock
   dependencies. An abandoned-upload decision must examine that same
   serialized row and accepted-job history, lock/recheck the matching
   reservation and owner, and fail fast rather than wait on an inverse
   owner/child lock. Include ordinary current-time expiry/retention and
   other deletion/publication fences. Test both lock orders, an owner fence,
   competing expiry claim and stale writer. Do not trust an API-side
   precheck followed by general discard, or a client-supplied state.
2. Commit exact unaccepted-eligibility decision plus the existing
   single-video pending outbox/tombstone together, preserving existing
   snapshot validation and `delete_metadata=false` scope. Real
   implementation must prove actual durable state and lock/receipt
   identity, not merely use the general revocation RPC which permits
   intentional discard of accepted work. A lost response re-reads only
   the matching receipt. No transaction spans Storage I/O; malformed,
   cross-owner, incomplete or uncertain response authorizes no new
   provider work. No trigger/permission/retention-policy bypass.
3. A future provider failure/ambiguous outcome must leave the exact
   durable receipt and existing charge/fences intact. Only independent
   evidence bound to the exact source, current attempt/observation and
   existing completion acknowledgement can show positive reconciliation.
   Verify the current `complete_video_media_deletion` and write-attempt
   fences (including any pending generated/owner/archive work), with
   false/malformed/lost acknowledgement staying pending. Do not infer
   absence from listing gaps or ordinary DELETE success. Test actual
   commit/rollback, crash windows, concurrent retries and stale receipt
   before changing the active route. Any provider-evidence collection,
   settlement semantics, quota release, migrations or historical-row
   backfill requires separate review and approval. No proposed mass scan.

Relevant existing code (not changed): `VideoRepository.revoke_for_discard`,
`StorageCleanupService.process_deletions`, `complete_video_media_deletion`
(20261029211904), `revoke_video_media` and current write-pending predicate
(20261029225507), `enqueue_video_analysis_job` (20261029180203),
`verify_video_upload` (20261029175000), `expire_video_upload_reservations`
(202609030001) and separate account settlement (20261224000100). The
accepted-work [transaction contract](../accepted-work/TRANSACTION-CONTRACT.md)
remains applicable.

## Run and limits

`python3 -B -m unittest -v` in this directory. All IDs, evidence and records
are fictional. The synthetic checks flag represents already verified proof
of the exact action/readback, not a client-mintable capability. Frozen model
records and structure checks reject malformed or contradictory state; a
trusted serialized database and real authenticated evidence are assumed,
not implemented. Simulated access revocation is a tombstone in this model,
not proof that any issued URL or hosted capability has been revoked.
No actual PostgreSQL concurrency, provider effect, retention, historical
data, hosted scenario or financial reserve is tested. Stop at this offline
design.
