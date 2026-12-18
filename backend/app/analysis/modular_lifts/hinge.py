"""Conservative, offline side-view hinge observations; thresholds are not validated."""
from __future__ import annotations

from dataclasses import dataclass
import math
from collections.abc import Mapping


@dataclass(frozen=True)
class HingeRule:
    slug: str
    top_start: bool
    folded_hip: float
    extended_hip: float
    extended_knee: float
    setup_description: str
    path_target: str
    min_folded_knee: float = 0.0


@dataclass(frozen=True)
class Sample:
    t: int
    side: str
    hip: float
    knee: float
    tilt: float
    ankle: tuple[float, float]


def _finite(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _point(node):
    if not isinstance(node, Mapping):
        return None
    x, y, v = (node.get(k) for k in ("x", "y", "visibility"))
    if not all(_finite(n) and 0 <= n <= 1 for n in (x, y, v)) or v < .65:
        return None
    return (x, y), v


def _angle(a, b, c):
    x, y = a[0]-b[0], a[1]-b[1]
    u, v = c[0]-b[0], c[1]-b[1]
    denominator = math.hypot(x, y)*math.hypot(u, v)
    if denominator < 1e-6:
        return None
    return math.degrees(math.acos(max(-1., min(1., (x*u+y*v)/denominator))))


def _sample(frame, prefer=None):
    """Keep one anatomical side for a whole cycle. No mixing occluded joints."""
    if not isinstance(frame, Mapping):
        return None
    t, lm = frame.get("timestamp_ms"), frame.get("landmarks")
    if not _finite(t) or t < 0 or not isinstance(lm, Mapping):
        return None
    options = []
    for side in ("left", "right"):
        pts = [_point(lm.get(f"{side}_{name}")) for name in ("shoulder", "hip", "knee", "ankle")]
        if not all(pts):
            continue
        shoulder, hip, knee, ankle = [pt[0] for pt in pts]
        ha, ka = _angle(shoulder, hip, knee), _angle(hip, knee, ankle)
        if ha is None or ka is None or hip[1]-shoulder[1] <= .02 or ankle[1]-hip[1] <= .04:
            continue
        tilt = math.degrees(math.atan2(abs(shoulder[0]-hip[0]), hip[1]-shoulder[1]))
        options.append((side == prefer, min(pt[1] for pt in pts),
                        Sample(int(t), side, ha, ka, tilt, ankle)))
    return max(options, key=lambda opt: opt[:2])[2] if options else None


def _stages(samples, rule):
    """Confirm two samples at each endpoint, with transit between; no partials."""
    def zone(s):
        if s.hip <= rule.folded_hip and s.knee >= rule.min_folded_knee:
            return "fold"
        if s.hip >= rule.extended_hip and s.knee >= rule.extended_knee:
            return "top"
        return "transit"

    target = ["top", "fold", "top"] if rule.top_start else ["fold", "top"]
    n = 0
    first = last = None
    milestones = []
    moved = False
    for i, s in enumerate(samples):
        z = zone(s)
        if z == "transit" and n:
            moved = True
        if z != target[n]:
            first = last = None
            continue
        if first is None:
            first = i
        last = i
        if last == first or (n and not moved):
            continue
        milestones.append(first)
        n += 1
        moved = False
        first = last = None
        if n < len(target):
            continue
        a, b = milestones[0], milestones[-1]
        duration = samples[b].t-samples[a].t
        if 350 <= duration <= 30000:
            yield samples[a:b+1], [samples[j] for j in milestones]
        # A completed RDL's top is also the start position for the next RDL.
        n = 1 if rule.top_start else 0
        milestones = [b] if rule.top_start else []


def _segments(frames):
    segment = []
    for frame in frames:
        s = _sample(frame, segment[-1].side if segment else None)
        if segment and (s is None or s.side != segment[-1].side
                        or not 0 < s.t-segment[-1].t <= 500
                        or math.dist(s.ankle, segment[0].ankle) > .075):
            yield segment
            segment = []
        if s is not None:
            segment.append(s)
    if segment:
        yield segment


def _check(key, confidence, message, at):
    return {"id": key, "confidence": confidence, "message": message, "timestamp_ms": at}


_VISUAL = {"observed", "manual", "manual_barbell", "detected", "detector"}


def _observable_track(equipment, start, end):
    rows = equipment.get("barbell") if isinstance(equipment, Mapping) else None
    if not isinstance(rows, (list, tuple)):
        return []
    accepted = {}
    for row in rows:
        if not isinstance(row, Mapping) or not isinstance(row.get("source"), str) or row["source"] not in _VISUAL:
            continue
        t, x, y, conf = (row.get(k) for k in ("timestamp_ms", "x", "y", "confidence"))
        if not all(_finite(n) for n in (t, x, y, conf)):
            continue
        if start <= t <= end and 0 <= x <= 1 and 0 <= y <= 1 and .7 <= conf <= 1:
            accepted[int(t)] = (int(t), x, y)
    points = sorted(accepted.values())
    if len(points) < 3:
        return []
    # Refuse to infer the whole path from an endpoint cluster or a large gap.
    gap = min(350, (end-start)*.4)
    if points[0][0]-start > gap or end-points[-1][0] > gap:
        return []
    if any(b[0]-a[0] > gap for a, b in zip(points, points[1:])):
        return []
    return points


def analyze_hinge(rule, frames, *, view="side", equipment=None):
    reps, checks = [], []
    ids = ("hip_hinge", "torso_position", "lockout", "bar_path")
    if view != "side":
        reason = "Use a fixed side view with the shoulder, hip, knee, ankle and load visible."
        return {"reps": [], "checks": [_check(k, "unreliable", reason, None) for k in ids]}
    for segment in _segments(frames):
        for seq, marks in _stages(segment, rule):
            a, b = marks[0].t, marks[-1].t
            if rule.top_start:
                folded = marks[1]
                spans = [("descent", a, folded.t), ("ascent", folded.t, b)]
            else:
                folded = marks[0]
                spans = [("low_setup", a, a), ("ascent", a, b)]
            spans.append(("standing_finish", b, b))
            phases = [{"name": name, "start_ms": start, "end_ms": end}
                      for name, start, end in spans]
            reps.append({"start_ms": a, "end_ms": b, "phases": phases})
            checks.append(_check("hip_hinge", "limited", rule.setup_description, folded.t))
            tilt = max(seq, key=lambda s: s.tilt)
            checks.append(_check("torso_position", "limited",
                                 "Greatest visible torso inclination in this rep; "
                                 "the shoulder-to-hip line does not measure spine shape.", tilt.t))
            checks.append(_check("lockout", "limited",
                                 "The visible hip and knee returned to an extended position; "
                                 "this side view is not a competition lockout judgment.", b))
            track = _observable_track(equipment, a, b)
            if track:
                origin = track[0][1]
                furthest = max(track, key=lambda p: abs(p[1]-origin))
                checks.append(_check("bar_path", "limited",
                                     f"{rule.path_target}: maximum observed horizontal displacement "
                                     f"from its start was {abs(furthest[1]-origin)*100:.1f}% of frame width. "
                                     "Camera movement also affects this measurement.", furthest[0]))
            else:
                checks.append(_check("bar_path", "unreliable",
                                     f"Keep the {rule.path_target.lower()} visible throughout the rep; "
                                     "no equipment path assessment.", None))
    if not reps:
        checks = [_check(k, "unreliable", "No complete, continuously visible side-view rep; "
                         "include the setup and standing finish.", None) for k in ids]
    return {"reps": reps, "checks": checks}

