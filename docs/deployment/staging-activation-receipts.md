# Private staging: bounded compute window receipts

This is an offline consistency check, not a provider adapter or permission to
start anything. Its narrow scope is the dedicated staging API and analysis
worker, with the website remaining on its **existing protected holding page**.
It neither proves nor enables a working upload. An actual upload/analysis trial
requires separately agreed fixture, identity, retention, isolation and cleanup
scope. The public/private-media flags in the tracked web binding remain off.
Do not apply production migrations, repoint production credentials, swap the web
deploy, enable public registration or change the holding site to make this pass.

## Health-only API rehearsal

Use a separate window with `"scope": "api-only"` for this rehearsal. The
default two-service procedure below remains for a separately approved pair.
The API-only plan is disabled until a reviewed full commit is independently
pinned in `REVIEWED_REHEARSAL_SHA`. Separately record the verified recovery
API's original `(source_sha, deploy_id)` tuple in `REVIEWED_API_RECOVERY`
only after checking its image identity, retained availability, isolated startup
and effective rollback settings. Both pins start unset. Matching plan and
receipt values alone cannot establish either pin. A replacement deployment
must still prove lineage to that original ID. Keep the worker suspended
with its original deployment, source, settings and
command throughout. Verify the API command below in all three observations.

```text
python -m uvicorn app.staging_origin:create_staging_rehearsal --factory --host 0.0.0.0 --port 10000 --no-proxy-headers
```

Keep the closed flags in the service table. The factory mounts only two GET
paths. Platform liveness at /health without Origin is intentionally shallow.
Check owner access and negative cases against /health/ready. Readiness checks
schema with HEAD and reads only the admission switch. No product requests,
worker startup or site publication belong in this window.

The API-only running receipt also requires two runtime observations.
For `foreign_origin_denied`, confirm that a foreign browser Origin on
GET /health/ready is denied. For `owner_product_routes_denied`, use an
owner-authenticated GET /openapi.json and require the rehearsal guard's
403 response. Do not send mutation requests, uploads or user record queries.

### Isolated rehearsal build

Use `python -IB scripts/check_rehearsal_package.py` with the backend Python
to boot from only the seven application files in `Dockerfile.rehearsal`.
The package omits product routes, worker code, analysis models and the job
repository. The read-only query helper is shared with the normal repository.
Synthetic owner and wrong-owner tokens exercise the real guard. An in-memory
transport verifies four schema HEAD requests and one GET of the admission row.
An open gate must yield 503 while liveness continues to return 200.

CI uses `python3 -IB scripts/check_rehearsal_package.py --context` to write
a compressed tar archive to standard output. Only the seven application
files, requirements, Dockerfile and ignore rules enter the build. CI passes
the archive to Docker on standard input. Missing or linked inputs fail
before any archive bytes are written.

The proposed CI steps build without pushing, check the image user, working
directory and command, run the smoke test with Docker networking disabled,
and scan the image. Require an actual passing image run before considering
this artifact for recovery. The local source test cannot prove the Linux
dependencies, registry retention, image identity or effective provider settings.

The shared configuration still requires a staging service key and cleanup
token. The SDK credential can have broader permissions than the read-only
probe uses. Verify isolation independently. Never include secrets in the build
context, verification logs or receipts. The existing Render Blueprint still
targets the product image. This recipe does not alter or resume that service.

For each receipt include five additional literal true proofs backed by
independent evidence. Record `owner_mfa_verified`, `accepted_work_preserved`,
`worker_continuously_suspended`, `no_retained_image_started` and `geo_current`.
Reserve at least 500 cents inside the strict monthly limit. Do not resume the
old deployment at 3fde3b4a. It lacks the staging factory. A compatible recovery
artifact and a provider procedure that keeps the old build stopped are required.
The checker cannot establish those facts from the SHA alone.

For both scopes, record Render’s effective `serviceDetails.healthCheckPath`
in `services.api.health_check_path` at every phase. Read it from the service
independently of the Blueprint. If it differs from `/health`, hold activation
and review the configuration change separately. An anonymous platform probe
of `/health/ready` receives 403. Keep that route owner-only.

## Before asking for a two-service window

1. Independently establish the target reviewed full source SHA for the dedicated
   staging pair. A branch name, last successful deploy, or a health-only factory
   without the application and worker routes is not the candidate. Confirm the
   provider can select that SHA without briefly serving the old app or consuming
   old jobs; establish a deny-by-default boundary before starting compute.
