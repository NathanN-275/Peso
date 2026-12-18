"""Local I/O boundaries, real runner integration, and synthetic decoder smoke."""
import json
from pathlib import Path

import pytest

from app.analysis.modular_lifts import local_input as cli
from app.analysis.modular_lifts.catalog import LIFTS

FIXTURE = Path(__file__).parent / "fixtures" / "media" / "portrait-vp9.webm"


def save(tmp_path, name, data):
  path = tmp_path / name
  path.write_text(json.dumps(data), encoding="utf-8")
  return path


def test_trace_dispatches_each_registered_lift_with_no_account(tmp_path):
  trace = save(tmp_path, "private-me.json", {"frames": [], "user_id": "not-for-output"})
  for lift in sorted(LIFTS):
    result = cli.analyze_local(lift, trace=trace)
    assert result["lift"] == lift and result["public_coaching"] is False
    assert result["availability"] in {"experimental", "not_implemented"}
    assert not result["reps"] and not result["local_input"]["pose_frames"]
    assert str(tmp_path) not in json.dumps(result)
    assert "not-for-output" not in json.dumps(result)


def test_json_cli_with_sidecar_is_deterministic_and_separates_real_tracks(tmp_path, capsys):
  trace = save(tmp_path, "trace.json", {"frames": [{"timestamp_ms": 1, "landmarks": {}}]})
  row = dict(timestamp_ms=1, x=.3, y=.4, confidence=.85, source="observed")
  tracks = save(tmp_path, "bars.json", {"barbell": [dict(row, source="wrist_proxy")],
                                        "left_dumbbell": [row], "right_dumbbell": [dict(row, x=.7)]})
  args = ["--lift", "trap_bar_deadlift", "--trace", str(trace), "--tracks", str(tracks)]
  assert cli.main(args) == 0
  first = capsys.readouterr().out
  assert cli.main(args) == 0 and capsys.readouterr().out == first
  assert json.loads(first)["local_input"]["equipment_observations"] == {
    "left_dumbbell": 1, "right_dumbbell": 1}


def test_reads_no_video_or_imports_estimator_for_trace(tmp_path, monkeypatch):
  monkeypatch.setattr(cli, "_video", lambda _: pytest.fail("unexpected inference"))
  trace = save(tmp_path, "good.json", {"frames": []})
  assert cli.analyze_local("clean", trace=trace)["lift"] == "clean"


def test_rejects_bad_times_and_ambiguous_inputs(tmp_path):
  frame = {"timestamp_ms": 100, "landmarks": {}}
  trace = save(tmp_path, "bad.json", {"frames": [frame, frame]})
  with pytest.raises(ValueError, match="strictly increasing"):
    cli.analyze_local("clean", trace=trace)
  with pytest.raises(cli.InputError, match="exactly one"):
    cli.analyze_local("clean", trace=trace, video=FIXTURE)
  with pytest.raises(cli.InputError, match="not both"):
    cli.analyze_local("clean", trace=trace, detections=trace, tracks=trace)


def test_missing_trace_and_url_do_not_echo_paths_or_urls(tmp_path, capsys):
  for args in (["--trace", str(tmp_path / "owner-identifier.json")],
               ["--video", "https://example.test/owner-identifier.mp4"]):
    assert cli.main(["--lift", "squat", *args]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "owner-identifier" not in captured.err


def test_nonvideo_content_is_not_passed_to_decoder(tmp_path):
  path = tmp_path / "playlist.mp4"
  path.write_text("#EXTM3U\nhttps://example.test/video", encoding="utf-8")
  with pytest.raises(cli.InputError, match="container"):
    cli.analyze_local("clean", video=path)


def test_video_mode_disables_environment_fallback_and_debug_export(monkeypatch):
  from app.analysis import pose_estimator, pose_landmarker
  seen = []
  class Fake:
    def __init__(self, config):
      seen.append(config)
    def run(self, path):
      assert cli.os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] == "protocol_whitelist;file"
      return {"frames": [], "frame_width": 64, "frame_height": 96, "sampled_frame_count": 5}
  monkeypatch.setenv("OPENCV_FFMPEG_CAPTURE_OPTIONS", "existing")
  monkeypatch.setenv("POSE_FALLBACK_ENABLED", "true")
  monkeypatch.setenv("POSE_DEBUG_LANDMARK_EXPORT_DIR", "/nonexistent")
  monkeypatch.setattr(pose_landmarker, "verified_model_path", lambda _: FIXTURE)
  monkeypatch.setattr(pose_estimator, "PoseEstimator", Fake)
  assert cli.analyze_local("clean", video=FIXTURE)["local_input"]["sampled_frames"] == 5
  assert seen[0].pose_backend == "mediapipe" and seen[0].model_complexity == 0
  assert not seen[0].pose_fallback_enabled and seen[0].debug_landmark_export_dir is None
  assert cli.os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] == "existing"


