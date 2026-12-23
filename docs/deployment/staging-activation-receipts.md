# Private staging: bounded compute window receipts

This is an offline consistency check, not a provider adapter or permission to
start anything. Its narrow scope is the dedicated staging API and analysis
worker, with the website remaining on its **existing protected holding page**.
It neither proves nor enables a working upload. An actual upload/analysis trial
requires separately agreed fixture, identity, retention, isolation and cleanup
scope. The public/private-media flags in the tracked web binding remain off.
Do not apply production migrations, repoint production credentials, swap the web
deploy, enable public registration or change the holding site to make this pass.

## Before asking for a window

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

Read the effective settings independently for each service. A blank API
override blocks the held check. Never copy expected values into a receipt
without a provider readback. An old image may lack the staging factory.
Resolve that risk before resuming either service.

| Field | API | Worker |
| --- | --- | --- |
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
python3 -B scripts/check_staging_activation.py WINDOW.json RESTORED.json --held HELD.json
```

Keep the original held receipt unmodified in the append-only record with its
independent provenance. Running requires both actual provider deployment IDs at
the approved SHA plus authenticated owner access and negative checks, including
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
