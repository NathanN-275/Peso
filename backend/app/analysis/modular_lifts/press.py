"""Experimental 2-D pressing mechanics. These parameters are not release-validated."""
from dataclasses import dataclass
from math import acos, atan2, degrees, hypot, isfinite
from collections.abc import Mapping


@dataclass(frozen=True)
class Press:
    slug: str
    flexed: float
    extended: float
    # There is no forced lockout or depth recommendation in these observations.
    starts_extended: bool
    context: str
    equipment: str = ""


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _unit(value):
    return _number(value) and 0 <= value <= 1


def _point(frame, side, joint):
    landmarks = frame.get("landmarks")
    p = landmarks.get(f"{side}_{joint}") if isinstance(landmarks, Mapping) else None
    if not isinstance(p, Mapping) or not all(_unit(p.get(k)) for k in ("x", "y", "visibility")):
        return None
    return p if p["visibility"] >= .55 else None


def _angle(frame, side, names):
    a, b, c = [_point(frame, side, n) for n in names]
    if any(p is None for p in (a, b, c)):
        return None
    ux, uy = a["x"] - b["x"], a["y"] - b["y"]
    vx, vy = c["x"] - b["x"], c["y"] - b["y"]
    norm = hypot(ux, uy) * hypot(vx, vy)
    if norm < .0004:
        return None
    return degrees(acos(max(-1., min(1., (ux*vx + uy*vy)/norm))))


def _cycles(frames, side, rule):
    """Find complete same-side cycles, never bridge a missing joint or >400ms gap."""
    found = []
    start = turn = previous = None
    sample_count = 0
    for index, frame in enumerate(frames):
        t = frame.get("timestamp_ms")
        angle = _angle(frame, side, ("shoulder", "elbow", "wrist"))
        if not _number(t) or t < 0 or angle is None:
            start = turn = previous = None
            sample_count = 0
            continue
        if previous is not None and not 0 < t - previous <= 400:
            start = turn = None
            sample_count = 0
        previous = t
        home = angle >= rule.extended if rule.starts_extended else angle <= rule.flexed
        far = angle <= rule.flexed if rule.starts_extended else angle >= rule.extended
        if start is None:
            if home:
                start = index
                sample_count = 1
            continue
        sample_count += 1
        if turn is None:
            if home:
                start = index
                sample_count = 1
            elif far:
                turn = index
        elif home:
            t0 = frames[start]["timestamp_ms"]
            tm = frames[turn]["timestamp_ms"]
            if sample_count >= 5 and tm - t0 >= 120 and t - tm >= 120 and t - t0 <= 15000:
                found.append((start, turn, index))
            start, turn, sample_count = index, None, 1
    return found


def _check(key, timestamp, message, confidence="limited"):
    return dict(id=key, timestamp_ms=timestamp, message=message, confidence=confidence)


def _missing(key, timestamp, why):
    return _check(key, timestamp, why, "unreliable")


def _trunk(frame, side):
    s, h = _point(frame, side, "shoulder"), _point(frame, side, "hip")
    if s is None or h is None or hypot(s["x"]-h["x"], s["y"]-h["y"]) < .08:
        return None
    return degrees(atan2(abs(s["y"]-h["y"]), abs(s["x"]-h["x"])))


def _observations(equipment, key, start, end):
    track = equipment.get(key, ()) if isinstance(equipment, Mapping) else ()
    if not isinstance(track, (list, tuple)):
        return []
    good = []
    for p in track:
        if not isinstance(p, Mapping) or p.get("source") not in ("observed","manual","manual_barbell","detected","detector"):
            continue
        if not all(_unit(p.get(k)) for k in ("x","y","confidence")) or p["confidence"] < .5:
            continue
        t = p.get("timestamp_ms")
        if _number(t) and start <= t <= end:
            good.append((t, p["y"]))
    good.sort()
    if (len(good) < 3 or good[0][0]-start > 100 or end-good[-1][0] > 100 or
        any(not 0 < b[0]-a[0] <= 400 for a,b in zip(good, good[1:]))):
        return []
    return good


def _equipment_check(equipment, rule, start, turn, end):
    if rule.equipment == "dumbbells":
        tracks = [_observations(equipment, key, start, end) for key in ("left_dumbbell","right_dumbbell")]
        key = "independent_dumbbell_timing"
        if not all(tracks):
            return _missing(key, turn, "Both dumbbells need separate, directly observed tracks over this rep.")
        # The extreme landmark is the load's low point for bench and high point for overhead.
        select = max if rule.starts_extended else min
        turns = []
        for track in tracks:
            extreme = select(y for _,y in track)
            near = [t for t,y in track if abs(y-extreme) <= .008]
            if min(abs(extreme-track[i][1]) for i in (0,-1)) < .035 or max(near)-min(near) > 300:
                return _missing(key, turn, "A distinct turning point was not visible for each dumbbell.")
            turns.append((min(near)+max(near))/2)
        travel = [round(100*(max(y for _,y in tr)-min(y for _,y in tr)),1) for tr in tracks]
        return dict(_check(key, turn, f"The observed dumbbell turning points were about {round(abs(turns[0]-turns[1]))} ms apart. Left/right vertical travel was {travel[0]}%/{travel[1]}% of image height; perspective affects this comparison."),
                    left_image_excursion=travel[0]/100, right_image_excursion=travel[1]/100)
    if rule.equipment == "barbell":
        track = _observations(equipment, "barbell", start, end)
        if not track:
            return _missing("barbell_motion", turn, "No continuous directly observed barbell track; bar motion was not assessed.")
        return _check("barbell_motion", turn, "A barbell track was visible through this cycle; its image path does not measure applied force.")
    return None


