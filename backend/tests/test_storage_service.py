from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

fake_fastapi = ModuleType("fastapi")


class FakeHTTPException(Exception):
  def __init__(self, *, status_code: int, detail: str) -> None:
    super().__init__(detail)
    self.status_code = status_code
    self.detail = detail


fake_fastapi.HTTPException = FakeHTTPException
fake_fastapi.status = SimpleNamespace(
  HTTP_400_BAD_REQUEST=400,
  HTTP_404_NOT_FOUND=404,
  HTTP_413_CONTENT_TOO_LARGE=413,
  HTTP_500_INTERNAL_SERVER_ERROR=500,
  HTTP_502_BAD_GATEWAY=502,
)
sys.modules.setdefault("fastapi", fake_fastapi)

fake_httpx = ModuleType("httpx")
fake_httpx.Client = object
fake_httpx.Limits = object
sys.modules.setdefault("httpx", fake_httpx)

fake_supabase = ModuleType("supabase")
fake_supabase.Client = object
fake_supabase.create_client = lambda *_args, **_kwargs: object()
sys.modules.setdefault("supabase", fake_supabase)

from fastapi import HTTPException

from app.services.storage_service import (
  StorageService,
  _has_expected_video_signature,
  _validate_video_stream,
)


class StorageServiceTest(unittest.TestCase):
  def test_directory_deletion_batches_and_propagates_partial_delete_failure(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'videos'
    paths = [f'owner/{i}.mp4' for i in range(205)]
    service.list_storage_prefix = MagicMock(return_value=paths)
    remove = service.client.storage.from_.return_value.remove
    remove.side_effect = [None, RuntimeError('delete unavailable')]
    with self.assertRaisesRegex(RuntimeError, 'delete unavailable'):
      service.delete_storage_prefix('owner/')
    self.assertEqual([call.args[0] for call in remove.call_args_list], [paths[:100], paths[100:200]])

  def test_directory_deletion_walks_nested_objects_without_listing_other_owners(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'profile-avatars'
    bucket = service.client.storage.from_.return_value
    folders = {
      'owner': [{'name': 'nested', 'id': None}, {'name': 'avatar.jpg', 'id': 'one'}],
      'owner/nested': [{'name': 'old.jpg', 'id': 'two'}],
    }
    bucket.list.side_effect = lambda folder, options: folders[folder]
    bucket.remove.return_value = [{'name': 'owner/avatar.jpg'}, {'name': 'owner/nested/old.jpg'}]
    service.delete_storage_prefix('owner/')
    bucket.remove.assert_called_once_with(['owner/avatar.jpg', 'owner/nested/old.jpg'])
    self.assertEqual([call.args[0] for call in bucket.list.call_args_list], ['owner', 'owner/nested'])

  def test_directory_listing_failure_never_deletes_a_partial_inventory(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'videos'
    bucket = service.client.storage.from_.return_value
    bucket.list.side_effect = [
      [{'name': 'clip.mp4', 'id': 'one'}, {'name': 'nested', 'id': None}],
      RuntimeError('storage unavailable'),
    ]
    with self.assertRaisesRegex(RuntimeError, 'storage unavailable'):
      service.delete_storage_prefix('owner/')
    bucket.remove.assert_not_called()

  def test_delete_storage_path_accepts_empty_and_clean_list_and_s3_deleted_responses(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'videos'
    service._is_azure_path = lambda _path: False
    remove = service.client.storage.from_.return_value.remove

    for payload in (
      None,
      [],
      [{'name': 'owner/clip.mp4', 'id': 'one'}],
      {'error': None},
      {'Errors': []},
      {'Deleted': [{'Key': 'owner/clip.mp4'}]},
    ):
      with self.subTest(payload=payload):
        remove.return_value = payload
        service.delete_storage_path('owner/clip.mp4')

  def test_delete_storage_path_raises_on_error_payloads_and_unexpected_types(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'videos'
    service._is_azure_path = lambda _path: False
    remove = service.client.storage.from_.return_value.remove

    cases = (
      ({'error': 'InternalError', 'message': 'boom'}, 'event=storage_delete_failed', 'failed for 1 of 1'),
      ({'Errors': [{'Key': 'owner/clip.mp4', 'Code': 'AccessDenied'}]}, 'event=storage_delete_failed', 'failed for 1 of 1'),
      ({'statusCode': '500', 'message': 'server error'}, 'event=storage_delete_failed', 'failed for 1 of 1'),
      ([{'name': 'owner/clip.mp4', 'error': 'denied'}], 'event=storage_delete_failed', 'failed for 1 of 1'),
      ([{'name': 'owner/clip.mp4', 'statusCode': 503}], 'event=storage_delete_failed', 'failed for 1 of 1'),
      ({'data': [{'name': 'owner/clip.mp4', 'Code': 'InternalError'}]}, 'event=storage_delete_failed', 'failed for 1 of 1'),
      ('unexpected-string', 'event=storage_delete_invalid_response', 'unexpected response'),
      ({'unexpected': True}, 'event=storage_delete_invalid_response', 'unexpected response'),
    )
    for payload, log_event, error_text in cases:
      with self.subTest(payload=payload):
        remove.return_value = payload
        with self.assertLogs('app.services.storage_service', level='WARNING') as logs:
          with self.assertRaisesRegex(RuntimeError, error_text):
            service.delete_storage_path('owner/clip.mp4')
        self.assertTrue(any(log_event in line for line in logs.output))

  def test_directory_deletion_stops_and_raises_on_partial_batch_error_payload(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'videos'
    paths = [f'owner/{i}.mp4' for i in range(205)]
    service.list_storage_prefix = MagicMock(return_value=paths)
    remove = service.client.storage.from_.return_value.remove
    remove.side_effect = [
      [{'name': path} for path in paths[:100]],
      {'Errors': [{'Key': paths[100], 'Code': 'InternalError'}, {'Key': paths[101], 'Code': 'AccessDenied'}]},
    ]
    with self.assertLogs('app.services.storage_service', level='WARNING') as logs:
      with self.assertRaisesRegex(RuntimeError, 'failed for 2 of 100'):
        service.delete_storage_prefix('owner/')
    self.assertEqual([call.args[0] for call in remove.call_args_list], [paths[:100], paths[100:200]])
    self.assertTrue(any('event=storage_delete_failed' in line and 'failed_count=2' in line for line in logs.output))

  def test_delete_storage_path_propagates_sdk_exceptions(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'videos'
    service._is_azure_path = lambda _path: False
    service.client.storage.from_.return_value.remove.side_effect = RuntimeError('network down')
    with self.assertRaisesRegex(RuntimeError, 'network down'):
      service.delete_storage_path('owner/clip.mp4')

  def test_export_listing_paginates_and_propagates_failure(self) -> None:
    service = object.__new__(StorageService)
    service.client = MagicMock()
    service.bucket = 'videos'
    listing = service.client.storage.from_.return_value.list
    listing.side_effect = [[{'name': f'clip-{i:03}.mp4'} for i in range(100)], [{'name': 'clip-100.mp4'}]]
    paths = service.list_storage_prefix('owner/exports/clip-')
    self.assertEqual(len(paths), 101)
    self.assertEqual(paths[-1], 'owner/exports/clip-100.mp4')
    self.assertEqual(listing.call_args.args[1]['offset'], 100)
    listing.side_effect = RuntimeError('unavailable')
    with self.assertRaisesRegex(RuntimeError, 'unavailable'):
      service.list_storage_prefix('owner/exports/clip-')

  def _service(self, object_info: dict[str, object]) -> StorageService:
    service = object.__new__(StorageService)
    service.get_object_info = MagicMock(return_value=object_info)
    service.create_signed_url = MagicMock(return_value="https://storage.example.test/signed")
    service.remove_tempfile = StorageService.remove_tempfile.__get__(service, StorageService)
    service.max_video_upload_bytes = 50 * 1024 * 1024
    service.download_signed_url_ttl_seconds = 120
    service.download_timeout_seconds = 60
    service.ffprobe_timeout_seconds = 30
    return service

  def test_validate_video_object_accepts_browser_recorded_webm_with_codec_mime(self) -> None:
    object_info = {
      "metadata": {
        "mimetype": "video/webm;codecs=vp9",
        "size": "1024",
      }
    }
    service = self._service(object_info)

    result = service.validate_video_object("user/uploads/recording.webm")

    self.assertEqual(result, object_info)

  def test_video_signature_accepts_webm_and_ios_compatible_containers(self) -> None:
    self.assertTrue(_has_expected_video_signature("user/uploads/recording.webm", b"\x1a\x45\xdf\xa3\x93B\x82\x84webm"))
    self.assertTrue(_has_expected_video_signature("user/uploads/recording.mov", b"\x00\x00\x00\x18ftypqt  \x00\x00\x00\x00"))

  def test_video_stream_validation_uses_devnull_without_ffprobe_nostdin_option(self) -> None:
    with (
      patch("app.services.storage_service.shutil.which", return_value="/usr/bin/ffprobe"),
      patch(
        "app.services.storage_service.subprocess.run",
        return_value=SimpleNamespace(returncode=0, stdout="video\n", stderr=""),
      ) as run,
    ):
      _validate_video_stream(Path("/tmp/recording.mov"), 30)

    command = run.call_args.args[0]
    self.assertNotIn("-nostdin", command)
    self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
    self.assertEqual(command[command.index("-protocol_whitelist") + 1], "file,pipe")

  @unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "ffmpeg and ffprobe are required for media validation",
  )
  def test_video_stream_validation_accepts_generated_mov_fixture(self) -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
      fixture = Path(temp_dir) / "regression.MOV"
      subprocess.run(
        [
          shutil.which("ffmpeg"),
          "-v",
          "error",
          "-f",
          "lavfi",
          "-i",
          "color=c=black:s=16x16:d=0.1",
          "-c:v",
          "mpeg4",
          "-an",
          str(fixture),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
      )

      self.assertGreater(fixture.stat().st_size, 0)
      _validate_video_stream(fixture, 30)

  def test_video_stream_validation_reports_backend_failures(self) -> None:
    with patch("app.services.storage_service.shutil.which", return_value=None):
      with self.assertRaises(HTTPException) as missing:
        _validate_video_stream(Path("/tmp/recording.mov"), 30)

    self.assertEqual(missing.exception.status_code, 500)

    for failure in (
      OSError("unable to start ffprobe"),
      subprocess.TimeoutExpired(["ffprobe"], 30),
    ):
      with self.subTest(failure=type(failure).__name__):
        with (
          patch("app.services.storage_service.shutil.which", return_value="/usr/bin/ffprobe"),
          patch("app.services.storage_service.subprocess.run", side_effect=failure),
        ):
          with self.assertRaises(HTTPException) as raised:
            _validate_video_stream(Path("/tmp/recording.mov"), 30)

        self.assertEqual(raised.exception.status_code, 500)
        self.assertIn("temporarily unavailable", raised.exception.detail)

  def test_validate_video_object_rejects_invalid_mime_type(self) -> None:
    service = self._service({"metadata": {"mimetype": "text/plain", "size": "1024"}})

    with self.assertRaises(HTTPException) as raised:
      service.validate_video_object("user/uploads/not-video.mp4")

    self.assertEqual(raised.exception.status_code, 400)

  def test_validate_video_object_rejects_oversized_video(self) -> None:
    service = self._service({"metadata": {"mimetype": "video/mp4", "size": str(51 * 1024 * 1024)}})

    with self.assertRaises(HTTPException) as raised:
      service.validate_video_object("user/uploads/large.mp4")

    self.assertEqual(raised.exception.status_code, 413)

  def test_download_to_tempfile_streams_signed_url(self) -> None:
    object_info = {
      "metadata": {
        "mimetype": "video/mp4",
        "size": "4",
      }
    }
    service = self._service(object_info)
    storage_client = MagicMock()
    service.client = storage_client

    class FakeResponse:
      def raise_for_status(self) -> None:
        return None

      def iter_bytes(self):
        yield b"\x00\x00\x00\x18ftypisom"
        yield b"\x00\x00\x00\x00"

    class FakeStream:
      def __enter__(self):
        return FakeResponse()

      def __exit__(self, *_args):
        return False

    http_client = MagicMock()
    http_client.stream.return_value = FakeStream()

    with (
      patch("app.services.storage_service.get_pooled_http_client", return_value=http_client),
      patch("app.services.storage_service.shutil.which", return_value="/usr/bin/ffprobe"),
      patch(
        "app.services.storage_service.subprocess.run",
        return_value=SimpleNamespace(returncode=0, stdout="video\n", stderr=""),
      ),
    ):
      temp_path = service.download_to_tempfile("user/uploads/recording.mp4")

    try:
      self.assertEqual(Path(temp_path).read_bytes(), b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00")
      http_client.stream.assert_called_once_with(
        "GET",
        "https://storage.example.test/signed",
        timeout=60,
        follow_redirects=True,
      )
      storage_client.storage.from_.return_value.download.assert_not_called()
    finally:
      service.remove_tempfile(temp_path)

  def test_download_to_tempfile_rejects_non_video_bytes_with_video_metadata(self) -> None:
    object_info = {
      "metadata": {
        "mimetype": "video/mp4",
        "size": "20",
      }
    }
    service = self._service(object_info)

    class FakeResponse:
      def raise_for_status(self) -> None:
        return None

      def iter_bytes(self):
        yield b"<?php echo 'not a video';"

    class FakeStream:
      def __enter__(self):
        return FakeResponse()

      def __exit__(self, *_args):
        return False

    http_client = MagicMock()
    http_client.stream.return_value = FakeStream()

    with patch("app.services.storage_service.get_pooled_http_client", return_value=http_client):
      with self.assertRaises(HTTPException) as raised:
        service.download_to_tempfile("user/uploads/not-a-video.mp4")

    self.assertEqual(raised.exception.status_code, 400)
    self.assertIn("contents do not match", raised.exception.detail)

  def test_download_to_tempfile_rejects_a_fake_mp4_header_without_a_video_stream(self) -> None:
    object_info = {
      "metadata": {
        "mimetype": "video/mp4",
        "size": "18",
      }
    }
    service = self._service(object_info)

    class FakeResponse:
      def raise_for_status(self) -> None:
        return None

      def iter_bytes(self):
        yield b"AAAAftypnot-a-video"

    class FakeStream:
      def __enter__(self):
        return FakeResponse()

      def __exit__(self, *_args):
        return False

    http_client = MagicMock()
    http_client.stream.return_value = FakeStream()

    with (
      patch("app.services.storage_service.get_pooled_http_client", return_value=http_client),
      patch("app.services.storage_service.shutil.which", return_value="/usr/bin/ffprobe"),
      patch(
        "app.services.storage_service.subprocess.run",
        return_value=SimpleNamespace(returncode=1, stdout="", stderr="Invalid data found"),
      ),
    ):
      with self.assertRaises(HTTPException) as raised:
        service.download_to_tempfile("user/uploads/fake.mp4")

    self.assertEqual(raised.exception.status_code, 400)
    self.assertIn("valid video stream", raised.exception.detail)


if __name__ == "__main__":
  unittest.main()
