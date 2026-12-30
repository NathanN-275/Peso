# Production recovery verification receipt | blank review specimen

This is a blank checklist, not backup or restore evidence. The reported protected drive is a possible destination, not proof that Peso can be restored. No device, archive, provider or key was accessed.

## Receipt A: independently confirm the encrypted copy

Record privately (do not commit values): run label, pinned release SHA, exact database/project labels, verified full-freeze time in UTC and approval deadline; protected drive and second device labels; trusted export receipt's encrypted SHA-256 and size; independent fresh reading from the drive (not a previous copy or the source Mac); second-device unlock independent of the source Mac; authenticated decryption result and inner archive hash matched; six logical SQL dump checks, inventory and actual object/byte counts; UTC completion and elapsed time. Stop if any observation is from the wrong project, relies on credentials available only on the source Mac, differs from the independent manifest, or requires creating an unapproved plaintext copy. Keep paths, keys, meaningful hashes and archive contents private.

The existing archive copy checking tooling only checks the supplied data and inventory. It does not prove encrypted custody, source identity, fresh second-device access, or restoration. A successful independent read is not proof that the backup can be restored.

## Receipt B: prove restoration on a separately approved isolated target

Verify the source SHA and same archived bytes, target isolation, no production access or public ingress, and outbound writers disabled. Restore the database, Auth identity/grants/RLS/default privileges, required provider settings, and Storage objects. Independently read object hashes and test owner access plus non-owner denial. Record UTC, duration and rollback status; stop on target drift, any incomplete inventory, or lack of an approved compatible rollback. Record separately whether the result is a disposable rehearsal or evidence tied to this exact production recovery point.

Before scheduling cutover, record Nathan’s maximum interruption, tolerated data loss (recommend none for accepted writes), and named authority for containment, recovery, and reopening. Before preview, independently verify the exact fresh copy and that the approved isolated restore path applies to that recovery point. Record separately any rehearsal and any restore of that exact copy; never claim the first proves the second.

Before apply, reserve measured time for apply, readback, and safe containment inside the approved window. If apply is partial or its outcome is unknown, do not reopen writers, restart the old API, or retry to meet the deadline. Escalate before expiry under a separately approved, time-bounded containment plan. A containment decision does not extend migration freshness or authorize another apply.

Before cutover, measure the approved export/copy/second-device verification and required checks against the shorter of full-freeze + 60 minutes and the approved deadline. Reserve explicit time to stop safely. Complete the long signed/resumable drains before starting this freshness clock; never infer terminal work from a timer or lack of traffic. Never treat this checklist as permission to freeze, create/read a protected backup, restore, apply migrations, or deploy.

## Restored media delivery | blocking acceptance

For the separately approved real Storage rehearsal, first warm owner A's
normal playback or download path with old synthetic bytes for a clip. Restore
a different verified fixture for that logical clip. On the first normal owner
read after recovery, the app must resolve to the restored bytes; verify the hash
and that owner B remains denied. A production version-bound URL issued by normal
lookup is acceptable. A test-only cache nonce, retry that bypasses a stale
result, or administrative read is not evidence for the normal owner read.

Additionally verify the object independently with a fresh Storage read. If
that checksum passes but the normal app route serves stale bytes, record
“Storage restored; app delivery blocked” and hold. The November 8 rehearsal's
first owner read mismatched; subsequent cache-bypassing reads passed. The cause
was not established. Do not promote timing or administrative checks to browser
acceptance.

### Chrome reproduction: same URL can play old media | blocked

Two separate local Chrome runs used generated MP4s through the unmodified
browser-session route and byte response, with a synthetic origin, grant ledger
and upstream bytes. They did not use Supabase or a real Peso sign-in. In both,
Chrome played the old 320×240 file after a synthetic replacement when the
player was created again with the unchanged scoped URL. In the diagnostic run,
that second video open made zero new requests to the app's asset source.
An ordinary credentialed fetch of the identical URL then returned the new
file's SHA-256, and a different valid URL for the same fixture resource played
the new 640×360 clip. Range, `private, no-store`, wrong-owner issuance and
cookie-free read controls passed. The result is browser-side reuse in this
fixture; no particular internal Chrome cache or hosted CDN is established.

