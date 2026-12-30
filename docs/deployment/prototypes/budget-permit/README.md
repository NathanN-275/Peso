# Budget freshness permit | offline model only

This is an inactive reference model, not a database migration, runtime API,
scheduler, provider integration or approved operating policy. The owner
approved the **90-minute operational permit as an offline design target**,
not live intake, an actual reserve, a billing-data SLA or a deployment.
Keep hosted intake closed.

## Two clocks, not a 90-minute billing SLA

- A trusted completed operational run has its own time and monotonic sequence.
  A lease is bounded by 90 minutes from that run, current decision time and
  the storage observation, not a job's dispatch time or a new HTTP read.
  Replay of the same run cannot extend it. A distinct successful run may
  renew an active lease using unchanged, still-valid bounded billing evidence.
  Monitor renewal can never reopen expired/stopped intake.
- Each cost observation has an independently verified evidence anchor,
  separate retrieval time, authoritative provider complete-through time if
  known, stable receipt/revision identity, UTC calendar month, USD amounts
  and evidence expiry. A new retrieval does not advance data-through, alter
  the revision or extend validity. Never restamp old bills or equate a
  bucket's end with a completeness watermark. A missing watermark is allowed
  only with an independently verified conservative charge ceiling for the
  unreported interval and explicitly bounded safe-through expiry.
- A positive owner-controlled measured reserve, with its own verified
  validity, must cover accepted work and safe containment/rollback not
  already included in the cost ceiling. The expiry is the earliest of the
  operational deadline, storage/evidence/rate/quota/config/safe-through and
  reserve validity, UTC month end and campaign end. If a new verified
  observation gives an earlier expiry, shorten the current permit. A
  timestamp at the exact deadline is closed.

Azure cost data updates on a multi-hour cadence, often with longer ingestion
lag; other provider dashboards/API buckets do not guarantee complete 90-minute
rated charges. The existing manual daily billing input and hourly scheduler
are not a trusted current cost or completed-run feed. Billing-data validity
and bounded lag need their own owner-reviewed evidence, not a blanket new
daily or hourly policy. The model does not compute provider prices or allow
unknown spend just because a read was successful.

## Synthetic evidence contract

`Bill` represents one fully attributed, non-overlapping charge scope:
Render, Supabase, Netlify, Cloudflare, Resend, Azure (including legacy),
GitHub, domain, other email, tax/fees and other attributable commitments.
Explicit zeroes require proof; omission, duplicate source or overlap fails
closed. Source attribution includes the exact account/project and reconciled
UTC consumption period outside this mock. The fields are:

- `observed_at` is the independently verified source/bound evidence anchor,
  `retrieved_at` is the transport/read time, `data_through` is the actual
  provider completeness watermark (or explicitly unavailable). They must
  respect the current UTC calendar month and chronology.
- `revision` identifies the immutable verified source/bound receipt, not a
  caller-generated digest of the current clock; `coverage_verified` attests
  the full attributed scope; `currency` must be USD.
- `actual_cents` and `forecast_cents` are exact nonnegative integer cents,
  with actual already included in forecast. `lag_cap_cents` is a separately
  proven upper bound for unreported/uncertain/incremental charges through the
  safe-through deadline that are not already in forecast. It is mandatory,
  even if explicitly verified zero. With no watermark, the bound must cover
  the full unknown exposure from the verified baseline (or whole month if
  necessary). No assumed zero or implicit free plan.
- `evidence_valid_until` and `bound_valid_until` are separately reviewed,
  exclusive expiry times. The latter is the earliest rate, quota,
  configuration or conservative safe-through limit, accounting for the
  allowed operations/spend; it cannot be extended by reading again.
  `bound_verified` is the trusted attestation of that proof.
- `Evidence.completed_at`, `run_sequence` and `run_verified` represent
  the trusted operational run, plus independent storage headroom and
  `costs_disjoint` attestation. A strictly boolean storage result is
  required; a verified lack of headroom denies admission without discarding
  the verified cost observation. The fixture uses frozen exact records and
  a tuple of bills, rejecting a mutable list or substituted record shape.
  `Gate.reserve_cents`,
  `reserve_verified` and `reserve_valid_until` model owner-reviewed,
  positive and separately measured reserve state.

The proof flags, revisions and time inputs are **synthetic stand-ins for
external verification**, not assertions an untrusted collector may mint.
This model assumes a trusted wall clock and serialized, owner-controlled
state. It models a clock regression relative to the last trusted decision,
not trust in the actual database clock. Retain accepted source revisions,
run high-water and generation across stop/reopen; reject superseded
revisions, rewritten evidence, stale generations and clock regression.
Because a decrease in actual/upper spend might be legitimate re-rating
but is not independently reconciled here, this prototype conservatively
rejects same-month downward revisions; a separate reviewed reconciliation
policy would be needed. Independently verified, unexpired source/run
evidence advances trusted high-water even when the storage, strict budget
or reserve decision vetoes an initial open or renewal. Malformed, expired,
unverified, replayed or regressed input does not replace that history. A newer high
projection cannot be forgotten merely because it closed intake.
The revision history is in-memory for a fixture
campaign only; durable authentication, retention and replay protection are
not implemented.

## Two independent budget boundaries

The conservative projection is the sum of `forecast_cents + lag_cap_cents`
for all scopes; do not add actual again or count the same lag/fee twice.
Only allow new admission when that projection is **strictly below $45**
and projection plus a positive verified reserve is **strictly below $50**.
These are the existing budget cutoffs, not authority to open intake.
Unverified cost coverage, unknown/expired bounds, bad amounts, missing
reserve or storage evidence fails closed. Actual accepted-work reserve
(e.g. full permitted backlog, retries, retention, transfer and rollback)
still requires measurement and independent pricing evidence. A private
API rehearsal cap or the nominal $5 difference is not a public-beta reserve.

Earlier accepted completions remain independent of new allocation admission,
still subject to normal ownership, object, expiry, byte and receipt fences.
No broad completion ban, new media capability or deletion is implied.
A current invalid renewal stops intake; an old-generation operation cannot
change the current gate. Owner reopening requires independent post-close
evidence, not a timestamp-only reread. Admission revalidates the stored
evidence's projection, reserve and derived deadline rather than trusting
a longer scalar. The issued grant binds the exact accepted evidence,
history, owner policy and generation; a changed reserve or owner policy
cannot reuse it. A real policy update must transactionally invalidate the
old grant and require the reviewed owner-close/reopen path. The Python
binding is an in-memory safeguard, not cryptographic proof or a database
integrity mechanism.

## Validation boundary

Run here: `python3 -B -m unittest -v`. The tests use synthetic values and
exercise transitions, replay/restamp and expiry, lag/reserve thresholds,
generation and accepted-work separation. No Docker, provider, database,
credentials or networking. No provider API or billing data has been verified
by this model, no live scheduler installed and no durable permit exists.
Future work requires owner-reviewed evidence cadence and reserve, actual
cost/lag and quota proof, trusted receipt issuance, transaction/role and
storage/source/avatar allocation lock tests on an isolated database,
compatibility and recovery, then separate hosted deployment approval.
Do not create new credentials, grant collector direct table writes or
activate any scheduler or service on this prototype alone.
