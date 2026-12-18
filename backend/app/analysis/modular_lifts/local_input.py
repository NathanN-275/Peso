"""Local-only file-to-experimental-analysis CLI. No account, uploads, or analysis artifacts."""
from __future__ import annotations

import argparse
from collections.abc import Mapping
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys

from .catalog import canonical_slug
from .evidence import finite, observed_equipment
from .runner import analyze_experimental


class InputError(ValueError):
  """Safe to show to the CLI user; do not embed a source path or payload."""


def _file(value):
  try:
    path = Path(value).expanduser()
    if not path.is_file():
      raise InputError("Input must be an existing regular local file, not a URL or device.")
  except (OSError, TypeError, RuntimeError) as exc:
    raise InputError("Cannot access local input file.") from exc
  return path


def _json_file(value):
  path = _file(value)
  try:
    if path.stat().st_size > 64 * 1024 * 1024:
      raise InputError("JSON input exceeds the 64 MiB local input limit.")
    with path.open(encoding="utf-8") as src:
      return json.load(src)
  except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
    raise InputError("Cannot read input as UTF-8 JSON.") from exc


def _session(trace):
  if not isinstance(trace, Mapping) or not isinstance(trace.get("frames"), list):
    raise InputError("Pose trace must be an object containing a frames array.")
  frames = []
  for frame in trace["frames"]:
    if not isinstance(frame, Mapping) or not isinstance(frame.get("landmarks"), Mapping):
      raise InputError("Every pose frame needs timestamp_ms and a landmarks object (empty if hidden).")
    # No paths, profile data, debug exports, or arbitrary user metadata go into rules.
    # Out-of-frame detections must not silently become valid measurements.
    lm = {}
    for name, pt in frame["landmarks"].items():
      # Never launder an occluded or repaired landmark into actual evidence by
      # stripping its original uncertainty flags at this file boundary.
      if isinstance(pt, Mapping) and (
          pt.get("visual_only") or pt.get("occluded") or pt.get("chain_valid") is False
          or pt.get("tracking_state") in ("estimated", "uncertain")
          or pt.get("accepted_source") in ("gap", "predicted")):
        continue
      if (isinstance(name, str) and isinstance(pt, Mapping)
          and all(finite(pt.get(k)) and 0 <= pt[k] <= 1 for k in ("x", "y", "visibility"))):
        lm[name] = {k: pt[k] for k in ("x", "y", "visibility")}
    frames.append({"timestamp_ms": frame.get("timestamp_ms"), "landmarks": lm})
  width, height = trace.get("frame_width"), trace.get("frame_height")
  aspect = width / height if all(finite(v) and v > 0 for v in (width, height)) else None
  return frames, aspect


@contextmanager
def _local_decoder_options():
  # This entry point is intended for an isolated single-process CLI, not server threads.
  # Refuse nested remote protocols even when a caller has custom OpenCV FFmpeg options.
  key = "OPENCV_FFMPEG_CAPTURE_OPTIONS"
  old = os.environ.get(key)
  os.environ[key] = "protocol_whitelist;file"
  try:
    yield
  finally:
    if old is None:
      os.environ.pop(key, None)
    else:
      os.environ[key] = old


def _video(value):
  from ..pose_estimator import PoseEstimator, PoseEstimatorConfig
  from ..pose_landmarker import verified_model_path

  path = _file(value)
  try:
    with path.open("rb") as src:
      signature = src.read(16)
  except OSError as exc:
    raise InputError("Cannot read local video file.") from exc
  # Recognize media content before invoking OpenCV: never pass URLs, playlists,
  # filename patterns, or other interpreted sources to a backend.
  if (path.suffix.lower() not in {".webm", ".mkv", ".mp4", ".mov", ".m4v"}
      or not (signature.startswith(b"\x1a\x45\xdf\xa3") or signature[4:8] == b"ftyp")):
    raise InputError("Provide a local WebM, MKV, MP4, M4V, or MOV video container.")
  try:
    verified_model_path(0)
  except (OSError, RuntimeError) as exc:
    raise InputError("Local MediaPipe lite model is missing or does not match its pinned checksum. "
                     "No model was downloaded.") from exc
  config = PoseEstimatorConfig(pose_backend="mediapipe", pose_fallback_enabled=False,
                               model_complexity=0, debug_landmark_export_dir=None)
  try:
    with _local_decoder_options():
      trace = PoseEstimator(config=config).run(str(path.resolve()))
  except (OSError, ImportError, RuntimeError, ValueError) as exc:
    raise InputError("Local video decoding or CPU MediaPipe inference failed. "
                     "Check the codec and installed backend dependencies.") from exc
  if not trace.get("sampled_frame_count"):
    raise InputError("No video frames could be decoded; no analysis was produced.")
  return trace


def analyze_local(lift, *, video=None, trace=None, tracks=None, detections=None, view="side"):
  """Return the experimental report plus counts, never source paths or pose traces."""
  if (video is None) == (trace is None):
    raise InputError("Choose exactly one local video or pose trace.")
  if not isinstance(lift, str) or not canonical_slug(lift):
    raise InputError("Unknown lift. Choose a lift from the experimental catalog.")
  if view not in ("front", "side", "diagonal", "unknown"):
    raise InputError("Unknown manual camera view.")
  if tracks is not None and detections is not None:
    raise InputError("Choose pre-labelled tracks or raw detections, not both.")
  equipment = {}
  if tracks is not None:
    rows = _json_file(tracks)
    if not isinstance(rows, Mapping):
      raise InputError("Equipment input must be an object keyed by equipment name.")
    equipment = observed_equipment(rows)
  data = _video(video) if video is not None else _json_file(trace)
  frames, aspect = _session(data)
  if detections is not None:
    rows = _json_file(detections)
    if not isinstance(rows, list):
      raise InputError("Detection input must be an array of timestamped detection frames.")
    try:
      from .equipment_tracks import build_observed_tracks
    except ModuleNotFoundError as exc:
      if exc.name != __package__ + ".equipment_tracks":
        raise
      raise InputError("Local equipment detection adapter is not installed in this checkout.") from exc
    equipment = observed_equipment(build_observed_tracks(frames, rows, aspect_ratio=aspect))
  result = analyze_experimental(lift, frames, equipment=equipment, view=view, aspect_ratio=aspect)
  result["local_input"] = {
    "kind": "video" if video is not None else "pose_trace",
    "sampled_frames": data["sampled_frame_count"] if video is not None else len(frames),
    "pose_frames": sum(bool(f["landmarks"]) for f in frames),
    "equipment_observations": {name: len(points) for name, points in equipment.items()},
  }
  return result


def main(argv=None):
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--lift", required=True)
  parser.add_argument("--view", choices=("side", "front", "diagonal", "unknown"), default="side")
  group = parser.add_mutually_exclusive_group(required=True)
  group.add_argument("--trace", help="Local JSON pose trace")
  group.add_argument("--video", help="Local video; offline CPU MediaPipe lite model required")
  evidence = parser.add_mutually_exclusive_group()
  evidence.add_argument("--detections", help="Optional JSON frames of attributed local equipment detections")
  evidence.add_argument("--tracks", help="Optional JSON mapping of independently observed equipment")
  args = parser.parse_args(argv)
  try:
    result = analyze_local(**vars(args))
    print(json.dumps(result, allow_nan=False, sort_keys=True))
  except (InputError, ValueError) as exc:
    print(f"Analysis unavailable: {exc}", file=sys.stderr)
    return 2
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
