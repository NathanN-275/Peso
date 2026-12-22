# Account Deletion Architecture & Design Spec (Peso Public Web Beta)

- **Baseline:** `origin/main` @ `9b315398` (design/spec only — zero code edits, zero RPC executions)
- **Status:** Launch blocker for Public Web Beta (`PRIVATE_MEDIA_ENABLED=false`)

## 1. Current Gap Matrix

| Layer | File & Lines | Current Behavior | Launch Gap |
| --- | --- | --- | --- |
| `DELETE /account` | `backend/app/routes/videos.py:879-898` | Sweeps storage (`videos`, `saved-lift-exports`, `profile-avatars`) → deletes `profiles` → `auth.admin.delete_user`. Broad `Exception` → HTTP `500`. | Never calls `begin_private_media_owner_deletion(uuid)`. Deletes Storage before fencing access. No attempt-ledger check, no receipt/status row, no idempotency after Auth deletion. |
| Storage cleanup helper | `backend/app/routes/videos.py:764-778`; `backend/app/services/storage_service.py:316-341, 386-433` | Prefix-sweep calls `.remove(batch)` and discards per-object return/errors. | Ignores `DeleteObjects.Errors`, misses unpublished/orphan ledger keys, cannot detect completed-backing/missing-metadata orphans; Azure path unfenced. |
| Web Settings UI | `src/web/web-app.tsx:1749-1785` | Renders analytics/updates toggles, policy links, and Sign out only. | Missing Delete Account UI, confirmation modal, pending/retry UX, and explicit client media-cache/epoch teardown. |
| Native Settings UI | `src/screens/SettingsScreen.tsx:415-437, 596-605, 668-712` | Typed-`DELETE` modal calls unfenced `/account`, best-effort `signOut()`. | Backdrop can dismiss while `deletingAccount=true`; no handling for `202`/`503` pending-cleanup states. |
| Owner deletion SQL fence | `supabase/migrations/20261029173814_private_media_owner_deletion_fence.sql` | Permanent `deleting_at` tombstone + grant revocation + `begin_private_media_owner_deletion(uuid)` + `read_private_media_owner_deletion(uuid)` + session denial. | Zero HTTP callers. No `account_deletion_receipts`, completion, or status RPC exists. |
| 5 Attempt Ledgers (3 SQL tables) | `private_media_write_attempts`, `private_media_generated_writes`, `private_media_avatar_writes` | Create-only/immutable records with no cascading FKs covering source PUT, thumbnails/playback/backfill, analyzed exports, ZIP archives, and avatars. | No `settled_at` column or settlement RPC exists; pending checks return `exists(...)` unconditionally, so historical attempts block finalizers permanently. |

Historical direct client video/avatar uploads and Azure SAS capabilities also remain uncovered.

## 2. Proposed End-to-End State Machine

1. `TOMBSTONE_COMMITTED` — **Exists:** `begin_private_media_owner_deletion(uuid)`. **Build:** `account_deletion_receipts` row + HTTP route invocation.
2. `METADATA_REVOKED` — **Build:** owner-wide atomic sweep (`prepare_private_media_owner_deletion`) revoking all videos, jobs, reservations, and snapshotting all 3 ledger tables.
3. `WRITERS_DRAINING` — **Exists:** owner-first lock denial. **Build:** attempt settlement columns/RPCs (`settled_at`, `settlement_kind`, `provider_receipt_ref`) across all 5 writer flows.
4. `STORAGE_CLEANUP` — **Build:** strict per-object error verification across `videos`, `saved-lift-exports`, and `profile-avatars` (+ Azure if enabled).
5. `DB_REMOVAL_COMMITTED` — **Build:** `complete_private_media_owner_deletion` verifying zero unsettled attempts and removing metadata/`profiles` while retaining tombstone and receipts.
6. `AUTH_DELETED` — **Exists:** `auth.admin.delete_user`. **Build:** handle `404` idempotently and record `auth_deleted_at`.
7. `CLIENT_TEARDOWN` — **Build:** Web Settings Delete Account UI + Native Settings hardening + session/cache/media-epoch/cookie teardown.

