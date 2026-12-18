"""Conservative experimental side-view phase rules for barbell clean and jerk.

The detector uses observed geometry only, not inferred or occlusion-filled bar
positions. Thresholds and cue semantics are candidates, not release evidence.
"""
from bisect import bisect_left
from collections.abc import Mapping
from dataclasses import dataclass

from .evidence import finite, observed_equipment


MAX_STEP_MS = 250
MATCH_MS = 85
RESET_MS = 5000
MIN_VIS = .65
JOINTS = ("ankle", "knee", "hip", "shoulder", "elbow", "wrist")


@dataclass(frozen=True)
class Sample:
    time: float
    joints: dict
    bar: dict

    def y(self, joint):
        return self.joints[joint]["y"]

    def x(self, joint):
        return self.joints[joint]["x"]

    @property
    def scale(self):
        return self.y("ankle") - self.y("shoulder")

    @property
    def standing(self):
        return (self.y("knee") - self.y("hip") >= .22 * self.scale
                and abs(self.x("hip") - self.x("knee")) <= .2 * self.scale
                and abs(self.x("ankle") - self.x("knee")) <= .13 * self.scale)

    @property
    def rack(self):
        # Look for a visible front-rack pose and an independent bar observation.
        return (abs(self.bar["y"] - self.y("shoulder")) <= .105 * self.scale
                and abs(self.bar["y"] - self.y("wrist")) <= .15 * self.scale
                and abs(self.bar["x"] - self.x("wrist")) <= .15 * self.scale
                and (self.x("elbow") - self.x("shoulder"))
                * (self.x("wrist") - self.x("shoulder")) > 0
                and abs(self.x("elbow") - self.x("shoulder")) >= .045 * self.scale
                and self.y("elbow") <= self.y("shoulder") + .18 * self.scale)

    @property
    def overhead(self):
        return (self.bar["y"] <= self.y("shoulder") - .20 * self.scale
                and self.y("shoulder") - self.y("elbow") >= .075 * self.scale
                and self.y("elbow") - self.y("wrist") >= .08 * self.scale
                and abs(self.bar["x"] - self.x("wrist")) <= .14 * self.scale
                and abs(self.bar["y"] - self.y("wrist")) <= .09 * self.scale)


def _point_valid(p):
    return (isinstance(p, Mapping) and all(finite(p.get(k)) for k in ("x", "y", "visibility"))
            and MIN_VIS <= p["visibility"] <= 1 and 0 <= p["x"] <= 1 and 0 <= p["y"] <= 1)


def _segments(frames, equipment):
    """Keep one anatomical side and break explicitly at any unusable sample."""
    points = observed_equipment(equipment).get("barbell", [])
    if not points:
        return []
    valid = {}
    for side in ("left", "right"):
        valid[side] = []
        for f in frames:
            lm = f.get("landmarks", {})
            joints = {joint: lm.get(f"{side}_{joint}") for joint in JOINTS}
            valid[side].append(joints if all(_point_valid(p) for p in joints.values()) else None)
    side = max(valid, key=lambda s: sum(row is not None for row in valid[s]))
    timestamps = [p["timestamp_ms"] for p in points]
    segments = []
    active = []
    last_bar = -1
    for frame, joints in zip(frames, valid[side]):
        t = frame["timestamp_ms"]
        i = bisect_left(timestamps, t)
        candidates = [j for j in (i-1, i) if 0 <= j < len(points)]
        j = min(candidates, key=lambda j: abs(timestamps[j]-t))
        if (joints is None or joints["ankle"]["y"] - joints["shoulder"]["y"] < .20
                or abs(points[j]["x"] - joints["wrist"]["x"]) > .18
                or abs(timestamps[j]-t) > MATCH_MS or j <= last_bar):
            if active:
                segments.append(active)
                active = []
            continue
        if active and (t - active[-1].time > MAX_STEP_MS
                       or timestamps[j] - timestamps[last_bar] > MAX_STEP_MS):
            segments.append(active)
            active = []
        active.append(Sample(t, joints, points[j]))
        last_bar = j
    if active:
        segments.append(active)
    return segments


def _phase(name, start, end):
    return {"name": name, "start_ms": start, "end_ms": end}


def _rep(phases):
    return {"start_ms": phases[0]["start_ms"], "end_ms": phases[-1]["end_ms"], "phases": phases}


def _start(s):
    # Depth alone cannot establish a hang start: the bar must clearly be off
    # the floor and below the hip, near the knee, and the body not on the floor.
    y = s.bar["y"]
    if (s.y("ankle") - .14 * s.scale <= y <= s.y("ankle") + .05 * s.scale
            and y - s.y("knee") >= .14 * s.scale):
        return "floor"
    if (s.y("hip") + .10 * s.scale <= y <= s.y("knee") + .08 * s.scale
            and y < s.y("ankle") - .19 * s.scale):
        return "hang"
    return None


