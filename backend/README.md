# Peso Backend

FastAPI backend for Peso, a mobile-first lifting analysis app.

The backend receives uploaded workout videos, runs the analysis pipeline, creates playback assets, and stores structured results for the mobile app to display.

## What this backend does

The backend handles the server-side video analysis flow for Peso.

At a high level, it:

* authenticates requests with Supabase JWT bearer tokens
* validates that users own the videos they are analyzing
* downloads uploaded videos from Supabase Storage
* runs pose estimation and barbell tracking
* segments squat repetitions
* computes squat-specific movement metrics
* creates analyzed playback assets
* creates saved-video thumbnails
* stores analysis results back in Supabase
* supports saving, discarding, and cleaning up uploaded videos

## Current analysis scope

The current implementation is focused on squat analysis.

Side-view squat videos receive the richest analysis. Other exercise or camera-view combinations may still return a limited result so the app can explain the constraint clearly instead of failing silently.

Current squat analysis includes:

* rep segmentation
* depth scoring
* torso angle tracking
* velocity statistics during each rep
* pose coverage diagnostics
* body visibility checks
* camera-angle quality checks
* coaching feedback
* analyzed playback generation

If pose detection fails completely, the result includes diagnostics explaining that no pose was detected.

## Requirements

* Python 3.11 or newer
* FFmpeg with `libx264` available on `PATH`
* Supabase project
* Supabase Storage bucket for uploaded videos
* `videos` table for video metadata
* `analysis_results` table for analysis output

FFmpeg is required for analyzed video exports and compressed saved-video playback assets.

## Environment variables

Required variables:

```bash
SUPABASE_URL=
SUPABASE_SERVICE_ROLE_KEY=
```

Optional variables:

