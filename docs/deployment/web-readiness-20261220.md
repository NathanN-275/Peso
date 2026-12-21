# December 20 release readiness and browser smoke

- Private production API pilot: approximately **55% ready** based on available evidence. Code, exact-SHA CI and local API/Storage checks are materially ahead of production recovery, private network proof and hosted rollout.
- Public Web Beta: approximately **40% ready** (rough 35–45% range), by evidence across the 14 launch gates. These are readiness estimates, not time predictions or approvals. No new production rollout was performed.

## Candidate and checks

Exact main: `af79dbd6e0232ca67107377a92676f2e60981aaa` (#75); three docs-only changes relative to the functionally tested `3bba28c6`. GitHub readback: Security Checks run 50694571128 and Render validation 50694571176 succeeded; budget guardrail 50694876597 was skipped, not evidence of live monitoring. #60 remains open, draft, and cleanly mergeable; do not merge. No provider dashboard or credentials were touched.

## Browser results

Built marketing (32 files) and an Expo web export offline from a clean archive of the exact revision. Dummy endpoints were `.invalid`; no sign-in was attempted. Served the artifacts on 127.0.0.1 and used fresh browser profiles with non-local page requests denied. All four combinations passed: Chromium and WebKit, 1280×900 desktop and 390×844 mobile width, with reduced motion. Verified that marketing loads a local font; the keyboard skip link becomes visible and Enter changes the fragment to `#main-content`; and the login and signup shells render and survive reload. Tab was used in Chromium and Option+Tab in WebKit; the test waits until focus styling is visibly settled. An immediate-read variant falsely reported an offscreen link before WebKit repainted. No application source change was needed.

This was an offline export and a shell/accessibility smoke, **not** protected Netlify preview acceptance, real login/signup/Turnstile, browser upload, real staging, visual screenshot comparison, or public exposure. Local browser UI acceptance should continue independently from identifying/retiring the old simulator install. No new simulator build is needed for the web release.

## Gates to close

- Private production pilot: prove legacy drain and fresh restorable recovery; verify live migration list, restore compatibility and exact private ingress/origin isolation. Keep the API-only pilot separate from upload/worker readiness and use separate action approvals.
- Public Web Beta: run browser upload and two-owner flows against an isolated reservation target, then approved hosted Auth and worker acceptance, geography/signup, real alert delivery, protected Netlify artifact binding and release checks, plus launch sign-off and monitoring.
