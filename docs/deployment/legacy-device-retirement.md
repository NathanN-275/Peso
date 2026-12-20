# Owner-controlled legacy device retirement

Nathan confirmed that the old app is installed only on devices he controls. The device list, actual build identifiers, distribution source, and in-flight transfers are not yet verified. This reduces coordination; it does not authorize a device change or production cutoff.

## Before replacing the first build

1. Inventory each device or emulator that can run the old client: a short local label, platform, installed build, and install source. Include offline/spare devices; no serial numbers, account IDs or tokens. A device stays **unverified** until actively checked.
2. Ask the owner to preserve the original recordings. Let any current old-client upload finish before closing the app. Independently reconcile pending or ambiguous clips against the same owner/path registration and stored bytes before a retry, deletion, uninstall, sign-out or data reset. Keep the matching legacy API available. The [legacy fixture](staging-upload-drain-disposable.md) proved a stored clip could still register, a premature Storage fence could interrupt bytes, and duplicate old registration does not replay success.
3. Bind the replacement to an exact reviewed commit and sign using the existing app identity and signing lineage. Verify installed metadata instead of assuming repository defaults are what shipped. Use a verified in-place update if available; do not uninstall/reinstall to resolve a mismatch. No OTA channel or update runtime is proved by the checked release configuration. Any hosted build, upload, account, or profile change needs its own approval.

## Prove the new path one device at a time

Desktop source review at `3bba28c65c3f4968dc1c45100aeb651db56f4c03` found a shared video submission path for iOS and Android: reserve, PUT to the returned URL, then complete. Platform-specific media preparation remains, including native compression. The source and 21 local policy tests passed; that is not physical-device evidence.

- Start with one approved device using only synthetic footage and an approved, isolated upload-capable reservation API. Pin both the backend URL and Supabase project, verify the signer and installed build, and keep the legacy route available during proof. Do not point the app at the health-only private pilot or open upload routes there.
- Verify native sign-in, camera/gallery permissions and, if used, local compression. Observe POST reservation, PUT content and POST complete on that build. Independently match the stored bytes to the actual uploaded input (which may be compressed), confirm exactly one video, and verify no direct client writes to the old Storage path. Prove upload failure leaves the original recording intact.
- Stop on wrong backend, session/identity mismatch, missing original, ambiguous registration or any install that needs data cleared. Preserve the current install/data and fall back to the still-running legacy service if the approved in-place rollback is unavailable; do not assume a package downgrade is safe. Record each successful device and handle remaining devices one at a time. For a retired device that cannot be updated, verify that the old installation cannot run and that outstanding work has settled before counting it as retired.
- Client retirement is only one required condition. Before a separately approved cutoff, independently reconcile outstanding direct uploads, signed/TUS/S3 or privileged paths and finalizers. No recent logs or a user statement alone does not prove terminal work. Recovery and private ingress still have separate approvals. Keep `#60` draft.

## First decision

Ask Nathan for count and platform of installed apps only. No device access, build, sign-in, or deployment is part of this inventory. Use that list to propose an exact first-device rehearsal when a suitable reservation target is available.
