from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch

from app.jobs import storage_cleanup
from app.services.saved_lift_exports import SavedLiftExportService
from app.services.storage_cleanup import StorageCleanupReport


class StorageCleanupCommandTest(unittest.TestCase):
  def setUp(self):
    self.storage = MagicMock()
    self.jobs = MagicMock()
    self.owner = "33333333-3333-3333-3333-333333333333"
    self.job_id = "55555555-5555-5555-5555-555555555555"
    self.path = f"{self.owner}/{self.job_id}.zip"
    self.jobs.list_expired.return_value = [
      {"id": self.job_id, "user_id": self.owner, "archive_path": self.path},
    ]
    self.storage.storage_object_size_bytes.return_value = 1234
    self.exports = SavedLiftExportService(
      jobs=self.jobs, archive_storage=self.storage, video_storage=MagicMock(),
      videos=MagicMock(), settings=MagicMock(),
    )

  def command(self, *args, exit_code=0, video_errors=()):
    report = StorageCleanupReport(
      dry_run="--dry-run" in args, bytes_reclaimable=100, storage_objects=2, errors=list(video_errors),
    )
    output = io.StringIO()
    with patch.object(sys, "argv", ["storage_cleanup", *args]), \
         patch.object(storage_cleanup, "StorageCleanupService") as cleanup, \
         patch("app.services.saved_lift_exports.SavedLiftExportService", return_value=self.exports) as archives, \
         redirect_stdout(output):
      cleanup.return_value.run.return_value = report
      if exit_code:
        with self.assertRaises(SystemExit) as raised:
          storage_cleanup.main()
        self.assertEqual(raised.exception.code, exit_code)
      else:
        storage_cleanup.main()
      cleanup.return_value.run.assert_called_once_with(dry_run=report.dry_run)
      data = json.loads(output.getvalue())
      if "--include-expired-archives" not in args:
        archives.assert_not_called()
        self.assertEqual(data, report.to_dict())
      return data

  def test_existing_commands_leave_archives_alone(self):
    self.command()
    self.command("--dry-run")
    self.jobs.list_expired.assert_not_called()

  def test_preview_counts_archive_bytes_without_deleting_or_expiring(self):
    data = self.command("--include-expired-archives", "--dry-run")
    self.assertTrue(data["dry_run"])
    self.assertEqual(data["expired_saved_lift_exports"], 1)
    self.assertEqual(data["deleted_saved_lift_exports"], 0)
    self.assertEqual(data["bytes_reclaimable"], 1334)
    self.assertEqual(data["storage_objects"], 3)
    self.storage.delete_storage_path.assert_not_called()
    self.jobs.mark_expired.assert_not_called()

  def test_explicit_run_reports_archive_deletion_separately_from_video_count(self):
    data = self.command("--include-expired-archives")
    self.assertEqual(data["deleted_count"], 0)
    self.assertEqual(data["deleted_saved_lift_exports"], 1)
    self.storage.delete_storage_path.assert_called_once_with(self.path)
    self.jobs.mark_expired.assert_called_once_with(self.job_id, self.owner)

  def test_failed_delete_is_reported_and_retryable(self):
    self.storage.delete_storage_path.side_effect = RuntimeError("storage unavailable")
    with self.assertLogs("app.services.saved_lift_exports", level="WARNING"):
      data = self.command("--include-expired-archives", exit_code=1)
    self.assertEqual(data["deleted_saved_lift_exports"], 0)
    self.assertTrue(data["errors"])
    self.jobs.mark_expired.assert_not_called()

  def test_listing_failure_is_not_reported_as_an_empty_successful_preview(self):
    self.jobs.list_expired.side_effect = RuntimeError("fixture provider error")
    with self.assertLogs("app.services.saved_lift_exports", level="WARNING"):
      data = self.command("--dry-run", "--include-expired-archives", exit_code=1)
    self.assertEqual(data["expired_saved_lift_exports"], 0)
    self.assertTrue(data["errors"])
    self.assertNotIn("fixture provider error", str(data))
    self.storage.delete_storage_path.assert_not_called()
    self.jobs.mark_expired.assert_not_called()

  def test_combined_run_preserves_video_errors_and_signals_failure(self):
    data = self.command("--dry-run", "--include-expired-archives", exit_code=1, video_errors=["video error"])
    self.assertEqual(data["errors"], ["video error"])
    self.assertEqual(data["expired_saved_lift_exports"], 1)
    default_data = self.command("--dry-run", exit_code=1, video_errors=["video error"])
    self.assertEqual(default_data["errors"], ["video error"])

  def test_default_live_run_exits_nonzero_on_errors_without_touching_archives(self):
    data = self.command(exit_code=1, video_errors=["video error"])
    self.assertEqual(data["errors"], ["video error"])
    self.jobs.list_expired.assert_not_called()

  def test_abbreviated_archive_flag_cannot_activate_cleanup(self):
    with patch.object(sys, "argv", ["storage_cleanup", "--include-expired"]), \
         patch.object(storage_cleanup, "StorageCleanupService") as cleanup, \
         redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
      storage_cleanup.main()
    self.assertEqual(raised.exception.code, 2)
    cleanup.assert_not_called()