```bash
BACKEND_ENV=development
VIDEO_BUCKET=videos
CLEANUP_JOB_TOKEN=replace-with-random-cleanup-secret
BACKEND_ALLOW_UNAUTHENTICATED_DEV_CLEANUP=false
BACKEND_EXPOSE_STORAGE_QUOTA_DETAILS=false
MAX_USER_IN_PROGRESS_VIDEOS=3
MAX_USER_UPLOADS_PER_HOUR=20
MAX_VIDEO_DURATION_MS=300000
SIGNED_URL_TTL_SECONDS=300
STORAGE_DOWNLOAD_SIGNED_URL_TTL_SECONDS=120
SUPABASE_HTTP_MAX_CONNECTIONS=20
SUPABASE_HTTP_MAX_KEEPALIVE_CONNECTIONS=10
SUPABASE_HTTP_KEEPALIVE_EXPIRY_SECONDS=30
SUPABASE_POSTGREST_TIMEOUT_SECONDS=30
SUPABASE_STORAGE_TIMEOUT_SECONDS=60
FFMPEG_TIMEOUT_SECONDS=120
MAX_GLOBAL_VIDEO_WORKERS=2
ANALYSIS_WORKER_LEASE_SECONDS=3600
ANALYSIS_WORKER_POLL_SECONDS=2
ANALYSIS_WORKER_RECOVERY_SECONDS=60
ANALYSIS_NORMAL_TIMEOUT_SECONDS=180
ANALYSIS_MAX_TIMEOUT_SECONDS=600
ANALYSIS_LONG_CLIP_TIMEOUT_MULTIPLIER=3
EXPORT_COOLDOWN_SECONDS=30
EXPORT_CACHE_TTL_HOURS=24
MAX_SAVED_LIFT_EXPORT_BYTES=52428800
ORPHAN_STORAGE_MIN_AGE_HOURS=24
STALE_PROCESSING_HOURS=6
MODEL_VERSION=mediapipe-rtmpose-v2-hip-crease-depth
ANALYSIS_PROFILE_MODE=legacy
ANALYSIS_CANDIDATE_PROFILE=fast_12fps_640px
POSE_TARGET_FPS=18
POSE_MAX_FRAME_DIMENSION=720
POSE_MODEL_COMPLEXITY=2
POSE_MIN_DETECTION_CONFIDENCE=0.6
POSE_MIN_TRACKING_CONFIDENCE=0.6
POSE_BACKEND=hybrid
POSE_FALLBACK_ENABLED=true
POSE_FALLBACK_DEVICE=auto
POSE_FALLBACK_DET_FREQUENCY=3
POSE_FALLBACK_MODE=balanced
POSE_DEBUG_LANDMARK_EXPORT_DIR=
POSE_REPAIR_ENABLED=true
POSE_REPAIR_MAX_GAP_FRAMES=3
POSE_REPAIR_VELOCITY_GAP_FRAMES=2
POSE_REPAIR_RECOVERY_HYSTERESIS_FRAMES=2
SIDE_SQUAT_PREFLIGHT_SAMPLE_COUNT=12
SIDE_SQUAT_PREFLIGHT_MAX_FRAME_DIMENSION=512
SIDE_SQUAT_PREFLIGHT_POSE_VISIBILITY=0.35
SIDE_SQUAT_PREFLIGHT_SIDE_BLOCK=0.42
SIDE_SQUAT_PREFLIGHT_SIDE_WARNING=0.58
SIDE_SQUAT_PREFLIGHT_CHAIN_BLOCK=0.55
SIDE_SQUAT_PREFLIGHT_CHAIN_WARNING=0.75
SIDE_SQUAT_PREFLIGHT_SUBJECT_BLOCK=0.28
SIDE_SQUAT_PREFLIGHT_SUBJECT_WARNING=0.38
SIDE_SQUAT_PREFLIGHT_BLUR_BLOCK=30
SIDE_SQUAT_PREFLIGHT_BLUR_WARNING=55
SIDE_SQUAT_PREFLIGHT_SECOND_PERSON_RATIO=0.55
SIDE_SQUAT_PREFLIGHT_PEOPLE_BLOCK=0.30
SIDE_SQUAT_PREFLIGHT_PEOPLE_WARNING=0.15
SIDE_SQUAT_PREFLIGHT_CAMERA_SHIFT_WARNING=0.035
SIDE_SQUAT_PREFLIGHT_LIGHTING_MEAN_LOW=45
SIDE_SQUAT_PREFLIGHT_LIGHTING_MEAN_HIGH=210
SIDE_SQUAT_PREFLIGHT_LIGHTING_CONTRAST_LOW=30
ANALYSIS_TRACE_ENABLED=true
ANALYSIS_TRACE_DIR=.peso/analysis-traces
ANALYSIS_TRACE_MAX_RUNS=20
YOLO_TRACKING_MODE=off
YOLO_TRACKING_MODEL_PATH=
YOLO_TRACKING_CLASS_NAMES=barbell_collar,rack_upright,j_hook,safety_arm,storage_peg,sleeve,plate_face
YOLO_TRACKING_CONFIDENCE_THRESHOLD=0.45
YOLO_TRACKING_NMS_IOU_THRESHOLD=0.45
YOLO_TRACKING_INPUT_SIZE=640
YOLO_TRACKING_MAX_COAST_SECONDS=0.25
FFMPEG_BINARY=
BACKEND_CORS_ORIGINS=http://localhost:8081,http://127.0.0.1:8081,http://localhost:8082,http://127.0.0.1:8082,http://localhost:19006,http://127.0.0.1:19006,http://localhost:3000,http://127.0.0.1:3000
BACKEND_CORS_ALLOW_PRIVATE_NETWORK=true
```

The backend reuses a singleton Supabase admin client and a bounded pooled HTTP client for signed storage downloads. Supabase SQL poolers, such as Supavisor or PgBouncer, apply when the backend is changed to use a direct Postgres connection string through a Postgres driver or ORM.

## Pose analysis settings

Pose analysis samples squat videos at `POSE_TARGET_FPS` and resizes frames so the longest side is at most `POSE_MAX_FRAME_DIMENSION` before inference.

New side-view squat submissions call `POST /videos/{video_id}/quality-preflight` before `POST /analyze/{video_id}`. The preflight samples frames across the clip, persists only numeric/frame metadata (never sampled images), and uses separate thresholds for side orientation, body-chain coverage, lifter scale, blur, and multi-person ambiguity. Any current-version verdict may queue; missing or outdated evidence cannot. Native mobile and mobile web viewports below 768px treat warning and blocked verdicts as advisories shown once in review, while desktop web keeps its client-side pre-analysis gate. Existing video rows remain compatible because `quality_preflight_required` defaults to `false`. Apply `supabase/migrations/202608060001_side_squat_quality_preflight.sql` before deploying this backend.

## Side-squat pose backend evaluation

