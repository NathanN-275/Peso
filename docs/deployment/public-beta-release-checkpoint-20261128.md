# Public Web Beta release checkpoint — November 28, 2026

## Candidate and source review

The release worktree was created clean from refreshed `origin/main` and local branch `codex/public-beta-release` was established at `a4effcc7cefd0ba5f7cca8110a316feb297f9ffe`. The previously named release branch was present only as a remote ref at `a0ae196c1739c8cf8ebc73ae05406ac7502aa0c2`; it was three commits behind refreshed `main`. The older dirty checkout was not modified.

The code delta from that remote release ref is seven files covering two budget guardrail fixes. Independent Standards and Spec reviews found no code-standard violations, baseline smells, spec mismatches, or scope creep. The review confirmed that hosted Gate 9 acceptance remains unproven by local code tests. `git diff --check origin/codex/public-beta-release...HEAD` passed.

## Candidate-matched engineering evidence

GitHub Security Checks run [45945637718](https://github.com/NathanN-275/Peso/actions/runs/45945637718) completed successfully on the exact candidate SHA `a4effcc7cefd0ba5f7cca8110a316feb297f9ffe` at 2026-11-27 05:24–05:26 UTC. The candidate's `backend-security`, `frontend-security`, `secret-scan`, `container-security`, `reservation-database-security`, and `marketing-build` jobs passed. The backend job ran backend tests, budget decisions, geography parsing/refresh checks, migration catalog/preflight, dependency audit, and RLS/migration audit. The container job built the candidate image, recorded its identity, passed the isolated non-root offline runtime check, and passed the HIGH/CRITICAL scan. `production-release-source` was skipped on this `main` push; the external Netlify preview contexts are PR checks and remain outstanding for Gate 13.

The run retained these candidate-bound reports (SHA-256 is the GitHub artifact digest):

- `container-security-a4effcc7cefd0ba5f7cca8110a316feb297f9ffe-1`: `c0f38667f4ac63955405aed90583997e688342f2f87bd1d8aa1ca65b18f5e76e`
- `source-secret-scan-a4effcc7cefd0ba5f7cca8110a316feb297f9ffe-1`: `38dc8cf162d8b8d4014bf32926860645bbae3be3c2f365c24aa1168e3df4ec1e`
- `python-audit-a4effcc7cefd0ba5f7cca8110a316feb297f9ffe-1`: `561ee44035355eb747783aa8b6f78b9a6b038152a113006dc5b280e6041952d7`
- `frontend-node-audit-a4effcc7cefd0ba5f7cca8110a316feb297f9ffe-1`: `9d8420caf5bea638ef2e24ea38c670c2bcb1f343d86495fef2f1c20347ea6f0e`
- `marketing-node-audit-a4effcc7cefd0ba5f7cca8110a316feb297f9ffe-1`: `7f67d23e7c822151718d171e3bf1d12d98187b1814661d8f81006c069ed6fc92`
- `gitleaks-results.sarif`: `5acbfe5b3b9c1273ba5bf15dd6c300f4df7e20b6a82bc1ac605788a40dc5ff9d`

Local checks on the same code candidate passed: `npm run deps:verify`, `npm run typecheck`, `npm run test:policy` (763/763), `npm run dashboard:typecheck`, `npm run dashboard:test` (17/17), `npm run dashboard:build`, and `npm run audit:ci` (no HIGH or CRITICAL findings). Direct budget-policy and monitor suites passed (5/5 and 13/13). The host used Node 22.12.0, which emitted engine warnings for packages requiring Node 22.13.0 or later; the successful candidate CI ran in its configured environment. The host used Python 3.14.7 and lacked FastAPI, so its direct `test_intake_stop.py` invocation could not start; the candidate's Python 3.11 `backend-security` CI job passed.

The initial local policy attempt was incomplete because the clean worktree had not yet installed the web package dependencies and sandbox write access prevented Vite temporary output. After installing the exact root, dashboard, and web lockfiles, the final policy run passed all 763 tests. No tracked dependency files changed.

## Fresh provider readback

Read-only provider checks on November 28 Eastern time found:

- **Netlify:** Team plan is Personal at $9/month for the November 19–December 18 billing period; current readback showed 47.1 credits consumed and approximately 982 available, with no team add-ons. This is a current snapshot, not the final launch cost. Project `peso-public-beta` is Private. Its published deploy `6b09141731a2c5175a996bf9` is built from the exact candidate SHA above, but it has no environment variables and only the `peso-public-beta.netlify.app` domain. Its `/app/signup` route redirects to `/beta/`, whose page says signup, sign-in, uploads, and analysis are unavailable. The combined production binding remains pending. The `usepeso.com` and `www.usepeso.com` domains remain assigned to the old `peso-webapp` project, which is also Private. No visibility, domain, deploy, or environment setting was changed.
- **Render:** All four existing services are suspended. The staging API `srv-dbrrjqjrjlhs73cbn6b0` (0.5 CPU/512 MB) and worker `srv-dbrrjqjrjlhs73cbn6bg` (1 CPU/2 GB) last deployed `1f6cf65e29c43de89abdad32bd447bb132821748`, not the current candidate; both are not billed while suspended. The older production pair `srv-dak9ohfqj5pc73ac2ga0` and `srv-dak9ohfqj5pc73ac2g8g` remains suspended. No fresh production pair exists in the inventory; no current quote or service creation was requested or performed.
- **Supabase:** Production `jfgiydtrskpqxyorvvbc` is `ACTIVE_HEALTHY` on Postgres 17.6.1.084. The migration-list read failed with PostgreSQL `28P01` password authentication failure, so current production migration history was not established. Staging `iseqgaewjpjcxrndibep` is `ACTIVE_HEALTHY` on Postgres 17.6.1.165 and currently lists all 51 selected migrations through `20261103022851`. Its security advisor returned 16 informational RLS-enabled/no-policy findings for service-only tables and a warning that leaked-password protection is disabled (observed `2026-11-29T00:23:25.558Z`). Recovery project `uhivjkfpfqtpicyjtmie` is `INACTIVE`. No schema or provider setting changed.
- **GitHub:** Production ruleset `22210122` remains active with strict up-to-date checks, pull requests required, deletion/force-push blocked, and no bypass actors. It requires nine contexts: `backend-security`, `frontend-security`, `secret-scan`, `production-release-source`, `netlify/peso-webapp/deploy-preview`, `container-security`, `reservation-database-security`, `marketing-build`, and `netlify/peso-marketing/deploy-preview`. There are no open PRs. The Public Beta Budget Guardrail schedule at `46198304080` and Geography Refresh schedule at `46144463911` both skipped; live monitoring and geography refresh are not proven active.
- **Gate 8/9 workflow configuration review:** At the current branch, `.github/workflows/public-beta-geography.yml` runs only when repository variable `PESO_PUBLIC_BETA_GEO_REFRESH_ENABLED` is `true`, and uses protected environment `public-beta-geography` with secret `PESO_GEO_DATABASE_URL`. `.github/workflows/public-beta-budget.yml` similarly requires `PESO_PUBLIC_BETA_BUDGET_MONITOR_ENABLED == 'true'`, uses protected environment `public-beta-budget`, and reads the six billing, service-role, and email secrets named in that workflow. November 18 GitHub metadata listed neither enable variable nor either protected environment; the scheduled runs skipped. Therefore the current workflow guardrails explain the skips, while the exact live secret bindings, recipients, and end-to-end hosted acceptance remain unverified. Any enablement and first real run must follow the separate activation approval and runbook.

## Live gate status

| Gate | Status | Current evidence and remaining requirement |
| --- | --- | --- |
| 1. Freeze candidate | Passed for code checkpoint `a4effcc7`; final protected-release source remains open | Refreshed `origin/main`, clean release branch, source checks and candidate CI passed. PR-specific production-source and preview checks must bind to the final release SHA. |
| 2. Security and offline runtime | Passed for code checkpoint `a4effcc7` | Candidate CI built/scanned the image and passed its isolated non-root offline runtime check; root/web/Python audits and secret scan passed. Bind the final production artifact at Gates 10–11. |
| 3. Credential history | Blocked | Candidate secret scan passed. Remaining credential retirement/rotation and deployed-consumer verification are not proven; the November 16 GitHub Support disposition applies only to the retired New Relic key. |
| 4. Staging authentication | Open | Staging database is healthy/current, but both staging Render services are suspended on `1f6cf65e`; current candidate browser/native acceptance is absent. The prior one-window staging deployment approval was consumed. |
| 5. Hosted recovery | Passed for November 6 snapshot scope; target inactive | Preserve prior isolated restore and byte-recovery evidence. The recovery project is now inactive; any new rehearsal needs fresh target validation and its own approval. |
| 6. Fresh recovery point | Open | A new writer freeze, export, complete Storage inventory/byte verification, protected off-machine copy, and cutover restore point remain required. |
| 7. Production migrations | Open / blocked on read access | Production project is healthy, but current migration enumeration failed authentication. Re-establish verified read access, review the exact dry run, then obtain separate approval before applying. No production migration was applied. |
| 8. US-IP signup | Open | Latest scheduled geography refresh skipped. Hosted refresh, trusted-proxy and IPv4/IPv6 failure behavior, and signup tests remain unverified. |
| 9. Guardrails and monitoring | Open | Local/CI stop and retry checks pass, but scheduled budget monitoring skipped. Hosted spend/quota collection, intake stop/drain, email delivery, and private-media cleanup acceptance remain open. |
| 10. Render cutover | Open | Existing services are suspended; staging is on an older SHA and no fresh production pair exists. Current cost quote, approved creation, production credentials, readiness, and long-clip evidence remain required. |
| 11. Private Web App | Blocked | The current private deploy is a “Beta coming soon” landing page, with no release environment variables, app route, production domain, or completed combined binding. The production domain remains on the old private project. |
| 12. End-to-end acceptance | Blocked on private-media and staging prerequisites | No current candidate two-owner flow through upload, analysis, playback, save, export, deletion, recovery, owner isolation, mobile, and expired sessions is recorded. |
| 13. Protected release | Open | Ruleset remains active, but no main-to-production PR exists; the candidate's production-source job was skipped on the main push and preview contexts have not run on a release PR. |
| 14. Public launch | Blocked | Mandatory gates, final cost/rollback packet, and Nathan's separate action-time public-exposure approval remain outstanding. Public smoke tests and first-cycle monitoring handoff must follow exposure. |

No hosted settings, credentials, database schema, Render service state, domain assignment, deployment visibility, or public exposure changed in this checkpoint. The first-cycle monitoring handoff has not begun.
