"""Offline contract tests. No subprocess/network/credentials."""
import json
from pathlib import Path
import unittest

import staging_ledger_readback as reader
from staging_migration_preview import Blocked, read_migration_catalog

ROOT = Path(__file__).resolve().parents[1]


def observation():
    return {"database": "postgres", "session_role": "peso_staging_ledger_reader",
            "effective_role": "peso_staging_ledger_reader", "default_read_only": "on",
            "transaction_read_only": "on", "role_guard": True,
            "history": [{"version": n.split("_", 1)[0], "name": n.split("_", 1)[1][:-4]}
                        for n in read_migration_catalog(ROOT)]}


class StagingLedgerReadback(unittest.TestCase):
    def test_exact_ordered_catalog_is_only_a_synthetic_ledger_match(self):
        report = reader.verify_observation(ROOT, json.dumps(observation()).encode())
        self.assertEqual(report, {"evidence": "synthetic_ledger_contract", "matched_rows": 52,
                                  "hosted_readback": False, "migration_dry_run": False,
                                  "approval_granted": False})

    def test_wrong_role_database_and_writable_or_ambiguous_sessions_are_blocked(self):
        for key, bad in (("database", "other"), ("session_role", "postgres"),
                         ("effective_role", "postgres"), ("default_read_only", "off"),
                         ("transaction_read_only", "off"), ("role_guard", False),
                         ("role_guard", 1), ("role_guard", None), ("unexpected", "value")):
            with self.subTest(key=key, bad=bad), self.assertRaises(Blocked):
                reader.verify_observation(ROOT, json.dumps({**observation(), key: bad}))

    def test_extra_missing_renamed_duplicate_unordered_and_missing_azure_are_blocked(self):
        obs = observation()
        rows = obs["history"]
        for changed in (rows + [rows[-1]], rows[1:], [{**rows[0], "name": "other"}] + rows[1:],
                        [rows[1]] + rows[1:], list(reversed(rows)),
                        [r for r in rows if r["version"] != "202608300001"]):
            with self.subTest(n=len(changed)), self.assertRaises(Blocked):
                reader.verify_observation(ROOT, json.dumps({**obs, "history": changed}))

    def test_only_one_literal_select_and_private_exact_match_transport(self):
        import hashlib
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlsplit
        sentinel = b"synthetic public CA"
        paths = []
        def fake_psql(args, env):
            self.assertEqual(args[0], "/synthetic-only/psql")
            self.assertIn("-X", args)
            self.assertIn("-w", args)
            self.assertEqual(args.count("-c"), 1)
            sql = args[args.index("-c")+1].strip()
            self.assertTrue(sql.startswith("SELECT "))
            self.assertNotIn(";", sql)
            self.assertIn("supabase_migrations.schema_migrations", sql)
            self.assertNotIn("PGOPTIONS", env)  # must not manufacture server read-only defaults
            self.assertNotIn("PGPASSWORD", env)
            dsn = urlsplit(args[args.index("-d")+1])
            self.assertIsNone(dsn.password)
            self.assertEqual((dsn.username, dsn.hostname, dsn.port, dsn.path),
                             ("peso_staging_ledger_reader.iseqgaewjpjcxrndibep",
                              "aws-0-us-west-2.pooler.supabase.com", 5432, "/postgres"))
            query = parse_qs(dsn.query)
            self.assertEqual(query["sslmode"], ["verify-full"])
            self.assertEqual(query["gssencmode"], ["disable"])
            self.assertEqual(query["target_session_attrs"], ["read-only"])
            ca = Path(query["sslrootcert"][0])
            pgpass = Path(env["PGPASSFILE"])
            paths.extend((ca, pgpass))
            self.assertEqual(ca.read_bytes(), sentinel)
            self.assertEqual(pgpass.stat().st_mode & 0o777, 0o600)
            row = pgpass.read_text().rstrip("\n")
            self.assertTrue(row.startswith("aws-0-us-west-2.pooler.supabase.com:5432:postgres:"
                                           "peso_staging_ledger_reader.iseqgaewjpjcxrndibep:"))
            self.assertNotIn(row.rsplit(":", 1)[-1], repr((args, env)))
            return (0, json.dumps(observation()).encode(), b"")
        with patch.object(reader, "STAGING_CA_SHA256", hashlib.sha256(sentinel).hexdigest()):
            result = reader.rehearse(ROOT, sentinel, fake_psql)
        self.assertFalse(result["hosted_readback"])
        self.assertEqual(len(paths), 2)
        self.assertTrue(all(not p.exists() for p in paths))

    def test_unreviewed_ca_refused_before_tool(self):
        with self.assertRaises(Blocked):
            reader.rehearse(ROOT, b"not the reviewed CA", lambda *args: self.fail("unexpected call"))

    def test_no_provider_output_on_errors(self):
        import hashlib
        from unittest.mock import patch
        private = b"synthetic-private-diagnostic"
        with patch.object(reader, "STAGING_CA_SHA256", hashlib.sha256(b"fixture").hexdigest()):
            for result in ((1, private, b""), (0, private, private), (0, private, b""),
                           (0, b"x"*65537, b"")):
                with self.subTest(code=result[0]), self.assertRaises(Blocked) as e:
                    reader.rehearse(ROOT, b"fixture", lambda *_: result)
                self.assertNotIn(private.decode(), str(e.exception))

    def test_mock_tool_exception_is_sanitized_and_temporary_passfile_removed(self):
        import hashlib
        from unittest.mock import patch
        temporary = []
        def fake(_args, env):
            temporary.append(Path(env["PGPASSFILE"]))
            raise RuntimeError("private-provider-message")
        with patch.object(reader, "STAGING_CA_SHA256", hashlib.sha256(b"fixture").hexdigest()):
            with self.assertRaisesRegex(Blocked, "^ledger_tool_failed$"):
                reader.rehearse(ROOT, b"fixture", fake)
        self.assertEqual(len(temporary), 1)
        self.assertFalse(temporary[0].exists())
