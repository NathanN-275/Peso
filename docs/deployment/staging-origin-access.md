# Staging product API origin access

Source review only. Do not auto-sync a Blueprint, resume an old deployment,
or copy these settings into the production health pilot or a worker.

The exact staging web service must run
`app.staging_origin:create_staging_api --factory`. Its ordinary Docker default
is **not** the guarded entry point. Keep the staging API and worker suspended
until this override, the approved SHA, and the stage-only Supabase bindings are
independently read back. Factory startup fails with missing Access configuration,
the wrong staging database or environment, or a non-exact web CORS origin.

The general entry point refuses to load if the dedicated Render service name,
the staging web CORS origin, or any staging Access variable is present.
This protects against a missing Docker command; it does **not** configure the
right command or prove the provider is using the reviewed image. The legacy
Student service shares the database project, so project identity alone is not
an entry-point selector.

Set the API-only issuer, audience and owner identity from the approved Cloudflare
Access application. Allow only the owner with MFA. Follow Cloudflare's
[origin verification](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/)
and [CORS](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/cors/)
configuration: keep the host proxied with verified HTTPS to the origin; respond
to the exact staging browser preflight at the edge rather than forwarding
anonymous OPTIONS; do not cache authenticated responses. No client service token,
Access bypass policy, or role change is needed. The origin pins the issuer and
audience and verifies the signed application identity, in addition to ordinary
Peso authorization. Disable the default Render hostname under separate approval
once the custom route is ready. Origin application-layer checks are not a
substitute for a private network if no public origin listener is required.

Render probes only shallow GET /health, regardless of its probe Host. This route
does not use stage credentials and is not a readiness or privacy check. Check
protected GET /health/ready separately, and verify API intake and the durable
admission state separately before any fixture use. In this initial staging
specimen, uploads, media and new analysis intake are off. Do not start the worker
until an approved test window and verified empty pre-existing queue.

Acceptance on exact stage SHA: unauthorized product paths and the direct host
do not reach the product API; only the approved account/device works; ordinary
HTTPS, edge OPTIONS, Peso Auth, Secure media cookies, and real upload in Chrome
and Safari each work in the approved fixture phase. Do not use an unguarded old
API as rollback: close intake, restore the protected holding page, and suspend
the staging pair.
