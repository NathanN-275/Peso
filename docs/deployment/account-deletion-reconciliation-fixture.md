# Option B: fake-only reconciliation tick

**Inactive local fixture.** Nothing schedules or registers this worker; there is no
default provider, network client, Storage/Auth SDK, cleanup CLI, or update to the
52 shipped migrations. No account is removed. A Phase 2 status read still sees
only an accepted request/pending cleanup. An empty manifest is not proof of a
complete inventory. Do not expose these fixture roles or attestations to a real
worker, provider, mobile/web client or database.

## Durable contract

The immutable Phase 1 receipt and manifest remain authoritative for owner,
ledger/attempt, provider, bucket and path. Seed at most one missing item per
tick; never treat an attempt UUID or path as an object version. Use a separately
attested immutable version. Only the candidate's narrow NOLOGIN caller role can
claim a due item via SKIP LOCKED, mark its dispatch or checkpoint; it cannot
write its own evidence. A separate trusted **synthetic** witness role can
attest only to the matching item/owner/receipt/ledger/attempt/provider/bucket/
path/version. Neither role can change tables directly, alter the manifest or
call a finalizer. Only a worker running with a reserved **cleanup** permit may
claim; closing new upload intake does not cancel accepted work. A single tick
handles at most one item; there is no production cost/budget service in this
fixture.

Claims have a 5-second database-clock lease and increasing epoch. Each RPC
uses a short transaction. Begin-action checks the current worker/epoch after
the row lock. Without positive writer quiescence, access drain, inventory and
version attestations it does not authorize a fake action. A contradictory
writer/access/inventory/version witness keeps work unresolved; it is not safe
to clear such a conflict automatically. The evidence source is an explicit
trust boundary: passing synthetic attestations does not prove hosted provider
semantics or historical completeness.

First dispatch persists a stable operation ID (the item UUID) before fake
provider work. Never keep a transaction open over I/O. On replay, inspect the
same operation and exact generation; never issue another unconditional delete.
A crash after marking dispatch but before a fake request can therefore leave
work unresolved. That is preferable to a duplicate or wrong-generation action.
A future real provider must support generation-preconditioned execution **and**
idempotent operation readback, or leave this path pending. Lease expiry cannot
undo a request already sent. A real gateway would also need its own dispatch-time
deadline and capacity checks. No such adapter is enabled or approved.

| Evidence | Item outcome |
| --- | --- |
| Missing/ambiguous response, generic 204 or 404, empty listing, timeout, batch/per-item error, contradictory evidence, or still-live authority | Unresolved, retain and retry. These responses are not authoritative facts. |
| Confirmed individual result for the exact immutable generation, followed by independent fresh exact-origin absence | Active-store removal verified for **this item only**. This is not physical erasure, backup disposal or receipt completion. |
| Narrowly identified, inaccessible possible backing orphan, with all preconditions and fresh matching readback | Provider follow-up pending; never convert to resolved because of age, later active-store removal, or a support ticket. |

For positive readback the independent witness must call **start_probe before
the fake origin read**. The one-use random ticket binds a specific active lease,
item and evidence watermark; stale, missing, replayed or reordered responses
are rejected. Accepted origin evidence carries the current lease epoch.
Adverse later evidence can reopen an item; proven possible backing orphans
cannot be erased from follow-up in this prototype. Checkpoint compares worker,
epoch and current DB clock and derives the outcome from durable evidence,
never a worker-supplied result string or provider return code.

The queue rotates across owners with due work, backs off retries with bounded
jitter, and leaves inaccessible-provider follow-up due for later review. These
fixture timers are not a customer-facing SLA. No raw bodies, status recovery
secrets, real media or personal data are needed for this test. The fake key is
not a public id; no per-user durable material should go into logs or alerts.

## Test scope and remaining approvals

Run the offline unit/boundary tests in backend/tests. For native concurrency,
use ONLY a newly initialized loopback-only PostgreSQL 17 cluster with the
explicit opt-ins in test_option_b_fake_reconcile_postgres.py, its dedicated
test database, synthetic rows and test-only roles. The native test harness is
not a staging or production runbook. Do not put the candidate SQL into
supabase/migrations.

Separate approval and evidence are required for protected staging, real
generation/operation receipts, authenticated callback/probe provenance,
legacy writer inventory, access revocation, protected monitoring and backup
disposition; also establish an operator and paid cleanup reserve before any
real worker start. No public erasure/launch claim or sign-off follows from these
tests. The existing storage cleanup sweep, per-video outbox and unsafe legacy
account-deletion endpoint are not replaced by this slice.