def _cleans(seg):
    events = []
    i = 0
    while i + 5 < len(seg):
        a, b = seg[i:i+2]
        origin = _start(a)
        if (not origin or origin != _start(b)
                or abs(a.bar["y"] - b.bar["y"]) > .045 * a.scale):
            i += 1
            continue
        pull = turn = catch = recovery = None
        deepest = float("-inf")
        for j in range(i+2, len(seg)):
            s = seg[j]
            if s.time - b.time > RESET_MS:
                break
            if pull is None:
                if (s.bar["y"] <= s.y("hip") and b.bar["y"] - s.bar["y"] >= .13 * b.scale
                        and not s.rack):
                    pull = j
                elif _start(s) == origin and abs(s.bar["y"]-b.bar["y"]) <= .045*a.scale:
                    # Slide along a stationary setup; don't lock onto the first idle frame.
                    break
            elif turn is None and (
                s.bar["y"] <= s.y("shoulder") + .30 * (s.y("hip")-s.y("shoulder"))
                and b.bar["y"] - s.bar["y"] >= .28 * b.scale
            ):
                # Require a distinct upper pull/turnover sample, not an already racked bar.
                if s.rack:
                    break
                turn = j
            elif turn is not None:
                if not s.rack:
                    if catch is not None or s.time - seg[turn].time > 450 or s.bar["y"] >= s.y("hip"):
                        break
                    continue
                if catch is None:
                    if s.standing or s.y("hip") - min(seg[pull].y("hip"), seg[turn].y("hip")) < .045*b.scale:
                        break
                    catch = j
                deepest = max(deepest, (s.y("hip") - s.y("knee")) / s.scale)
                if j > catch and s.standing and seg[j-1].standing:
                    recovery = j
                    break
        if recovery is None:
            i += 1
            continue
        depth = ("deep" if deepest >= .02 else "high" if deepest <= -.09 else "ambiguous")
        phases = [_phase("pull", b.time, seg[pull].time),
                  _phase("turnover", seg[pull].time, seg[catch].time),
                  _phase("catch", seg[catch].time, seg[recovery-1].time),
                  _phase("recovery", seg[recovery-1].time, seg[recovery].time)]
        events.append((origin, depth, _rep(phases), recovery, seg[catch].time))
        i = recovery + 1
    return events


def _jerks(seg):
    events = []
    i = 0
    while i + 6 < len(seg):
        a, b = seg[i:i+2]
        if not (a.rack and b.rack and a.standing and b.standing):
            i += 1
            continue
        dip = drive = catch = recovery = None
        highest_hip = b.y("hip")
        for j in range(i+2, len(seg)):
            s = seg[j]
            if s.time - b.time > RESET_MS:
                break
            if dip is None:
                if (s.rack and s.y("hip") - b.y("hip") >= .065 * b.scale
                        and s.bar["y"] - b.bar["y"] >= .035 * b.scale
                        and abs(s.x("hip")-b.x("hip")) <= .15*b.scale):
                    dip = j
                elif not s.rack or s.standing:
                    break
            elif drive is None:
                if s.rack and s.y("hip") >= seg[dip].y("hip"):
                    dip = j
                elif (seg[dip].y("hip") - s.y("hip") >= .085 * b.scale
                      and seg[dip].bar["y"] - s.bar["y"] >= .12 * b.scale
                      and not s.overhead):
                    drive = j
                    highest_hip = s.y("hip")
                elif s.overhead:
                    break
            elif catch is None:
                if s.time - seg[drive].time > 500:
                    break
                if (s.overhead and s.y("hip") - highest_hip >= .055 * b.scale
                        and not s.standing):
                    catch = j
                elif not s.overhead:
                    highest_hip = min(highest_hip, s.y("hip"))
            elif not s.overhead:
                break
            elif s.standing and seg[j-1].standing:
                recovery = j
                break
        if recovery is None:
            i += 1
            continue
        phases = [_phase("dip", b.time, seg[dip].time),
                  _phase("drive", seg[dip].time, seg[catch].time),
                  _phase("catch", seg[catch].time, seg[recovery-1].time),
                  _phase("recovery", seg[recovery-1].time, seg[recovery].time)]
        events.append((_rep(phases), i+1, recovery, seg[catch].time))
        i = recovery + 1
    return events


def _check(name, time=None):
    return {"id": name, "confidence": "reliable" if time is not None else "unreliable",
            "message": ("Visible catch and recovery observed in this side-view sequence."
                        if time is not None else "Not enough visible evidence to assess this lift."),
            "timestamp_ms": time}


def analyze_olympic(frames, *, view, equipment, mode):
    supported_modes = {"clean", "power_clean", "hang_clean", "squat_clean", "jerk", "clean_and_jerk"}
    if mode not in supported_modes:
        raise ValueError("Unknown clean-family mode")
    names = (["clean_catch", "jerk_catch"] if mode == "clean_and_jerk" else
             ["jerk_catch"] if mode == "jerk" else ["clean_catch"])
    reps, checks = [], []
    for seg in _segments(frames, equipment) if view == "side" else []:
        if mode == "jerk":
            for rep, _, _, catch in _jerks(seg):
                reps.append(rep)
                checks.append(_check(names[0], catch))
            continue
        clean_events = _cleans(seg)
        if mode != "clean_and_jerk":
            for origin, depth, rep, _, catch in clean_events:
                expected_origin = "hang" if mode == "hang_clean" else "floor"
                expected_depth = {"power_clean": "high", "squat_clean": "deep"}.get(mode)
                if origin == expected_origin and (expected_depth is None or depth == expected_depth):
                    reps.append(rep)
                    checks.append(_check(names[0], catch))
            continue
        jerks = _jerks(seg)
        for origin, _, clean, recovered, catch in clean_events:
            if origin != "floor":
                continue
            for jerk, started, _, jerk_catch in jerks:
                if (recovered <= started and 0 <= jerk["start_ms"] - clean["end_ms"] <= 3000
                        and all(s.rack and s.standing for s in seg[recovered:started+1])):
                    phases = [{**p, "name": f"{kind}_{p['name']}"}
                              for kind, rep in (("clean", clean), ("jerk", jerk)) for p in rep["phases"]]
                    reps.append(_rep(phases))
                    checks.extend((_check(names[0], catch), _check(names[1], jerk_catch)))
                    break
    return {"reps": reps, "checks": checks or [_check(name) for name in names]}
