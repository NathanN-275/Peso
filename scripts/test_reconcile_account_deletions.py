from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import sys
from unittest.mock import patch
from pathlib import Path
import tempfile
import unittest

from reconcile_account_deletions import (
    PendingReconciliationItem,
    main,
    staging_retry,
    reconcile_pending_items,
)


USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"
REC_1 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
REC_2 = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
NOW = datetime(2026, 12, 24, 2, 0, tzinfo=timezone.utc)


class FakeAdapter:
    def __init__(self, objects: dict[str, list[str]], *, fail_delete: bool = False, leave_orphan: bool = False):
        self.objects = {k: list(v) for k, v in objects.items()}
        self.fail_delete = fail_delete
        self.leave_orphan = leave_orphan
        self.deleted_calls: list[tuple[str, str]] = []

    def list_prefix(self, bucket: str, prefix: str) -> list[str]:
        return [path for path in self.objects.get(bucket, []) if path.startswith(prefix)]

    def delete_prefix(self, bucket: str, prefix: str) -> None:
        self.deleted_calls.append((bucket, prefix))
        if self.fail_delete:
            raise RuntimeError("storage unavailable")
        if not self.leave_orphan:
            self.objects[bucket] = [p for p in self.objects.get(bucket, []) if not p.startswith(prefix)]


