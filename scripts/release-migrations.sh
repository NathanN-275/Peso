#!/usr/bin/env bash
set -euo pipefail

target="$1"
evidence="$(node -p 'require("node:path").resolve(process.argv[1])' "$2")"
node scripts/release-database-url.js "$target"
workspace="$(mktemp -d)"
trap 'rm -rf -- "$workspace"' EXIT
mkdir -p "$workspace/supabase/migrations" "$evidence"
# Use only the candidate's SQL. Keep the reviewed Azure-only exclusion out
# of production, and never send seeds, role files or provider configuration.
cp supabase/migrations/*.sql "$workspace/supabase/migrations/"
if [[ "$target" == production ]]; then
  node - "$workspace" <<'NODE'
const { readFileSync, unlinkSync } = require('node:fs');
const { createHash } = require('node:crypto');
const { join } = require('node:path');
const catalog = require('./config/web-mvp-migrations.json');
for (const { file, sha256 } of catalog.excludedMigrations) {
  if (!/^\d+_[\w-]+\.sql$/.test(file)) throw new Error('Invalid excluded migration filename.');
  const copy = join(process.argv[2], 'supabase/migrations', file);
  if (createHash('sha256').update(readFileSync(copy)).digest('hex') !== sha256) {
    throw new Error('The excluded migration changed. Review the migration catalog.');
  }
  unlinkSync(copy);
}
NODE
fi

cd "$workspace"
export NO_COLOR=1 LC_ALL=C
inspect() {
  if ! supabase migration list --db-url "$SUPABASE_DB_URL" >"$workspace/history" 2>&1 ||
    ! supabase db push --db-url "$SUPABASE_DB_URL" --dry-run >"$workspace/dry-run" 2>&1; then
    echo 'Supabase migration inspection failed. Verify the database connection and migration history.'
    exit 1
  fi
}

inspect
python3 - "$target" "$evidence/plan.json" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import re
import sys

def stop(message):
    raise SystemExit(message)

files = {}
for path in sorted(Path("supabase/migrations").glob("*.sql")):
    match = re.fullmatch(r"(\d+)_[\w-]+\.sql", path.name, re.ASCII)
    if not match or match[1] in files:
        stop("Unrecognized or duplicate migration version.")
    files[match[1]] = {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

history = Path("history").read_text()
rows = re.findall(r"^ *(?:[|│] *)?`? *([0-9]*) *`? *[|│] *`? *([0-9]*) *`? *[|│].*$", history, re.M)
rows = [(local, remote) for local, remote in rows if local or remote]
if not rows or [local for local, _ in rows if local] != list(files):
    stop("Migration history output did not list the complete candidate catalog.")
if any(remote and local != remote for local, remote in rows):
    stop("Hosted migration history diverges from the candidate.")
pending = [files[local] for local, remote in rows if local and not remote]
dry_run = Path("dry-run").read_text()
planned = re.findall(r"^\s*[•-] (\d+_[\w-]+\.sql)\s*$", dry_run, re.M | re.ASCII)
if pending:
    if "Would push these migrations:" not in dry_run or planned != [entry["file"] for entry in pending]:
        stop("Dry run did not match the pending migration history.")
elif planned or "Remote database is up to date." not in dry_run:
    stop("Dry run did not confirm an up to date database.")
plan = {
    "source_sha": os.environ["RELEASE_SOURCE_SHA"],
    "target": sys.argv[1],
    "applied_versions": [remote for _, remote in rows if remote],
    "catalog": list(files.values()),
    "pending": pending,
}
Path(sys.argv[2]).write_text(json.dumps(plan, indent=2) + "\n")
PY

digest="$(sha256sum "$evidence/plan.json" | cut -d ' ' -f 1)"
printf '%s\n' "$digest" > "$evidence/plan.sha256"
echo "Reviewed migration plan SHA-256 for $target: $digest"
if [[ "${RELEASE_MIGRATION_PREVIEW_ONLY:-}" == true ]]; then
  exit 0
fi
if jq -e '.pending | length == 0' "$evidence/plan.json" >/dev/null; then
  exit 0
fi
if [[ "$digest" != "${REVIEWED_MIGRATION_PLAN_SHA256:-}" ]]; then
  echo 'Pending migrations require the reviewed plan digest for this source and environment.'
  exit 1
fi
if ! supabase db push --db-url "$SUPABASE_DB_URL" --yes >"$workspace/apply" 2>&1; then
  echo 'Migration application failed. Review hosted history and the migration recovery plan before retrying.'
  exit 1
fi
inspect
if ! grep -Fxq 'Remote database is up to date.' "$workspace/dry-run"; then
  echo 'Post-application inspection did not confirm the migration plan was applied.'
  exit 1
fi
echo 'Applied the reviewed expand migration plan.' > "$evidence/result.txt"