2. Get fresh signed-in readbacks of both staging service IDs, their individual
   retained deploy IDs and SHAs, suspension and auto-deploy off. Verify there
   is no independent Blueprint synchronization or build hook that can deploy
   behind this control. Before resume, obtain a fresh staging-only aggregate
   readback of all active analysis jobs: `queued`, `processing`, and
   `retry_wait` must each be zero, including retries not yet due. The
   worker recovers expired leases immediately and polls independently of the
   API's intake flag. Verify all analysis producers sharing this staging DB
   are fenced for the entire compute-only window, including any Student or
   direct producer. Closing the tested API alone is insufficient. A snapshot
   of zero and a flag in a Blueprint are not proof of a sustained fence.
   Do not cancel old jobs or change other services to make this check pass.
   Capture the dedicated Netlify site and *original*
   holding deploy. Verify it is still selectable, private and compatible:
   Nathan can see it, anonymous viewers cannot see content on custom, default
   or immutable deploy hostnames, and no automatic web publish can change it.
   Check these against the [holding checkpoint](dedicated-staging-preflight-20261116.md).
   Do not infer today's state from the November checkpoint.
3. Under separate read-only authority, independently verify every effective
   project binding (including inherited environment and secret groups) for
   Auth, DB, Storage and worker/queue; verify no production credential or route
   is accessible. URL equality and masked secret names are **not** identity
   evidence. Preserve source/owner/timestamp in an independent append-only
   audit record. Establish that staging work leaves existing data and all
   production resources untouched; inventory permitted synthetic additions and
   separately authorized, scoped cleanup. Do not put raw secrets, logs, account
   identities, clip URLs or any token into either checker input.
4. Review the effective API access policy for the custom host, provider host
   and other ingress. Check owner access and anonymous/other-owner denial on
   protected endpoints *after* activation; CORS or a public 503/health response
   is not private-route authorization. Establish private ingress *before* any
   sensitive traffic if network-level privacy is required. A suspended service
   has no runtime results: record null, not fictional successful probes.
5. Collect current UTC-month actual **and full-month projected** charges for
   Render, Netlify and Supabase separately. Add taxes, recurring charges and
   every other provider (e.g., Cloudflare and Azure) not already included.
   Unknown cost, taxes or scope blocks. Establish the incremental worst-case
   spend for the exact window *including shutdown, usage and tax*, a positive
   contingency reserve and an enforceable ceiling. Have a named operator and
   independent stop timer/containment plan. The checker cannot meter, limit or
   stop spending. Price estimates or one invoice aren't a complete forecast.
6. Show Nathan the verified evidence, exact SHAs/IDs, bounded actions, risks,
   fallback, incremental ceiling, reserve and UTC start/end/duration. Obtain
   **new, specific approval outside this tool**; an entered JSON file, fixture,
   old approval or consistency result is not consent. Keep the source approval
   and reviewed window/baseline independently under the owner's control.

## Inputs and phases

Use `scripts/test_check_staging_activation.py:fixture` as the executable shape
reference (synthetic dates, IDs and numbers; never submit it as evidence).
Inputs are two private JSON files, at most 64 KiB each; unexpected/duplicate
fields are rejected. Keep them out of Git. The checker outputs only a redacted
summary and uses the system UTC clock. It never fetches a resource.

