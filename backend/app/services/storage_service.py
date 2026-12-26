from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import logging
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status

from .config import get_settings
from .http_client import get_pooled_http_client
from .supabase_client import get_supabase_admin_client
from .legacy_storage import get_azure_blob_storage, is_azure_source_path


ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm"}
ALLOWED_VIDEO_MIME_TYPES = {
  "video/mp4",
  "video/quicktime",
  "video/x-m4v",
  "video/m4v",
  "video/webm",
}
ISO_BASE_MEDIA_EXTENSIONS = {".mp4", ".mov", ".m4v"}
VIDEO_SIGNATURE_BYTES = 4096
DEFAULT_CACHE_CONTROL_SECONDS = "3600"
IMMUTABLE_CACHE_CONTROL_SECONDS = "31536000"
FFPROBE_ERROR_LOG_LIMIT = 500


logger = logging.getLogger(__name__)


def _is_http_error_status(value: Any) -> bool:
  if isinstance(value, bool):
    return False
  if isinstance(value, int):
    return value >= 400
  if isinstance(value, str) and value.isdigit():
    return int(value) >= 400
  return False


def _remove_item_has_error(item: Any) -> bool:
  if not isinstance(item, dict):
    return False
  for key in ("error", "errors", "Errors", "Code"):
    if item.get(key):
      return True
  return _is_http_error_status(item.get("statusCode"))


def _validate_remove_response(bucket: str, response: Any, requested_paths: list[str]) -> None:
  """Validate a Supabase Storage remove() response and fail closed on object errors."""
  if response is None:
    return

  failed_count = 0
  invalid_payload = False

  if isinstance(response, dict):
    errors_value = response.get("Errors")
    if errors_value is None:
      errors_value = response.get("errors")
    if isinstance(errors_value, list):
      failed_count = len(errors_value)
    elif errors_value:
      failed_count = 1
    elif response.get("error") or response.get("Code") or _is_http_error_status(response.get("statusCode")):
      failed_count = 1
    elif isinstance(response.get("data"), list):
      failed_count = sum(1 for item in response["data"] if _remove_item_has_error(item))
    elif isinstance(response.get("Deleted"), list):
      failed_count = 0
    elif errors_value is None and "error" not in response and "Errors" not in response and "errors" not in response:
      invalid_payload = True
  elif isinstance(response, list):
    failed_count = sum(1 for item in response if _remove_item_has_error(item))
  else:
    invalid_payload = True

  if invalid_payload:
    logger.warning(
      "Storage deletion returned unexpected payload event=storage_delete_invalid_response bucket=%s requested_count=%d response_type=%s",
      bucket,
      len(requested_paths),
      type(response).__name__,
    )
    raise RuntimeError(f"Storage deletion returned an unexpected response in bucket {bucket}.")

  if failed_count > 0:
    logger.warning(
      "Storage deletion reported errors event=storage_delete_failed bucket=%s requested_count=%d failed_count=%d",
      bucket,
      len(requested_paths),
      failed_count,
    )
    raise RuntimeError(
      f"Storage deletion failed for {failed_count} of {len(requested_paths)} object(s) in bucket {bucket}."
    )


def _metadata_value(object_info: dict[str, Any], *keys: str) -> Any:
  metadata = object_info.get("metadata")

  for key in keys:
    if key in object_info:
      return object_info[key]

    if isinstance(metadata, dict) and key in metadata:
      return metadata[key]

  return None


def _parse_size_bytes(value: Any) -> int | None:
  if isinstance(value, int):
    return value

  if isinstance(value, str) and value.isdigit():
    return int(value)

  return None


def _storage_item_is_folder(item: dict[str, Any]) -> bool:
  metadata = item.get("metadata")
  name = item.get("name")

  if item.get("id"):
    return False

  if isinstance(metadata, dict) and any(
    key in metadata for key in ("size", "mimetype", "mimeType", "contentType", "content_length")
  ):
    return False

  return isinstance(name, str) and not Path(name).suffix


def _has_expected_video_signature(path: str, contents: bytes) -> bool:
  extension = Path(path).suffix.lower()

  if extension == ".webm":
    return contents.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in contents.lower()

  if extension in ISO_BASE_MEDIA_EXTENSIONS:
    return len(contents) >= 12 and contents[4:8] == b"ftyp"

  return False