**Hold in-place private video recovery on the Web Beta acceptance path.**
Recreating the player and adding `no-store` did not solve this case. Review a
server-issued, opaque **content revision** in the playback URL path under its
existing owner/session/resource cookie scope. A restored replacement must be
written to a new immutable object and published only after independent hash
verification; publish the pointer and the revision atomically. On every new
read or Range, validate the live grant, exact owner/session/resource, and
current revision before resolving Storage. Reject missing or stale revisions
without falling back to old bytes. Thumb, export, archive, native transport,
and logout cookie paths should not widen. Update the strict browser issuer
parser with the exact path contract; no client nonce, query credential, raw
provider URL, account token on byte requests or manufactured Auth session.

Acceptance: one unchanged owner/Auth session and logical video, previously
warmed playback, new server-issued content revision, first normal open plays
the restored clip with no retry or test-only cache bypass. Check wrong owner,
session expiry/revocation, stale URL and seek; run in Chrome and WebKit.
A revoked response cannot retroactively recall already buffered frames, so
also verify closing the existing player before claiming those frames are gone.
No product code or flags were changed by this diagnosis.

## Cutover timing worksheet | planning only

Use the earlier of the fresh-evidence deadline (verified full freeze + 60
minutes) and Nathan's approved end time. The signed/resumable drain and
terminal-work checks happen before freeze; do not spend the freshness window
waiting for them. Do not budget any unknown step as zero.

| Segment | Measure on a separate, authorized rehearsal | When to block |
| --- | --- | --- |
| Recoverability | Six SQL exports, separate Storage inventory and bytes, encrypt, copy, independent unlock/read/hash and verification. Record elapsed time and object count/bytes separately. | No representative data size, second-device verification, or proven isolated restore method. |
| Migration preview | Fresh target/ledger readback, pinned preview and result review. Include the time needed for the separate apply decision. | The result, release SHA or target drift, or approval comes too late. |
| Apply and verify | Exact reviewed migration chain on an isolated, compatible target; include post-apply ledger, policy and closed-intake readbacks. | Do not start if conservative time estimates plus containment leave no positive margin. |
| Failure reserve | Record the longer of pre-apply return to the verified baseline or post-apply containment and handoff, including confirming final state. Time isolated data restoration separately. | Never use the reserve to retry or reopen after a partial or uncertain apply. |

At the decision point, subtract the measured remaining steps and reserved
containment time from the deadline. If there is no positive margin, stop before
apply; a fresh approval cannot make stale evidence current. Example for
checking the arithmetic only: with a 60-minute clock and 12 minutes reserved,
at minute 29 an estimated 19 minutes of remaining work leaves zero margin
(60 − 29 − 19 − 12), so do not start. These are invented values, not timing
estimates or an approved window. The documented historical rehearsals are
success/failure evidence; they are not a measured duration for this cutover.

Next measurement: time export, independent verification, isolated restore,
preview, apply/readback and each failure path separately using a disposable
synthetic fixture with a representative byte and object count. Do not use
production data or the reported protected drive for that rehearsal. Provision,
cost, any provider interaction and the protected-drive check need their own
approvals.

### Timing observations, not cutover estimates

- September 29: six logical exports took 24 seconds; the inventory had no
  Storage objects or bytes, and writer freeze was not independently proven.
- November 9: the exact 30-migration CLI apply on the isolated small restore
  took 2.22 seconds; the first recorded readback was 15.23 seconds after CLI
  exit. No measured preview duration. November 8's final restore readback
  occurred 46m 20s after restore commit, including grant remediation and
  follow-up; the restore start was not recorded.
- December 20: three same-Mac run-throughs of the existing archive checker
  with ten synthetic objects (80 MiB total) and six fixture SQL files.
  Slowest fixture pack/local copy: 2.44s. Slowest integrity check: 0.73s.
  These are scratch disk timings only, with no encryption, independent
  device, external drive, database restore, or hosted data. Do not
  extrapolate to a production freeze or claim the window fits.