`scripts/evaluate_pose_backends.py` runs the production hybrid profile, MediaPipe, and RTMPose in isolated CPU workers on the same private manifest. It reports landmark/confidence coverage, physical-side stability proxies, temporal jitter residuals, bone-length consistency, sudden displacement frequency, labeled-bottom stability, processing time, peak resident memory, package/model versions, device, fallback events, and only the compatibility of the platform actually executed. Proxy metrics and ground-truth metrics are separate; sparse, missing, or synthetic labels set `accuracyClaimEligible` to false. When explicitly enabled, the harness recommends a backend only when it passes every accuracy/identity gate and improves p95 labeled error over production; it never changes configuration.

Use `scripts/prepare_pose_evaluation_annotations.py` to inspect or convert CVAT labels. The annotation schema, private manifest template, and exact commands are in `tests/fixtures/pose_backend_evaluation/README.md`. Source videos, real labels, model weights, and generated benchmark reports must remain outside Git.

`POSE_BACKEND=hybrid` runs MediaPipe first and can retry hard clips with RTMPose when:

```bash
POSE_FALLBACK_ENABLED=true
```

and the required `rtmlib` / `onnxruntime` dependencies are installed.

`POSE_REPAIR_ENABLED=true` runs a backend-only selected-side pose repair pass after
manual pin assistance and before squat analysis. It scores visibility, temporal
jumps, segment consistency, and side consistency; short unreliable runs are
interpolated or velocity-estimated with segment constraints, while longer runs
remain explicit low-confidence gaps. The analysis diagnostics expose `pose_repair`
with quality, repair counts, gap counts, the worst frame segments, and a capped
`raw_repair_debug` list for changed selected-side landmarks.

## YOLO collar tracking

`YOLO_TRACKING_MODE=off` is the safe default. `shadow` runs the externally stored
ONNX detector on every pose-sampled frame and stores only `diagnostics.yolo_tracking`;
the legacy OpenCV tracker and pose repair remain authoritative. `candidate` supplies
the same detector boxes to pose repair and the existing temporal collar tracker. If
the model cannot load or infer, analysis falls back to legacy tracking and records a
failure reason.

Model binaries must remain outside Git. Set `YOLO_TRACKING_MODEL_PATH` to an immutable
artifact path and declare its exported class order in `YOLO_TRACKING_CLASS_NAMES`.
Set `YOLO_TRACKING_MODEL_VERSION` to the reviewed model-card version; diagnostics also
record the artifact SHA-256, input size, class order, and runtime.
The required detector classes are `barbell_collar`, `rack_upright`, `j_hook`,
`safety_arm`, `storage_peg`, `sleeve`, and `plate_face`; hardware classes are negative
classes used to reject rack-associated false positives.

Before training, add tight `barbell_collar` boxes around CVAT collar-center point
tracks and retain boxes for every labeled hardware class. Convert versioned CVAT
exports with a source-video split manifest:

```bash
python scripts/convert_cvat_video_to_yolo.py \
  --manifest /path/to/source-video-splits.json \
  --output-dir /path/to/yolo-dataset
```

Each source video must occur in exactly one of `train`, `val`, or `test`; the current
single clip is only a pipeline smoke dataset. Do not promote a YOLO artifact until the
held-out set contains at least ten varied independent source videos and meets the
existing collar-error and zero-hardware-switch benchmark gates.

Prepare and audit the supplied reference datasets outside Git:

```bash
PYTHONPATH=. .venv/bin/python scripts/prepare_endcap_dataset.py \
  --archive /path/to/bar-path-yolov11.zip \
  --audit-only

PYTHONPATH=. .venv/bin/python scripts/prepare_endcap_dataset.py \
  --archive /path/to/bar-path-yolov11.zip \
  --output-dir /private/path/endcap-pretraining

PYTHONPATH=. .venv/bin/python scripts/audit_fms_squat_reference.py \
  --root '/private/path/Skeleton data' \
  --output /private/path/fms-squat-audit.json
```

Train in a separate environment after licensing review and after reviewed Peso CVAT
labels are available. Supply local YOLO11 base weights so training never performs an
implicit network download:

```bash
python -m venv .training-venv
.training-venv/bin/pip install -r requirements-training.txt
.training-venv/bin/python scripts/train_yolo11_tracking.py \
  --pretrain-data /private/path/endcap-pretraining/data.yaml \
  --peso-data /private/path/peso-tracking/data.yaml \
  --base-weight-dir /private/path/base-weights \
  --output-dir /private/path/training-output \
  --device 0
```