def _validate_video_stream(path: Path, timeout_seconds: int) -> None:
  ffprobe_binary = shutil.which("ffprobe")
  if not ffprobe_binary:
    raise HTTPException(
      status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
      detail="Video validation is unavailable because ffprobe is not installed.",
    )

  command = [
    ffprobe_binary,
    "-v",
    "error",
    "-protocol_whitelist",
    "file,pipe",
    "-select_streams",
    "v:0",
    "-show_entries",
    "stream=codec_type",
    "-of",
    "default=noprint_wrappers=1:nokey=1",
    str(path),
  ]

  try:
    completed = subprocess.run(
      command,
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
      timeout=timeout_seconds,
      env={"PATH": os.defpath, "HOME": tempfile.gettempdir()},
    )
  except subprocess.TimeoutExpired as error:
    logger.warning(
      "Video stream validation timed out path=%s timeout_seconds=%s",
      path,
      timeout_seconds,
    )
    raise HTTPException(
      status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
      detail="Video validation is temporarily unavailable. Please try again.",
    ) from error
  except OSError as error:
    logger.exception("Unable to start ffprobe for video validation path=%s", path)
    raise HTTPException(
      status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
      detail="Video validation is temporarily unavailable. Please try again.",
    ) from error

  if completed.returncode != 0 or completed.stdout.strip() != "video":
    stderr = " ".join((completed.stderr or "").split())
    sanitized_stderr = stderr.replace(str(path), "<video>")[:FFPROBE_ERROR_LOG_LIMIT]
    logger.warning(
      "ffprobe rejected uploaded video path=%s returncode=%s stderr=%s",
      path,
      completed.returncode,
      sanitized_stderr or "<empty>",
    )
    raise HTTPException(
      status_code=status.HTTP_400_BAD_REQUEST,
      detail="Uploaded file contents do not contain a valid video stream.",
    )


