from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import FastAPI, HTTPException, status
from fastapi.testclient import TestClient

from app.routes.videos import _authorize_cleanup, router as videos_router
from app.services.config import Settings, get_settings as load_settings
from app.services.storage_cleanup import StorageCleanupService


NOW = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
USER_ID = "33333333-3333-3333-3333-333333333333"
OTHER_USER_ID = "44444444-4444-4444-4444-444444444444"


def iso_hours_ago(hours: int) -> str:
  return (NOW - timedelta(hours=hours)).isoformat()


def settings(**overrides) -> Settings:
  defaults = {
    "backend_env": "test",
    "supabase_url": "https://example.supabase.co",
    "supabase_service_role_key": "service-role",
    "cleanup_job_token": "cleanup-secret",
    "export_cache_ttl_hours": 24,
    "orphan_storage_min_age_hours": 24,
    "stale_processing_hours": 6,
  }
  defaults.update(overrides)
  return Settings(**defaults)


def storage_object(path: str, size_bytes: int, hours_old: int) -> dict:
  return {
    "path": path,
    "name": path.rsplit("/", 1)[-1],
    "id": path,
    "created_at": iso_hours_ago(hours_old),
    "updated_at": iso_hours_ago(hours_old),
    "metadata": {
      "size": size_bytes,
    },
  }


def video(
  video_id: str,
  *,
  user_id: str = USER_ID,
  status_value: str = "completed",
  save_state: str = "pending",
  storage_path: str | None = None,
  thumbnail_path: str | None = None,
  updated_hours_ago: int = 30,
) -> dict:
  return {
    "id": video_id,
    "user_id": user_id,
    "status": status_value,
    "save_state": save_state,
    "storage_path": storage_path or f"{user_id}/{video_id}.mp4",
    "thumbnail_path": thumbnail_path,
    "created_at": iso_hours_ago(updated_hours_ago),
    "updated_at": iso_hours_ago(updated_hours_ago),
    "expires_at": iso_hours_ago(1),
  }


class FakeRepository:
  def __init__(
    self,
    *,
    expired_videos: list[dict] | None = None,
    stale_videos: list[dict] | None = None,
    referenced_videos: list[dict] | None = None,
  ) -> None:
    self.expired_videos = expired_videos or []
    self.stale_videos = stale_videos or []
    self.referenced_videos = referenced_videos or []
    self.deleted_video_ids: list[str] = []
    self.pending_deletions: dict[str, dict] = {}
    self.claimed_video_ids: list[str] = []

  def claim_expired_deletion(self, video_id: str) -> dict | None:
    row = next((v for v in self.expired_videos if v['id'] == video_id), None)
    if not row or row.get('save_state') == 'saved':
      return None
    self.claimed_video_ids.append(video_id)
    task = {'video_id': video_id, 'user_id': row['user_id'], 'storage_paths': [
      row[key] for key in ('storage_path', 'original_storage_path', 'playback_path', 'thumbnail_path') if row.get(key)
    ]}
    task.update(archive_paths=[], export_prefixes=[], delete_metadata=False)
    self.pending_deletions[video_id] = task
    self.expired_videos.remove(row)
    return task

  def list_pending_deletions(self) -> list[dict]:
    return list(self.pending_deletions.values())

  def complete_deletion(self, task: dict) -> bool:
    video_id = task["video_id"]
    self.pending_deletions.pop(video_id, None)
    self.deleted_video_ids.append(video_id)
    return True

  def list_expired_pending_videos(self) -> list[dict]:
    return self.expired_videos

  def list_stale_pending_in_progress_videos(self, cutoff_iso: str) -> list[dict]:
    self.stale_cutoff_iso = cutoff_iso
    return self.stale_videos

  def list_storage_referenced_videos(self) -> list[dict]:
    return self.referenced_videos

  def delete_video_with_analysis(self, video_id: str) -> None:
    self.deleted_video_ids.append(video_id)

  def mark_discarded(self, video_id: str) -> None:
    self.deleted_video_ids.append(video_id)


class FakeStorage:
  def __init__(self, storage_objects: list[dict] | None = None) -> None:
    self.storage_objects = storage_objects or []
    self.deleted_paths: list[str] = []

  def list_storage_objects_recursive(self) -> list[dict]:
    return self.storage_objects

  def delete_storage_path(self, storage_path: str) -> None:
    self.deleted_paths.append(storage_path)

  def list_storage_prefix(self, prefix: str) -> list[str]:
    return [o['path'] for o in self.storage_objects if o['path'].startswith(prefix)]