### December 20 isolated PostgreSQL timing run

One approved local Docker rehearsal used the cached stock PostgreSQL 17
image with no network, published ports or host bindings. Repo fixture Auth
and minimal Storage catalog stand-ins were synthetic. The migration sources
and manifest match candidate `af79dbd6`; all 52 SQL digests were checked and
only the Azure-only migration was excluded from the selected 51. The cached
Supabase database image attempt stopped when the expected Auth and Storage
tables did not initialize in that standalone container. No migration SQL ran
on that attempt. Both attempts removed their own containers and verified
cleanup; no existing container or image was changed.

| Observed phase | Single local run |
| --- | ---: |
| Logical dump of synthetic baseline | 0.280 s |
| Restore into separate empty fixture database and verify rows/ledger | 0.754 s |
| Read-only ledger/catalog preview | 0.339 s |
| Direct apply of exact 30 selected SQL files and update fixture ledger | 9.376 s |
| Read back 51 ledger entries, unchanged 8,192 fixture rows and admission singleton presence | 0.399 s |
| Discard migrated fixture and restore to the verified 21-entry baseline | 0.931 s |

Catalog preview checked the ordered 21-to-30 split without mutation. This was
not a hosted or Supabase CLI preview. The dump was a PostgreSQL custom archive,
not the production six-export packet. No real Auth, Storage bytes, encryption,
independent device, live rollback, or admission-closed state was verified.
Fixture replacement was safe because the migrated database was disposable;
it is not a license to drop or restore over production. Do not use these
single-run times as the maintenance-window estimate. Keep the next
representative isolated rehearsal and any protected-copy verification under
their own approvals.

### December 20 encrypted file-copy rehearsal, same Mac only

A temporary recipient key sealed a synthetic archive with authenticated
encryption. The receiver scratch directory matched the copied encrypted digest
before decryption; the archive checker matched all six fixture SQL entries and
12 file hashes. The test restored 84,424,657 payload bytes: two generated H.264
clips verified by FFprobe and ten synthetic bulk fixtures. Elapsed seconds:
pack 2.377, encrypt 0.653, copy and encrypted digest 0.455, decrypt 0.536,
archive verification 0.625, file restore and media probe 0.664. Scratch files
and the fixture key were removed.

This verifies a local archive round-trip and file restoration only. No second
device, protected drive, real key custody, hosted Storage, playback route,
network throughput, or production restore was tested. The temporary OpenSSL
format is not a production encryption or key-management decision.

### December 20 local playback recovery and owner separation

The unmodified private-media browser session route, grant resolver and byte
response on candidate `af79dbd6` were tested against cached stock Supabase
Storage and disposable PostgreSQL. Used two different generated H.264 clips
under the same private object path. At first the ordinary app URL served the
old bytes. After an approved synthetic replacement, its first read at the
same URL, with no client cache buster, served the restored bytes. Both
responses had `Cache-Control: private, no-store`; a subsequent Range read
returned 206 with the exact restored byte span. An independent fresh
authenticated Storage read matched the restored checksum, and the restored
Storage RLS policies denied the other identity.

The first run used a fixture grant ledger; the second used the real migrated
grant issue/authorize functions and actual video lookup against an isolated
database with two synthetic account/session rows. The non-owner's grant
request and direct playback read were denied. The second run measured 1.125s
from synthetic replacement to completed first app read; this is not a CDN or
user playback estimate. 36 route tests and 34 stream tests also passed.
No existing Docker resources were modified; all rehearsal containers and
their private networks were removed.

The app client was an ASGI HTTP client, not a browser. Auth context and SDK
transport were substituted only for this loopback fixture. No real browser
decoder/cache, same-site TLS/cookie policy, hosted Auth or CDN, real data,
production settings, or off-device recovery were tested. Keep the real
browser acceptance gate open.