class StorageService:
  def __init__(self, bucket: str | None = None) -> None:
    settings = get_settings()
    self.bucket = bucket or settings.video_bucket
    self.upload_storage_provider = settings.upload_storage_provider
    self.max_video_upload_bytes = settings.max_video_upload_bytes
    self.download_signed_url_ttl_seconds = settings.storage_download_signed_url_ttl_seconds
    self.download_timeout_seconds = settings.supabase_storage_timeout_seconds
    self.ffprobe_timeout_seconds = min(settings.ffmpeg_timeout_seconds, 30)
    self.client = get_supabase_admin_client()

  def _is_azure_path(self, storage_path: str) -> bool:
    return getattr(self, "upload_storage_provider", "azure") == "azure" and is_azure_source_path(storage_path)

  def get_object_info(self, storage_path: str) -> dict[str, Any]:
    if self._is_azure_path(storage_path):
      return get_azure_blob_storage().get_object_info(storage_path)
    try:
      response = self.client.storage.from_(self.bucket).info(storage_path)
    except Exception as error:
      raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Uploaded video file was not found in storage.",
      ) from error

    if isinstance(response, list):
      if not response:
        raise HTTPException(
          status_code=status.HTTP_404_NOT_FOUND,
          detail="Uploaded video file was not found in storage.",
        )
      return response[0]

    if isinstance(response, dict):
      return response

    raise HTTPException(
      status_code=status.HTTP_400_BAD_REQUEST,
      detail="Unable to read uploaded video metadata.",
    )

  def validate_video_object(self, storage_path: str) -> dict[str, Any]:
    extension = Path(storage_path).suffix.lower()

    if extension not in ALLOWED_VIDEO_EXTENSIONS:
      raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported video file type. Upload an MP4, MOV, M4V, or WebM file.",
      )

    object_info = self.get_object_info(storage_path)
    mime_type = _metadata_value(object_info, "mimetype", "mimeType", "contentType", "content_type")

    normalized_mime_type = mime_type.split(";", 1)[0].strip().lower() if isinstance(mime_type, str) else None

    if normalized_mime_type not in ALLOWED_VIDEO_MIME_TYPES:
      raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported video MIME type. Upload an MP4, MOV, M4V, or WebM video.",
      )

    size_bytes = _parse_size_bytes(
      _metadata_value(object_info, "size", "contentLength", "content_length")
    )

    if size_bytes is None:
      raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unable to verify uploaded video size.",
      )

    if size_bytes > self.max_video_upload_bytes:
      raise HTTPException(
        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        detail="Uploaded video exceeds the configured analysis limit.",
      )

    return object_info

  def download_to_tempfile(self, storage_path: str) -> Path:
    self.validate_video_object(storage_path)
    suffix = Path(storage_path).suffix or ".mp4"
    signed_url = (
      None if self._is_azure_path(storage_path)
      else self.create_signed_url(storage_path, expires_in=self.download_signed_url_ttl_seconds)
    )
    temp_path: Path | None = None
    downloaded_bytes = 0

    try:
      with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
        temp_path = Path(temp_file.name)
      if self._is_azure_path(storage_path):
        downloaded_bytes = get_azure_blob_storage().download_to_path(
          storage_path, temp_path, max_bytes=self.max_video_upload_bytes,
        )
      else:
        with get_pooled_http_client().stream(
          "GET",
          signed_url,
          timeout=self.download_timeout_seconds,
          follow_redirects=True,
        ) as response:
          response.raise_for_status()

          with temp_path.open("wb") as temp_file:
            for chunk in response.iter_bytes():
              if not chunk:
                continue

              downloaded_bytes += len(chunk)

              if downloaded_bytes > self.max_video_upload_bytes:
                raise HTTPException(
                  status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                  detail="Downloaded video exceeds the configured analysis limit.",
                )

              temp_file.write(chunk)
    except HTTPException:
      if temp_path:
        self.remove_tempfile(temp_path)
      raise
    except Exception as error:
      if temp_path:
        self.remove_tempfile(temp_path)
      raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Unable to download uploaded video from storage.",
      ) from error

    logger.info("Downloaded storage object path=%s size_bytes=%s", storage_path, downloaded_bytes)

    try:
      with temp_path.open("rb") as video_file:
        header = video_file.read(VIDEO_SIGNATURE_BYTES)
    except OSError as error:
      self.remove_tempfile(temp_path)
      raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unable to validate uploaded video contents.",
      ) from error

    if not _has_expected_video_signature(storage_path, header):
      self.remove_tempfile(temp_path)
      raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Uploaded file contents do not match the selected video format.",
      )

    try:
      _validate_video_stream(temp_path, self.ffprobe_timeout_seconds)
    except HTTPException:
      self.remove_tempfile(temp_path)
      raise

    return temp_path

  def remove_tempfile(self, path: Path) -> None:
    try:
      os.remove(path)
    except FileNotFoundError:
      return

  def _remove_paths(self, paths: list[str]) -> None:
    response = self.client.storage.from_(self.bucket).remove(paths)
    _validate_remove_response(self.bucket, response, paths)

  def delete_storage_path(self, storage_path: str) -> None:
    if not storage_path:
      return

    if self._is_azure_path(storage_path):
      from .upload_reservations import UploadReservationRepository

      get_azure_blob_storage().delete(storage_path)
      UploadReservationRepository().mark_blob_deleted(storage_path)
      return

    self._remove_paths([storage_path])

  def list_storage_objects(self, folder: str = "") -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    offset = 0
    while True:
      page = self.client.storage.from_(self.bucket).list(folder.strip("/"), {
        "limit": 100, "offset": offset, "sortBy": {"column": "name", "order": "asc"},
      })
      if not isinstance(page, list):
        raise RuntimeError("Storage listing returned an invalid response.")
      objects.extend(page)
      if len(page) < 100:
        return objects
      offset += len(page)

  def list_storage_objects_recursive(
    self,
    folder: str = "",
    *,
    max_depth: int = 4,
  ) -> list[dict[str, Any]]:
    storage_objects: list[dict[str, Any]] = []
    normalized_folder = folder.strip("/")

    def walk(current_folder: str, depth: int) -> None:
      if depth > max_depth:
        return

      for item in self.list_storage_objects(current_folder):
        if not isinstance(item, dict):
          continue

        name = item.get("name")

        if not isinstance(name, str) or not name:
          continue

        path = f"{current_folder}/{name}" if current_folder else name

        if _storage_item_is_folder(item):
          walk(path, depth + 1)
          continue

        storage_objects.append({**item, "path": path})

    walk(normalized_folder, 0)
    settings = get_settings()
    if self.bucket == settings.video_bucket and self.upload_storage_provider == "azure" and settings.azure_blob_account_url:
      storage_objects.extend(get_azure_blob_storage().list_objects(normalized_folder))
    return storage_objects

  @staticmethod
  def storage_object_size_bytes(object_info: dict[str, Any]) -> int:
    size_bytes = _parse_size_bytes(
      _metadata_value(object_info, "size", "contentLength", "content_length")
    )
    return size_bytes if size_bytes is not None else 0

  def list_storage_prefix(self, prefix: str) -> list[str]:
    if prefix.endswith("/"):
      # A directory prefix must enumerate its contents, not remove the virtual
      # folder entry returned by listing its parent. Finish listing before any
      # deletion so a partial listing cannot be mistaken for complete cleanup.
      root = prefix.strip("/")
      if not root:
        raise ValueError("Refusing an empty storage directory prefix.")
      paths: list[str] = []
      pending = [(root, 0)]
      while pending:
        folder, depth = pending.pop()
        if depth > 32:
          raise RuntimeError("Storage directory exceeds the cleanup depth limit.")
        for item in self.list_storage_objects(folder):
          if not isinstance(item, dict):
            raise RuntimeError("Storage directory returned an invalid entry.")
          name = item.get("name")
          if not isinstance(name, str) or not name or name in {".", ".."} or "/" in name:
            raise RuntimeError("Storage directory returned an invalid object name.")
          path = f"{folder}/{name}"
          if _storage_item_is_folder(item):
            pending.append((path, depth + 1))
          else:
            paths.append(path)
      return paths
    folder, _, name_prefix = prefix.rstrip("/").rpartition("/")
    # Listing failure is not an empty folder: deletion must remain retryable.
    objects = self.list_storage_objects(folder)

    return [
      f"{folder}/{item['name']}" if folder else item["name"]
      for item in objects
      if isinstance(item, dict)
      and item.get("name")
      and str(item["name"]).startswith(name_prefix)
    ]

  def delete_storage_prefix(self, prefix: str) -> None:
    paths = self.list_storage_prefix(prefix)

    for offset in range(0, len(paths), 100):
      self._remove_paths(paths[offset:offset + 100])

  def delete_storage_paths(self, storage_paths: list[str]) -> None:
    paths = [path for path in dict.fromkeys(storage_paths) if path]
    for path in paths:
      self.delete_storage_path(path)

  def storage_path_exists(self, storage_path: str) -> bool:
    if self._is_azure_path(storage_path):
      try:
        return bool(get_azure_blob_storage().get_object_info(storage_path))
      except HTTPException:
        return False
    try:
      return bool(self.client.storage.from_(self.bucket).exists(storage_path))
    except Exception:
      return False

  def upload_file(
    self,
    storage_path: str,
    local_path: Path,
    content_type: str,
    cache_control: str = DEFAULT_CACHE_CONTROL_SECONDS,
  ) -> None:
    size_bytes = local_path.stat().st_size
    logger.info(
      "Uploading storage object path=%s content_type=%s cache_control=%s size_bytes=%s",
      storage_path,
      content_type,
      cache_control,
      size_bytes,
    )
    self.client.storage.from_(self.bucket).upload(
      storage_path,
      local_path,
      {
        "content-type": content_type,
        "cache-control": cache_control,
        "upsert": "true",
      },
    )

  def create_file(
    self,
    storage_path: str,
    local_path: Path,
    content_type: str,
    cache_control: str = DEFAULT_CACHE_CONTROL_SECONDS,
  ) -> None:
    with local_path.open("rb") as source:
      self.client.storage.from_(self.bucket).upload(
        storage_path,
        source,
        {
          "content-type": content_type,
          "cache-control": cache_control,
          "upsert": "false",
        },
      )

  def create_signed_url(self, storage_path: str, expires_in: int = 3600) -> str:
    expires_in = min(expires_in, get_settings().signed_url_ttl_seconds)
    if self._is_azure_path(storage_path):
      return get_azure_blob_storage().create_read_sas(storage_path, expires_in=expires_in)
    response = self.client.storage.from_(self.bucket).create_signed_url(
      storage_path,
      expires_in,
    )
    signed_url = response.get("signedUrl") or response.get("signedURL")

    if not signed_url:
      raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Unable to create signed storage URL.",
      )

    return signed_url

  def download_to_path(self, storage_path: str, destination: Path, *, max_bytes: int) -> int:
    signed_url = self.create_signed_url(storage_path, expires_in=self.download_signed_url_ttl_seconds)
    downloaded_bytes = 0
    try:
      with get_pooled_http_client().stream(
        "GET",
        signed_url,
        timeout=self.download_timeout_seconds,
        follow_redirects=True,
      ) as response:
        response.raise_for_status()
        with destination.open("wb") as target:
          for chunk in response.iter_bytes():
            if not chunk:
              continue
            downloaded_bytes += len(chunk)
            if downloaded_bytes > max_bytes:
              raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Downloaded video exceeds the configured analysis limit.",
              )
            target.write(chunk)
    except HTTPException:
      raise
    except Exception as error:
      raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Unable to download uploaded video from storage.",
      ) from error
    return downloaded_bytes

  def delete(self, storage_path: str) -> None:
    self.delete_storage_path(storage_path)