class StorageCleanupServiceTest(unittest.TestCase):
  def test_partial_storage_failure_keeps_outbox_and_retry_is_idempotent(self) -> None:
    item = video('11111111-1111-1111-1111-111111111111', thumbnail_path=f'{USER_ID}/thumb.jpg')
    repository = FakeRepository(expired_videos=[item], referenced_videos=[item])
    storage = FakeStorage()
    original_delete = storage.delete_storage_path
    def fail_thumbnail(path):
      if path.endswith('thumb.jpg'):
        raise RuntimeError('Storage temporarily unavailable')
      original_delete(path)
    storage.delete_storage_path = fail_thumbnail
    service = StorageCleanupService(repository, storage, settings())
    report = service.run(now=NOW)
    self.assertTrue(report.errors)
    self.assertEqual(report.deleted_count, 0)
    self.assertIn(item['id'], repository.pending_deletions)
    self.assertEqual(repository.expired_videos, [])
    storage.delete_storage_path = original_delete
    self.assertEqual(service.run(now=NOW).deleted_count, 1)
    self.assertEqual(repository.pending_deletions, {})
    self.assertEqual(service.run(now=NOW).deleted_count, 0)

  def test_save_after_candidate_listing_wins_before_claim(self) -> None:
    item = video('11111111-1111-1111-1111-111111111111')
    repository = FakeRepository(expired_videos=[item], referenced_videos=[item])
    repository.claim_expired_deletion = lambda _video_id: None
    storage = FakeStorage()
    report = StorageCleanupService(repository, storage, settings()).run(now=NOW)
    self.assertEqual(report.deleted_count, 0)
    self.assertEqual(storage.deleted_paths, [])

  def test_missing_claim_migration_does_not_fall_back_to_storage_first_deletion(self) -> None:
    item = video('11111111-1111-1111-1111-111111111111')
    repository = FakeRepository(expired_videos=[item], referenced_videos=[item])
    storage = FakeStorage()
    with patch.object(repository, 'claim_expired_deletion', side_effect=RuntimeError('missing RPC')):
      report = StorageCleanupService(repository, storage, settings()).run(now=NOW)
    self.assertTrue(report.errors)
    self.assertEqual(storage.deleted_paths, [])

  def test_export_listing_failure_preserves_pending_deletion(self) -> None:
    item = video('11111111-1111-1111-1111-111111111111')
    repository = FakeRepository(expired_videos=[item], referenced_videos=[item])
    storage = FakeStorage()
    with patch.object(storage, 'list_storage_prefix', side_effect=RuntimeError('unavailable')):
      report = StorageCleanupService(repository, storage, settings()).run(now=NOW)
    self.assertTrue(report.errors)
    self.assertIn(item['id'], repository.pending_deletions)
    self.assertEqual(storage.deleted_paths, [])

  def test_expired_pending_video_cleanup_deletes_storage_exports_and_row(self) -> None:
    video_id = "11111111-1111-1111-1111-111111111111"
    source_path = f"{USER_ID}/{video_id}.mp4"
    thumbnail_path = f"{USER_ID}/{video_id}.jpg"
    export_path = f"{USER_ID}/exports/{video_id}-22222222-2222-2222-2222-222222222222-h264-v1.mp4"
    repository = FakeRepository(
      expired_videos=[
        video(video_id, storage_path=source_path, thumbnail_path=thumbnail_path),
      ],
      referenced_videos=[
        video(video_id, storage_path=source_path, thumbnail_path=thumbnail_path),
      ],
    )
    storage = FakeStorage(
      [
        storage_object(source_path, 100, 30),
        storage_object(thumbnail_path, 10, 30),
        storage_object(export_path, 50, 30),
      ]
    )

    report = StorageCleanupService(repository, storage, settings()).run(now=NOW)

    self.assertEqual(report.deleted_count, 1)
    self.assertEqual(report.expired_pending_videos, 1)
    self.assertEqual(report.stale_pending_videos, 0)
    self.assertEqual(report.storage_objects, 3)
    self.assertEqual(report.bytes_reclaimable, 160)
    self.assertEqual(repository.deleted_video_ids, [video_id])
    self.assertCountEqual(storage.deleted_paths, [source_path, thumbnail_path, export_path])

  def test_saved_video_is_never_deleted_even_if_returned_as_expired(self) -> None:
    video_id = "11111111-1111-1111-1111-111111111111"
    source_path = f"{USER_ID}/{video_id}.mp4"
    repository = FakeRepository(
      expired_videos=[
        video(video_id, save_state="saved", storage_path=source_path),
      ],
      referenced_videos=[
        video(video_id, save_state="saved", storage_path=source_path),
      ],
    )
    storage = FakeStorage([storage_object(source_path, 100, 30)])

    report = StorageCleanupService(repository, storage, settings()).run(now=NOW)

    self.assertEqual(report.deleted_count, 0)
    self.assertEqual(report.storage_objects, 0)
    self.assertEqual(repository.deleted_video_ids, [])
    self.assertEqual(storage.deleted_paths, [])

  def test_retention_never_deletes_active_or_stale_analysis_jobs(self) -> None:
    active_id = "11111111-1111-1111-1111-111111111111"
    stale_id = "22222222-2222-2222-2222-222222222222"
    active_path = f"{USER_ID}/{active_id}.mp4"
    stale_path = f"{USER_ID}/{stale_id}.mp4"
    repository = FakeRepository(
      expired_videos=[
        video(active_id, status_value="queued", storage_path=active_path, updated_hours_ago=1),
      ],
      stale_videos=[
        video(stale_id, status_value="processing", storage_path=stale_path, updated_hours_ago=7),
      ],
      referenced_videos=[
        video(active_id, status_value="queued", storage_path=active_path, updated_hours_ago=1),
        video(stale_id, status_value="processing", storage_path=stale_path, updated_hours_ago=7),
      ],
    )
    storage = FakeStorage(
      [
        storage_object(active_path, 100, 1),
        storage_object(stale_path, 200, 7),
      ]
    )

    report = StorageCleanupService(repository, storage, settings()).run(now=NOW)

    self.assertEqual(report.deleted_count, 0)
    self.assertEqual(report.expired_pending_videos, 0)
    self.assertEqual(report.stale_pending_videos, 0)
    self.assertEqual(repository.deleted_video_ids, [])
    self.assertEqual(storage.deleted_paths, [])

  def test_old_exports_are_temporary_and_regenerated_on_demand(self) -> None:
    old_export = f"{USER_ID}/exports/11111111-1111-1111-1111-111111111111-analysis-h264-v1.mp4"
    fresh_export = f"{USER_ID}/exports/22222222-2222-2222-2222-222222222222-analysis-h264-v1.mp4"
    repository = FakeRepository()
    storage = FakeStorage(
      [
        storage_object(old_export, 100, 25),
        storage_object(fresh_export, 200, 1),
      ]
    )

    report = StorageCleanupService(repository, storage, settings()).run(now=NOW)

    self.assertEqual(report.deleted_count, 0)
    self.assertEqual(report.old_export_objects, 1)
    self.assertEqual(report.storage_objects, 1)
    self.assertEqual(report.bytes_reclaimable, 100)
    self.assertEqual(storage.deleted_paths, [old_export])

  def test_orphan_cleanup_deletes_only_unreferenced_old_app_uploads(self) -> None:
    referenced_path = f"{USER_ID}/referenced.mp4"
    orphan_path = f"{USER_ID}/orphan.mp4"
    fresh_orphan_path = f"{USER_ID}/fresh-orphan.mp4"
    non_app_path = "public/manual-upload.mp4"
    repository = FakeRepository(
      referenced_videos=[
        video("11111111-1111-1111-1111-111111111111", storage_path=referenced_path),
      ]
    )
    storage = FakeStorage(
      [
        storage_object(referenced_path, 100, 30),
        storage_object(orphan_path, 200, 30),
        storage_object(fresh_orphan_path, 300, 1),
        storage_object(non_app_path, 400, 30),
      ]
    )

    report = StorageCleanupService(repository, storage, settings()).run(now=NOW)

    self.assertEqual(report.orphan_objects, 1)
    self.assertEqual(report.storage_objects, 1)
    self.assertEqual(report.bytes_reclaimable, 200)
    self.assertEqual(storage.deleted_paths, [orphan_path])

  def test_pending_video_cleanup_skips_cross_user_storage_path(self) -> None:
    video_id = "11111111-1111-1111-1111-111111111111"
    unsafe_path = f"{OTHER_USER_ID}/{video_id}.mp4"
    repository = FakeRepository(
      expired_videos=[
        video(video_id, storage_path=unsafe_path),
      ],
      referenced_videos=[
        video(video_id, storage_path=unsafe_path),
        video(
          "22222222-2222-2222-2222-222222222222",
          user_id=OTHER_USER_ID,
          storage_path=unsafe_path,
        ),
      ],
    )
    storage = FakeStorage([storage_object(unsafe_path, 100, 30)])

    report = StorageCleanupService(repository, storage, settings()).run(now=NOW)

    self.assertEqual(report.deleted_count, 0)
    self.assertEqual(report.storage_objects, 0)
    self.assertEqual(repository.deleted_video_ids, [])
    self.assertEqual(storage.deleted_paths, [])
    self.assertIn("outside the owning user folder", report.errors[0])

  def test_dry_run_reports_reclaimable_storage_without_deleting(self) -> None:
    video_id = "11111111-1111-1111-1111-111111111111"
    source_path = f"{USER_ID}/{video_id}.mp4"
    repository = FakeRepository(
      expired_videos=[
        video(video_id, storage_path=source_path),
      ],
      referenced_videos=[
        video(video_id, storage_path=source_path),
      ],
    )
    storage = FakeStorage([storage_object(source_path, 100, 30)])

    report = StorageCleanupService(repository, storage, settings()).run(dry_run=True, now=NOW)

    self.assertTrue(report.dry_run)
    self.assertEqual(report.deleted_count, 0)
    self.assertEqual(report.expired_pending_videos, 1)
    self.assertEqual(report.storage_objects, 1)
    self.assertEqual(report.bytes_reclaimable, 100)
    self.assertEqual(repository.deleted_video_ids, [])
    self.assertEqual(storage.deleted_paths, [])


