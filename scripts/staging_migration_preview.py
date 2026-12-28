#!/usr/bin/env python3
"""Report only a sanitized, staging-only zero-pending migration preview."""
import argparse
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qsl, unquote, urlsplit, urlencode


CATALOG_SHA256 = "e3dbca0a3795629aa5f82adaa6bc7f139707956cb2df1e01c224aaecc9949927"
AZURE_HISTORY = "202608300001_azure_analysis_queue_scaler.sql"
VERSION = "2.98.2"
REVIEWED_SOURCE = "33850ca00914e981f45ab619654a9e457606a583"
REGULAR_MIGRATION = re.compile(r"([0-9]{12,14})_([a-z][a-z0-9_]*)\.sql\Z", re.ASCII)
DRY_RUN_LINES = [
  "DRY RUN: migrations will *not* be pushed to the database.",
  "Connecting to remote database...",
  "Remote database is up to date.",
]
UPGRADE_NOTICE = re.compile(r"A new version of Supabase CLI is available: v[0-9]+\.[0-9]+\.[0-9]+ "
                            r"\(currently installed v2\.98\.2\)\Z")
UPGRADE_GUIDE = ("We recommend updating regularly for new features and bug fixes: "
                 "https://supabase.com/docs/guides/cli/getting-started#updating-the-supabase-cli")
MAX_EVIDENCE_BYTES = 65536


class Blocked(ValueError):
  """Fixed diagnostics only. Never include input or provider output."""


def require(ok, code):
  if not ok:
    raise Blocked(code)


def sha(data):
  return hashlib.sha256(data).hexdigest()


def unique(pairs):
  result = {}
  for k, v in pairs:
    require(k not in result, "invalid_evidence_json")
    result[k] = v
  return result


def parse_json(data):
  require(isinstance(data, (str, bytes)) and len(data) <= MAX_EVIDENCE_BYTES, "invalid_evidence_json")
  try:
    return json.loads(data, object_pairs_hook=unique,
                      parse_constant=lambda _: require(False, "invalid_evidence_json"))
  except (ValueError, RecursionError):
    raise Blocked("invalid_evidence_json") from None


def migration_identity(name):
  require(type(name) is str, "invalid_reviewed_catalog")
  match = REGULAR_MIGRATION.fullmatch(name)
  require(match is not None, "invalid_reviewed_catalog")
  return {"version": match[1], "name": match[2]}


def migration_bytes(root):
  manifest = root/"config/web-mvp-migrations.json"
  require(manifest.is_file() and not manifest.is_symlink(), "invalid_reviewed_catalog")
  raw = manifest.read_bytes()
  require(sha(raw) == CATALOG_SHA256, "unreviewed_catalog")
  catalog = parse_json(raw)["catalog"]
  names = [item["file"] for item in catalog]
  require(len(names) == 56 and names == sorted(set(names)) and AZURE_HISTORY in names,
          "invalid_reviewed_catalog")
  require(len({migration_identity(n)["version"] for n in names}) == len(names),
          "invalid_reviewed_catalog")
  migrations = root/"supabase/migrations"
  require(migrations.is_dir() and not migrations.is_symlink()
          and sorted(p.name for p in migrations.iterdir()) == names, "migration_directory_drift")
  files = {}
  for item in catalog:
    name = item["file"]
    path = migrations/name
    require(path.is_file() and not path.is_symlink(), "invalid_migration_file")
    data = path.read_bytes()
    require(sha(data) == item["sha256"], "migration_hash_mismatch")
    files[name] = data
  return files


def read_migration_catalog(root):
  return list(migration_bytes(root))


def require_exact_history(names, observation):
  expected = [migration_identity(name) for name in names]
  require(type(observation) is list and observation == expected, "staging_ledger_not_exact")


def verify_evidence(names, before, dry_run, after):
  require(len(names) == 56 and AZURE_HISTORY in names, "invalid_reviewed_catalog")
  require_exact_history(names, parse_json(before))
  require_exact_history(names, parse_json(after))
  require(isinstance(dry_run, str) and len(dry_run) <= MAX_EVIDENCE_BYTES, "unexpected_dry_run_result")
  lines = [line.strip() for line in dry_run.splitlines() if line.strip()]
  if len(lines) >= 2 and lines[-1] == UPGRADE_GUIDE and UPGRADE_NOTICE.fullmatch(lines[-2]):
    lines = lines[:-2]
  require(lines == DRY_RUN_LINES, "unexpected_dry_run_result")
  return {"applied": len(names), "pending": 0, "ledger_unchanged": True, "approval_granted": False}

