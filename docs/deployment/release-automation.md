# Web Beta release workflow

[Web Beta Release](../../.github/workflows/release.yml) runs from `main` for a
full candidate SHA reachable from protected `main`. It requires a successful
Security Checks run on that commit. Use a candidate that includes the release
scripts. Dispatch a fresh run for a retry so an earlier approval cannot authorize
new deploys.

The release runs serially across both environments. Render's Git backed API and
worker use the same explicit commit SHA, and the workflow waits for Render to
report that SHA on both live deploys. The locally tested Docker image ID is
retained as CI evidence. Netlify receives separate validated staging and
production static builds made from the same commit.

## Activation

Keep `PESO_RELEASE_AUTOMATION_PHASE_ZERO_COMPLETE` unset until the
[release automation prerequisites](release-automation-plan.md#0-close-prerequisites-for-hosted-automation)
and the [first launch gates](public-beta-launch-plan.md) are complete. Validation
can still produce a candidate record. The staging binding must also be
`private-config-verified` and the production binding must be
`private-candidate-verified` before their respective jobs run.

Use branch restrictions for protected `main` in each GitHub environment.
Configure required reviewers on `web-staging`, `staging-acceptance`,
`production`, and `production-verification`. Confirm the exact Netlify sites,
deploy contexts, visibility, private logs, and public build values. Confirm
the Render services, Git source, Dockerfile, environment values and database
connections. Disable competing provider automatic deployments before handing
routine release control to this workflow. The existing protected release PR
remains part of initial launch. Routine deployment selects the accepted
protected-main SHA through GitHub environment approval.

Repository Actions variables include `NETLIFY_CLI_VERSION` and
`SUPABASE_CLI_VERSION`, each an exact reviewed version. The migration parser
uses the history and dry-run format reviewed for Supabase CLI 2.98.2. If the
Render pair overrides the source's default model version, set
`PESO_ANALYSIS_MODEL_VERSION` from verified runtime settings.

| Environment | Variables | Secrets |
| --- | --- | --- |
| `web-staging` | `PESO_STAGING_NETLIFY_SITE_ID`, `PESO_STAGING_WEB_ORIGIN`, `PESO_STAGING_API_URL`, `PESO_STAGING_AUTH_CHALLENGE_URL`, `PESO_STAGING_PRIVATE_MEDIA_ENABLED`, `PESO_STAGING_RENDER_API_SERVICE_ID`, `PESO_STAGING_RENDER_WORKER_SERVICE_ID` | `NETLIFY_AUTH_TOKEN`, `RENDER_API_KEY`, `SUPABASE_DB_URL`, `EXPO_PUBLIC_SUPABASE_URL`, `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `EXPO_PUBLIC_TURNSTILE_SITE_KEY` |
| `production` | `PESO_PRODUCTION_NETLIFY_SITE_ID`, `PESO_PRODUCTION_WEB_ORIGIN`, `PESO_PRODUCTION_API_URL`, `PESO_PRODUCTION_AUTH_CHALLENGE_URL`, `PESO_PRODUCTION_SUPABASE_URL`, `PESO_PRODUCTION_PRIVATE_MEDIA_ENABLED`, `PESO_PRODUCTION_RENDER_API_SERVICE_ID`, `PESO_PRODUCTION_RENDER_WORKER_SERVICE_ID` | `NETLIFY_AUTH_TOKEN`, `RENDER_API_KEY`, `SUPABASE_DB_URL`, `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `EXPO_PUBLIC_TURNSTILE_SITE_KEY` |
| `staging-acceptance` | Required reviewers | |
| `production-verification` | `PESO_PRODUCTION_API_URL` and required reviewers | |

Use distinct environment credentials. Use the narrowest available provider
access. Keep database URLs, browser state, test accounts and media outside
GitHub Actions artifacts.

## Review migrations

For changes that include migrations, dispatch with `migration_preview_only`
first. The workflow produces separate staging and production `plan.json` and
`plan.sha256` files containing the target, candidate SHA, applied versions,
pending SQL files and hashes. Production excludes the pinned Azure-only
migration under the [Web MVP migration policy](web-mvp-migrations.md). Any remote
history discrepancy or unexpected CLI output stops deployment.

Review the exact pending SQL and recovery procedure. Routine expands may add
tables, nullable columns or new API objects when existing code and permissions
remain compatible. Use the separate migration procedure for drops, renames,
changes to existing privileges or contracts, blocking rewrites, or data
backfills. Set `REVIEWED_MIGRATION_PLAN_SHA256` on each protected deploy
environment for the reviewed nonempty plan. Leave it unset for a release with
no pending SQL. The deploy run recalculates the plan, requires the same digest
before applying SQL, and confirms the apply with a new dry run before deploying
code. If the plan changes or application stops mid-chain, obtain fresh evidence
before dispatching again.

## Review staging and production

When staging deploys, use the approved test accounts and media lifecycle to
check login, upload, queue progress, completed review, playback, save, discard,
and isolation between two owners. Check API readiness, worker heartbeat,
queue age, and errors. Run the existing Chromium browser suite using the
[private staging procedure](dedicated-staging-preflight-20261116.md#hosted-acceptance-and-fixture-cleanup),
including fixture reconciliation, and retain private evidence. The job summary
supplies the exact `staging smoke passed <sha> <web-id> <api-id> <worker-id>`
comment. Enter it in the `staging-acceptance` approval after those checks pass.
The workflow reads the approval for the matching run and deploy IDs before
production can request approval.

After production deploys, verify the served release identity, redirects and
headers. Use the approved account and small test clip to sign in, upload, follow
the queue, open the review and confirm cleanup. Check worker heartbeat, queue
age and provider errors. Enter the exact `production smoke passed <sha>
<web-id> <api-id> <worker-id>` comment from the promotion job summary in the
`production-verification` approval after verification succeeds. Run browser
and media checks with the approved accounts and fixture procedure outside CI.
The workflow records who reviewed them and separately checks API readiness.

Download the run's release record along with its staging and production
migration evidence. Before a deploy, the job captures the currently published
Netlify deploy and the live Render revisions. Confirm these are known good
before approving a change. If verification fails, use the
[intake stop procedure](intake-stop.md) when needed, republish the last known
good web deploy and restore the recorded Render deployments after confirming
compatibility with the current schema. Reconcile database state using the
migration-specific recovery procedure.
