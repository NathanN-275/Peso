"""Unpublished Phase 1 motion rules. Signals are 2-D; they are not 3-D form scores."""
from math import acos, degrees, hypot, isfinite

MAX_GAP_MS = 500
MIN_CYCLE_MS = 350
MIN_VIS = 0.65
OBSERVED_SOURCES = {"observed", "detector", "manual", "manual_barbell", "detected"}


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x)


def point(frame, side, name):
    p = frame.get("landmarks", {}).get(f"{side}_{name}")
    if not isinstance(p, dict) or not all(number(p.get(k)) for k in ("x", "y", "visibility")):
        return None
    if (not MIN_VIS <= p["visibility"] <= 1 or not 0 <= p["x"] <= 1 or not 0 <= p["y"] <= 1
            or p.get("visual_only")
            or p.get("chain_valid") is False or p.get("tracking_state") in {"uncertain", "estimated"}
            or p.get("accepted_source") in {"gap", "predicted"}):
        return None
    return p["x"], p["y"]


def signal(frame, side, family, posture):
    if not isinstance(frame.get("landmarks"), dict):
        return None
    if family == "squat":
        hip, knee, ankle = [point(frame, side, j) for j in ("hip", "knee", "ankle")]
        if not all((hip, knee, ankle)) or ankle[1] - knee[1] <= 0.025:
            return None
        # A same-axis ratio avoids pretending normalized x/y are square pixels.
        return (knee[1] - hip[1]) / (ankle[1] - knee[1])
    sh, el, wr, hip = [point(frame, side, j) for j in ("shoulder", "elbow", "wrist", "hip")]
    if not all((sh, el, wr, hip)):
        return None
    # Reject an incompatible setup without trying to identify the selected movement.
    dx, dy = abs(sh[0] - hip[0]), hip[1] - sh[1]
    if posture == "flat" and abs(dy) > dx:
        return None
    if posture == "incline" and not (dx > 0.04 and dy > 0.025):
        return None
    if posture == "upright" and not (dy > 0.05 and dy > dx):
        return None
    a, b = (sh[0]-el[0], sh[1]-el[1]), (wr[0]-el[0], wr[1]-el[1])
    scale = hypot(*a) * hypot(*b)
    if scale < 0.0004 or wr[1] > sh[1] + 0.06:
        return None
    # A projected motion discriminator, never a measured anatomical angle.
    extension = degrees(acos(max(-1, min(1, (a[0]*b[0] + a[1]*b[1])/scale))))
    if posture == "upright" and extension >= 150 and sh[1] - wr[1] < .45 * dy:
        # A straight elbow at shoulder level is a sideways reach, not an overhead phase.
        return None
    return extension


def check(name, quality, message, t):
    return {"id": name, "confidence": quality, "message": message, "timestamp_ms": t}


def observed_drift(equipment, name, start, end):
    if not isinstance(equipment, dict) or not isinstance(equipment.get(name), (tuple, list)):
        return None
    samples = []
    for p in equipment[name]:
        if not isinstance(p, dict) or not number(p.get("timestamp_ms")):
            return None
        t = p["timestamp_ms"]
        if not start <= t <= end:
            continue
        if (not all(number(p.get(k)) for k in ("x", "y", "confidence"))
                or not isinstance(p.get("source"), str) or p["source"] not in OBSERVED_SOURCES):
            return None
        if not 0.65 <= p["confidence"] <= 1 or not 0 <= p["x"] <= 1 or not 0 <= p["y"] <= 1:
            return None
        if samples and not 0 < t-samples[-1][0] <= MAX_GAP_MS:
            return None
        samples.append((t, p["x"]))
    if (len(samples) < 3 or samples[0][0] - start > 100 or end - samples[-1][0] > 100):
        return None
    xs = [x for _, x in samples]
    return max(xs) - min(xs)