STAGING_ROLE = "peso_staging_ledger_reader.iseqgaewjpjcxrndibep"
STAGING_HOST = "aws-0-us-west-2.pooler.supabase.com"
STAGING_CA_SHA256 = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"
READ_HISTORY = (
  "BEGIN READ ONLY; SELECT json_build_object('database',current_database(),'owner',session_user,"
  "'default_read_only',current_setting('default_transaction_read_only'),"
  "'transaction_read_only',current_setting('transaction_read_only'),"
  "'history',(SELECT coalesce(json_agg(json_build_object('version',version,'name',name) "
  "ORDER BY version),'[]'::json) FROM supabase_migrations.schema_migrations)); ROLLBACK;"
)


@dataclass(frozen=True)
class Transport:
  passfile_line: str = field(repr=False)

  def uri(self, ca, *, cli=False):
    # Do not depend on implicit CLI/libpq sslmode defaults or DNS alone.
    query = {"sslmode": "verify-full", "sslrootcert": str(ca),
             "target_session_attrs": "read-only", "connect_timeout": "10"}
    if cli:
      query["default_transaction_read_only"] = "on"
    return f"postgresql://{STAGING_ROLE}@{STAGING_HOST}:5432/postgres?" + urlencode(query)


def staging_transport(secret):
  require(isinstance(secret, str) and len(secret) <= 4096
          and not any(ord(c) <= 32 or ord(c) == 127 for c in secret), "invalid_staging_connection")
  try:
    url = urlsplit(secret)
    params = parse_qsl(url.query, strict_parsing=True)
    require(url.scheme in {"postgresql", "postgres"} and url.hostname == STAGING_HOST
            and url.port in (None, 5432) and url.username == STAGING_ROLE
            and url.path == "/postgres" and not url.fragment
            and params in ([("sslmode", "require")], [("sslmode", "verify-full")]),
            "invalid_staging_connection")
    escaped = url.password
    require(isinstance(escaped, str) and not re.search(r"%(?![0-9a-fA-F]{2})", escaped),
            "invalid_staging_connection")
    password = unquote(escaped, encoding="utf-8", errors="strict")
    require(bool(password) and password == password.strip()
            and not any(ord(c) < 32 or ord(c) == 127 for c in password),
            "invalid_staging_connection")
  except (ValueError, AttributeError, UnicodeError):
    raise Blocked("invalid_staging_connection") from None
  pgpass_value = password.replace("\\", "\\\\").replace(":", "\\:")
  return Transport(passfile_line=f"{STAGING_HOST}:5432:postgres:{STAGING_ROLE}:{pgpass_value}\n")


def run_local_tool(argv, cwd, env, *, combined=False):
  try:
    result = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT if combined else subprocess.PIPE,
                            timeout=60, check=False)
  except (OSError, subprocess.SubprocessError):
    raise Blocked("tool_failed") from None
  require(result.returncode == 0 and len(result.stdout)+len(result.stderr or b"") <= MAX_EVIDENCE_BYTES,
          "tool_failed")
  return result


def validated_history(result):
  require(not result.stderr.strip(), "unexpected_history_output")
  identity = parse_json(result.stdout)
  require(type(identity) is dict and set(identity) == {
    "database", "owner", "default_read_only", "transaction_read_only", "history",
  } and identity["database"] == "postgres" and identity["owner"] == "peso_staging_ledger_reader"
      and identity["default_read_only"] == "on" and identity["transaction_read_only"] == "on",
      "staging_session_not_verified_read_only")
  return json.dumps(identity["history"])


def protected_file(path, contents):
  with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
    file.write(contents)


