# Accepted-work transaction and failure test contract

**Inactive test design, not a migration or an implementation.** This is the
next integration seam after the [accepted-work model](README.md) and
[two-clock budget model](../budget-permit/README.md). It is pinned to the
reviewed source at main `14d7f02523338100717824bad1c24d3e036ec2f7` (tree
`27e228093462e725943ac977fa5f829978231157`, PR #138). No actual SQL fixture,
connection, schema, runtime, scheduler, hosting or spending change is in
this document. Nothing here authorizes applying a migration or opening intake.

## Proposed transaction boundaries to prove

These are invariants for a future isolated test fixture, not final table or
RPC names. Keep approved campaign limits immutable for its lifetime; a new
campaign/policy version requires its own measured reserve and owner decision.

- **Gate and evidence:** one authoritative closed-by-default gate with a
  generation, campaign/policy identity, exact evidence receipt/high-water,
  reserve proof and exclusive permit deadline. Owner open or stop changes
  generation; an operational renewal is only for the same active generation.
  A verified expensive observation remains recorded even if it vetoes a
  permit; missing/unverified/replayed evidence cannot grant or extend one.
  Evaluate the strict $45 projection and $50 projection-plus-reserve bounds
  and current UTC month under the lock. Use database `clock_timestamp()`
  after all waits, not transaction-start time or a request timestamp. The
  existing offline 90-minute design is not a billing SLA or current permit.
- **One logical acceptance:** atomically commit the exact immutable receipt
  (identity, owner, kind, generation, campaign, policy, accepted time, bounds
  and resource snapshot), the lifetime campaign count and the reservation or
  job row. A count or receipt may not commit alone. Preserve the monotonic
  count across failure, abandonment, deletion, cleanup, stop and reopening;
  do not derive it by counting currently live jobs or source rows. Avoid
  indefinite retention of personal identities: final ledger retention and
  minimal tombstones need separate privacy review, not deletion of the count.
- **Initial analysis:** accepted reservation owns one entitlement. Finalize
  the actual verified video once under its original owner/reservation and
  generation, then atomically bind exactly one successful initial job and
  consume the entitlement. Failure to enqueue (including capacity rejection)
  rolls back consumption. The same committed receipt stays readable after a
  lost response or terminal job; it never authorizes another enqueue. New
  optional reanalysis requires a new current-gate acceptance. Source expiry,
  deletion, revocation and normal rights still dominate both old and new work.
- **Attempts and external effects:** one fresh claim increments the immutable
  job attempt and binds the worker, attempt start, exclusive lease and
  absolute accepted-work deadline. Bound claim/renew/progress/publication by
  the remaining accepted tail and source/attempt deadlines; renew cannot
  grow the absolute bound. No lock is held across provider I/O. Database
  fencing does not terminate a physical child or prove an object write failed;
  require independently proven containment before another attempt. Retain
  unresolved external effects as charged/pending until positively reconciled.
- **Archive and access:** at acceptance, freeze exact ordered video IDs,
  analysis IDs/model/revision and owner; claim and publication must recheck
  the same snapshot. A change must not quietly substitute another result or
  generate an unaccepted archive. An old accepted archive may finish within
  its original tail; published artifact retrieval remains its own owner,
  publication, expiry and revocation decision, not fresh generation. Required
  privacy/deletion/support and cleanup remain available under their own
  authorized checks; they are neither a new compute bypass nor free by fiat.

## Existing code seams (read only)

| Current seam | Specific fixture contract to exercise before integration |
|---|---|
| [`reserve_video_upload`](../../../../supabase/migrations/20261030000756_avatar_write_attempts.sql), [`disable_video_upload_admission`](../../../../supabase/migrations/20260922002632_intake_stop_reason.sql); [`create_upload_reservation`](../../../../backend/app/routes/upload_reservations.py), [`UploadReservationRepository.reserve`](../../../../backend/app/services/upload_reservations.py) | Gate, lifetime acceptance and receipt share one commit before a write URL is issued; stop closes common new-intake admission, not prior reservations. Existing upload byte/global/user constraints remain. |
| [`mark_video_upload_received`, `verify_video_upload`](../../../../supabase/migrations/20261029175000_owner_upload_publication_fence.sql); [`admit_private_media_source_write`, `observe_private_media_source_write_success`](../../../../supabase/migrations/20261029211904_source_write_attempts.sql) | Absolute accepted tail plus separately bounded reservation/validation/write attempts; same verified video after lost acknowledgement; no uncertain or duplicate external dispatch; existing positive settlement/cleanup path stays available. |
| [`enqueue_video_analysis_job`](../../../../supabase/migrations/20261029180203_owner_analysis_admission.sql), [`queue_analysis`, `run_quality_preflight`](../../../../backend/app/routes/videos.py), [`AnalysisJobRepository.enqueue`](../../../../backend/app/services/analysis_job_repository.py) | Explicit initial-vs-optional admission under locks, capacity failure rollback and exact durable job receipt. Current preflight is a separate costly operation; its attempt envelope must be bound before implementation. |
| [`claim_video_analysis_job`, `recover_expired_video_analysis_jobs`, `lock_video_analysis_attempt`](../../../../supabase/migrations/20261029180203_owner_analysis_admission.sql), [`renew_video_analysis_job_lease`, `report_video_analysis_job_progress`, `publish_video_analysis`, `complete_video_analysis_job`, `record_video_analysis_job_failure`](../../../../supabase/migrations/20261027194652_analysis_publication_fence.sql), [`AnalysisWorker.run_once`](../../../../backend/app/jobs/analysis_worker.py), [`VideoRepository._publish_analysis`](../../../../backend/app/services/video_repository.py) | Worker proof must bind exact committed job/attempt with finite remaining time. Current renew uses relative lease and claim/recover handle DB expiry, not full physical containment. Publication and completion are separate transactions; a result upsert by video/model is not proof of this attempt's completion. Test atomic final result+job settlement if feasible or explicit exact publication receipt reconciliation before retry. |
| [`admit_private_media_generated_write`](../../../../supabase/migrations/20261029214355_generated_media_write_attempts.sql), [`plan_private_media_archive`, `admit_private_media_archive_write`, `publish_private_media_archive`, `read_private_media_archive`](../../../../supabase/migrations/20261029225507_archive_write_attempts.sql); [`SavedLiftExportRepository.create/mark_processing`](../../../../backend/app/services/saved_lift_export_repository.py), [`SavedLiftExportService.create_job/process_job`](../../../../backend/app/services/saved_lift_exports.py), [`create_saved_lift_export`](../../../../backend/app/routes/saved_lift_exports.py) | Current archive job is a direct INSERT then process-local background work, member snapshot planned during processing. Future accepted archive RPC needs snapshot and count at admission, exact bounded claim/settlement or expressly chosen one-shot failure contract, existing artifact publication/readback preserved. |
| [`evaluate_budget_admission`, `disable_budget_admission`](../../../../backend/app/routes/budget_admission.py), [`process`, freshness dry run](../../../../scripts/run_public_beta_budget_monitor.py), [`check_queue_readiness`](../../../../backend/app/services/queue_readiness.py) | Split trusted operational renewal/stop vs owner open vs alert acknowledgment; exact schema/version/gate readiness. Old service-role writes, old RPC overloads and stale binaries must not become alternate admission paths. No monitor activation in this fixture. |

`export_analyzed_video` can generate optional artifacts directly; avatar and
other generated-media writes have independent cost and security paths. Their
classification, bounded integration and required privacy-data fulfillment
must be reviewed separately, not inferred from this upload/analysis/archive
model. Leave existing deletion/cleanup/ownership fences intact.

## Lock discipline to prove, not a new global lock assumption

The existing reserve path locks active owner then
`peso:upload-capacity`; the existing stop takes that same advisory transaction
lock and updates only the gate. Analysis admission takes
`peso:analysis-admission`, video row, owner `NOWAIT`, then active job checks.
The enqueue path subsequently updates `upload_reservations`; its reservation
row, FK and trigger lock dependencies must be included, not assumed locked
by the preceding video row.
Archive planning locks active owner, selected videos (sorted IDs) and job
`NOWAIT`; media write paths also contend on upload capacity. Owner deletion
has owner-first fencing, and child-first operations must fail fast rather
than wait on it. Preserve that property.

Candidate test design: reuse `peso:upload-capacity` as the common
new-acceptance/stop lock, after existing necessary owner/video/job/reservation
and concurrency locks. Prelock or fail fast on the exact reservation row
before acquiring the common lock where enqueue/finalization updates it;
recheck its binding, state and deadlines after waits. A stop/renew must not
grab resource locks while holding the common lock. No new blocking child,
reservation, FK or trigger lock after acquiring it. For new acceptance,
recheck exact gate, owner, snapshot, capacity, evidence and wall-clock
deadlines just before commit. If existing triggers/foreign keys/other paths
introduce an inverse wait, the lock graph needs redesign before implementation. Do not hold a DB
transaction over upload/analysis/SMTP/storage I/O. Do not make completion,
owner deletion or positive cleanup depend on a current permit; their own
resource/attempt fences remain mandatory. An older acceptance generation
remains valid for its exact prior committed obligation after stop, owner
reopen or permit expiry. A mismatch is against the immutable receipt/job/
attempt generation, not merely the newer current gate generation.

## Lost responses and dispatch authority

Use stable, typed identity for the whole logical operation and an immutable
receipt digest covering its exact payload, policy/generation and deadlines.
Do not log private payloads or return another owner's receipt. These outcomes
must be distinguishable (names illustrative):

- **Fresh committed acceptance/claim:** one exact result and independent
  durable readback, current ownership/lease/bounds and normal authorization
  before dispatch. Acceptance receipt is not a worker execution token or
  proof of provider success.
- **Existing receipt:** exact idempotent status/identity, no new capacity,
  no renewed deadline and no authority to redispatch. After lost ACK, query
  the exact durable receipt; if a fresh execution cannot be established,
  reconcile/wait under its original bound instead of resending it.
- **Known rolled-back transaction:** a bounded retry of the same logical
  identity, fresh gate/owner/time checks (e.g. explicitly verified rollback
  on lock unavailable/deadlock/serialization failure). Contrast transport
  timeout/lost ACK: not evidence of rollback. Missing or inconsistent
  readback remains unknown until independently reconciled; no new work.
- **Published attempt / unsettled job:** require an exact job/attempt/result
  snapshot and output receipt, not "latest analysis exists". Reconcile that
  receipt to one terminal job without recomputing committed work. An unknown
  external write stays pending and charged until proven settled; a stale
  attempt cannot publish, erase committed output or receive a fresh grant.
  A valid deletion/tombstone prevents publication even if an attempt was
  accepted before the budget stop. Existing lawful cleanup stays possible.

## Deterministic isolated test protocol (future execution only)

When separately authorized, create only a disposable local PostgreSQL test
catalog with a distinct synthetic test namespace and identities. Do not accept
an arbitrary DSN or provision/start any database from this document. Reuse
the guarded localhost, dedicated `/peso_security_test` style in
[`test_upload_reservations_postgres.py`](../../../../backend/tests/test_upload_reservations_postgres.py)
and the thread/barrier `wait_blocked` style in
[`test_archive_writes_postgres.py`](../../../../backend/tests/test_archive_writes_postgres.py),
not their environment or fixture writes on a shared database. The future
fixture must have its own distinctive sentinel and refuse a wrong catalog,
nonlocal endpoint, missing role guard or preexisting nonfixture resources.
Load only generated fictional rows; no account credentials, live source,
media, cost data or provider calls. Test limits/receipts are synthetic; no
real prices, TTL approval or campaign size implied.

Use independent connections A and B (and C for readback) with explicit
transaction commits/rollbacks and named barriers. Verify blocking on the
intended lock via backend PID/lock metadata, bounded waits/timeouts, and final
readback from C. Do not use sleep alone to assert interleaving. For real wall
clock expiry, set an intentionally short fixture deadline, prove B is waiting,
allow it to pass, release A and verify B rechecks; exact equality/cross-month
boundaries can be tested separately without changing the real clock. Assert
both attempted and committed operations, row/receipt/counter cardinalities,
exact owner/generation/deadline/attempt identity, final gate and dispatch
count. Inject lost responses **after commit**, not just a failed call before
execution. For external effects, use fake dispatch and independently
classified containment/receipt outcomes, not a real Storage or worker.

| Case | Interleaving or fault | Required readback / denial |
|---|---|---|
| T01 acceptance wins | A holds common lock after receipt/reservation/count insert; B stop waits; A commits, then B commits. | Exactly one accepted receipt and reservation, count +1, gate closed. Replay after stop returns prior identity only; no second dispatch. |
| T02 stop wins | B holds common lock; A attempts new upload/optional analysis/optional archive. B commits stop. | A rereads closed/current generation; zero new receipt, job or count. Finalization with no prior receipt cannot mint work. |
| T03 rollback | A prepares gate/count/reservation or optional job then rolls back; B closes or admits under same lock. | No partial receipt/count/row remains from A. If gate stays open, same logical identity can be retried only after known rollback. |
| T04 shared campaign cap | Final remaining lifetime allowance, competing upload and optional job; finish/delete/expire a prior job and stop/reopen. | At most one additional acceptance across kinds, even across replicas; no allowance refill. Existing queue/storage limits remain independent; no deadlock. |
| T05 time under wait | New admission B starts before permit/evidence/reserve expiry and waits for A's lock until after deadline; separately an accepted operation waits beyond its own source/attempt/tail deadline. | No stale transaction-start `now()` admission/publication. Exact cutoff, UTC month/campaign expiry and shorter evidence bound close new admission; accepted work is checked against its own bounds, not the expired new-intake permit. |
| T06 stale renewal | Older generation or run/revision heartbeat arrives after owner close/open; newer valid costly evidence vetoes, then lower/replayed input arrives. | Stale generation is no mutation; no auto reopen or replay extension, costly high-water retained, no unsupported downward reset. |
| T07 owner/deletion fence | Owner-first deletion holds owner lock while child/admission attempts, and reverse order; competing reservation finalization holds the reservation row while an enqueue/new optional acceptance or stop waits for the common lock. Exercise inverse ordering and FK/trigger dependencies. | Bounded busy/fail-closed or consistent serialization; reservation lock precondition and post-wait recheck hold, no blocking child lock while owning the common lock. Stale/owner-revoked work cannot publish; cleanup remains independently authorized. No new inverse waits. |
| T08 verified binding | Accepted reservation before stop; duplicate finalization/lost ACK; new reservation after stop; source expired or validation lease stale. | Exactly one owner/video binding; verified receipt remains eligible only within accepted tail/current source rights. Signed reservation expiry does not reauthorize transfer or revoke already verified video. |
| T09 initial consumption | Competing verification/finalization/reservation-row update, optional acceptance and stop; enqueue queue-full or known rollback, then first initial enqueue from a committed old-generation entitlement after stop, generation advance/reopen, or new-intake permit expiry. Duplicate/lost ACK, wrong bound generation, terminal/exhausted job and new job ID. | No blocking reservation/FK/child lock after common lock; failure leaves entitlement. Within original source/tail/owner checks, first initial enqueue atomically binds one job without a new permit or count; exact duplicate status only. Wrong receipt generation denies; old entitlement cannot requeue terminal job; optional work needs current permit. |
| T10 claim/renew guard | Two workers race same job; lost claim ACK, duplicate claim; positive claim/renew/publication of exact prior accepted job after stop, current gate generation advance or new-intake permit expiry; late renewal/publication at/after accepted tail and mismatched bound receipt/attempt generation. | One attempt increment and exact current worker; no uncertain dispatch; valid accepted attempt within source/lease/tail may finish without new permit/count. Renewal never exceeds original attempt/source/tail. Mismatched worker/identity/receipt/attempt generation cannot publish; older accepted generation alone is not stale. |
| T11 recovery | Expire lease but containment unknown; then prove exact prior attempt stopped, with attempt or tail exhaustion variants. | No retry from expiry alone, one next same-job attempt if bounded, none after cap/deadline. Expired old attempt cannot publish/reclaim its former lease. |
| T12 result crash | A commits exact attempt publication but loses completion ACK or dies before job settlement; storage write response uncertain; repeat with publication rollback. | Reconcile known exact committed result without recompute; unknown effect stays charged/pending; no latest-result shortcut; known rollback still subject to existing bounded attempt/tail. |
| T13 archive identity | Accept frozen members; owner/analysis/video revision changes during wait or generation; simulate lost publish ACK and expired/missing artifact. | No member substitution or new optional work. Exact published current owner artifact can be read, wrong/expired/revoked denied. Preserve already published bytes on uncertain readback; cleanup by existing settlement rules. |
| T14 roles/readiness | Attempt direct gate/count/receipt/job mutation, old overloads, wrong role or stale binary; remove singleton or required schema in isolated fixture. | Collectors cannot open or directly write ledger; worker cannot mint admissions; clients cannot invoke privileged RPCs; unknown schema/gate fails closed, no old bypass. |
| T15 independent rights | Gate closed/campaign capped; normal authorized existing read/download/deletion/required privacy request/support/cleanup plus same actions without normal authorization and reclassified optional generation. | Only existing independently authorized action survives, no new artifact/analysis, no broader access. Privacy fulfillment cost/path remains a separate bounded design. |
| T16 rollout/rollback | Legacy verified/queued/export rows lacking a committed entitlement; mismatched old/new API or worker with intake shut. | Do not invent retroactive accepted cost/identity or reopen. Reconcile under separately approved drain/classification/recovery; old binary cannot bypass. Existing reads, legal requests and cleanup do not disappear. |

Passing these future tests would prove isolated transaction/receipt/role
behavior only. It would not measure physical workload cost, prove provider
containment, or verify a hosted deployment. No actual PG run was performed for
this document.

## Separate approval gates before active integration

- Decide actual campaign/acceptance/attempt/preflight/transfer/archive/retention
  exposure and legal privacy fulfillment. Measure positive reserve, lag,
  finite cost/containment and independent provider evidence; do not invent
  prices or count-limit policy from the fixture.
- Review a concrete migration, grant/role transition (including current
  service-role direct table grants), common lock graph and old-version
  compatibility. Trusted evidence issuer/collector and owner open path need
  separate least privilege; the collector must not mint its own proof or
  update the gate/entitlements directly. Preserve current private-media
  deletion/owner/write-attempt fences and positive settlement.
- Prepare separately approved legacy classification, backup/recovery, actual
  local PG test execution and migration rehearsals, then exact hosted private
  acceptance and deployment/rollback approvals. All-in current evidence,
  scheduler activation, new credentials and spending remain separate.