def feature_check(rule, frame, side, t):
    """Report a visible landmark relationship, not a universal correctness cutoff."""
    feature = rule["feature"]
    joints = {"hip_knee_height": ("hip", "knee"), "front_elbow_height": ("elbow", "shoulder"),
              "goblet_hand_height": ("wrist", "shoulder"), "zercher_elbow_height": ("elbow", "hip"),
              "wrist_elbow_offset": ("wrist", "elbow"), "wrist_shoulder_offset": ("wrist", "shoulder")}
    first, second = joints[feature]
    a, b = (point(frame, side, key) for key in (first, second))
    if not a or not b:
        return check(feature, "unreliable", f"Keep the {first} and {second} visible to compare their positions.", t)
    horizontal = "offset" in feature
    axis = 0 if horizontal else 1
    delta = a[axis] - b[axis]
    position = (("right of" if delta > 0 else "left of") if horizontal
                else ("below" if delta > 0 else "above"))
    if abs(delta) < 0.015:
        desc = f"approximately aligned with the {second} in {'horizontal position' if horizontal else 'height'}"
    else:
        desc = f"{abs(delta):.1%} of the frame {'width' if horizontal else 'height'} {position} the {second}"
    return check(feature, "limited", f"At the measured reversal the {first} was {desc} in this view. "
                 + rule["feature_boundary"], t)

def run(rule, frames, *, view="side", equipment=None):
    checks, reps = [], []
    if view != "side":
        return {"reps": [], "checks": [check("camera_view", "unreliable",
                "Use a side view for this experimental motion check.", 0)]}
    family, posture = rule["family"], rule["posture"]
    lo, hi = rule["motion_thresholds"]
    reverse = rule["start_flexed"]
    def ready(x):
        return x <= lo if reverse else x >= hi
    def far(x):
        return x >= hi if reverse else x <= lo

    side = start = mid = peak = last = None
    for frame in frames:
        if not isinstance(frame, dict) or not number(frame.get("timestamp_ms")) or frame["timestamp_ms"] < 0:
            side = start = mid = peak = last = None
            continue
        t = frame["timestamp_ms"]
        if last is not None and t <= last:
            # An out-of-order clip has no trustworthy global time base.
            return {"reps": [], "checks": [check("timestamps", "unreliable",
                    "Frame times are not strictly increasing.", t)]}
        if last is not None and t-last > MAX_GAP_MS:
            side = start = mid = peak = None
        last = t
        if side is None:
            for candidate in ("left", "right"):
                v = signal(frame, candidate, family, posture)
                if v is not None and ready(v):
                    side = candidate
                    break
        v = signal(frame, side, family, posture) if side else None
        if v is None:
            side = start = mid = peak = None
            continue
        if mid is None:
            if ready(v):
                start = t
            elif start is not None and far(v):
                mid, peak, turn_frame = t, v, frame
            continue
        if (reverse and v > peak) or (not reverse and v < peak):
            mid, peak, turn_frame = t, v, frame
        if not ready(v):
            continue
        if t-start >= MIN_CYCLE_MS:
            phase_a, phase_b = rule["phase_names"]
            reps.append({"start_ms": start, "end_ms": t, "phases": [
                {"name": phase_a, "start_ms": start, "end_ms": mid},
                {"name": phase_b, "start_ms": mid, "end_ms": t}]})
            checks.append(check(rule["motion_check"], "limited", rule["motion_message"], mid))
            checks.append(feature_check(rule, turn_frame, side, mid))
            name = rule["equipment_track"]
            delta = observed_drift(equipment, name, start, t) if name else None
            if delta is not None:
                checks.append(check("equipment_travel", "limited",
                    f"The observed {name} moved across {delta:.1%} of the frame width; this is not a body-relative path.", mid))
            else:
                checks.append(check("equipment_visibility", "unreliable", rule["equipment_message"], mid))
        start, mid, peak = t, None, None
    if not reps:
        checks.append(check("complete_cycle", "unreliable",
            "No complete cycle with a continuously visible joint chain. Keep the full movement in frame.", last or 0))
    return {"reps": reps, "checks": checks}
