# Peso private API pilot | December 20, 2026

Decision: **not ready for hosted rehearsal or release**. Keep PR #60 draft. The public Web Beta is a separate release.

Candidate: `3bba28c65c3f4968dc1c45100aeb651db56f4c03`; production: `d92dfea5334d338cf7af842f0d1b3672ca3d1cc9`. Both refs were independently read on Dec 20. PR #60 is open/draft and targets production. GitHub's enforced ruleset lists nine required checks, including both Netlify preview checks and production-release-source; it requires zero reviewer approvals. Clean/mergeable is not release approval.

| Gate | Owner / target | Source and date | Result | Dependency / next action / approval |
| --- | --- | --- | --- | --- |
| Exact source and runtime policy | Orchestrator; GitHub main | Dec 20; main, PR #60, Security 50530819745 and Render 50530825125 | Backend, frontend, secrets, container, reservations and Render Blueprint/runtime passed. Post-merge production-release-source skipped. | No release approval; budget runs skipped, and no staging migration run proved. |
| Local health-only API | Orchestrator; isolated checkout of reviewed SHA | Dec 20; 14 preflight, 9 Blueprint policy and 2 actual localhost Uvicorn TLS tests | 25 passed. Does not verify hosted identity, device restrictions, live TLS or live readiness. | Provisioning and private ingress each require separate approval. |
| Staging migration preview | Orchestrator and Nathan; staging only | Dec 20; 8 preview and 7 synthetic ledger checks, reviewed SHA plus local 344699ab | 15 passed offline; no live ledger result. Shared student owner credential is not proof of a least-privilege read-only role; do not dispatch. | Dedicated protected scope and real staging-reader grants, reviewed psql provenance and separate dispatch approval. Do not change the shared Azure workflow environment. |
| Upload cutoff and completion | Orchestrator and Nathan; staging only, separate synthetic fixture | Dec 20 checks on 61e0242d and 97e45967; Dec 19 dashboard history | Local validators pass; live cutoff and cleanup unverified. Last observed Supabase staging Healthy; Render staging API suspended. Neither proves a safe fixture. | Read-only inventory approval below. An actual upload test requires a separate decision and must never use production or tenant data. |
| Recovery and compatibility | Nathan and orchestrator; production recovery | Historical dashboard showed no provider backup; current recovery location is user-reported | No independent restore or compatibility proof, no maintenance window. | Owner decision on isolated restore target, authority and recovery tolerance; independently verify encrypted off-device recovery and rollback before production mutation. |
| Ingress, controls, budget | Nathan and orchestrator; private production only | Historical Cloudflare/Render status and scheduled CI checks | No verified live private service, device denial, costs or budget enforcement. | Separately review credentials, exact private endpoint, access, monitored cost and rollback. No public hostname or worker. |

## Recommended next approval: staging inventory only

One read-only dashboard pass, up to **15 minutes**, **$0 added spend**. Verify on staging only whether a disposable Storage fixture, narrowly scoped test actors and a compatible legacy completion path already exist; review quota and the holding state. Do not inspect tenant data or secret values or create anything. No health/API probes, SQL, workflow dispatch, uploads, service resume, or production. Stop on sign-in, wrong target, unclear isolation, possible cost, or expiry. No settings change and no rollback needed. If no safe fixture is visible, report missing prerequisites instead of running a test.

The future drain rehearsal must prove both a paused, server-accepted upload and an already stored but unregistered clip can complete registration exactly once after a separate cutoff denies new work. Prove a fresh upload after restoration and verify cleanup independently. A staging rehearsal is not a production drain. The original legacy path must remain available for accepted production work until its separate drain is complete.

## Reproduce offline

```sh
python3 -B -m unittest discover -s scripts -p test_staging_migration_preview.py
python3 -B -m unittest discover -s scripts -p test_private_api_release_preflight.py
node --test scripts/render-beta-blueprint-policy.test.js
"$BACKEND_PYTHON" -IB scripts/test_private_api_loopback.py
git diff --check
```
Run in a clean checkout of the full SHA above; use the existing matching backend environment and workspace Node dependencies. No hosted credentials or provider calls. Tests of the drain and ledger prototypes are separate because they are not on main.

## Local review increment (Dec 20)

The review branch adds the inactive staging-reader contract and a v2 drain evidence validator. No enabled workflow changed. The readback prototype accepts synthetic observations only and reports a 52-row match without claiming a hosted readback or a migration dry run. The v2 drain validator requires the two linked legacy registrations and a fresh, independently observed write after restoration; v1 remains readable but is insufficient for the rehearsal.

On this isolated checkout: 174 focused tests passed (115 backend route/config/queue tests, 14 pilot preflight, 2 Uvicorn TLS loopback, 9 Blueprint policy, 18 staging preview/ledger/policy, 16 drain). The reservation suite initially could not create temporary fixtures in the read-only shell; all 19 passed with isolated temporary-file access. Another 12 recovery tests passed on earlier local commit `97e45967`; these are not live results. Use installed backend and Node dependencies for local reproduction; only hosted CI represents the reviewed Linux image.

```sh
python3 -B -m unittest discover -s scripts -p 'test_staging*.py'
python3 -B -m unittest discover -s scripts -p test_check_staging_drain_matrix.py
```
