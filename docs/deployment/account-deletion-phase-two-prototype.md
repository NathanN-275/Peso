# Option B: local request and recovery prototype

This review branch adds an **unregistered** service backed only by abstract
ports. It has no default adapter, outbound dependencies, ASGI route, SQL change
or background worker. The existing legacy deletion route is unchanged and is
not a fallback. Nothing here enables a public deletion button, enrollment or
private media.

## What the prototype does

1. A **trusted** recent-authentication adapter would construct `VerifiedOwner`
   after interactive reauthentication. The current auth context's user ID,
   session ID and expiry do not establish that fact; neither does a refresh
   or a caller-supplied timestamp. Until a real adapter proves it, do not wire
   this service. The local prototype window is strictly less than 5 minutes;
   reject future, missing/naive or expired timestamps.
2. `prepare` arranges an immutable, owner-bound request ID and status capability
   before asking for destructive confirmation. It uses 32 random bytes from
   the system-backed standard library. Only the verifier (SHA-256 over the
   canonical ASCII recovery code) is passed to the repository, together with
   the original request ID, owner UUID and issue time. The raw recovery code is
   returned to its owner, not logged or stored. Preparation/cancel performs
   **no** acceptance. The code is not a password, media URL, Auth credential
   or privilege to delete. Do not serialize internal binding or receipt
   records into responses; suppressing repr is not a substitute for that.
3. `accept` requires trusted recent auth for the same owner, the exact prepared
   tuple, literal `DELETE` without normalization, and confirmation within
   10 minutes of preparation. It will not accept a new tuple as a replay;
   phase-one cardinality is **one receipt per owner**, not per browser
   preparation. It rejects mismatches before dispatch. No automatic retries.
   Only a fresh, matching, committed receipt read from the source of truth can
   yield `accepted_pending`, never a write acknowledgement. If the write
   times out after commit, the same evidence can recover the result. With an
   ambiguous outcome, check status/use the original binding; do not assume the
   account was deleted or trigger the legacy endpoint.
4. `status` is a read-only, signed-out operation accepting only the recovery
   code, never an email/owner ID/receipt ID. With a live verified binding and
   no receipt it returns `not_confirmed`; with a committed matching receipt
   it returns `accepted_pending`. Unrecognized, expired (24 hours from
   preparation), unavailable or inconsistent lookups say `status_unavailable`.
   Never map receipt age, a missing record, empty manifest, provider observation,
   or Auth removal to erasure or even to full access revocation.

## Integration gates — not part of this prototype

- No persistent preparation store or real phase-one adapter exists. Future
  adapters must enforce uniqueness/immutability, freshness at the durable
  acceptance boundary, owner authorization and original tuple binding against
  the authoritative database; read committed evidence, not a cache/replica.
  The acceptance port receives the earlier of the auth and confirmation
  deadlines explicitly as `not_after`. It must refuse or roll back the whole
  transaction if it expires while waiting to accept. The three-argument
  phase-one SQL RPC **alone does not enforce this deadline**. No durable
  adapter or proof of that hosted integration exists.
  Do not implement in-memory preparations as a production substitute.
- A future HTTP layer must add anti-CSRF where applicable, rate limits,
  no-store responses, no URL credentials/referrer leakage, and strict
  log/analytics redaction. It must not expose private IDs, raw rows or evidence.
  Bind TTLs, recovery after expiry, support references and retention to reviewed
  operational/privacy policy before any user-facing promise.
- No cleanup, Auth removal, orphan classification or verification of all media
  URLs occurs. Public beta and provider activation are separate decisions.

Run the offline tests from the repository root:

```sh
PYTHONPATH=backend python3 -m unittest discover -s backend/tests -p 'test_option_b*prototype*.py' -v
```

See [the phase-one candidate](account-deletion-phase-one-candidate.md) for the
unapplied SQL contract underlying the test doubles.
