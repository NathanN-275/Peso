"""Unreleased 2-D pulling rules. Distances are fractions of visible torso length."""
from dataclasses import dataclass
from math import acos, degrees, hypot, isfinite
from typing import Mapping

from .evidence import observed_equipment


@dataclass(frozen=True)
class PullRule:
    slug: str
    mode: str
    extended: float
    flexed: float
    excursion: float
    torso_swing: float
    phases: tuple[str, str, str]
    peak_message: str
    tracks: tuple[str, ...] = ()


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def coord(p):
    if not isinstance(p, Mapping):
        return False
    return all(number(p.get(k)) and 0 <= p[k] <= 1 for k in ("x", "y"))


def angle(a, b, c):
    u = (a[0]-b[0], a[1]-b[1])
    v = (c[0]-b[0], c[1]-b[1])
    scale = hypot(*u) * hypot(*v)
    if scale < 1e-5:
        return None
    return degrees(acos(max(-1., min(1., (u[0]*v[0] + u[1]*v[1]) / scale))))


@dataclass(frozen=True)
class Sample:
    t: float
    elbow: float
    shoulder: tuple
    hip: tuple
    wrist: tuple
    torso: float
    lean: float


def sample(frame, side):
    if not isinstance(frame, Mapping):
        return None
    t = frame.get("timestamp_ms")
    points = frame.get("landmarks")
    if not number(t) or t < 0 or not isinstance(points, Mapping):
        return None
    joints = []
    for joint in ("shoulder", "elbow", "wrist", "hip"):
        p = points.get(f"{side}_{joint}")
        if not coord(p) or not number(p.get("visibility")) or not .6 <= p["visibility"] <= 1:
            return None
        joints.append((p["x"], p["y"]))
    s, e, w, h = joints
    elbow = angle(s, e, w)
    length = hypot(s[0]-h[0], s[1]-h[1])
    if elbow is None or length < .04:
        return None
    lean = degrees(acos(max(-1., min(1., (h[1]-s[1])/length))))
    return Sample(t, elbow, s, h, w, length, lean)


def traveled(cfg, start, peak):
    scale = start.torso
    if cfg.mode == "bodyweight":
        # Body rises beneath relatively stationary hands (not a pulldown).
        wrist_motion = hypot(start.wrist[0]-peak.wrist[0], start.wrist[1]-peak.wrist[1])
        return (start.shoulder[1]-peak.shoulder[1] >= cfg.excursion*scale
                and start.hip[1]-peak.hip[1] >= .7*cfg.excursion*scale
                and wrist_motion <= .25*scale)
    if cfg.mode == "pulldown":
        # Hand descends relative to shoulder while the seated trunk stays put.
        return (peak.wrist[1]-start.wrist[1] >= cfg.excursion*scale
                and abs(start.hip[1]-peak.hip[1]) <= .25*scale
                and start.wrist[1] < start.shoulder[1])
    axis = 0 if cfg.mode == "horizontal_row" else 1
    def distance(p):
        return abs(p.wrist[axis]-p.shoulder[axis])
    return distance(start)-distance(peak) >= cfg.excursion*scale


def cycles(cfg, samples):
    completed = []
    start = peak = previous = None
    lo = hi = None
    for p in samples:
        if p is None or previous is not None and not 0 < p.t-previous <= 500:
            start = peak = None
        previous = p.t if p else None
        if p is None:
            continue
        if start is not None and p.t-start.t > 10000:
            start = peak = None
        if start is not None:
            lo, hi = min(lo, p.lean), max(hi, p.lean)
        if p.elbow >= cfg.extended:
            if peak and p.t-start.t >= 400 and traveled(cfg, p, peak):
                completed.append((start, peak, p, hi-lo))
            start, peak, lo, hi = p, None, p.lean, p.lean
        elif start and p.elbow <= cfg.flexed and traveled(cfg, start, p):
            if peak is None or p.elbow < peak.elbow:
                peak = p
    return completed


def check(name, confidence, message, timestamp):
    return {"id": name, "confidence": confidence, "message": message, "timestamp_ms": timestamp}


def point_distance(a, b):
    return hypot(a[0]-b[0], a[1]-b[1])


