"""Small, deterministic helpers for advisory angle and equipment evidence."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import math


def finite(value):
  return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


# No wrist proxies, interpolations, pose-estimated bar or track predictions. A provider
# must explicitly mark an observation with one of these trusted provenance labels.
EQUIPMENT_SOURCES = frozenset({"observed", "manual", "manual_barbell", "detected", "detector"})
EQUIPMENT_NAMES = frozenset({"barbell", "left_dumbbell", "right_dumbbell"})


def observed_equipment(tracks):
  out = {}
  if not isinstance(tracks, Mapping):
    return out
  for name in EQUIPMENT_NAMES:
    points = tracks.get(name)
    if not isinstance(points, Sequence) or isinstance(points, (str, bytes)):
      continue
    accepted = []
    for point in points:
      if not isinstance(point, Mapping):
        continue
      if not isinstance(point.get("source"), str) or point["source"] not in EQUIPMENT_SOURCES:
        continue
      if not all(finite(point.get(k)) for k in ("timestamp_ms", "confidence", "x", "y")):
        continue
      if point["timestamp_ms"] < 0 or not 0.5 <= point["confidence"] <= 1:
        continue
      if not all(0 <= point[k] <= 1 for k in ("x", "y")):
        continue
      if not accepted or point["timestamp_ms"] > accepted[-1]["timestamp_ms"]:
        accepted.append(dict(point))
    if accepted:
      out[name] = accepted
  return out


def advisory_angle(frames, manual_view, *, aspect_ratio=None):
  """Shoulder-span / torso-length heuristic, local advisory only; never changes view.

  Normalized x and y have different scale. Require actual display aspect ratio,
  otherwise give an unknown suggestion. Insufficient/conflicting evidence abstains.
  """
  base = {"manual_view": manual_view, "suggested_view": None, "mode": "advisory",
          "used_for_dispatch": False}
  if not finite(aspect_ratio) or aspect_ratio <= 0:
    return base
  votes = []
  for frame in frames:
    lm = frame.get("landmarks") or {}
    points = [lm.get(name) for name in ("left_shoulder", "right_shoulder", "left_hip", "right_hip")]
    if any(not isinstance(pt, Mapping) or not all(finite(pt.get(k)) for k in ("x", "y", "visibility"))
           or pt["visibility"] < .65 for pt in points):
      continue
    sl, sr, hl, hr = points
    span = math.hypot((sl["x"]-sr["x"])*aspect_ratio, sl["y"]-sr["y"])
    mid_dx = ((sl["x"]+sr["x"])-(hl["x"]+hr["x"]))*aspect_ratio/2
    mid_dy = ((sl["y"]+sr["y"])-(hl["y"]+hr["y"]))/2
    torso = math.hypot(mid_dx, mid_dy)
    if torso < .08:
      continue
    ratio = span / torso
    votes.append("side" if ratio < .30 else "front_like" if ratio > .65 else "oblique_or_unclear")
  if len(votes) >= 5 and len(votes) >= len(frames)*.6:
    best = max(sorted(set(votes)), key=votes.count)
    if votes.count(best)/len(votes) >= .8:
      base["suggested_view"] = best
  return base