Run `scripts/run_tracking_core_benchmark.py --enforce` on both pin-assisted and
automatic held-out results, then pass the combined latency/tracking evidence to
`scripts/select_tracking_model.py`. The full provenance and promotion policy is in
`docs/model-cards/squat-pose-barbell-tracking.md`.

`POSE_FALLBACK_MODE` accepts:

```text
performance
lightweight
balanced
```

The original and processed video dimensions are preserved in saved analysis metadata.

## Analysis performance benchmark

`tests/fixtures/analysis_benchmark/pressing_manifest.json` defines the required 15-second press cases for side and front bench press, incline bench press, and overhead press. Save one completed analysis result per case as `<case-id>.json`, then summarize latency and enforce the 30-second payload-ready target with:

```bash
PYTHONPATH=. .venv/bin/python scripts/summarize_analysis_benchmark.py \
  --results-dir /path/to/analysis-results
```

The manifest deliberately does not ship synthetic lift clips or expected rep counts. Populate it with reviewed, representative recordings before using it as a release gate. Each saved benchmark result must include `benchmark_gates.passed`; the harness will not promote latency-only evidence.
Run the same corpus in this order: `fast_12fps_640px`, `balanced_15fps_640px`, then `current_18fps_720px`. The harness selects the first profile that passes every reviewed accuracy, identity, and latency gate. `ANALYSIS_PROFILE_MODE=legacy|shadow|candidate|default` controls rollout, and changing it to `legacy` is the immediate rollback. Shadow mode runs and times the candidate pose and barbell paths but persists the legacy result, so enable it only for a bounded traffic sample.

For a private two-minute recording, copy `tests/fixtures/analysis_benchmark/slow_recording.template.json` outside the repository, replace its exercise, view, and expected rep count, then compare all profiles without committing the source video or its results:

```bash
PYTHONPATH=. .venv/bin/python scripts/summarize_analysis_benchmark.py \
  --manifest /private/slow-recording.json \
  --profile-results fast_12fps_640px=/private/peso-results/12fps \
  --profile-results balanced_15fps_640px=/private/peso-results/15fps \
  --profile-results current_18fps_720px=/private/peso-results/current
```

Record `ui_ready_delay_ms` from queue/activity observations, then check both the
60-second server budget and one-poll-interval delivery budget:

```bash
PYTHONPATH=. .venv/bin/python scripts/check_analysis_latency.py \
  /private/peso-results/12fps/*.json
```

## CORS behavior

`BACKEND_CORS_ORIGINS` supports common Expo web, simulator, and local browser ports used by the mobile client.

In development mode, the API also allows local browser origins matching:

```text
localhost
127.0.0.1
0.0.0.0
private LAN IPs
```

on any port. This helps Expo web and Expo Go work when they choose different local ports.

Set this in production:

```bash
BACKEND_ENV=production
```

Production mode disables the local-development regex and relies only on explicit `BACKEND_CORS_ORIGINS`.

`BACKEND_CORS_ALLOW_PRIVATE_NETWORK=true` supports Chrome local private-network preflight behavior during development. It is ignored when `BACKEND_ENV=production`.

## Installation

From the project root:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Install FFmpeg for local development:

```bash
brew install ffmpeg
ffmpeg -version
```

For production, install an OS FFmpeg package in the runtime image or set `FFMPEG_BINARY` to the deployed binary path.

The FFmpeg binary must support H.264 encoding through `libx264`.

## Running the API

Start the server from the `backend` directory so `app.main:app` resolves correctly:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Use `--host 0.0.0.0` for Expo Go on a physical phone. Binding FastAPI to `localhost` only makes it unreachable from another device on the same network.

If environment variables are stored in a file, you can also run:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --env-file .env
```

For Expo web on the same Mac as the backend:

```bash
EXPO_PUBLIC_BACKEND_URL=http://localhost:8000
npx expo start -c
```

For Expo Go on a physical phone, keep FastAPI bound to `0.0.0.0:8000`.

If `EXPO_PUBLIC_BACKEND_URL` is accidentally set to `http://localhost:8000`, the frontend ignores that loopback value on-device and auto-detects the Expo dev server LAN IP for backend requests.

## Starting from the project root

From the project root, this command starts both the local FastAPI backend and Expo:

