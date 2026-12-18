"""Explicit off-line entry point. Never enables a lift for production submissions."""
from __future__ import annotations

from collections.abc import Mapping
from importlib import import_module

from .catalog import canonical_slug
from .evidence import advisory_angle, finite, observed_equipment

SCHEMA_VERSION = "modular-lift/v1"
CONFIDENCE = {"reliable", "limited", "unreliable"}


def _validate_result(result):
  if not isinstance(result, dict) or not all(isinstance(result.get(k), list) for k in ("reps", "checks")):
    raise ValueError("Rule must return lists of reps and checks")
  last_end = -1
  for rep in result["reps"]:
    if not isinstance(rep, Mapping) or not all(finite(rep.get(k)) for k in ("start_ms", "end_ms")):
      raise ValueError("Rep requires finite start_ms and end_ms")
    if not 0 <= rep["start_ms"] < rep["end_ms"] or rep["start_ms"] < last_end:
      raise ValueError("Invalid or overlapping rep time interval")
    phases = rep.get("phases", [])
    if not isinstance(phases, list):
      raise ValueError("Rep phases must be an ordered list")
    previous = rep["start_ms"]
    for phase in phases:
      if (not isinstance(phase, Mapping) or not isinstance(phase.get("name"), str) or not phase["name"].strip()
          or not all(finite(phase.get(k)) for k in ("start_ms", "end_ms"))
          or not previous <= phase["start_ms"] <= phase["end_ms"] <= rep["end_ms"]):
        raise ValueError("Phase requires a name and ordered timestamps within its rep")
      previous = phase["end_ms"]
    last_end = rep["end_ms"]
  for check in result["checks"]:
    if not isinstance(check, Mapping) or not all(isinstance(check.get(k), str) and check[k].strip()
                                                for k in ("id", "confidence", "message")):
      raise ValueError("Check requires id, confidence, and message")
    if check["confidence"] not in CONFIDENCE or "timestamp_ms" not in check:
      raise ValueError("Invalid check confidence or missing timestamp field")
    t = check["timestamp_ms"]
    if t is not None and (not finite(t) or t < 0):
      raise ValueError("Invalid check timestamp")
    if check["confidence"] == "unreliable" and check.get("assessment") is not None:
      raise ValueError("Unreliable assessment must be withheld")


def analyze_experimental(label, frames, *, view="side", equipment=None, aspect_ratio=None):
  """Load only known modules, never from arbitrary user-supplied import paths."""
  slug = canonical_slug(label)
  if not slug:
    raise ValueError(f"Unknown lift: {label}")
  frames = list(frames)
  last = -1
  for frame in frames:
    if (not isinstance(frame, Mapping) or not finite(frame.get("timestamp_ms"))
        or frame["timestamp_ms"] < 0 or frame["timestamp_ms"] <= last
        or not isinstance(frame.get("landmarks", {}), Mapping)):
      raise ValueError("Expected pose frames in strictly increasing millisecond time order")
    last = frame["timestamp_ms"]
  advisory = advisory_angle(frames, view, aspect_ratio=aspect_ratio)
  name = f"{__package__}.rules.{slug}"
  base = {"lift": slug, "schema_version": SCHEMA_VERSION, "availability": "experimental",
          "public_coaching": False, "angle_advisory": advisory}
  try:
    module = import_module(name)
  except ModuleNotFoundError as exc:
    if exc.name != name:
      raise
    return {**base, "availability": "not_implemented", "reps": [], "checks": []}
  meta = module.RULE
  if meta.get("slug") != slug or not all(isinstance(meta.get(k), str) and meta[k] for k in ("version", "family")):
    raise ValueError("Invalid rule identity or version")
  result = module.analyze(frames, view=view, equipment=observed_equipment(equipment))
  _validate_result(result)
  return {**result, **base, "rule_version": meta["version"], "family": meta["family"]}
