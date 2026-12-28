# Option B: local receipt/fence candidate

**Status: not a deployment migration.** The reviewed staging catalog still has
52 files. The SQL lives under [supabase/candidates](../../supabase/candidates/20261223000100_account_deletion_phase_one.sql),
outside the automatic migration directory. Do not move it, alter the deployed
catalog, or dispatch any hosted workflow on the strength of these local tests.

## Contract

A future service accepts a recently authenticated owner's explicit confirmation.
It supplies the owner UUID, original nonzero request UUID and a 64-character,
lowercase hex verifier for a previously arranged high-entropy status capability.
These inputs are not end-user authorization. This candidate does not issue
tokens, allow signed-out lookups or grant an HTTP caller access. Never pass the
raw status capability or personal details to these functions.

- `public.accept_account_deletion(uuid,uuid,text)` returns `(receipt_id,replayed)`.
  Under READ COMMITTED it takes the existing owner-first deletion fence,
  which revokes media grants, and creates one immutable receipt and manifest
  in that same transaction. Reply only **after commit**. An exact replay returns
  the original receipt. Different bindings fail; an uncommitted or failed
  transaction is not an accepted request. A pre-existing tombstone alone is
  not evidence that acceptance already happened. The receipt retains distinct
  timestamps for when fencing and acceptance occurred.
- The receipt row is the initial durable pending-work record; there are no
  leases, worker, status endpoint, or Auth/profile/storage deletion here.
  Source, generated (including exports and archives), and avatar write-attempt
  identities are snapshotted regardless of their last observed outcome.
  The key is **receipt + ledger + attempt**, not a path or a UUID alone. An
  application attempt is **not** a provider generation. The snapshot does not
  inventory historical direct writes, all published objects, signed capabilities
  or backups. An empty manifest does not establish that no cleanup is needed.
- `public.record_account_deletion_observation(uuid,uuid,text,uuid,text)` adds
  an idempotent, owner/receipt/ledger/attempt-scoped fact: `writer_unverified`,
  `access_unverified`, `delete_inconclusive`, or `provider_uncertain`. These
  facts only accumulate; none authorizes deleting Auth, opening an orphan
  exception, or completing cleanup. No evidence means **unknown**, never clean.
  In particular, `provider_uncertain` is not a verified inaccessible orphan.
  An eventual evidence verifier, exact-generation settlement and retry worker
  require independent review.
- The two fixed-SQL functions are owned by a dedicated NOLOGIN, NOINHERIT,
  NOBYPASSRLS role with transactionally scoped setup privileges, fixed empty
  search paths and no runtime CREATE grant. Neither runs as the installation
  superuser. RLS and column privileges admit only the owner fence/grant
  revocation, known-ledger snapshot and append-only artifacts. Service callers
  can read the protected tables and call the two functions but cannot directly
  mutate them. Client roles have neither read nor execute. The databases'
  trusted owner remains a maintenance authority; these controls are not a claim
  against a compromised database administrator. Never log the verifier or
  expose the service receipt/manifest as a public status response.

## Verification and remaining gates

Run the local catalog boundary unit test with
`python3 -m unittest discover -s scripts -p test_account_deletion_candidate_boundary.py`.
For the offline single-connection database contract, use a local installation of
`@electric-sql/pglite` 0.6.1 (no package installation or network call by the adapter):

```sh
PESO_PGLITE_PACKAGE_ROOT=/absolute/path/to/node_modules/@electric-sql/pglite \
  python3 backend/tests/run_account_deletion_phase_one_pglite.py
```

This adapter loads the underlying repository fixture/migrations, first verifies
that unmodified main lacks the new RPC, then applies the candidate only to the
in-memory engine. It does not exercise PostgreSQL 17 or multiple connections.
The native database acceptance suite is
`backend/tests/test_account_deletion_phase_one_postgres.py`. Run it only
against a newly created **disposable localhost PostgreSQL 17** test database;
use its guarded, explicit-opt-in fixture, not a shared development or hosted database. The
native multi-session tests must pass before promotion. Preserve the existing
release catalog, security-definer allowlist and disabled feature gates until
a separate adoption review explicitly covers the two new functions and role.

This work changes neither the existing HTTP deletion route nor private-media
availability. A later phase must verify session denial, other previously
issued capabilities, complete physical-object and historical-writer inventory,
safe cleanup/retention, retries, owner isolation, and public status wording.
See [the original design](account-deletion-design-20261222.md) and
[the known provider gap](private-media-upload-reconciliation.md).

## Staging recovery after the settlement candidate

The settlement candidate queues one ticket each for videos, avatars and saved
exports in the transaction that permanently fences an owner. It also covers
owners fenced before installation. A replay keeps the same tickets. A failed
queue insert rolls back the fence, so the API must still stop before touching
Storage on any fence failure. Every ticket starts pending, even when the
request later finishes its visible cleanup.

The staging command requires separate approval to apply the candidates and
run a live test. Use the backend Python environment with the isolated student
configuration, web-mvp runtime and Supabase Storage. Select one pending
reconciliation UUID for the disposable test account. The command reads the
owner, bucket and fence from the queue and its related owner row.

```sh
python scripts/reconcile_account_deletions.py --staging-id "$RECONCILIATION_ID" --dry-run
```

Check the bucket and visible count against the test account. Only during an
approved deletion test, replace `--dry-run` with `--confirm-delete-visible`.
This removes the current contents of that owner's bucket prefix, including
objects that appeared after the dry run. It leaves the ticket pending and
does not finalize Auth, metadata, ledger settlement or provider receipts.

Exit 0 means the inspection succeeded. Exit 1 means invalid evidence, a
Storage error or work still pending. A verified empty listing still returns
1 after a retry with `provider_evidence_required`. Keep the ticket open for
[provider reconciliation](private-media-upload-reconciliation.md). Exit 2
means an argument, configuration or queue lookup failure.

## Account access during cleanup

Deploy the API before the clients. The clients require `GET /account/access`
to return the current user ID before displaying account content. The API
requires the existing owner backfill and deletion-state RPC. A committed
deletion returns HTTP 423 on ordinary bearer routes. A missing or unreadable
owner returns 503. Verified deletion retries and session revocation stay
available. Supabase Auth can still issue credentials until identity cleanup.

The separate `20261228000200_account_access_lock.sql` candidate adds restrictive
policies for direct authenticated requests. Before release, promote and test
it with the other reviewed candidates. Use two disposable owners, keep an
existing token for each and verify that only the fenced account loses access.
Include direct profile, video, analysis and Storage requests. Independently
check outstanding signed links and already downloaded media. These policies
cannot recall copies or invalidate an existing signed URL.
