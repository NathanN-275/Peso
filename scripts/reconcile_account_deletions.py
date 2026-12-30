"""Dry-run-safe orphan reconciliation helper for Option B account deletion.

Operates only on permanently fenced owners and allowlisted user-scoped bucket
prefixes (<user_id>/). Staging can retry one queued prefix after candidate
promotion. Storage visibility alone never certifies backing-object erasure.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Callable, Protocol, Sequence
from uuid import UUID


ALLOWED_BUCKETS = frozenset({"videos", "profile-avatars", "saved-lift-exports"})


class BucketReconciliationAdapter(Protocol):
    def list_prefix(self, bucket: str, prefix: str) -> list[str]: ...
    def delete_prefix(self, bucket: str, prefix: str) -> None: ...


@dataclass(frozen=True)
class PendingReconciliationItem:
    reconciliation_id: str
    user_id: str
    bucket: str
    fenced_at: str | None = None


@dataclass
class ReconciliationReport:
    dry_run: bool
    checked: int = 0
    reconciled: int = 0
    still_pending: int = 0
    skipped_invalid: int = 0
    errors: list[str] = field(default_factory=list)
    outcomes: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _is_nonzero_uuid(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = UUID(value)
    except ValueError:
        return False
    return bool(parsed.int) and str(parsed) == value


def validate_pending_item(item: PendingReconciliationItem) -> str | None:
    if not _is_nonzero_uuid(item.reconciliation_id):
        return "invalid_reconciliation_id"
    if not _is_nonzero_uuid(item.user_id):
        return "invalid_user_id"
    if not isinstance(item.bucket, str) or item.bucket not in ALLOWED_BUCKETS:
        return "unsupported_bucket"
    if not isinstance(item.fenced_at, str) or not item.fenced_at.strip():
        return "missing_owner_fence"
    try:
        parsed = datetime.fromisoformat(item.fenced_at.replace("Z", "+00:00"))
    except ValueError:
        return "invalid_owner_fence"
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return "invalid_owner_fence"
    if parsed > datetime.now(timezone.utc):
        return "invalid_owner_fence"
    return None


def _all_paths_scoped_to_user(paths: list[str], user_id: str) -> bool:
    prefix = f"{user_id}/"
    return all(isinstance(path, str) and path.startswith(prefix) and ".." not in path.split("/") for path in paths)


def reconcile_pending_items(
    items: Sequence[PendingReconciliationItem],
    adapter: BucketReconciliationAdapter,
    *,
    mark_reconciled: Callable[[PendingReconciliationItem, str], None] | None = None,
    dry_run: bool = True,
    now: datetime | None = None,
) -> ReconciliationReport:
    """Inspect and optionally clear user-scoped prefixes for fenced accounts."""
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    report = ReconciliationReport(dry_run=dry_run)

    for item in items:
        report.checked += 1
        reason = validate_pending_item(item)
        if reason is not None:
            report.skipped_invalid += 1
            report.errors.append(f"{item.reconciliation_id}: {reason}")
            report.outcomes.append({"reconciliation_id": item.reconciliation_id, "status": "skipped_invalid", "reason": reason})
            continue

        prefix = f"{item.user_id}/"
        try:
            remaining_before = adapter.list_prefix(item.bucket, prefix)
        except Exception:
            report.still_pending += 1
            report.errors.append(f"{item.reconciliation_id}: list_failed")
            report.outcomes.append({"reconciliation_id": item.reconciliation_id, "status": "pending_orphan_reconciliation", "reason": "list_failed"})
            continue

        if not _all_paths_scoped_to_user(remaining_before, item.user_id):
            report.skipped_invalid += 1
            report.errors.append(f"{item.reconciliation_id}: cross_owner_path_detected")
            report.outcomes.append({"reconciliation_id": item.reconciliation_id, "status": "skipped_invalid", "reason": "cross_owner_path_detected"})
            continue

        if dry_run:
            status = "would_retry_visible_cleanup" if remaining_before else "no_visible_objects"
            report.outcomes.append({
                "reconciliation_id": item.reconciliation_id,
                "bucket": item.bucket,
                "status": status,
                "object_count": len(remaining_before),
            })
            continue

        if remaining_before:
            try:
                adapter.delete_prefix(item.bucket, prefix)
            except Exception:
                report.still_pending += 1
                report.errors.append(f"{item.reconciliation_id}: delete_failed")
                report.outcomes.append({"reconciliation_id": item.reconciliation_id, "status": "pending_orphan_reconciliation", "reason": "delete_failed"})
                continue

        try:
            remaining_after = adapter.list_prefix(item.bucket, prefix)
        except Exception:
            report.still_pending += 1
            report.errors.append(f"{item.reconciliation_id}: verify_list_failed")
            report.outcomes.append({"reconciliation_id": item.reconciliation_id, "status": "pending_orphan_reconciliation", "reason": "verify_list_failed"})
            continue

        if remaining_after:
            report.still_pending += 1
            report.errors.append(f"{item.reconciliation_id}: objects_still_present")
            report.outcomes.append({
                "reconciliation_id": item.reconciliation_id,
                "status": "pending_orphan_reconciliation",
                "reason": "objects_still_present",
                "remaining_count": len(remaining_after),
            })
            continue

        if mark_reconciled is None:
            # A provider crash can leave backing bytes outside the Storage listing.
            report.still_pending += 1
            report.outcomes.append({
                "reconciliation_id": item.reconciliation_id,
                "status": "pending_orphan_reconciliation",
                "reason": "provider_evidence_required",
            })
            continue

        receipt_ref = f"reconciled:{item.bucket}:{item.reconciliation_id}:{stamp}"
        try:
            mark_reconciled(item, receipt_ref)
        except Exception:
            report.still_pending += 1
            report.errors.append(f"{item.reconciliation_id}: receipt_update_failed")
            report.outcomes.append({"reconciliation_id": item.reconciliation_id, "status": "pending_orphan_reconciliation", "reason": "receipt_update_failed"})
            continue

        report.reconciled += 1
        report.outcomes.append({
            "reconciliation_id": item.reconciliation_id,
            "bucket": item.bucket,
            "status": "reconciled",
            "provider_receipt_ref": receipt_ref,
        })

    return report


class _FixtureAdapter:
    def __init__(self, buckets: dict[str, list[str]]) -> None:
        self._buckets = buckets

    def list_prefix(self, bucket: str, prefix: str) -> list[str]:
        return [path for path in self._buckets.get(bucket, []) if path.startswith(prefix)]

    def delete_prefix(self, bucket: str, prefix: str) -> None:
        raise RuntimeError("Fixture CLI supports dry-run only.")


def staging_retry(reconciliation_id: str, *, dry_run: bool) -> ReconciliationReport:
    if not _is_nonzero_uuid(reconciliation_id) or os.getenv("PESO_DEPLOYMENT_ENVIRONMENT") != "student":
        raise ValueError("Expected one staging queue ID.")

    backend = str(Path(__file__).resolve().parents[1] / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
    from app.services.config import SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT, get_settings
    from app.services.storage_service import StorageService
    from app.services.supabase_client import get_supabase_admin_client

    settings = get_settings()
    if (settings.supabase_url != SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["student"]
            or settings.runtime_profile != "web-mvp" or settings.video_bucket != "videos"
            or settings.upload_storage_provider != "supabase"):
        raise ValueError("Expected isolated staging Storage.")

    row = (get_supabase_admin_client().table("account_deletion_reconciliation_queue")
           .select("reconciliation_id,user_id,bucket,status,private_media_owners!inner(user_id,deleting_at)")
           .eq("reconciliation_id", reconciliation_id).eq("status", "pending_orphan_reconciliation")
           .single().execute().data)
    owner = row["private_media_owners"]
    if (row["reconciliation_id"] != reconciliation_id or row["status"] != "pending_orphan_reconciliation"
            or row["user_id"] != owner["user_id"]):
        raise ValueError("Queue binding mismatch.")
    item = PendingReconciliationItem(reconciliation_id, row["user_id"], row["bucket"], owner["deleting_at"])

    class StagingStorage:
        def list_prefix(self, bucket: str, prefix: str) -> list[str]:
            return StorageService(bucket=bucket).list_storage_prefix(prefix)

        def delete_prefix(self, bucket: str, prefix: str) -> None:
            StorageService(bucket=bucket).delete_storage_prefix(prefix)

    return reconcile_pending_items([item], StagingStorage(), dry_run=dry_run)


def main(argv: Sequence[str] = ()) -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run-safe reconciliation helper for Option B account deletion.",
        allow_abbrev=False,
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Inspect without changing Storage.")
    mode.add_argument("--confirm-delete-visible", action="store_true", help="Retry one staging prefix. Leaves the ticket pending.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fixture-json", help="Synthetic JSON fixture for offline dry runs.")
    source.add_argument("--staging-id", help="One pending staging reconciliation UUID.")
    args = parser.parse_args(list(argv))

    if args.staging_id and (args.dry_run or args.confirm_delete_visible):
        try:
            report = staging_retry(args.staging_id, dry_run=args.dry_run)
        except Exception:
            print("Staging configuration or pending queue lookup failed.", file=sys.stderr)
            return 2
    elif args.dry_run and args.fixture_json:
        data = json.loads(Path(args.fixture_json).read_text(encoding="utf-8"))
        items = [PendingReconciliationItem(**entry) for entry in data.get("pending", [])]
        report = reconcile_pending_items(items, _FixtureAdapter(data.get("objects", {})), dry_run=True)
    else:
        parser.print_usage(sys.stderr)
        return 2
    print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    return 1 if report.errors or report.still_pending else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