def _context(rule, frames, side, cycle, view):
    a, b, c = cycle
    at = frames[b]["timestamp_ms"]
    key = rule.context
    if key in ("bench_trunk","incline_trunk","seated_trunk"):
        readings = [_trunk(f, side) for f in frames[a:c+1]]
        if view != "side" or None in readings:
            return _missing(key, at, "A continuous side view of the hip and shoulder is needed to describe torso orientation.")
        if key == "seated_trunk":
            return _check(key, at, f"Projected torso angle changed by {round(max(readings)-min(readings))}° during this cycle; seat contact cannot be confirmed.")
        description = "Flat bench" if key == "bench_trunk" else "Incline bench"
        return _check(key, at, f"{description} setup: torso was about {round(readings[b-a])}° above image horizontal at the bottom. This is not the bench angle.")
    if key == "overhead_finish":
        wrist, shoulder = (_point(frames[b], side, j) for j in ("wrist","shoulder"))
        relation = "above" if wrist["y"] < shoulder["y"]-.03 else "not clearly above"
        return _check(key, at, f"At the top, the tracked wrist was {relation} the shoulder in the image; this is not a dumbbell path.")
    if key == "dip_depth":
        s, e = (_point(frames[b], side, j) for j in ("shoulder","elbow"))
        if view != "side":
            return _missing(key, at, "Dip depth was not described without a side view.")
        delta = s["y"]-e["y"]
        relation = "near elbow height" if abs(delta)<.04 else ("below elbow height" if delta>0 else "above elbow height")
        return _check(key, at, f"At the elbow-bend threshold the visible shoulder was {relation} in the image; this does not prescribe a target depth.")
    if key == "leg_drive_sequence":
        if view != "side":
            return _missing(key, at, "A side view is needed to compare knee bend and press timing.")
        return _leg_drive(frames, side, a, b)
    raise ValueError(f"Unknown pressing context: {key}")


def _leg_drive(frames, side, a, b):
    # Include the rack hold: elbow angle can stay at home while knees dip and extend.
    first = a
    while first > 0:
        t0, prev = frames[first].get("timestamp_ms"), frames[first-1].get("timestamp_ms")
        if not _number(prev) or not 0 < t0-prev <= 400 or frames[a]["timestamp_ms"]-prev > 900:
            break
        first -= 1
    knees = [_angle(f,side,("hip","knee","ankle")) for f in frames[first:b+1]]
    at = frames[b]["timestamp_ms"]
    if None in knees or len(knees) < 3:
        return _missing("leg_drive_sequence", at, "Hip, knee and ankle must remain visible to assess dip-to-press timing.")
    low = knees.index(min(knees))
    if low == 0 or low == len(knees)-1 or max(knees[:low])-knees[low] < 12 or max(knees[low+1:])-knees[low] < 12:
        return _missing("leg_drive_sequence", at, "No clear knee dip and extension before the top; leg drive cannot be inferred.")
    return _check("leg_drive_sequence", frames[first+low]["timestamp_ms"], "A visible knee dip and re-extension preceded the top of the press; timing does not quantify force.")


def analyze_press(frames, rule, *, view="side", equipment=None):
    frames = [f if isinstance(f, Mapping) else {} for f in frames]
    t = next((f["timestamp_ms"] for f in frames if _number(f.get("timestamp_ms")) and f["timestamp_ms"]>=0),0)
    fail = lambda message: {"reps":[],"checks":[_missing("cycle_visibility",t,message)]}
    if view not in ("side","front"):
        return fail("Unsupported camera view for this experimental rule.")
    # Keep one limb throughout; picking a new side per frame can fabricate a cycle.
    # Prefer complete observations and use visibility only to break ties.
    def side_score(side):
        cycles = _cycles(frames,side,rule)
        coverage = sum(p["visibility"] for f in frames for j in ("shoulder","elbow","wrist") if (p:=_point(f,side,j)))
        return len(cycles),coverage
    side = max(("left","right"),key=side_score)
    cycles = _cycles(frames,side,rule)
    if not cycles:
        return fail("No complete same-side press cycle was visible; no form assessment was made.")
    reps, checks = [], []
    for a,b,c in cycles:
        start, turn, end = [frames[i]["timestamp_ms"] for i in (a,b,c)]
        phases = ("lowering","pressing") if rule.starts_extended else ("pressing","lowering")
        reps.append(dict(start_ms=start, end_ms=end, phases=[
            dict(name=phases[0], start_ms=start, end_ms=turn),
            dict(name=phases[1], start_ms=turn, end_ms=end)]))
        checks.append(_context(rule,frames,side,(a,b,c),view))
        eq = _equipment_check(equipment,rule,start,turn,end)
        if eq is not None:
            checks.append(eq)
    # Do not compare across untracked reps; doing so disguises gaps in visual evidence.
    db = [c for c in checks if c["id"] == "independent_dumbbell_timing"]
    if len(db) >= 2 and all("left_image_excursion" in c for c in db):
        spreads = []
        for side_name in ("left","right"):
            values = [c[side_name+"_image_excursion"] for c in db]
            spreads.append(round((max(values)-min(values))*100,1))
        checks.append(_check("dumbbell_excursion_consistency",db[-1]["timestamp_ms"],
            f"Across {len(db)} tracked reps, the range of left/right vertical travel varied by {spreads[0]}%/{spreads[1]}% of image height. This assumes a fixed camera."))
    return dict(reps=reps,checks=checks)
