from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch

import cleanup_supabase_storage
from app.jobs import storage_cleanup
from app.services.saved_lift_exports import SavedLiftExportService
from app.services.storage_cleanup import StorageCleanupReport


class CleanupSupabaseStorageScriptTest(unittest.TestCase):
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
      jobs=self.jobs,
      archive_storage=self.storage,
      video_storage=MagicMock(),
      videos=MagicMock(),
      settings=MagicMock(),
    )

  def run_script(self, *args, expected_dry_run=True, video_errors=(), expected_exit=0):
    report = StorageCleanupReport(
      dry_run=expected_dry_run,
      bytes_reclaimable=100,
      storage_objects=2,
      errors=list(video_errors),
    )
    output = io.StringIO()
    with patch.object(sys, "argv", ["cleanup_supabase_storage.py", *args]), \
         patch.object(cleanup_supabase_storage, "load_backend_env"), \
         patch.object(storage_cleanup, "StorageCleanupService") as cleanup, \
         patch("app.services.saved_lift_exports.SavedLiftExportService", return_value=self.exports) as archives, \
         redirect_stdout(output):
      cleanup.return_value.run.return_value = report
      exit_code = cleanup_supabase_storage.main()
      self.assertEqual(exit_code, expected_exit)
      cleanup.return_value.run.assert_called_once_with(dry_run=expected_dry_run)
      data = json.loads(output.getvalue())
      if "--include-expired-archives" not in args:
        archives.assert_not_called()
        self.assertEqual(data, report.to_dict())
      return data

  def test_default_run_is_dry_run_and_skips_expired_archives(self):
    data = self.run_script()
    self.assertTrue(data["dry_run"])
    self.jobs.list_expired.assert_not_called()

  def test_include_expired_archives_defaults_to_dry_run(self):
    data = self.run_script("--include-expired-archives")
    self.assertTrue(data["dry_run"])
    self.assertEqual(data["expired_saved_lift_exports"], 1)
    self.assertEqual(data["deleted_saved_lift_exports"], 0)
    self.assertEqual(data["bytes_reclaimable"], 1334)
    self.assertEqual(data["storage_objects"], 3)
    self.storage.delete_storage_path.assert_not_called()
    self.jobs.mark_expired.assert_not_called()

  def test_confirm_with_include_expired_archives_deletes_and_merges_report(self):
    data = self.run_script("--confirm", "--include-expired-archives", expected_dry_run=False)
    self.assertFalse(data["dry_run"])
    self.assertEqual(data["deleted_saved_lift_exports"], 1)
    self.assertEqual(data["expired_saved_lift_exports"], 1)
    self.storage.delete_storage_path.assert_called_once_with(self.path)
    self.jobs.mark_expired.assert_called_once_with(self.job_id, self.owner)

  def test_dry_run_flag_overrides_confirm_with_archives(self):
    data = self.run_script("--dry-run", "--confirm", "--include-expired-archives", expected_dry_run=True)
    self.assertTrue(data["dry_run"])
    self.storage.delete_storage_path.assert_not_called()
    self.jobs.mark_expired.assert_not_called()

  def test_video_errors_return_nonzero_with_and_without_archives(self):
    data = self.run_script("--confirm", video_errors=["video error"], expected_dry_run=False, expected_exit=1)
    self.assertEqual(data["errors"], ["video error"])
    self.jobs.list_expired.assert_not_called()

    combined = self.run_script(
      "--dry-run",
      "--include-expired-archives",
      video_errors=["video error"],
      expected_exit=1,
    )
    self.assertEqual(combined["errors"], ["video error"])

  def test_archive_delete_error_returns_nonzero_and_keeps_retryable(self):
    self.storage.delete_storage_path.side_effect = RuntimeError("storage unavailable")
    with self.assertLogs("app.services.saved_lift_exports", level="WARNING"):
      data = self.run_script(
        "--confirm",
        "--include-expired-archives",
        expected_dry_run=False,
        expected_exit=1,
      )
    self.assertEqual(data["deleted_saved_lift_exports"], 0)
    self.assertTrue(data["errors"])
    self.jobs.mark_expired.assert_not_called()

  def test_abbreviated_archive_flag_is_rejected_before_cleanup(self):
    with patch.object(sys, "argv", ["cleanup_supabase_storage.py", "--include-expired"]), \
         patch.object(cleanup_supabase_storage, "load_backend_env") as load_env, \
         patch.object(cleanup_supabase_storage, "run_storage_cleanup") as run_cleanup, \
         redirect_stderr(io.StringIO()), \
         self.assertRaises(SystemExit) as raised:
      cleanup_supabase_storage.main()
    self.assertEqual(raised.exception.code, 2)
    load_env.assert_not_called()
    run_cleanup.assert_not_called()
