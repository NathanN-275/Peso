"""Offline staging-ledger proposal. No credentials, subprocess or live entry point.

The documented pooler username shape is not proof this staging identity exists. A future live
diagnostic would require independent provider confirmation of project/role
mapping, least privilege (including PUBLIC/function grants) and new approval.
This contract cannot demonstrate pending migrations, applied SQL bytes, schema
compatibility, production readiness or a before/after CLI dry run.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from staging_migration_preview import (Blocked, STAGING_CA_SHA256, STAGING_HOST,
                                       parse_json, protected_file, read_migration_catalog,
                                       require, require_exact_history, sha)

ROLE = "peso_staging_ledger_reader"
POOL_USER = ROLE + ".iseqgaewjpjcxrndibep"

# A single statement/snapshot. No caller-controlled SQL and no client-side
# read-only override: reject an otherwise writable default rather than masking it.
# LIMIT 53 detects extra rows without returning an unbounded ledger.
READBACK = """
SELECT pg_catalog.json_build_object(
  'database', pg_catalog.current_database(), 'session_role', session_user, 'effective_role', current_user,
  'default_read_only', pg_catalog.current_setting('default_transaction_read_only'),
  'transaction_read_only', pg_catalog.current_setting('transaction_read_only'),
  'role_guard', g.ok, 'history', CASE WHEN g.ok THEN (
    SELECT pg_catalog.json_agg(pg_catalog.json_build_object('version', v, 'name', n)
                               ORDER BY v COLLATE pg_catalog."C")
    FROM (SELECT version AS v, name AS n FROM supabase_migrations.schema_migrations
          ORDER BY version COLLATE pg_catalog."C" LIMIT 53) rows
  ) END
)
FROM (
  SELECT session_user = 'peso_staging_ledger_reader' AND current_user = session_user
    AND pg_catalog.current_database() = 'postgres'
    AND pg_catalog.current_setting('default_transaction_read_only') = 'on'
    AND pg_catalog.current_setting('transaction_read_only') = 'on'
    AND r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb
      OR r.rolreplication OR r.rolbypassrls)
    AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member = r.oid)
    AND r.oid NOT IN (d.datdba, ns.nspowner, t.relowner)
    AND t.relkind = 'r' AND NOT t.relrowsecurity
    AND NOT pg_catalog.has_database_privilege(r.oid, d.oid, 'CREATE,TEMP')
    AND NOT pg_catalog.has_schema_privilege(r.oid, ns.oid, 'CREATE')
    AND NOT pg_catalog.has_table_privilege(r.oid, t.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
    AND NOT pg_catalog.has_any_column_privilege(r.oid, t.oid, 'INSERT,UPDATE,REFERENCES')
    AS ok
  FROM pg_catalog.pg_roles r, pg_catalog.pg_database d, pg_catalog.pg_namespace ns,
       pg_catalog.pg_class t
  WHERE r.rolname = session_user AND d.datname = pg_catalog.current_database()
    AND ns.nspname = 'supabase_migrations' AND t.relnamespace = ns.oid
    AND t.relname = 'schema_migrations'
) g
""".strip()


def _verify(names, data):
    obs = parse_json(data)
    expected = {"database": "postgres", "session_role": ROLE, "effective_role": ROLE,
                "default_read_only": "on", "transaction_read_only": "on"}
    require(type(obs) is dict and set(obs) == expected.keys() | {"history", "role_guard"}
            and all(obs[k] == v for k, v in expected.items()) and obs["role_guard"] is True,
            "ledger_session_not_verified")
    require_exact_history(names, obs["history"])
    return {"evidence": "synthetic_ledger_contract", "matched_rows": len(names),
            "hosted_readback": False, "migration_dry_run": False, "approval_granted": False}


def verify_observation(root, data):
    return _verify(read_migration_catalog(root), data)


def rehearse(root, ca_pem, fake_psql):
    """Exercise the mock boundary; takes neither a real executable nor a password."""
    names = read_migration_catalog(root)
    require(type(ca_pem) is bytes and len(ca_pem) <= 8192 and sha(ca_pem) == STAGING_CA_SHA256,
            "unreviewed_staging_ca")
    with TemporaryDirectory(prefix="peso-ledger-rehearsal-") as tmp:
        ca, passfile = Path(tmp)/"ca.pem", Path(tmp)/"pgpass"
        protected_file(ca, ca_pem)
        protected_file(passfile, f"{STAGING_HOST}:5432:postgres:{POOL_USER}:unused-fixture-only\n".encode())
        params = urlencode({"sslmode": "verify-full", "sslrootcert": str(ca),
                            "gssencmode": "disable", "target_session_attrs": "read-only",
                            "connect_timeout": "10"})
        dsn = f"postgresql://{POOL_USER}@{STAGING_HOST}:5432/postgres?{params}"
        args = ["/synthetic-only/psql", "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1",
                "-d", dsn, "-c", READBACK]
        env = {"HOME": tmp, "LC_ALL": "C", "PGPASSFILE": str(passfile)}
        try:
            code, stdout, stderr = fake_psql(args, env)
        except Exception:  # Never expose a simulated provider diagnostic.
            raise Blocked("ledger_tool_failed") from None
        require(type(code) is int and code == 0 and stderr == b"" and type(stdout) is bytes,
                "ledger_tool_failed")
        return _verify(names, stdout)
