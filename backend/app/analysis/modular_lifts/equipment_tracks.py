"""Associate attributed object observations. Does not detect objects or fit trajectories."""
from __future__ import annotations

from collections.abc import Mapping
from math import hypot

from .evidence import finite

_MIN_CONF = .7
_RADIUS = .10
_MARGIN = .045
_CONTIGUOUS_MS = 400
_SIDES = ("left", "right")


def _unit(value):
    return finite(value) and 0 <= value <= 1


def _xy_ok(p):
    return isinstance(p, Mapping) and _unit(p.get("x")) and _unit(p.get("y"))


def _witness(lm, name):
    p = lm.get(name)
    if not _xy_ok(p) or not _unit(p.get("visibility")) or p["visibility"] < _MIN_CONF:
        return None
    if (p.get("visual_only") or p.get("occluded") or p.get("chain_valid") is False
            or p.get("tracking_state") in ("estimated", "uncertain")
            or p.get("accepted_source") in ("gap", "predicted")):
        return None
    return p


def _physical(p):
    if (not _xy_ok(p) or p.get("label") not in ("dumbbell", "barbell")
            or p.get("source") not in ("detector", "detected")
            or not isinstance(p.get("detector"), str) or not p["detector"].strip()
            or any(marker in p["detector"].lower() for marker in ("wrist_proxy", "pose_proxy", "interpolat", "kinematic_coast"))
            or not _unit(p.get("confidence")) or p["confidence"] < _MIN_CONF
            or any(p.get(k) for k in ("occluded", "predicted", "interpolated", "proxy"))):
        return False
    tid = p.get("track_id")
    return tid is None or (isinstance(tid, str) and bool(tid.strip())) or type(tid) is int


def _key(p):
    if p is None or p.get("track_id") is None:
        return None
    return p["detector"], p["track_id"]


def _timed(sequence):
    last = -1
    for frame in sequence:
        if (not isinstance(frame, Mapping) or not finite(frame.get("timestamp_ms"))
                or frame["timestamp_ms"] <= last or frame["timestamp_ms"] < 0):
            raise ValueError("Frame timestamps must be strictly increasing, nonnegative milliseconds")
        last = frame["timestamp_ms"]
        yield last, frame


def build_observed_tracks(frames, detection_frames, *, aspect_ratio=None):
    """Return tracks for runner.analyze_experimental. Timestamps must match exactly.

    Required detector fields: label, x/y (observed center), confidence, source,
    detector (provider identifier). Anatomical left/right, not screen left/right.
    An unattributed wrist can never create an object. No gap filling or guesses.
    """
    if aspect_ratio is not None and (not finite(aspect_ratio) or aspect_ratio <= 0):
        raise ValueError("aspect_ratio must be a positive finite width/height ratio")
    x_scale = aspect_ratio if aspect_ratio is not None else 1
    def distance(p, q):
        return hypot((p["x"] - q["x"]) * x_scale, p["y"] - q["y"])

    by_time = dict(_timed(detection_frames))
    result, history, identities = {}, {}, {}
    # Sign is based only on a confidently separated configuration, not screen-side naming.
    reference_order = 0
    for t, frame in _timed(frames):
        batch = by_time.get(t, {}).get("detections")
        if not isinstance(batch, (list, tuple)):
            continue
        objects = [p for p in batch if _physical(p)]

        def record(name, p, confidence):
            key = _key(p)
            old = history.get(name)
            if key is not None and identities.get(key, name) != name:
                return
            if old and t - old[0] <= _CONTIGUOUS_MS:
                prior = old[1]
                if _key(prior) is not None and key is not None and _key(prior) != key:
                    return
                if distance(prior, p) > .30:
                    return
            if key is not None:
                identities[key] = name
            history[name] = (t, p)
            entry = {"timestamp_ms": t, "x": p["x"], "y": p["y"],
                     "confidence": confidence, "source": "detector", "detector": p["detector"]}
            if key is not None:
                entry["track_id"] = p["track_id"]
            result.setdefault(name, []).append(entry)

        bars = [p for p in objects if p["label"] == "barbell"]
        bells = [p for p in objects if p["label"] == "dumbbell"]
        if len(bars) == 1 and (_key(bars[0]) is None or sum(_key(p) == _key(bars[0]) for p in objects) == 1):
            record("barbell", bars[0], bars[0]["confidence"])
        if not bells:
            continue
        lm = frame.get("landmarks")
        if not isinstance(lm, Mapping):
            continue
        wrists = {s: _witness(lm, s + "_wrist") for s in _SIDES}
        both = all(wrists.values())
        order = 0
        if both:
            left, right = wrists["left"], wrists["right"]
            dx = (left["x"] - right["x"]) * x_scale
            if abs(dx) < _MARGIN or distance(left, right) < .12:
                continue
            order = 1 if dx > 0 else -1
            ls, rs = [_witness(lm, s + "_shoulder") for s in _SIDES]
            if ls and rs and (ls["x"] - rs["x"]) * x_scale * order < -_MARGIN:
                continue
            if reference_order and order != reference_order:
                continue

        candidates = {s: [] for s in _SIDES}
        for bell in bells:
            key = _key(bell)
            if key is not None and sum(_key(p) == key for p in objects) != 1:
                continue
            for side, opposite in (("left", "right"), ("right", "left")):
                wrist = wrists[side]
                if not wrist:
                    continue
                d = distance(bell, wrist)
                name = side + "_dumbbell"
                if d > _RADIUS:
                    continue
                if both:
                    if distance(bell, wrists[opposite]) - d < _MARGIN:
                        continue
                elif not (key and identities.get(key) == name and d <= _MARGIN
                          and t - history[name][0] <= _CONTIGUOUS_MS):
                    # With one hidden wrist, a nearby object is not enough to assign a new identity.
                    continue
                opposite_history = history.get(opposite + "_dumbbell")
                if opposite_history and t-opposite_history[0] <= _CONTIGUOUS_MS and key is None:
                    if distance(opposite_history[1], bell) < _MARGIN:
                        continue
                candidates[side].append(bell)
        for side, matches in candidates.items():
            if len(matches) == 1:
                name = side + "_dumbbell"
                record(name, matches[0], min(matches[0]["confidence"], wrists[side]["visibility"]))
                if order and history.get(name, (-1,))[0] == t:
                    reference_order = order
    return result