class CleanupRouteAuthorizationTest(unittest.TestCase):
  def test_cleanup_token_is_required_outside_development(self) -> None:
    with patch("app.routes.videos.get_settings", return_value=settings(backend_env="production")):
      with self.assertRaises(HTTPException) as raised:
        _authorize_cleanup(None)

    self.assertEqual(raised.exception.status_code, status.HTTP_401_UNAUTHORIZED)

  def test_cleanup_token_allows_production_cleanup(self) -> None:
    with patch("app.routes.videos.get_settings", return_value=settings(backend_env="production")):
      _authorize_cleanup("cleanup-secret")

  def test_invalid_cleanup_token_is_logged_without_token_value(self) -> None:
    with (
      patch("app.routes.videos.get_settings", return_value=settings(backend_env="production")),
      self.assertLogs("app.routes.videos", level="WARNING") as logs,
      self.assertRaises(HTTPException) as raised,
    ):
      _authorize_cleanup("wrong-secret")

    self.assertEqual(raised.exception.status_code, status.HTTP_401_UNAUTHORIZED)
    joined_logs = "\n".join(logs.output)
    self.assertIn("invalid cleanup token", joined_logs)
    self.assertNotIn("wrong-secret", joined_logs)

  def test_cleanup_token_is_required_by_default_in_development(self) -> None:
    with patch("app.routes.videos.get_settings", return_value=settings(backend_env="development")):
      with self.assertRaises(HTTPException) as raised:
        _authorize_cleanup(None)

    self.assertEqual(raised.exception.status_code, status.HTTP_401_UNAUTHORIZED)

  def test_cleanup_token_can_be_explicitly_disabled_in_development(self) -> None:
    dev_settings = settings(
      backend_env="development",
      allow_unauthenticated_dev_cleanup=True,
    )

    with patch("app.routes.videos.get_settings", return_value=dev_settings):
      _authorize_cleanup(None)

  def test_cleanup_route_checks_token_before_query_validation(self) -> None:
    app = FastAPI()
    app.include_router(videos_router)
    with patch("app.routes.videos.get_settings", return_value=settings(backend_env="production")):
      with TestClient(app) as client:
        malformed = client.post(
          "/videos/cleanup-expired?confirm=maybe",
          headers={b"X-Cleanup-Token": b"bad\xc3\xa9"},
        )
        self.assertEqual(malformed.status_code, status.HTTP_401_UNAUTHORIZED)
        missing = client.post("/videos/cleanup-expired?confirm=maybe")
        wrong = client.post(
          "/videos/cleanup-expired?confirm=maybe",
          headers={"X-Cleanup-Token": "wrong-secret"},
        )
        valid = client.post(
          "/videos/cleanup-expired?confirm=maybe",
          headers={"X-Cleanup-Token": "cleanup-secret"},
        )
    self.assertEqual(missing.status_code, status.HTTP_401_UNAUTHORIZED)
    self.assertEqual(missing.json()["detail"], "Invalid cleanup token.")
    self.assertEqual(wrong.status_code, status.HTTP_401_UNAUTHORIZED)
    self.assertEqual(wrong.json()["detail"], "Invalid cleanup token.")
    self.assertEqual(valid.status_code, status.HTTP_422_UNPROCESSABLE_CONTENT)

    with patch(
      "app.routes.videos.get_settings",
      return_value=settings(backend_env="production", cleanup_job_token=None),
    ):
      with TestClient(app) as client:
        unconfigured = client.post("/videos/cleanup-expired?confirm=maybe")
    self.assertEqual(unconfigured.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)


