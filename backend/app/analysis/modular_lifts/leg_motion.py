"""Offline side-view lower-body evidence and complete-cycle detection."""
from __future__ import annotations

from dataclasses import dataclass
from math import acos, degrees, hypot
from collections.abc import Callable, Mapping

from .evidence import finite

SIDES = ("left", "right")
Point = tuple[float, float]
LANDMARK_VISIBILITY = .72
MAX_GAP_MS = 300


@dataclass(frozen=True)
class Sample:
  timestamp_ms: float
  score: float
  points: dict[str, Point]


@dataclass(frozen=True)
class Cycle:
  samples: tuple[Sample, ...]
  peak: Sample

  @property
  def start(self) -> Sample:
    return self.samples[0]

  @property
  def end(self) -> Sample:
    return self.samples[-1]


def evidence(frame, names):
  """Treat offscreen, invisible and degenerate evidence as missing."""
  landmarks = frame.get("landmarks") or {}
  out = {}
  for name in names:
    pt = landmarks.get(name)
    if (not isinstance(pt, Mapping) or not all(finite(pt.get(k)) for k in ("x", "y", "visibility"))
        or not all(.015 <= pt[k] <= .985 for k in ("x", "y"))
        or not LANDMARK_VISIBILITY <= pt["visibility"] <= 1):
      return None
    out[name] = (pt["x"], pt["y"])
  return out


def distance(a: Point, b: Point) -> float:
  return hypot(a[0]-b[0], a[1]-b[1])


def angle(a: Point, b: Point, c: Point) -> float | None:
  """Projected angle; not a calibrated anatomical 3D angle."""
  ba, bc = (a[0]-b[0], a[1]-b[1]), (c[0]-b[0], c[1]-b[1])
  den = hypot(*ba)*hypot(*bc)
  if den < .0004:
    return None
  return degrees(acos(max(-1.0, min(1.0, (ba[0]*bc[0]+ba[1]*bc[1])/den))))


def complete_cycles(frames, feature: Callable, *, start_level, peak_level, min_ms=400, max_ms=8000):
  """Complete excursion and return; abort on gaps or lack of visible evidence.

  A peak needs two consecutive observations. Starting at midrep and ending
  at the loaded position are not reps. Scores rise as the active phase proceeds.
  """
  candidate: list[Sample] = []
  previous = None
  peak_run = 0
  reached = False
  for frame in frames:
    t = frame["timestamp_ms"]
    value = feature(frame)
    if (value is None or (previous is not None and not 0 < t-previous <= MAX_GAP_MS)
        or (candidate and t-candidate[0].timestamp_ms > max_ms)):
      candidate = []
      peak_run = 0
      reached = False
    previous = t
    if value is None:
      continue
    score, points = value
    if not finite(score):
      candidate = []
      peak_run = 0
      reached = False
      continue
    sample = Sample(t, score, points)
    if score <= start_level:
      if reached and candidate and t-candidate[0].timestamp_ms >= min_ms:
        peak = max(candidate, key=lambda s:s.score)
        yield Cycle(tuple([*candidate, sample]), peak)
      candidate = [sample]
      peak_run = 0
      reached = False
    elif candidate:
      candidate.append(sample)
      peak_run = peak_run + 1 if score >= peak_level else 0
      reached = reached or peak_run >= 2


def rep(cycle, first, second, *, side=None):
  start, peak, end = cycle.start.timestamp_ms, cycle.peak.timestamp_ms, cycle.end.timestamp_ms
  result = {
    "start_ms": start, "end_ms": end,
    "phases": [{"name": first, "start_ms": start, "end_ms": peak},
               {"name": second, "start_ms": peak, "end_ms": end}],
  }
  if side is not None:
    result["side"] = side
  return result


def check(name, message, *, sample=None):
  # These private, unvalidated rules can provide qualified observations, not a
  # definitive judgement of form or equipment position.
  return {"id": name, "confidence": "unreliable" if sample is None else "limited",
          "message": message, "timestamp_ms": sample.timestamp_ms if sample else None}


def side_analysis(frames, *, view, identifier, guidance, names, feature, verify, phases,
                  start_level, peak_level, message, boundaries):
  if view != "side":
    return {"reps":[], "checks":[check(identifier, guidance), *boundaries]}
  candidates = []
  for side in SIDES:
    def signal(frame):
      points = evidence(frame, [f"{side}_{name}" for name in names])
      if points is None:
        return None
      landmarks = {name: points[f"{side}_{name}"] for name in names}
      score = feature(landmarks)
      return None if score is None else (score, landmarks)
    for cycle in complete_cycles(frames, signal, start_level=start_level, peak_level=peak_level):
      if verify(cycle):
        candidates.append((cycle, side))
  # A single bilateral lift can appear on both sides. Prefer the stronger
  # projected excursion when windows overlap instead of double-counting.
  accepted = []
  strength = lambda item: item[0].peak.score-item[0].start.score
  for cycle, side in sorted(candidates,key=strength,reverse=True):
    if all(cycle.start.timestamp_ms >= other.end.timestamp_ms
           or cycle.end.timestamp_ms <= other.start.timestamp_ms for other, _ in accepted):
      accepted.append((cycle, side))
  accepted.sort(key=lambda item:item[0].start.timestamp_ms)
  checks = [check(identifier, message(cycle), sample=cycle.peak) for cycle, _ in accepted]
  return {"reps":[rep(cycle,*phases) for cycle, _ in accepted],
          "checks":[*(checks or [check(identifier, guidance)]), *boundaries]}
