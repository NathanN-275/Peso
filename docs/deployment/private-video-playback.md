# Private video playback

Source preparation only. All private-media flags remain off. This does not enable
hosted media or complete the launch gates.

Remote analysis review and Saved Lift playback now use `useVideoPlayback`.
Native and web review routes fetch analysis metadata first and leave byte-session
issuance to the mounted reader. Failure to load a clip leaves the review metadata
and Save/Discard actions available. Upload review retains a device-local source;
private mode accepts only file/content/blob sources there, and a local source is
bound to the accepted session and media epoch at first observation.

When enabled, the issuer sends the captured account Bearer only to the configured
public HTTPS backend's fixed media-session POST. It validates the complete bounded
response, exact resource and asset URL map, canonical media credential and expiry.
Browser transport uses the verified session namespace, credentials include,
no-store and keepalive false; the response must contain all six existing video
assets and no JavaScript media credential. Native transport requests playback only,
uses the media-grant header for video bytes and explicitly disables Expo caching.
No query credential, provider URL, account-Bearer byte request or raw fallback is
supported. The old client playback-URL adapters reject calls in private mode.

Issuance has a 30-second header/body deadline independent of whether the transport
honors abort, an 8192-byte JSON bound and session/epoch/backend checks before and
after asynchronous work. Session release aborts pending issuers. Retained source
leases independently reject use after expiry or a context change. Local abort does
not prove physical cookie erasure or browser/network drain.

Each opened remote clip permits one automatic renewal, triggered by expiry or a
player error. Subsequent failure or expiry requires Retry playback. Issuance
failures immediately offer Retry; there is no background retry loop or persisted
credential cache. Native source replacements are serialized per player; release
waits for an in-flight replacement and its final clear before acknowledging. A
failed decoder clear blocks acknowledgement. Unmount retains the release callback
until an unfinished replacement and its queued clear have settled. Ordinary component cleanup remains
best effort because Expo owns final player disposal on unmount.

Both actual web video elements use crossOrigin use-credentials before a private
source is attached. The HTML Saved Lift player remounts for a new lease even when
the cookie URL is unchanged. Review's Expo player uses explicit serialized source
replacement for that same case. Renewal pauses playback and attempts to retain
its position without resetting review forms or overlays. Real player event timing,
seek restoration and cache behavior still need device/browser acceptance.

## Verification and limits

Deterministic tests execute the actual Peso issuer, React hook and player-lifecycle
modules with synthetic transport/player/React scheduling. They do not import or
probe an Auth SDK, contact providers, establish actual CORS/Secure/SameSite cookie
behavior, or establish native decoder/HTTP-cache absence. TypeScript and a local
synthetic combined build are separate checks. No installed dependency was changed.
The current Expo documentation is SDK58; the repository remains on installed
expo-video57.0.2, whose source and types were checked directly for headers,
useCaching, crossOrigin forwarding and explicit replacement behavior.

Primary references checked November 3, 2026:

- [Expo Video](https://docs.expo.dev/versions/latest/sdk/video/)
- [HTML media CORS setting](https://html.spec.whatwg.org/multipage/media.html#attr-media-crossorigin)

Thumbnail consumers now use the bounded memory reader described in
[private-video-thumbnails.md](private-video-thumbnails.md). Analyzed exports and
archive downloads still need their actual consumer/issuer migrations and bounded
download contract. Old server URL issuers
and historical capabilities still need retirement. Same-site custom application
and API origins, hosted SQL/provider policy, two-owner current-browser/native
acceptance, deletion/orphan/backup settlement and all other launch gates remain
required. The historical avatar normalizer failure remains unexplained.

## Recovery publication boundary

A changed video must be restored to a **new immutable object path**, not
overwritten at the current key. Verify the restored object before atomically
publishing the selected playback pointer. The reader uses `playback_path`,
then `storage_path`, then `original_storage_path`. A source-only update
does not replace a still-selected derivative; replace or clear stale
higher-priority pointers in the same publication transaction. Check both
the ledger and the issued revision after recovery and rollback.
A browser playback revision derived from the
resolved object path is a cache identity, not a media credential or a content
digest. Reusing or overwriting a path, including reusing a path from a prior
publication during rollback, defeats the revision contract. Roll back to
known-good bytes on a newly verified immutable path. Never accept a revision
chosen by an untrusted client as authorization or a Storage locator.

Ship the revised browser issuer, reader, and strict web parser as one reviewed
release. Do not serve mismatched versions. If private media is already
active, contain browser ingress before any split deploy or rollback, then
restore only the matched pair or continue holding it private. Turning the
backend feature flag off can restore legacy signed playback routes; it is not
a fail-closed ingress control. For this source-only change, do not change the
existing disabled setting or run any hosted deployment. The old browser
playback URL must not silently recover by reading the unversioned path. Do not modify cookie scope, thumbnail/export/download
paths, native transport, or the health-only pilot for this change. Approval
to merge source does not enable private media. The exact normal first read
with a warmed player, restoration bytes, browser Cache/Range behavior and
wrong-owner denial remain explicit acceptance checks with the real provider.

### Local versioned playback regression

The browser video issuer returns a canonical, opaque playback revision under
the existing resource cookie path. The web issuer checks that exact URL form;
the read route verifies the live grant and recomputes the revision from the
current owner-scoped path before requesting Storage. Open/Range requests for
an old revision fail closed. Other media URL forms are unchanged.

On the integrated local backend and web code, **154 backend and 38 frontend
tests passed**, including health, route, stream, thumbnail and unchanged native
paths. TypeScript and offline browser fixture syntax also passed. The initial
integrated test invocation included a nonexistent test module; replacing it
with the actual health suite produced the passing result.

Chrome played the restored 640×360 fixture on its first normal open with the
same account, session and logical video after warming a different 320×240
clip. The old revision was denied, new Range returned 206, the response
remained private/no-store, and a second account and a cookie-free read were
denied. These used the actual integrated route and resolver, a local test page,
and synthetic database/Storage transport. Safari on localhost HTTP issued the
session but did not send the production `Secure` cookie; its first Range
returned 401. A repeat with a different **fixture-only** cookie (no `Secure`
on local HTTP) passed the same Safari decoder, Range, old revision, and
wrong-owner checks. Production cookie behavior was not weakened or verified
by that Safari diagnostic. Protected same-site HTTPS, real Auth and Storage,
immutable recovery publication and browser acceptance remain release gates.