```bash
npm start
```

If a backend is already responding on:

```text
http://127.0.0.1:8000/health
```

the script reuses it instead of starting another copy.

To run the two processes separately:

```bash
npm run start:backend
npm run start:frontend
```

## Local analysis trace dashboard

`ANALYSIS_TRACE_ENABLED` defaults to `true` only for `development`, `dev`, and `local` backend environments. Every local analysis writes an atomic, local-only trace to `ANALYSIS_TRACE_DIR`; completed traces are pruned to `ANALYSIS_TRACE_MAX_RUNS` (20 by default). The artifacts are ignored by Git and tracing is rejected when `BACKEND_ENV=production`.

From the repository root, run the desktop dashboard in a second terminal after the API is available:

```bash
npm --prefix dashboard install
npm run dashboard
```

The dashboard signs in through the public Supabase client and sends that user's bearer token to the development-only `/dev/analysis-runs` endpoints. The backend enforces trace ownership, and the export endpoint strips user/video IDs, storage locations, signed URLs, tokens, and secrets before returning a ZIP of JSON and CSV diagnostics. It never includes the source video or still frames.

## Health check

```http
GET /health
```

Example response:

```json
{
  "status": "ok"
}
```

## Authentication

Protected endpoints require a Supabase access token:

```http
Authorization: Bearer <supabase_access_token>
```

## Durable analysis worker

