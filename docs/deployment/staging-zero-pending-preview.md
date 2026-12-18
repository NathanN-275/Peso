# Proposed staging-only migration verification (not wired to GitHub)

This local candidate replaces neither the existing Render validation runner nor its historical manual staging migration step. Do not dispatch the historical job: it publishes raw diagnostics and does not re-read the ledger. Review a separate workflow before moving this candidate into the protected GitHub `student` environment. It does not depend on Render and must not execute on pull requests or production.

The approved immutable SQL source is `f583a61114f7cd9285ae5cd830a3e9a6b6434955`. The wrapper must descend from that source and all workspace catalog and SQL bytes must match the pins. All 52 migrations, including the already-applied Azure history entry, are present solely to compare staging's exact version/name ledger. No new migrations (Azure or otherwise) may be pending. This evidence cannot be used for the separate 51-file Azure-free production procedure.

In a separately approved, protected staging-only job, inject the existing `SUPABASE_DB_URL` only to the Python runner. The URL must name exactly the dashboard-confirmed staging session pooler on port 5432 and the staging owner role; transaction-pooling, alternate regions, direct connections and production are rejected. The wrapper consumes and removes that value, reconstructs passwordless command arguments, and writes an escaped mode-0600 passfile in an isolated temporary directory; credentials and provider output are never emitted or offered for artifacts. Child environments are allowlisted. Require an independently obtained CA PEM with the pinned SHA-256, reviewed Supabase CLI 2.98.2 binary and `psql`. Verify installer integrity before using it; version checking alone does not establish binary provenance.

The runner requires verify-full TLS, a read-only target session and `default_transaction_read_only=on`. Before the dry run it independently checks database/owner, default and current read-only session state, and the exact ordered staging ledger via `psql -X -w` in a `BEGIN READ ONLY` transaction. It then runs only the pinned CLI's dry run in a private temporary workspace containing the exact catalog. It attempts the same ledger read afterward even on dry-run failure or timeout. It refuses to retry with weaker transport, render/provision, repair history or apply. A blocked read-only option through the actual pooler is a stop, not a reason to relax a setting.

Interface checks (no hosted access):

```sh
python3 -B -m unittest discover -s scripts -p test_staging_migration_preview.py
```

The eventual job would invoke `scripts/staging_migration_preview.py --source <approved SHA> --cli <absolute path> --psql <absolute path> --ca <approved file>` after separate approval, outside ordinary PR CI. No connection secret should appear in command arguments or logs. Only a sanitized zero-pending result is reported. Identical before/after ledger rows do not prove absence of all unrelated writes or validate production. Nothing in this candidate authorizes a job dispatch, a migration, or a release.