class ConfigSecurityTest(unittest.TestCase):
  def test_unsaved_retention_defaults_to_three_days(self) -> None:
    with patch.dict(os.environ, {
      "SUPABASE_URL": "https://example.supabase.co",
      "SUPABASE_SERVICE_ROLE_KEY": "service-role",
      "BACKEND_ENV": "test",
      "CLEANUP_JOB_TOKEN": "cleanup-test-token",
    }, clear=True):
      load_settings.cache_clear()
      self.assertEqual(load_settings().saved_video_storage_ttl_hours, 72)

  def tearDown(self) -> None:
    load_settings.cache_clear()

  def test_production_requires_cleanup_token(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "production",
        "BACKEND_CORS_ORIGINS": "https://app.example.com",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "CLEANUP_JOB_TOKEN"):
        load_settings()

  def test_production_accepts_explicit_non_local_cors_and_cleanup_token(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "production",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
        "BACKEND_CORS_ORIGINS": "https://app.example.com",
        "BACKEND_CORS_ALLOW_PRIVATE_NETWORK": "false",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      loaded = load_settings()

    self.assertEqual(loaded.backend_env, "production")
    self.assertEqual(loaded.cors_origins, ("https://app.example.com",))

  def test_development_enables_local_analysis_tracing_by_default(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "development",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      loaded = load_settings()

    self.assertTrue(loaded.analysis_trace_enabled)
    self.assertEqual(str(loaded.analysis_trace_dir), ".peso/analysis-traces")
    self.assertEqual(loaded.analysis_trace_max_runs, 20)

  def test_production_rejects_analysis_tracing(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "production",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
        "BACKEND_CORS_ORIGINS": "https://app.example.com",
        "ANALYSIS_TRACE_ENABLED": "true",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "ANALYSIS_TRACE_ENABLED"):
        load_settings()

  def test_development_requires_cleanup_token_without_explicit_allow_flag(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "development",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "CLEANUP_JOB_TOKEN"):
        load_settings()

  def test_development_can_explicitly_allow_unauthenticated_cleanup_without_token(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "development",
        "BACKEND_ALLOW_UNAUTHENTICATED_DEV_CLEANUP": "true",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      loaded = load_settings()

    self.assertTrue(loaded.allow_unauthenticated_dev_cleanup)

  def test_deployed_environment_requires_explicit_backend_env(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
        "RENDER": "true",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "BACKEND_ENV"):
        load_settings()

  def test_production_rejects_wildcard_cors_origin(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "production",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
        "BACKEND_CORS_ORIGINS": "*",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "wildcard"):
        load_settings()

  def test_production_rejects_local_cors_origin(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "production",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
        "BACKEND_CORS_ORIGINS": "http://localhost:3000",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "local origins"):
        load_settings()

  def test_production_rejects_private_network_cors_regex(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "production",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
        "BACKEND_CORS_ORIGINS": "https://app.example.com",
        "BACKEND_CORS_ORIGIN_REGEX": r"^https?://192\\.168\\.1\\.10:8000$",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "private-network"):
        load_settings()

  def test_production_rejects_debug_landmark_export_dir(self) -> None:
    with patch.dict(
      os.environ,
      {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role",
        "SUPABASE_JWT_SECRET": "secret",
        "BACKEND_ENV": "production",
        "CLEANUP_JOB_TOKEN": "cleanup-secret",
        "BACKEND_CORS_ORIGINS": "https://app.example.com",
        "POSE_DEBUG_LANDMARK_EXPORT_DIR": "/tmp/peso-landmarks",
      },
      clear=True,
    ):
      load_settings.cache_clear()
      with self.assertRaisesRegex(RuntimeError, "POSE_DEBUG_LANDMARK_EXPORT_DIR"):
        load_settings()


if __name__ == "__main__":
  unittest.main()