def run_preview(repo, *, source, cli, psql, ca, secret):
  require(source == REVIEWED_SOURCE,
          "invalid_reviewed_source")
  env = {"PATH": os.environ.get("PATH","/usr/bin:/bin"), "LANG": "C", "LC_ALL": "C",
         "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1",
         "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
  pin = run_local_tool(["git","-c","protocol.allow=never","rev-parse","--verify",source+"^{commit}"], repo, env)
  require(pin.stdout.strip() == source.encode("ascii"), "invalid_reviewed_source")
  run_local_tool(["git","-c","protocol.allow=never","merge-base","--is-ancestor",source,"HEAD"], repo, env)
  run_local_tool(["git", "-c", "protocol.allow=never", "diff", "--quiet", "--no-ext-diff",
                  source, "HEAD", "--", "config/web-mvp-migrations.json", "supabase/migrations"], repo, env)
  files = migration_bytes(repo)
  require(ca.is_file() and not ca.is_symlink() and ca.stat().st_size <= 8192,
          "unreviewed_staging_ca")
  cert = ca.read_bytes()
  require(sha(cert)==STAGING_CA_SHA256, "unreviewed_staging_ca")
  conn = staging_transport(secret)
  with TemporaryDirectory(prefix="peso-staging-preview-") as directory:
    tmp = Path(directory).resolve()
    protected_file(tmp/"ca.pem",cert)
    protected_file(tmp/"passfile",conn.passfile_line.encode("utf-8"))
    migrations = tmp/"supabase/migrations"
    migrations.mkdir(parents=True)
    for name, data in files.items():
      protected_file(migrations/name,data)
    clean = {"PATH": env["PATH"], "HOME": directory, "LANG": "C", "LC_ALL": "C",
             "CI": "true", "NO_COLOR": "1", "SUPABASE_TELEMETRY_DISABLED": "1",
             "PGSSLMODE":"verify-full","PGSSLROOTCERT":str(tmp/"ca.pem"),"PGPASSFILE":str(tmp/"passfile"),
             "PGTARGETSESSIONATTRS":"read-only","PGCONNECT_TIMEOUT":"10"}
    version = run_local_tool([str(cli),"--version"], tmp, clean)
    require(version.stdout.strip()==VERSION.encode("ascii"), "unreviewed_cli")
    psql_env = {**clean, "PGOPTIONS": "-c default_transaction_read_only=on"}
    psql_args = [str(psql),"-X","-w","-qAt","-d",conn.uri(tmp/"ca.pem"),"-v","ON_ERROR_STOP=1","-c",READ_HISTORY]
    before = validated_history(run_local_tool(psql_args,tmp,psql_env))
    require_exact_history(list(files),parse_json(before))
    # Do not connect via CLI when the independent read-only pre-probe or full history fails.
    try:
      result = run_local_tool([str(cli),"db","push","--db-url",conn.uri(tmp/"ca.pem", cli=True),"--dry-run","--agent","no",
                               "--workdir",str(tmp)],
                              tmp,clean,combined=True)
      dry_run = result.stdout.decode("utf-8")
    finally:
      # Reverify the ledger even when the preview errors, times out or emits invalid output.
      after = validated_history(run_local_tool(psql_args,tmp,psql_env))
      require_exact_history(list(files),parse_json(after))
    return {**verify_evidence(list(files),before,dry_run,after), "source_sha":source,
            "cli_version":VERSION,"target":"peso-staging","evidence":"read_only_zero_pending"}


def main(argv=None):
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument("--source",required=True)
  p.add_argument("--cli",required=True,type=Path)
  p.add_argument("--psql",required=True,type=Path)
  p.add_argument("--ca",required=True,type=Path)
  opts = p.parse_args(argv)
  try:
    require(opts.cli.is_absolute() and opts.psql.is_absolute(), "invalid_executable_path")
    secret = os.environ.pop("STAGING_LEDGER_READBACK_DB_URL", None)
    report = run_preview(Path(__file__).resolve().parents[1],source=opts.source,cli=opts.cli,
                         psql=opts.psql,ca=opts.ca,secret=secret)
  except Blocked as e:
    print(f"Staging preview blocked: {e}. No approval granted.",file=sys.stderr)
    return 1
  except (OSError,ValueError,KeyError,AttributeError,RecursionError):
    print("Staging preview blocked: invalid local inputs or unexpected output. No approval granted.",
          file=sys.stderr)
    return 1
  print(json.dumps(report,sort_keys=True))
  return 0


if __name__=="__main__":
  raise SystemExit(main())
