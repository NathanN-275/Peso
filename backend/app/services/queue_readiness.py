"""Read-only queue schema and admission checks shared by the API and worker."""
from __future__ import annotations

from typing import Any


ANALYSIS_JOB_COLUMNS = (
  "id,video_id,status,attempt_count,max_attempts,available_at,lease_owner,"
  "lease_expires_at,last_error,created_at,updated_at,completed_at,stage,"
  "stage_started_at,stage_timestamps,last_heartbeat_at,failure_class"
)


def check_queue_readiness(client: Any, *, uploads_enabled: bool,
                          require_closed_upload_admission: bool, schema_head_only: bool) -> None:
  # Rehearsal needs schema access without returning job or media records.
  def probe(table: str, columns: str) -> None:
    options = {"head": True} if schema_head_only else {}
    client.table(table).select(columns, **options).limit(1).execute()

  probe("video_deletion_outbox", "video_id,user_id,storage_paths,archive_paths,export_prefixes,delete_metadata")
  probe("saved_lift_deletion_receipts", "video_id,user_id,created_at,completed_at")
  probe("analysis_jobs", ANALYSIS_JOB_COLUMNS)
  if require_closed_upload_admission or uploads_enabled:
    probe("upload_reservations", "id,state,validation_owner,cleanup_confirmed_at")
    admission = client.table("upload_admission_control").select("id,enabled").eq("id", 1).single().execute()
    if require_closed_upload_admission:
      row = admission.data
      if (not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] != 1
          or row.get("enabled") is not False):
        raise RuntimeError("Private API requires the durable upload admission gate to be closed.")
