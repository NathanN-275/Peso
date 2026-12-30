# Accepted-work reserve | offline model only

Inactive reference model and synthetic tests for the owner's approved
**offline accepted-work design**. No API, schema, database, scheduler, worker,
provider or operating-policy integration. This is not a measured reserve,
a budget permit, or authority to open any hosted gate.

## Acceptance, not a new request after closure

The synthetic ledger uses one serialized, atomic admission seam. These are
three different events in the real app:

1. `reserve_video_upload` commits an owner-bound Upload Reservation before
   an exact object upload contract can be issued (ADR 0013). The model reserves
   one bounded initial-analysis entitlement at that commitment, not when a
   client later requests verification or analysis. Issuance, transfer,
   reservation expiry, byte limits, media validation leases and ownership
   remain independently required. A failed/abandoned reservation still uses
   one lifetime campaign allowance here; no replenishment by expiry.
2. `verify_video_upload` creates the video ID at verified finalization and
   binds it to that reservation (202609030001 migration). The prototype
   binds owner/reservation/video/acceptance-generation once at this step.
   New verification must be before both the reservation expiry and the
   entitlement tail. An already verified video is not unverified merely
   because its original signed-upload contract expires; current media
   availability, expiry and owner/revocation checks still apply.
3. A successful `enqueue_video_analysis_job` admission consumes the initial
   entitlement and commits a single job identity. Queue-full or missing
   verification, quality, ownership or capacity checks do not consume it.
   Exact lost-acknowledgement replay returns the existing receipt and never
   creates a second job; a changed video, job, owner, type or generation is
   not a retry. A finished/exhausted initial job cannot be re-enqueued under
   the old entitlement. Ordinary status/read paths remain separate.

When intake closes, a prior committed reservation or job can continue within
its existing bounds, **without requiring a new open permit**. A stale generation
cannot create anything new or reopen the gate. Serialization is required so
acceptance and intake closure happen in one order: when acceptance wins, the
same prior receipt can be recovered after closure; when closure wins, an
uncommitted request cannot mint an entitlement at finalization. Owner reopening
requires the current closed generation and a separately verified current budget
permit. Every new acceptance also requires that permit under the same lock;
a previously open flag is not proof of a current permit.

`accept_work` distinguishes optional reanalysis and new optional archive
preparation from the initial obligation. Both require current open intake,
a fresh independently verified budget permit and appropriate ordinary
admission/eligibility checks. An archive accepted before closure retains its
exact owner, job, member video IDs and analysis IDs (immutable ordered tuple);
its payload cannot be substituted. An analysis ID already known to the ledger
cannot be reassigned to another video or owner. An existing archive download
is not new archive generation. The existing published artifact must match the owner,
job and artifact ID, remain unexpired and pass normal current access checks.
Published artifact retention can outlive the compute tail; its read/storage
costs must be accounted for separately.

## Bounded work and independent privacy rights

- `Limits` has no production defaults. The fixture provides finite positive
  integer campaign acceptance count `N`, maximum attempts `A` per job,
  absolute acceptance tail `T`, reservation lifetime, per-attempt duration
  `D`, archive member maximum `M`, and latest intake time. All numbers and
  the `envelope_verified` attestation are synthetic. Completed, failed,
  expired and abandoned rows count toward the same campaign total; neither
  closure, reopening nor a new cohort replenishes it. There is no public
  policy-mutation seam; campaign bounds are assumed immutable once reviewed.
- Each successful claim increments the same immutable job's attempt number,
  pins the lease owner and an exclusive expiry at the earliest of its
  per-attempt, source and absolute tail deadlines. A stale or duplicate
  attempt cannot publish. An expired attempt may only be reacquired as the
  next bounded attempt after independent proof the previous attempt is
  contained/stopped; expiry alone is not proof of physical termination.
  A retryable failure uses the existing job identity and remaining attempts;
  nonretryable failure or exhaustion does not mint another job.
- The modeled envelope permits at most `N` committed acceptances, at most
  `N × A` new claims and at most `N × A × D` modeled attempt seconds under
  successful actual containment. These are **not measured compute seconds,
  billable wall time or a monetary upper bound**. At most `M` distinct
  members per archive is not a per-member byte/CPU/transfer ceiling.
  Real reserve proof must cover upload and validation retries, analysis and
  archive work, initialization/idle/lease waits/shutdown, storage/data/egress,
  cleanup, existing reads, retained artifacts, legal data requests and
  everything else in the all-in forecast without double counting.
- `independent_access` represents a trusted existing route classification
  whose ordinary authorization already passed (not a client-selected bypass).
  Existing authorized reads/downloads, genuine required privacy requests,
  deletion, support and cleanup are not blocked by new-intake budget closure.
  This does not grant access, issue URLs, waive tombstones/expiry, create
  optional artifacts, or assume a privacy-data fulfillment path is cost-free.
  The lawful required-export workflow and bounded fulfillment must be
  designed/reviewed separately; do not relabel optional ZIP generation as a
  privacy request. Existing download checks still require a published,
  owner-authorized, unexpired artifact under its own policy.

## Verification boundary and source mapping

The inactive [transaction and failure test contract](TRANSACTION-CONTRACT.md)
records exact future PostgreSQL receipt/lock/crash tests without creating or
executing a migration or database fixture.

`Key`, `Work` and rows are frozen synthetic records. The model rejects
ambiguous duplicate/contradictory identities and mutable archive payloads.
Each ledger operation checks stored phases, configured acceptance bounds,
exact derived deadlines, attempt counts, lease start/expiry and publication
shape before authorizing work; malformed state does not create authority.
These structural controls are not protection against coherently rewritten
trusted state. Video IDs and analysis IDs are separate namespaces from the
receipt/job/artifact identifiers. Each API-like function operates on the
latest trusted serialized ledger; flags such as
`checks_verified`, `permit_verified`, `owner_authorized` and `prior_stopped`
stand in for authoritative checks bound to that exact action/identity. They
cannot be caller-issued proof. Integer time is a synthetic monotone trusted
clock; no real database lock, durability, authentication, physical process
termination, writer fencing or budget evidence is implemented. Real state
must preserve unique identities, accepted limits, tombstones, attempts,
generations and campaign counts across crashes and migrations; a trusted
ledger here is not a cryptographic or persistence boundary.

The current runtime is deliberately unchanged. In particular, the separate
expensive recording-quality preflight (`videos.py`, `/quality-preflight`) and
its retries are not yet atomically bound to this entitlement; repeated
transfer/media validation, source/media revocation, avatar/generated-media
work, archive sub-work, and required legal export fulfillment need explicit
bounded integration. Existing per-owner/global concurrency controls are not
lifetime accepted-work counts. Current reanalysis and archive routes are not
proof of this proposed cost-admission contract. Neither the nominal $5
headroom nor the 90-minute offline permit measures the positive reserve.
Before any implementation outside this prototype, review the specific real
limits, all independent cost sources/lag and reserve, exact SQL transaction
and stale-worker/owner fences, retry/containment envelope, required data
rights and separately approved deployment.

Run from this folder: `python3 -B -m unittest -v`. These tests use fictional
identities, timestamps and limits only. They do not contact any provider,
read credentials or private media, exercise real SQL locks, or demonstrate
hosted readiness. Keep intake, staging workers and services unchanged.