class ReconcileAccountDeletionsTest(unittest.TestCase):
    def test_dry_run_reports_without_mutating_storage_or_receipts(self) -> None:
        adapter = FakeAdapter({"videos": [f"{USER_A}/clip.mp4", f"{USER_B}/keep.mp4"]})
        marked: list[tuple[str, str]] = []
        item = PendingReconciliationItem(REC_1, USER_A, "videos", "2026-12-24T01:00:00+00:00")
        report = reconcile_pending_items([item], adapter, mark_reconciled=lambda i, r: marked.append((i.reconciliation_id, r)), dry_run=True, now=NOW)
        self.assertEqual(report.reconciled, 0)
        self.assertEqual(report.errors, [])
        self.assertEqual(adapter.deleted_calls, [])
        self.assertEqual(marked, [])
        self.assertEqual(report.outcomes[0]["status"], "would_retry_visible_cleanup")

    def test_clean_delete_and_verify_reconciles_only_fenced_owner_prefix(self) -> None:
        adapter = FakeAdapter({"videos": [f"{USER_A}/clip.mp4", f"{USER_B}/keep.mp4"]})
        marked: list[tuple[str, str]] = []
        item = PendingReconciliationItem(REC_1, USER_A, "videos", "2026-12-24T01:00:00+00:00")
        report = reconcile_pending_items([item], adapter, mark_reconciled=lambda i, r: marked.append((i.reconciliation_id, r)), dry_run=False, now=NOW)
        self.assertEqual(report.reconciled, 1)
        self.assertEqual(report.still_pending, 0)
        self.assertEqual(report.errors, [])
        self.assertEqual(adapter.deleted_calls, [("videos", f"{USER_A}/")])
        self.assertEqual(adapter.objects["videos"], [f"{USER_B}/keep.mp4"])
        self.assertEqual(len(marked), 1)

    def test_absent_objects_without_evidence_remain_pending(self) -> None:
        adapter = FakeAdapter({"profile-avatars": []})
        item = PendingReconciliationItem(REC_1, USER_A, "profile-avatars", "2026-12-24T01:00:00+00:00")
        report = reconcile_pending_items([item], adapter, dry_run=False, now=NOW)
        self.assertEqual((report.reconciled, report.still_pending), (0, 1))
        self.assertEqual(report.outcomes[0]["reason"], "provider_evidence_required")
        self.assertEqual(adapter.deleted_calls, [])

    def test_delete_failure_and_remaining_object_keep_item_pending(self) -> None:
        item = PendingReconciliationItem(REC_1, USER_A, "videos", "2026-12-24T01:00:00+00:00")
        failed = FakeAdapter({"videos": [f"{USER_A}/clip.mp4"]}, fail_delete=True)
        report_fail = reconcile_pending_items([item], failed, dry_run=False, now=NOW)
        self.assertEqual((report_fail.reconciled, report_fail.still_pending), (0, 1))
        self.assertEqual(report_fail.errors, [f"{REC_1}: delete_failed"])

        orphan = FakeAdapter({"videos": [f"{USER_A}/clip.mp4"]}, leave_orphan=True)
        report_orphan = reconcile_pending_items([item], orphan, dry_run=False, now=NOW)
        self.assertEqual((report_orphan.reconciled, report_orphan.still_pending), (0, 1))
        self.assertEqual(report_orphan.errors, [f"{REC_1}: objects_still_present"])

    def test_invalid_items_and_cross_owner_paths_fail_closed_without_delete(self) -> None:
        adapter = FakeAdapter({"videos": [f"{USER_B}/clip.mp4"]})
        items = [
            PendingReconciliationItem(REC_1, USER_A, "videos", None),
            PendingReconciliationItem(REC_2, USER_A, "unknown-bucket", "2026-12-24T01:00:00+00:00"),
            PendingReconciliationItem("not-a-uuid", USER_A, "videos", "2026-12-24T01:00:00+00:00"),
        ]
        report = reconcile_pending_items(items, adapter, dry_run=False, now=NOW)
        self.assertEqual((report.reconciled, report.skipped_invalid), (0, 3))
        self.assertEqual(adapter.deleted_calls, [])

        class LeakyAdapter(FakeAdapter):
            def list_prefix(self, bucket: str, prefix: str) -> list[str]:
                return [f"{USER_B}/leaked.mp4"]

        leaky = LeakyAdapter({})
        report_leak = reconcile_pending_items(
            [PendingReconciliationItem(REC_1, USER_A, "videos", "2026-12-24T01:00:00+00:00")],
            leaky,
            dry_run=False,
            now=NOW,
        )
        self.assertEqual(report_leak.skipped_invalid, 1)
        self.assertEqual(report_leak.errors, [f"{REC_1}: cross_owner_path_detected"])
        self.assertEqual(leaky.deleted_calls, [])

    def test_staging_retry_checks_queue_and_owner_before_visible_cleanup(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from app.services.config import SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT
        with (patch.dict(os.environ, {"PESO_DEPLOYMENT_ENVIRONMENT": "student"}),
              patch("app.services.config.get_settings") as config,
              patch("app.services.supabase_client.get_supabase_admin_client") as admin,
              patch("app.services.storage_service.StorageService") as storage):
            cfg = config.return_value
            cfg.runtime_profile, cfg.video_bucket, cfg.upload_storage_provider = "web-mvp", "videos", "supabase"
            cfg.supabase_url = SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["production"]
            self.assertEqual(main(["--staging-id", REC_1, "--confirm-delete-visible"]), 2)
            admin.assert_not_called()
            cfg.supabase_url = SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["student"]
            self.assertEqual(main(["--staging-id", REC_1]), 2)
            admin.assert_not_called()
            owner = {"user_id": USER_B, "deleting_at": None}
            row = {"reconciliation_id": REC_1, "user_id": USER_A, "bucket": "videos",
                   "status": "pending_orphan_reconciliation", "private_media_owners": owner}
            query = admin.return_value.table.return_value.select.return_value
            query.eq.return_value = query
            query.single.return_value.execute.return_value.data = row
            with self.assertRaises(ValueError):
                staging_retry(REC_1, dry_run=False)
            owner["user_id"] = USER_A
            self.assertEqual(staging_retry(REC_1, dry_run=False).skipped_invalid, 1)
            row["status"] = "reconciled"
            with self.assertRaises(ValueError):
                staging_retry(REC_1, dry_run=False)
            storage.assert_not_called()
            row["status"] = "pending_orphan_reconciliation"
            owner["deleting_at"] = "2020-01-01T00:00:00Z"
            visible = [f"{USER_A}/clip.mp4"]
            storage.return_value.list_storage_prefix.side_effect = [visible, visible, []]
            self.assertEqual(main(["--staging-id", REC_1, "--dry-run"]), 0)
            storage.return_value.delete_storage_prefix.assert_not_called()
            report = staging_retry(REC_1, dry_run=False)
            storage.return_value.delete_storage_prefix.assert_called_once_with(f"{USER_A}/")
            self.assertEqual((report.reconciled, report.still_pending), (0, 1))
            self.assertNotIn("provider_receipt_ref", report.outcomes[0])

    def test_cli_refuses_live_mode_and_supports_fixture_dry_run(self) -> None:
        self.assertEqual(main([]), 2)
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.json"
            fixture.write_text(json.dumps({
                "pending": [{
                    "reconciliation_id": REC_1,
                    "user_id": USER_A,
                    "bucket": "videos",
                    "fenced_at": "2026-12-24T01:00:00+00:00",
                }],
                "objects": {"videos": [f"{USER_A}/clip.mp4"]},
            }), encoding="utf-8")
            self.assertEqual(main(["--dry-run", "--fixture-json", str(fixture)]), 0)


if __name__ == "__main__":
    unittest.main()