Also build a background reconciliation worker so cleanup converges even after client disconnect or Auth expiry.

## 3. Hard Provider Blocker: Supabase Storage Crash Window

Per `docs/deployment/private-media-upload-reconciliation.md`, if Supabase Storage writes backing S3 bytes and crashes before committing `storage.objects`, the orphan backing bytes and `.info` sidecar persist with no metadata row. Tenant TUS DELETE (`400`), REST exact-version DELETE (`400 NoSuchKey`), S3 `AbortMultipartUpload` (`200`), `DeleteObject` (`204`), and `HeadObject` (`404`) do not clear or certify erasure, and S3 removal ignores per-object `DeleteObjects.Errors`.

| Option | Posture | Trade-off |
| --- | --- | --- |
| **A. Wait for Supabase exact-generation receipt** | Keep `PRIVATE_MEDIA_ENABLED=false` and block launch until vendor supplies reconciliation/erasure receipt contract. | Strongest erasure proof; blocked indefinitely on external vendor support. |
| **B. Compensating-control beta (accepted residual risk)** | Implement full state machine; settle cleanly observed attempts after delete+verify, route crash-window orphans to `pending_orphan_reconciliation` (permanent tombstone + Auth removed + zero accessible URLs + operator ticket queue), and update Privacy Policy/Terms explicitly. | Unblocks Public Beta once engineering + E2E pass; requires explicit risk acceptance and Privacy Policy wording. |
| **C. Migrate media bytes to directly controlled bucket** | Move video/media storage to R2/S3/Azure where Peso owns multipart listing/abort, versioning, and per-key `DeleteObjects` errors. | Full direct reconciliation; high migration, testing, and schedule cost. |

## 4. Failure, Retry, Lost-Response & Isolation Rules

- **Post-tombstone failure:** Owner stays permanently denied; `DELETE /account` returns retryable `503`/`202` (never `200`). Background worker completes cleanup even if client token expires.
- **Post-DB-removal / Auth failure:** Receipt stays in `db_removed`; retrying Auth deletion treats `404` as idempotent success.
- **Lost response:** `begin_private_media_owner_deletion` replays safely (`replayed=true`); client clears local sensitive state and shows accurate in-progress/recovery copy.
- **UUID reuse & second-owner isolation:** Tombstone has no Auth FK and cannot be cleared. Every lock, snapshot, ledger check, and trailing-slash Storage path is strictly scoped to `p_user_id`.

## 5. Acceptance Test Matrix

- **PostgreSQL (real disposable PG):** Idempotency/replay, lock-wait ordering both directions, non-service role denial, full 3-ledger snapshot capture, finalizer rejection while any attempt is unsettled, UUID-reuse permanent denial, second-owner isolation.
- **Backend (FastAPI + fault injection):** Tombstone called before any Storage/Auth call; no legacy fallback; `DeleteObjects.Errors`/partial failure returns `503`/`202`; unsettled attempt blocks DB/Auth removal; crash/retry convergence; zero internal key/token leakage.
- **Storage integration:** Real bucket cleanup across `videos`, `saved-lift-exports`, `profile-avatars`; export prefix refresh; restrictive RLS blocks post-tombstone client writes; crash-window orphan held pending (Option A) or queued in `pending_orphan_reconciliation` (Option B); second owner untouched.
- **Browser E2E (Chromium + WebKit):** Web Settings typed-`DELETE` modal (disabled backdrop mid-flight), cancel triggers zero calls, teardown clears session/localStorage/cache/epoch/cookies, Back button cannot show cached data, error/retry copy never fakes success, second owner in same browser sees zero leakage, Native Settings parity.

## 6. Staging vs. Public Launch Gate

- **Private owner-only staging CAN proceed now** (`PRIVATE_MEDIA_ENABLED=false`, controlled owner account only, no public erasure promise).
- **Public beta launch REMAINS BLOCKED** until Nathan chooses Option A/B/C, approves implementation, and passes the full acceptance test matrix.
