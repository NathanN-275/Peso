"""Behavioral tests use synthetic data, never a linked Supabase project."""
import json
import secrets
import subprocess
import unittest
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit

import staging_migration_preview as preview


ROOT = Path(__file__).resolve().parents[1]
STAGING_TARGET = 56
AZURE_VERSION = "202608300001"
NO_PENDING = ("DRY RUN: migrations will *not* be pushed to the database.\n"
              "Connecting to remote database...\nRemote database is up to date.\n")


def fixture_url(password):
    # The parser verifies the exact staging role/host; no client connects to it.
    role = "peso_staging_ledger_reader.iseqgaewjpjcxrndibep"
    host = "aws-0-us-west-2.pooler.supabase.com"
    authority = f"{role}:{quote(password, safe='')}@{host}:5432"
    return urlunsplit(("postgresql", authority, "/postgres", "sslmode=require", ""))


class StagingEvidence(unittest.TestCase):
    def test_exact_reviewed_history_has_no_pending_work_including_historical_azure(self):
        names = preview.read_migration_catalog(ROOT)
        history = [{"version": name.split("_", 1)[0], "name": name.split("_", 1)[1][:-4]}
                   for name in names]
        report = preview.verify_evidence(names, json.dumps(history), NO_PENDING, json.dumps(history))
        self.assertEqual(len(names), STAGING_TARGET)
        self.assertTrue(any(row["version"] == AZURE_VERSION for row in history))
        self.assertEqual(report, {"applied": 56, "pending": 0, "ledger_unchanged": True,
                                  "approval_granted": False})

    def test_history_mutation_rename_pending_or_no_banner_fail_closed(self):
        names = preview.read_migration_catalog(ROOT)
        history = [{"version": name.split("_", 1)[0], "name": name.split("_", 1)[1][:-4]}
                   for name in names]
        after = [*history[:-1], {**history[-1], "name": "unexpected"}]
        cases = [
            (json.dumps(history[:52]), NO_PENDING, json.dumps(history[:52])),
            (json.dumps(history[1:]), NO_PENDING, json.dumps(history)),
            (json.dumps(history), NO_PENDING, json.dumps(after)),
            (json.dumps(history), NO_PENDING.replace("Remote database is up to date.",
                                                      "Would push these migrations:"), json.dumps(history)),
            (json.dumps(history), NO_PENDING.split("\n", 1)[1], json.dumps(history)),
        ]
        for before, dry_run, after in cases:
            with self.subTest(dry_run=dry_run), self.assertRaises(preview.Blocked):
                preview.verify_evidence(names, before, dry_run, after)

    def test_passwordless_transport_disallows_production_and_transaction_pooling(self):
        left, right = secrets.token_hex(16), secrets.token_hex(16)
        password = f"{left}:{right}"
        secret = fixture_url(password)
        conn = preview.staging_transport(secret)
        parsed = urlsplit(conn.uri(Path("/fixture-ca.pem"), cli=True))
        self.assertIsNone(parsed.password)
        self.assertEqual(parsed.port, 5432)
        for cli in (True, False):
            uri = conn.uri(Path("/fixture-ca.pem"), cli=cli)
            self.assertIsNone(urlsplit(uri).password)
            self.assertNotIn(left, uri)
            self.assertNotIn(right, uri)
            query = parse_qs(urlsplit(uri).query)
            self.assertEqual(query["sslmode"], ["verify-full"])
            self.assertEqual(query["sslrootcert"], ["/fixture-ca.pem"])
            self.assertEqual(query["target_session_attrs"], ["read-only"])
        self.assertEqual(parse_qs(parsed.query)["default_transaction_read_only"], ["on"])
        self.assertTrue(conn.passfile_line.endswith(f":{left}\\:{right}\n"))
        for unsafe in (secret.replace("peso_staging_ledger_reader.", "postgres."),
                       secret.replace("iseqgaewjpjcxrndibep", "jfgiydtrskpqxyorvvbc"),
                       secret.replace(":5432", ":6543"),
                       secret.replace("us-west-2", "us-east-1"),
                       secret + "&sslmode=verify-full",
                       fixture_url(f"{left}\n{right}"),
                       fixture_url(password + " "),
                       secret.replace("sslmode=require", "sslmode=disable")):
            with self.assertRaises(preview.Blocked):
                preview.staging_transport(unsafe)

    def test_provider_error_never_echoes_password_or_response(self):
        password = secrets.token_hex(16)
        result = subprocess.CompletedProcess([], 1, b"", password.encode())
        from unittest.mock import patch
        with patch.object(preview.subprocess, "run", return_value=result), self.assertRaises(preview.Blocked) as exc:
            preview.run_local_tool(["supabase", "--version"], ROOT, {})
        self.assertNotIn(password, str(exc.exception))


    def test_runner_uses_read_only_staging_transport_and_never_exposes_secret(self):
        import hashlib
        import tempfile
        from unittest.mock import patch

        names = preview.read_migration_catalog(ROOT)
        history = [{"version": n.split("_", 1)[0], "name": n.split("_", 1)[1][:-4]} for n in names]
        observed = json.dumps({
            "database": "postgres", "owner": "peso_staging_ledger_reader", "transaction_read_only": "on",
            "default_read_only": "on", "history": history,
        }).encode()
        source = "33850ca00914e981f45ab619654a9e457606a583"
        synthetic = secrets.token_hex(16)
        url = fixture_url(synthetic)
        calls = []
        fail_dry_run = False
        def runner(argv, cwd, env, **kwargs):
            self.assertNotIn(synthetic, str(argv))
            self.assertNotIn(synthetic, str(env))
            self.assertNotIn("STAGING_LEDGER_READBACK_DB_URL", env)
            self.assertNotIn("SUPABASE_DB_PASSWORD", env)
            self.assertNotIn("SUPABASE_ACCESS_TOKEN", env)
            self.assertNotIn("PGPASSWORD", env)
            calls.append(argv[:])
            if argv[0] == "git":
                return subprocess.CompletedProcess(argv, 0, source.encode(), b"")
            self.assertNotEqual(cwd, ROOT)
            self.assertEqual(env["PGSSLMODE"], "verify-full")
            self.assertEqual(env["PGTARGETSESSIONATTRS"], "read-only")
            passfile = Path(env["PGPASSFILE"])
            self.assertEqual(passfile.stat().st_mode & 0o777, 0o600)
            self.assertIn(synthetic, passfile.read_text())
            saved = cwd / "supabase/migrations"
            self.assertEqual(sorted(p.name for p in saved.iterdir()), names)
            if argv[0] == "/fake/psql":
                self.assertIn("default_transaction_read_only=on", env["PGOPTIONS"])
                self.assertIn("BEGIN READ ONLY", argv[-1])
                return subprocess.CompletedProcess(argv, 0, observed, b"")
            if argv[-1] == "--version":
                return subprocess.CompletedProcess(argv, 0, b"2.98.2\n", b"")
            self.assertEqual(argv[1:4], ["db", "push", "--db-url"])
            self.assertIn("default_transaction_read_only=on", argv[4])
            self.assertEqual(argv[5:], ["--dry-run", "--agent", "no", "--workdir", str(cwd.resolve())])
            self.assertEqual(kwargs.get("stderr"), subprocess.STDOUT)
            if fail_dry_run:
                return subprocess.CompletedProcess(argv, 1, f"provider error: {synthetic}".encode(), None)
            return subprocess.CompletedProcess(argv, 0, NO_PENDING.encode(), None)

        with tempfile.TemporaryDirectory() as d:
            ca = Path(d)/"synthetic-ca.pem"
            ca.write_bytes(b"synthetic certificate specimen")
            with patch.object(preview, "STAGING_CA_SHA256", hashlib.sha256(ca.read_bytes()).hexdigest()), patch.object(
                preview.subprocess, "run", side_effect=runner
            ):
                report = preview.run_preview(ROOT,source=source,cli=Path("/fake/supabase"),
                                             psql=Path("/fake/psql"),ca=ca,secret=url)
                expected = list(calls)
                calls.clear()
                fail_dry_run = True
                with self.assertRaisesRegex(preview.Blocked, 'tool_failed') as failure:
                    preview.run_preview(ROOT,source=source,cli=Path('/fake/supabase'),
                                        psql=Path('/fake/psql'),ca=ca,secret=url)
                self.assertNotIn("provider error", str(failure.exception))
                self.assertNotIn(synthetic, str(failure.exception))
                self.assertEqual(calls[-1][0], '/fake/psql')
        self.assertEqual([args[0] for args in expected], ["git","git","git","/fake/supabase","/fake/psql","/fake/supabase","/fake/psql"])
        self.assertEqual(report["pending"], 0)
        self.assertNotIn(synthetic, json.dumps(report))

    def test_preprobe_writable_or_wrong_db_never_runs_preview(self):
        names = preview.read_migration_catalog(ROOT)
        history = [{"version": n.split("_", 1)[0], "name": n.split("_", 1)[1][:-4]} for n in names]
        base = {"database":"postgres","owner":"peso_staging_ledger_reader","transaction_read_only":"on",
                "default_read_only":"on","history":history}
        for field,value in (("transaction_read_only","off"),("default_read_only","off"),
                            ("database","incorrect"),("owner","incorrect")):
            raw = json.dumps({**base,field:value}).encode()
            with self.subTest(field=field),self.assertRaises(preview.Blocked):
                preview.validated_history(subprocess.CompletedProcess([],0,raw,b""))

    def test_sql_or_catalog_drift_and_unexpected_file_fail_before_connection(self):
        from shutil import copy, copytree
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "config/web-mvp-migrations.json"
            catalog.parent.mkdir()
            copy(ROOT / "config/web-mvp-migrations.json", catalog)
            migrations = root / "supabase/migrations"
            copytree(ROOT / "supabase/migrations", migrations)
            self.assertEqual(len(preview.migration_bytes(root)), 56)
            unexpected = migrations / "209901010000_synthetic.sql"
            unexpected.write_text("-- fixture")
            with self.assertRaisesRegex(preview.Blocked, "migration_directory_drift"):
                preview.migration_bytes(root)
            unexpected.unlink()
            first = sorted(migrations.iterdir())[0]
            first.write_bytes(first.read_bytes() + b"-- fixture")
            with self.assertRaisesRegex(preview.Blocked, "migration_hash_mismatch"):
                preview.migration_bytes(root)
            catalog.write_bytes(catalog.read_bytes() + b" ")
            with self.assertRaisesRegex(preview.Blocked, "unreviewed_catalog"):
                preview.migration_bytes(root)

    def test_ca_or_source_drift_never_spawns_a_database_client(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            ca = Path(directory) / "ca.pem"
            ca.write_text("not the pinned staging CA")
            def git_only(argv, *_args, **_kwargs):
                self.assertEqual(argv[0], "git")
                return subprocess.CompletedProcess(argv, 0, preview.REVIEWED_SOURCE.encode(), b"")
            with patch.object(preview, "run_local_tool", side_effect=git_only):
                for source, expected in [(preview.REVIEWED_SOURCE, "unreviewed_staging_ca"),
                                         ("0"*40, "invalid_reviewed_source")]:
                    with self.subTest(source=source), self.assertRaisesRegex(preview.Blocked, expected):
                        preview.run_preview(ROOT, source=source, ca=ca, secret="unused",
                                            cli=Path("/no/cli"), psql=Path("/no/psql"))
