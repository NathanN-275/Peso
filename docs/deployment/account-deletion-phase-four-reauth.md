# Option B: local password step-up validator

**Inactive candidate.** No HTTP route, login UI, SDK, database adapter, provider calls,
deletion, or changes to the existing session. The service accepts synthetic trusted
evidence in tests. A successful decision is not a deletion request or receipt.

## One intent, one verified password sign-in

1. Start a short-lived deletion intent bound to the verified original owner/session,
   expected project, purpose and a server-resolved browser binding. This is an
   authentication challenge, not the phase-two deletion preparation.
2. The user would sign in directly to Supabase in an isolated password flow; Peso’s
   backend must not accept passwords or OTPs. To qualify, the new session must be
   distinct, for the same owner and project, and originate from a trusted ceremony
   correlated to this specific intent/browser. A subsequent ordinary login, even by
   the same owner, is insufficient. A client posting an intent ID plus a valid JWT
   cannot establish this association. No such production verifier is implemented.
3. Validate the provider-verified audience/role, non-anonymous status, session IDs
   and expiry. Require exactly one password AMR event strictly after intent issue
   and no later than the authoritative clock. AMR has whole-second timestamps:
   ambiguous same-second events must retry, not borrow the JWT issuance time.
   A refresh event, token expiry or recently issued bearer is not reauthentication.
   Independently check both sessions are live, exact-project and eligible for
   password-only step-up. Existing or unknown MFA requirements, OAuth, recovery
   and unsupported methods are denied; no forced sign-out or policy downgrade.
4. The repository contract atomically matches the immutable intent and private
   callback record and spends the intent, auth transaction and proof session once.
   Check wall time after waits. The exclusive deadline is the earliest of the
   five-minute intent/evidence limits, both token expiries, and five seconds from
   either session-liveness check. Late, lost or ambiguous acknowledgements deny.
   Only the test double implements the contract. Never log raw claims,
   credentials, tokens, browser bindings, IDs or provider error details.

## Before any real integration

- Prove the exact-project token verifier, first-party identity, original/new session
  liveness, independently derived account-level MFA policy, and browser binding.
  Pin the issuer in trusted deployment configuration, never on a request. Require
  origin/CSRF controls, rate limits, redaction, and an explicit typed confirmation.
- Establish a provider-verifiable or comparably trustworthy way to bind the
  original, pre-registered ceremony to the returned **specific** new session.
  The [Supabase AMR claim](https://supabase.com/docs/guides/auth/jwt-fields)
  documents method/time, not an application intent or provider challenge ID.
  Do not assume [password sign-in](https://supabase.com/docs/reference/javascript/auth-signinwithpassword)
  supplies that binding. If it cannot be established, keep the path disabled.
  Calling [reauthenticate](https://supabase.com/docs/reference/javascript/auth-reauthenticate)
  sends a nonce; delivery is not deletion authorization. An existing MFA factor
  would need a separately reviewed, verifiable flow rather than this fallback.
- Implement durable one-time consumption together with acceptance of the **same**
  prepared deletion request in a single transaction or equivalent atomic handoff.
  Recheck revocation, account policy and deadlines at that boundary. Do not
  convert the internal result into the phase-two owner-only principal or accept
  it as a transferable bearer. Keep post-acceptance receipt recovery independent.
- With separate authorization, verify real staging behavior using two synthetic
  owners, refresh, cross-tab login/cancel/replay, existing MFA and concurrent
  consent/expiry. Mock checks cannot prove provider behavior or SQL atomicity.

Offline tests: from backend, run
`python3 -B -m unittest discover -s tests -p 'test_option_b_reauth*.py'`.
