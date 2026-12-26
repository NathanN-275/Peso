# Run the experimental lift analyzer locally

From the `backend` directory, using the backend Python environment:

```sh
python -m app.analysis.modular_lifts.local_input --lift conventional_deadlift --view side --video clip.mp4
python -m app.analysis.modular_lifts.local_input --lift dumbbell_row --view side --trace pose.json --tracks equipment.json
python -m app.analysis.modular_lifts.local_input --lift back_squat --trace pose.json --detections detections.json
```

The CLI reads local files and writes one JSON report to stdout. No app account, upload, public coaching, cloud inference, automatic model download, or landmark/debug export. Native dependencies may use their normal local runtime caches. The report contains counts, phases, and confidence-qualified observations, not input paths, user IDs, source frames or landmark coordinates. An unavailable rule returns `availability: not_implemented`. Unsupported views and absent or hidden equipment are not grounds to guess. Use the manual `--view`; advisory angle estimates do not change it.

**Video mode.** This entry uses the existing PoseEstimator with checksum-pinned CPU MediaPipe lite only, without RTMPose fallback. Provision the project's pinned `pose_landmarker_lite.task` in `app/analysis/models/` yourself from a trusted local copy. If absent or incorrect, video analysis stops; trace mode still works. WebM, MKV and ISO base-media MP4/M4V/MOV require installed codec support and a recognized container signature. Playlists, URLs and devices are not inputs. No equipment detector runs automatically. The synthetic VP9 fixture is a decoder/inference smoke test, not evidence of rep accuracy.

**Trace mode.** Input is a UTF-8 JSON object; only timestamp and landmark fields are forwarded. Frames are strictly increasing milliseconds, points are normalized display coordinates, visibility is in [0,1]. An occluded frame has an empty landmark map. Optional `frame_width` and `frame_height` describe the display frame for the camera advisory.

```json
{"frame_width":640,"frame_height":480,"frames":[
  {"timestamp_ms":0,"landmarks":{"left_hip":{"x":0.45,"y":0.55,"visibility":0.94}}},
  {"timestamp_ms":100,"landmarks":{}}
]}
```

**Equipment sidecars.** Optional `--tracks` contains pre-labelled observations in the same display coordinate system and millisecond clock as the clip. The three independent keys are `barbell`, `left_dumbbell`, and `right_dumbbell`. Missing tracks stay missing. Never supply a wrist or interpolation relabelled as a detection. Framework filters confidence, bounds, monotonicity and source. Per-lift analyzers may additionally require higher confidence or time coverage.

```json
{"barbell":[{"timestamp_ms":0,"x":0.45,"y":0.82,"confidence":0.92,"source":"observed"}]}
```

Alternatively, `--detections` uses the local attributed-detector adapter when installed. Its input is a JSON array of pose-aligned timestamp records, each with a `detections` array containing `label` (barbell or dumbbell), normalized center x/y, confidence, provenance `source`, and `detector` name. It does not create detections from pose. This option and `--tracks` are mutually exclusive. Results remain experimental regardless of input format.
