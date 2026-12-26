# Option B: disposable PostgreSQL adapter

**Test fixture only.** The adapter lives in `backend/tests/option_b_disposable_adapter.py`;
its SQL is [a separate candidate](../../supabase/candidates/20261223000200_disposable_option_b_adapter.sql),
outside the 52 reviewed active migrations. Neither is used by any app route,
worker or provider integration. Do not install the fixture into hosted staging
or production. It does not delete Auth users, profiles, or media.

## What the fixture verifies

- `prepare_binding` persists the original owner, request, verifier and issue
  time. No raw recovery code is stored. An exact duplicate is idempotent;
  assigning the request or verifier to another owner is denied. Preparing
  does not fence an owner.
- `accept_binding` requires the original bound tuple and finite deadline.
  New acceptance is limited to the earlier of the server-supplied trusted
  reauthentication deadline and the preparation's 10-minute window. The test
  role is not an identity provider: the service must still obtain reliable
  recent reauthentication, not a refreshed token or untrusted timestamp.
- In one READ COMMITTED transaction the phase-one RPC waits for the owner,
  fences it, revokes tracked grants, stores its receipt and snapshots tracked
  attempts. The outer function checks the matching receipt and then checks
  the **database wall clock** after those waits. On expiry it raises and the
  entire transaction rolls back. This is a deadline at the checked decision
  point, not a guarantee about future commit-acknowledgement delivery time.
- An already-accepted, exact tuple can recover its existing receipt read-only
  after the shorter confirmation deadline, but not after the 24-hour lookup
  window. This neither re-fences the owner nor accepts a second request.
- Every port call opens a new connection to a non-standby, loopback PostgreSQL
  17 fixture. Lookups run in read-only transactions. Only committed, matching
  records can produce `accepted_pending` in the service. A missing/malformed
  row, denied operation, timeout or transaction failure cannot prove erasure.
  The server decision can be recovered even if the caller loses its response
  after commit; never retry through the legacy deletion endpoint.
- The dedicated `peso_deletion_adapter_caller` role can invoke only the four
  new RPCs through the fixture schema. It cannot write/read the base tables
  directly, call the raw phase-one acceptance function or impersonate its
  narrow definer. The existing trusted service role/database admin is outside
  this boundary; the test connection itself is configured by the fixture
  owner and switches to the restricted role before each operation.

## Reproduction and limits

The native suite is `backend/tests/test_option_b_disposable_adapter_postgres.py`.
Use its documented explicit opt-in and **new, dedicated, loopback-only
PostgreSQL 17 cluster/database**; it initializes synthetic schema and roles.
No automatic installation, DSN discovery, Docker start or hosted fallback.
The pure boundary tests run with:

```sh
PYTHONPATH=backend:backend/tests python3 -m unittest discover -s backend/tests -p test_option_b_adapter_isolation.py
```

**Local evidence:** all 11 native tests passed on a disposable PostgreSQL 17.12
instance. In two independent-connection races, a competing owner or grant lock
delayed the write past its deadline. Neither case left a new owner fence,
grant revocation or receipt; a separate restricted-caller check verified
the precise authorization-expiry error (SQLSTATE 22023), not a lock timeout. This does not establish
anything about a managed storage provider or already-issued media URLs.

No rollout or feature flag is implied. Before a real integration, approve
production-quality role provisioning, adapter/clock authority, identity and
retention policy; review the schema separately; and verify real authentication,
access revocation, historical writer coverage, cleanup and orphan reconciliation.