Apply `supabase/migrations/20260713233319_durable_analysis_jobs.sql` and
`supabase/migrations/202608170001_analysis_job_observability.sql`, then run
the API and worker as separate processes from the same deployed revision:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
python -m app.jobs.analysis_worker
```

`npm start` and `npm run web` start the worker automatically for local Expo
development. `python -m app.jobs.analysis_worker --once` is available for a
single-job operational check. Do not deploy the API without a continuously
running worker: the API intentionally returns `503` if the durable queue schema
is unavailable rather than promising background work it cannot preserve.
The worker runs every analysis in a child process, renews its database lease,
and enforces a 180-second deadline for clips up to one minute. Longer clips use
a duration-scaled deadline capped at ten minutes.

## API endpoints

### `POST /analyze/{video_id}`

Queues a durable analysis job for a video owned by the current user.

The backend validates ownership with Supabase before queueing the job. The request returns immediately with `queued`; a separate worker performs the analysis.

Example response:

```json
{
  "video_id": "uuid",
  "job_id": "uuid",
  "status": "queued",
  "stage": "queued"
}
```

### `GET /videos/analysis-activity`

Returns the current user's unsaved durable jobs as `queued`, `processing`,
`ready`, or `failed`. Internal retry waits are presented as `queued`, and no
other users' work is exposed. Responses include the public stage, stage
timestamps, latest worker heartbeat, and a bounded failure class. The Home
screen refreshes immediately on resume and polls active work every four seconds.

### `POST /videos/{video_id}/save`

Marks the video as saved by updating metadata only.

This does not copy or duplicate the storage object.

### `POST /videos/{video_id}/discard`

Deletes explicit storage objects for the video and marks the row discarded.

### `GET /videos/saved`

Returns saved video metadata, a small analysis summary for card text, and signed thumbnail URLs.

This does not return signed full-video URLs or full pose / analysis payloads.

### `GET /videos/{video_id}/playback-url`

Returns a short-lived signed full-video URL for review playback.

The backend signs `playback_path` when available and falls back to `storage_path` only when a compressed playback file has not been created yet.

The mobile client requests this only after the user opens the playback screen.

### `POST /saved-lift-exports`

Creates an owner-scoped background job for one ZIP containing each selected
Saved Lift once. The backend revalidates saved state, ownership, source
availability, and analysis availability before accepting the job and again
before generation.

### `GET /saved-lift-exports/{job_id}`

Returns the owner-scoped export status. Completed jobs include a short-lived
signed archive URL until `EXPORT_CACHE_TTL_HOURS` elapses. Generated archives
are stored in the private `saved-lift-exports` bucket and are capped by
`MAX_SAVED_LIFT_EXPORT_BYTES` (50 MB by default).

### `POST /saved-lifts/delete`

Prevalidates an owned Saved Lift selection, removes its storage objects and
analysis rows, and deletes the shared video records so the lifts disappear from
both web and mobile.

### `POST /videos/cleanup-expired`

Dry-runs cleanup by default and reports reclaimable storage without deleting anything.

Pass `confirm=true` to delete unnecessary Supabase Storage data and mark eligible rows discarded.

Cleanup removes:

* expired pending uploads
* stale pending analysis jobs
* old analyzed export MP4s
* expired Saved Lift export ZIPs
* unreferenced app-owned upload objects

Saved source videos are never deleted.

Outside local development, requests must include:

```http
X-Cleanup-Token: <CLEANUP_JOB_TOKEN>
```

Use `dry_run=true` to inspect reclaimable storage without deleting anything:

```http
POST /videos/cleanup-expired?dry_run=true
```

### `GET /videos/{video_id}/status`

Returns the current status and basic metadata for a video.

### `GET /analysis/{video_id}`

Returns the latest stored analysis result for the video.

If analysis has not completed yet, the API returns `404`.

The result payload is stored as JSON and includes:

* rep summaries
* quality diagnostics
* video dimensions
* coaching feedback
* limited-analysis reasons when full analysis is unavailable

## Saved thumbnail backfill

Existing saved videos that predate `thumbnail_path` can be backfilled without copying videos or deleting originals.

Dry run:

```bash
backend/.venv/bin/python scripts/backfill_saved_video_thumbnails.py
```

Confirmed run:

```bash
backend/.venv/bin/python scripts/backfill_saved_video_thumbnails.py --confirm
```

Force regeneration:

```bash
backend/.venv/bin/python scripts/backfill_saved_video_thumbnails.py --force --confirm
```

The script loads `backend/.env` automatically and is dry-run by default.

With `--confirm`, it:

1. downloads only saved videos missing the current thumbnail version
2. writes one JPEG thumbnail to `thumbnails/`
3. updates the row
4. logs each source and thumbnail path

Add `--force` to regenerate saved thumbnails that already have the current thumbnail path.

Apply this migration before running confirmed backfill or production optimization:

```text
supabase/migrations/202605240001_storage_egress_cleanup.sql
```

It adds:

* `thumbnail_path`
* `playback_path`
* `original_storage_path`
* saved metadata
* discard metadata
* cleanup indexes

## Development notes

* CORS defaults to common Expo and local web development origins.
* The backend uses Supabase service-role credentials server-side only.
* Temporary video files are downloaded to the local filesystem during analysis.
* Temporary files are removed after processing.
* After analysis results are saved, the backend creates one JPEG thumbnail and a 720p H.264 playback copy with long cache-control.
* The original upload is deleted only after the thumbnail path and playback path are written successfully.
* If thumbnail or playback generation fails, analysis still completes and the original storage path remains available for playback.
* The analysis pipeline is built around `PoseEstimator` and `SquatAnalyzer`.
* Results are written back through `VideoRepository`.
* `model_version` is stored with each analysis result so future analysis passes can coexist with older ones.

## Storage cleanup

Run storage cleanup from the backend environment.

Dry run:

```bash
python -m app.jobs.storage_cleanup --dry-run
```

Confirmed cleanup:

```bash
python -m app.jobs.storage_cleanup
```

Schedule the real cleanup command daily in production after the dry-run report looks correct.

The commands above skip expired Saved Lifts ZIPs. To preview those alongside
the standard cleanup, run the following command.

```bash
python -m app.jobs.storage_cleanup --dry-run --include-expired-archives
```

With explicit approval for deletion, omit `--dry-run` to process both sets.
Use the full flag names. The combined report includes ZIP candidates in
`storage_objects` and their estimated size in `bytes_reclaimable`.
`expired_saved_lift_exports` counts ZIP candidates, `deleted_saved_lift_exports`
counts ZIPs processed successfully, and `deleted_count` still counts videos.
The combined command prints its report and exits with status 1 if either pass
reports errors. A failed archive deletion remains eligible for retry.
This command does not configure a schedule or settle provider backup retention.

## Typical local flow

1. Start Supabase and make sure the `videos` table and storage bucket exist.
2. Set the required environment variables.
3. Start this backend on port `8000`.
4. Point the frontend at the backend URL for your platform.
5. Upload a video from the app.
6. Trigger analysis.
7. Review the stored analysis result and playback asset.

## Project notes

The larger Peso product vision includes a more complete technique coach, bar-path visualization, and support for additional exercises.

This backend currently supports the core video analysis and storage pipeline that the mobile app depends on.