def test_missing_model_fails_locally_before_inference(tmp_path, monkeypatch):
  from app.analysis import pose_landmarker
  monkeypatch.setattr(pose_landmarker, "MODEL_DIRECTORY", tmp_path)
  with pytest.raises(cli.InputError, match="No model was downloaded"):
    cli.analyze_local("clean", video=FIXTURE)


def test_real_synthetic_vp9_offline_inference():
  # Test pattern, not footage of a lifter. Optional only when dependencies are absent.
  from app.analysis import pose_landmarker
  if not (pose_landmarker.MODEL_DIRECTORY / "pose_landmarker_lite.task").is_file():
    pytest.skip("the local pinned lite model is not provisioned")
  pytest.importorskip("cv2")
  pytest.importorskip("mediapipe")
  out = cli.analyze_local("conventional_deadlift", video=FIXTURE)
  assert out["local_input"] == {"kind": "video", "sampled_frames": 5,
                                "pose_frames": 0, "equipment_observations": {}}
  assert not out["reps"] and not out["public_coaching"]


def test_complete_synthetic_trace_reaches_installed_rule(tmp_path):
  pytest.importorskip("app.analysis.modular_lifts.rules.conventional_deadlift")
  frames = []
  bottom = ((.56, .35), (.34, .59), (.53, .74), (.5, .94))
  top = ((.5, .2), (.5, .51), (.5, .73), (.5, .94))
  for i, k in enumerate((0, 0, .2, .4, .6, .8, 1, 1)):
    points = {
      "left_" + name: {"x": a + (c-a)*k, "y": b + (d-b)*k, "visibility": .96}
      for name, (a,b), (c,d) in zip(("shoulder","hip","knee","ankle"), bottom, top)}
    frames.append({"timestamp_ms": i*100, "landmarks": points})
  result = cli.analyze_local("deadlift", trace=save(tmp_path, "rep.json", {"frames": frames}))
  assert result["availability"] == "experimental" and len(result["reps"]) == 1
  assert any(c["id"] == "bar_path" and c["confidence"] == "unreliable" for c in result["checks"])


def test_local_attributed_detection_adapter_when_installed(tmp_path):
  pytest.importorskip("app.analysis.modular_lifts.equipment_tracks")
  trace = save(tmp_path, "landmarks.json", {"frames": [{"timestamp_ms": 100, "landmarks": {}}],
                                           "frame_width": 100, "frame_height": 100})
  detection = {"label": "barbell", "x": .5, "y": .4, "confidence": .9,
               "source": "detector", "detector": "fixture-provider"}
  rows = save(tmp_path, "detections.json", [{"timestamp_ms": 100, "detections": [detection]}])
  result = cli.analyze_local("deadlift", trace=trace, detections=rows)
  assert result["local_input"]["equipment_observations"] == {"barbell": 1}

def test_trace_does_not_relabel_hidden_or_repaired_joints_as_observations():
  point = {"x": .4, "y": .5, "visibility": .99}
  lm = {"left_hip": dict(point, occluded=True), "left_knee": dict(point, accepted_source="gap"),
        "left_shoulder": dict(point, visual_only=True), "left_wrist": dict(point, chain_valid=False),
        "right_wrist": dict(point, tracking_state="estimated"), "left_ankle": point}
  frames, _ = cli._session({"frames": [{"timestamp_ms": 1, "landmarks": lm}]})
  assert frames[0]["landmarks"] == {"left_ankle": point}
