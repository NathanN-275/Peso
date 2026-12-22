from __future__ import annotations

import argparse
import json

from ..services.storage_cleanup import StorageCleanupService


def main() -> None:
  parser = argparse.ArgumentParser(
    description="Clean unnecessary Supabase Storage objects.",
    allow_abbrev=False,
  )
  parser.add_argument(
    "--dry-run",
    action="store_true",
    help="Report objects and rows that would be cleaned without deleting anything.",
  )
  parser.add_argument(
    "--include-expired-archives",
    action="store_true",
    help="Also process expired Saved Lifts ZIPs. Use --dry-run to preview both cleanup passes.",
  )
  args = parser.parse_args()

  # Keep the export renderer and its dependencies out of the default job.
  exports = None
  if args.include_expired_archives:
    from ..services.saved_lift_exports import SavedLiftExportService

    exports = SavedLiftExportService()

  report = StorageCleanupService().run(dry_run=args.dry_run).to_dict()
  if exports is not None:
    archives = exports.cleanup_expired_archives(dry_run=args.dry_run)
    report["expired_saved_lift_exports"] = archives.candidates
    report["deleted_saved_lift_exports"] = archives.deleted
    report["storage_objects"] += archives.candidates
    report["bytes_reclaimable"] += archives.bytes_reclaimable
    if archives.errors:
      report["errors"].append("Saved Lifts archive cleanup was incomplete.")

  print(json.dumps(report, indent=2, sort_keys=True))
  if args.include_expired_archives and report["errors"]:
    raise SystemExit(1)


if __name__ == "__main__":
  main()