- **Window**: `source_sha`; `window` tuple (`start_utc`, `end_utc`,
  `duration_minutes`, `ceiling_cents`); `rollback` with `holding_deploy` and
  `api` / `worker` retained `source_sha` and `deploy_id`. Use the actual
  independently reviewed targets, **not** values copied out of a later receipt.
  For both rollback targets, record `pre_deploy_command` from the actual
  target deployment. Use an empty string only after verifying no hook is set.
  Check current service settings independently in each phase. A hook could
  change data before the API or worker starts. For `rollback.api`, also verify
  the target’s `docker_command` for the selected scope and `health_check_path`
  of `/health`. Unknown settings block activation. [Render rollback behavior](https://render.com/docs/rollbacks)
  makes the target configuration relevant even if the saved service was edited.
  Verify the target image independently includes the selected factory. An
  unrecognized source alone cannot establish compatibility.
- **Readback**: `phase`, `observed_utc`, independently selected `target_sha`
  and `window`, `web` (site ID, origin, deploy ID), `api_origin`, both
  `services` (ID, project URL and credential-project reference, auto-deploy
  boolean, state, source, deployment ID and settings below), `queue`, `proofs`, `budget`,
  `runtime`. Every held/running/restored readback includes fresh integer
  counts for the three active states and literal `all_producers_fenced: true`
  backed by independent evidence up to that observation. Terminal job history
  need not be empty. This compute-only contract does **not** cover a window
  that admits a test clip; never report fake zeroes for real fixture work.
  The proof fields must be literal booleans backed by the checks above.
  Each held, running and restored record in **both** scopes needs two distinct
  operator observations: `blueprint_sync_fenced` (independent Blueprint sync
  cannot deploy either scoped service) and `deploy_hooks_fenced` (no build
  hook can trigger a deploy of either service outside this window’s controls).
  These are conclusions backed by independent evidence, not Render API field
  names. Record timestamp, source and scope privately; never record hook URLs
  or tokens. Per-service auto-deploy off, web publishing off, and an empty
  pre-deploy command do not establish either fact. If either is false or
  unknown, hold. Historical receipts missing these proofs remain historical;
  do not backfill them from today's observations or use them as predecessors
  for a new window.
  Use the **old retained** deploy IDs in the held state. Do not invent future
  deploy IDs. Window forecasts use integer USD cents; all-in uses the *full
  approved ceiling*, even if the incremental upper bound is lower. At $50
  projected the existing repo guardrail stops new uploads, hence $50 is not a
  passing bound. No cross-calendar-month window.
- Gather all operational facts within 15 minutes, and all billing samples
  within the shared budget policy's 24-hour limit. Use a single conservative
  observation time; individually recheck reused facts. Start the held check
  inside the approved window, before any mutation. Reserve more than ten
  minutes for containment and graceful shutdown; use more if operations need it.

### Required service settings in all three phases

For API-only windows substitute the rehearsal command above for the API
command in this table. The product command applies only to a paired window.

Read the effective settings independently for each service. A blank API
override blocks the held check. Never copy expected values into a receipt
without a provider readback. An old image may lack the staging factory.
Resolve that risk before resuming either service.

| Field | API | Worker |
| --- | --- | --- |
| `pre_deploy_command` | `""` | `""` |
| `health_check_path` | `/health` | omit this field |
| `docker_command` | `python -m uvicorn app.staging_origin:create_staging_api --factory --host 0.0.0.0 --port 10000 --no-proxy-headers` | `python -m app.jobs.analysis_worker` |
| `upload_reservations_enabled` | false | true |
| `analysis_intake_enabled` | false | false |
| `private_media_enabled` | false | false |

Use JSON booleans. The worker requires the reservation flag for readiness.
It can still poll the queue. Check [verified reservations](../staging-reservation-triage.md)
before any later intake window.

From repository root:

```sh
python3 -B scripts/check_staging_activation.py WINDOW.json HELD.json
python3 -B scripts/check_staging_activation.py WINDOW.json RUNNING.json --held HELD.json
python3 -B scripts/check_staging_activation.py WINDOW.json RESTORED.json --held HELD.json --running RUNNING.json
```

Keep the held and running originals with independent provenance in the
append-only record. Record observations in strictly increasing UTC seconds.
For each service that ran, the new deployment must differ from the baseline.
Restoration rejects either running deployment ID for any service that ran,
even if both builds used the same source. An API-only worker stays suspended
on its original ID. Running requires each active service at the approved SHA plus authenticated owner access and negative checks, including
direct ingress. Restored requires the original retained artifacts,
auto-deploy off, suspension and original web holding deploy **before** the
deadline. If rollback creates a new deploy ID, supply the provider's actual
new ID and the original source SHA. The changed service also requires
`rollback_lineage`: the exact original `target_deploy_id` and independent
positive evidence for `provider_artifact_identity_matched` and
`effective_settings_restored`. Matching source SHA alone cannot establish a
rolled-back artifact. Without provider lineage, stop short of claiming restoration. Do not deploy twice or widen permissions just to obtain a pass.

On any discrepancy, stop admitting fixtures; follow the already approved
containment plan, reconcile any accepted work and stop worker then API by the
deadline. A checker failure is **never** a reason to delay shutdown. If past
deadline, contain and record a late incident rather than backdating a receipt.

This tool does not authenticate the input files, attest effective credentials,
verify artifact contents or TLS, observe live role checks, prove an append-only
store, check individual usage meters, validate rollback compatibility, authorize
cleanup, validate private media, or exercise the real upload, queue or analysis
path. Confirm all of those independently at the appropriate gate.
