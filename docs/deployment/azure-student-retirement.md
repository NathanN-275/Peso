# Azure Student retirement

On December 20, 2026 (US Eastern), the Peso Student deployment was retired.
The Azure for Students subscription remains open. The retirement concerned only
`peso-student-centralus-rg`. The separate `peso-rg` and other subscriptions
were outside the change.

## Provider checks

- The resource group had no compute or storage accounts. Azure reported
  zero current spend against the group's USD 10 monthly budget. This is a
  point-in-time observation, not a final invoice.
- The two Student managed identities had only group or vault assignments.
  The deployment identity trusted the repository's Student environment.
  No attached workload was found.
- The vault had zero active secrets, keys and certificates. The temporary
  metadata reader assignment was removed and its absence verified. Vault
  soft deletion was enabled for 30 days. No purge was requested.
- Azure confirmed group deletion. GitHub's Student publishing, backend,
  compute and daily cost workflows were disabled. The pending cost job was
  cancelled. The Student environment and its six secret copies were removed
  and absence confirmed. This does not revoke credentials at their issuers.

## Current release path

Use Netlify, Render and Supabase. Render's internal `student` staging profile
still pins the staging Supabase project. Keep historical SQL migrations intact.
Preserve the legacy storage reader until media provenance has been verified.
This retirement neither migrated production media nor established that every
historical credential has been rotated.

The staging migration preview was disabled in GitHub. No replacement reviewer,
environment, role or credential was provisioned. Before any future enablement,
review a protected main-only `staging-ledger-preview` environment, independent
approval, reader grants for `peso_staging_ledger_reader`, the
`STAGING_LEDGER_READBACK_DB_URL` secret and the verified
`STAGING_LEDGER_PSQL_SHA256` variable. Verify dry-run compatibility without
elevating the role. No hosted dry run was performed.
