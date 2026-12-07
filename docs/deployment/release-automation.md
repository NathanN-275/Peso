# Web Beta release workflow

`.github/workflows/release.yml` implements a manually dispatched release for a
full commit SHA on protected `main`. It creates candidate evidence, runs source,
security, type, backend, frontend, migration-policy, container and size checks,
then sequences private staging, authenticated staging acceptance, production
promotion and production readiness verification. The Render deploy helper sends
the same explicit `commitId` to the API and worker and checks the reported live
revision. Netlify receives the locally built artifact from that checkout.

The workflow is intentionally fail-closed while phase 0 is open. It skips hosted
stage and production jobs unless:

- `PESO_RELEASE_AUTOMATION_PHASE_ZERO_COMPLETE` is `true` in repository Actions
  variables after the provider and first-launch evidence has been reviewed;
- `config/staging-web-release-binding.json` is `private-config-verified` for
  staging; and
- `config/combined-web-release-binding.json` is `private-candidate-verified` for
  production.

The binding files currently say `pending`, and the launch plan still lists
first-launch gates. Validation can create a candidate record, but hosted deploys
remain skipped until those records and protections are completed.

## GitHub Actions configuration

Create the following GitHub environments and protect `production` with required
reviewers. Keep approval rules separate for `web-staging`, `staging-acceptance`,
`production`, and `production-verification` so credentials are available only
to the job that uses them.

Repository variables:

- `PESO_RELEASE_AUTOMATION_PHASE_ZERO_COMPLETE`
- `PESO_ANALYSIS_MODEL_VERSION` (the provider-verified Render API/worker setting)
- `NETLIFY_CLI_VERSION` (exact `x.y.z` version)
- `SUPABASE_CLI_VERSION`

`web-staging` variables: `PESO_STAGING_NETLIFY_SITE_ID`,
`PESO_STAGING_WEB_ORIGIN`, `PESO_STAGING_API_URL`,
`PESO_STAGING_AUTH_CHALLENGE_URL`, `PESO_STAGING_PRIVATE_MEDIA_ENABLED`,
`PESO_STAGING_RENDER_API_SERVICE_ID`, `PESO_STAGING_RENDER_WORKER_SERVICE_ID`.

`web-staging` secrets: `NETLIFY_AUTH_TOKEN`, `RENDER_API_KEY`,
`SUPABASE_DB_URL`, `EXPO_PUBLIC_SUPABASE_URL`,
`EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, and
`EXPO_PUBLIC_TURNSTILE_SITE_KEY`. The staging database URL is validated against
the `iseqgaewjpjcxrndibep` project before the migration read and dry run.

`staging-acceptance` variables: `PESO_STAGING_NETLIFY_SITE_ID`,
`PESO_STAGING_WEB_ORIGIN`, `PESO_STAGING_API_URL`, and
`PESO_STAGING_SUPABASE_URL`. Secrets: `PESO_E2E_SUPABASE_SERVICE_ROLE_KEY`,
`PESO_E2E_SIGNUP_EMAIL`, `PESO_E2E_SIGNUP_PASSWORD`, and
`PESO_E2E_STORAGE_STATE_BASE64` (the private Playwright storage-state JSON,
base64 encoded).

`production` variables: `PESO_PRODUCTION_NETLIFY_SITE_ID`,
`PESO_PRODUCTION_WEB_ORIGIN`, `PESO_PRODUCTION_API_URL`,
`PESO_PRODUCTION_AUTH_CHALLENGE_URL`, `PESO_PRODUCTION_SUPABASE_URL`,
`PESO_PRODUCTION_RENDER_API_SERVICE_ID`, and
`PESO_PRODUCTION_RENDER_WORKER_SERVICE_ID`. Secrets: `NETLIFY_AUTH_TOKEN`,
`RENDER_API_KEY`, `SUPABASE_DB_URL`, `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, and
`EXPO_PUBLIC_TURNSTILE_SITE_KEY`. The database URL is validated against the
`jfgiydtrskpqxyorvvbc` project before migration inspection.

`production-verification` needs `PESO_PRODUCTION_API_URL` as a variable.

Do not reuse credentials between environments. Use a Render key scoped to the
approved services where provider permissions allow it. Keep logs and artifacts
free of database URLs, keys, passwords, storage state and private user media.

## Migration behavior

Both environments get a migration list and dry-run bound to the selected source
and the exact protected database URL. A staging dry run with pending migrations
stops before the application deploy; production does the same before any
production service changes. The current migration baseline and routine
expand-migration classification are not yet approved for automatic application.
Apply reviewed migrations through their migration-specific recovery procedure,
then rerun the release workflow after the target history matches the candidate.
The workflow never applies the full repository migration directory as a routine
deployment, never repairs history, and never rolls back database state by
redeploying old application code.

## Release evidence and remaining manual acceptance

The 90-day candidate artifact records the selected SHA, root/web/dashboard
lockfile hashes, migration names and hashes, model version, backend Dockerfile
hash and image ID, and expected provider targets. Staging and production job
summaries record deploy IDs and snapshot the previously published Netlify deploy
and live Render revisions as rollback targets. Production readiness verification checks API
readiness; the authorized bounded authenticated upload-to-review smoke flow,
worker heartbeat/queue review and cleanup confirmation remain a protected
human acceptance until an approved production fixture and media lifecycle are
configured. A successful workflow run alone does not claim those checks passed.

If an environment's binding is pending, the hosted job is skipped rather than
guessing a target. If the migration dry run is non-empty, promotion stops and
the migration-specific procedure must be completed first. Keep the public beta
private until the existing launch plan authorizes exposure.