def track_check(name, tracks, side_samples, working_side, start, peak, end):
    """Only measure observed equipment that follows the visible row, not a wrist proxy."""
    withheld = check(f"{name}_path", "unreliable",
                     f"Keep the {name.replace('_', ' ')} and working arm visible together through the repetition.",
                     start.t)
    scale = start.torso
    times = [t for t in side_samples[working_side] if start.t <= t <= end.t]
    track = tracks.get(name, {})
    if len(times) < 3 or any(t not in track for t in times):
        return withheld

    anchor_side = working_side if name == "barbell" else name.split("_", 1)[0]
    opposite = "right" if anchor_side == "left" else "left"
    other = side_samples[opposite]
    primary = side_samples[anchor_side]
    if any(t not in primary for t in times):
        return withheld

    path = [track[t] for t in times]
    anchor = [primary[t].wrist for t in times]
    dual = [t for t in times if t in other]
    if name == "barbell" and len(dual) == len(times):
        # The visible detector point may be at bar center, not at either hand.
        # Both hands must additionally show a compatible vertical row.
        paired = [other[t].wrist for t in times]
        if (any(abs(a[1]-b[1]) > .45*scale for a,b in zip(anchor,paired))
                or min(other[t].wrist[1]-other[peak.t].wrist[1] for t in (start.t,end.t)) < .12*scale):
            return withheld
        anchor = [((a[0]+b[0])/2, (a[1]+b[1])/2) for a,b in zip(anchor, paired)]
    elif name != "barbell" and dual:
        # If visible hands overlap or the other hand fits better, side attribution is unresolved.
        preference = sum(point_distance(track[t], other[t].wrist)-point_distance(track[t], primary[t].wrist)
                         for t in dual) / len(dual)
        if preference < .08*scale:
            return withheld

    proximity = .35 if name == "barbell" else .27
    if any(point_distance(a, p) > proximity*scale for a,p in zip(anchor,path)):
        return withheld
    top = times.index(peak.t)
    wrist_rise = min(anchor[0][1], anchor[-1][1])-anchor[top][1]
    equipment_rise = min(path[0][1], path[-1][1])-path[top][1]
    if wrist_rise < .15*scale or equipment_rise < max(.13*scale, .45*wrist_rise):
        return withheld
    # Reject single-frame jumps mismatched to hand motion even if each point lies nearby.
    if any(point_distance((b[0]-a[0], b[1]-a[1]), (q[0]-p[0], q[1]-p[1])) > .34*scale
           for a,b,p,q in zip(anchor,anchor[1:],path,path[1:])):
        return withheld

    drift = max(p[0] for p in path)-min(p[0] for p in path)
    travel = max(p[1] for p in path)-min(p[1] for p in path)
    return check(f"{name}_path", "reliable",
                 f"Observed vertical travel {travel/scale:.2f} torso lengths; horizontal span {drift/scale:.2f}.", start.t)

def analyze_pull(cfg, frames, *, view, equipment):
    frames = list(frames or [])
    times = [f["timestamp_ms"] for f in frames if isinstance(f, Mapping) and number(f.get("timestamp_ms")) and f["timestamp_ms"] >= 0]
    first = int(times[0]) if times else 0
    valid_view = view == "side"
    result = {"reps": [], "checks": []}
    checks = result["checks"]
    # Never stitch left and right landmarks to make a repetition.
    sides = ("left", "right")
    series = {side: [sample(f, side) for f in frames] for side in sides} if valid_view else {}
    candidates = {side: cycles(cfg, seq) for side,seq in series.items()}
    working_side = max(candidates, key=lambda side: len(candidates[side]), default=None)
    reps = candidates.get(working_side, [])
    side_samples = {side: {p.t:p for p in seq if p is not None} for side,seq in series.items()}
    tracks = {name: {p["timestamp_ms"]:(p["x"],p["y"]) for p in track}
              for name,track in observed_equipment(equipment).items()} if cfg.tracks else {}
    if not reps:
        reason = ("Record from the side to assess this motion." if not valid_view else
                  "No complete, clearly visible repetition; keep the arm and trunk in frame.")
        for name in ("elbow_excursion", "torso_motion", *(f"{t}_path" for t in cfg.tracks)):
            checks.append(check(name, "unreliable", reason, first))
    for start, peak, end, swing in reps:
        result["reps"].append({"start_ms": start.t, "end_ms": end.t, "phases": [
            {"name": name, "start_ms": a, "end_ms": b} for name,a,b in zip(
                cfg.phases,(start.t,peak.t,peak.t),(peak.t,peak.t,end.t))]})
        checks.append(check("elbow_excursion","reliable",cfg.peak_message,peak.t))
        checks.append(check("torso_motion","reliable",
                            f"Visible trunk angle changed by {swing:.0f}°." +
                            (" Compare trunk position at the start and finish." if swing > cfg.torso_swing else ""),peak.t))
        checks.extend(track_check(name, tracks, side_samples, working_side, start, peak, end) for name in cfg.tracks)
    if cfg.mode in ("bodyweight","pulldown"):
        checks.append(check("grip_orientation","unreliable",
                            "Grip orientation cannot be determined from arm landmarks.", first))
    return result
