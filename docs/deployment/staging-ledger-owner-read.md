# Owner-run staging migration history read | review only

Nathan confirmed he is the sole collaborator. The proposed independent-review GitHub workflow remains inactive; do not invite anyone or relax branch, reviewer, self-review, or bypass protections. A one-time supervised direct read is a separate procedure, not a workaround for an Actions approval. It may answer a narrow staging-ledger question; it cannot close any gate that explicitly requires an independent human approval or hosted migration dry run.

## Prerequisites before any live step

- Confirm exact staging project, verified TLS host/CA, and the reviewed catalog (expected 52 ordered version/name pairs, including the known staging-only Azure entry). Production and the shared GitHub `student` credential are out of scope.
- Separately approve reviewing candidate grants and, only if needed later, provisioning a staging-only login. Require minimum effective privileges before use: connect to the staging database, usage on the migration schema, and read of the version/name columns. Verify memberships, ownership, inherited and PUBLIC grants, other schemas/tables, executable write functions, temp/create, default read-only, and no elevated attributes. Do not reuse an owner credential, rely on a client transaction option to mask a writer, or change shared default grants just to make this diagnostic pass.
- Independently bind the audited local client and CA; do not put a secret in chat, command arguments, git, or exported logs. No third party contacts or invitations. If role or client provenance cannot be verified, remain blocked; use dated dashboard evidence only as historical context.

## Proposed one-time scope, pending a separate approval

Up to 10 minutes and $0, current staging ledger only. The owner starts the single bounded query in an approved, reviewed local client with a temporary staging-only binding. Independently confirm effective and session identities, role scope, read-only mode and the staged connection target before the fixed query. Compare the ordered history to the expected catalog and keep only sanitized match/count evidence. No migration CLI, apply, workflow runs, production access, app data, permission edits, or repeat connection on ambiguous identity. Stop on mismatch or expiry and close the connection; remove only temporary local credential material. There is no supported live entry point in the repo's current synthetic verifier.

Possible result: “52 staging ledger version/name pairs matched at [UTC].” Do not claim the ledger proves applied SQL bytes, zero pending according to the migration CLI, production schema compatibility, or launch clearance.

## Staging dashboard role review | December 20

Reviewed only the Supabase Database Roles page for the verified `peso-staging`
project. The project role list showed the PostgreSQL administrator and the
analysis scaler; the scaler cannot log in. The provider-managed read-only
role can log in and bypasses row-level security. None is an acceptable
ledger-only identity. The page shows role attributes but did not establish
effective grants. No SQL, member access rule, connection credentials, table
rows, production project or edits were involved.

**Do not create the login yet.** PostgreSQL adds privileges from `PUBLIC` to
direct grants and memberships. Revoking a privilege only from the proposed
role cannot negate a shared grant; a read-only default is not a substitute.
Before any separately approved provisioning, review a bounded read-only
staging catalog snapshot: project/database, owner and runtime roles,
memberships, ownership, database/schema/table/column ACLs and default ACLs,
temporary object privileges, and callable app functions with elevated rights.
Use only sanitized grant and blocker counts. Retain ordinary system-catalog
visibility separately from application-data access. If the design requires
altering shared grants, modifying an existing role, or depending on an
unreviewable access path, stop and leave the live ledger check deferred.

References: [PostgreSQL GRANT](https://www.postgresql.org/docs/18/sql-grant.html)
and [Supabase database token scope](https://supabase.com/docs/guides/integrations/build-a-supabase-oauth-integration/database-token-access-for-trusted-partners).

## Read-only staging catalog result | December 20, 20:13 ET

One approved private SQL Editor scratch query selected only aggregate catalog
metadata on the verified staging project and confirmed the expected database
and dashboard audit identity. The proposed role was absent; both intended
ledger column definitions were present (no ledger rows read). `PUBLIC`
has database temporary-table permission. One non-system schema granted
`PUBLIC` usage. In those shared schemas, the audit counted zero relations
or columns with direct `PUBLIC` grants and zero security-definer functions
with `PUBLIC` execute. These limited counts are not a full permission
readback for a future role, and do not certify staging migration state.

**Hold.** The existing strict reader requires no temporary-table privilege.
A new login would inherit it through `PUBLIC`, so do not provision a login
or alter shared defaults for this check. Leave the staging ledger workflow
inactive and continue other pilot preparation. The only dashboard artifact
created was the approved private query draft; no data, grants, settings,
production, or migration history were touched.
