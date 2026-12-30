"""Experimental side-view snatch phase evidence; not a video-validated classifier.

Use normalized image-space thresholds, relative to the visible shin. Bar observations
must coincide with pose samples; no interpolation, wrist proxy or side stitching.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from math import hypot

from .evidence import finite, observed_equipment


@dataclass(frozen=True)
class SnatchRule:
    slug: str
    setup: str
    high_catch: bool
    min_setup_ms: int
    min_recovery_ms: int
    min_pull: float
    catch_name: str


@dataclass(frozen=True)
class Pose:
    t: float
    shoulder: tuple
    elbow: tuple
    wrist: tuple
    hip: tuple
    knee: tuple
    ankle: tuple
    shin: float

    @property
    def arm_overhead(self):
        s, e, w, scale = self.shoulder, self.elbow, self.wrist, self.shin
        # Observable projected overhead extension only. Do not infer grip/3D lockout.
        return (s[1]-e[1] >= .2*scale and e[1]-w[1] >= .2*scale
                and abs(s[0]-w[0]) <= .7*scale
                and self.arm_straightness >= .95)

    @property
    def arm_straightness(self):
        s,e,w = self.shoulder, self.elbow, self.wrist
        d = hypot(s[0]-e[0],s[1]-e[1])+hypot(w[0]-e[0],w[1]-e[1])
        return hypot(s[0]-w[0],s[1]-w[1])/d if d > .02 else 0.


def pose(frame, side):
    points = frame.get("landmarks", {})
    joints = []
    for name in ("shoulder","elbow","wrist","hip","knee","ankle"):
        v = points.get(f"{side}_{name}")
        if (not isinstance(v, Mapping) or not all(finite(v.get(k)) for k in ("x","y","visibility"))
                or not all(0 <= v[k] <= 1 for k in ("x","y")) or not .65 <= v["visibility"] <= 1):
            return None
        joints.append((v["x"],v["y"]))
    knee, ankle = joints[-2:]
    shin = hypot(knee[0]-ankle[0],knee[1]-ankle[1])
    return Pose(frame["timestamp_ms"], *joints, shin) if shin >= .07 and ankle[1]-knee[1] > .35*shin else None


def setup_matches(cfg, p, bar):
    if p.arm_straightness < .90 or bar[1] <= p.shoulder[1] or bar[1] < p.hip[1]-.25*p.shin:
        return False
    if cfg.setup == "floor":
        # Low-shin / ankle region; this does not establish plate contact with the floor.
        return p.ankle[1]-.55*p.shin <= bar[1] <= p.ankle[1]+.18*p.shin
    return p.hip[1]-.20*p.shin <= bar[1] <= p.knee[1]-.12*p.shin


def near_hand(p, bar):
    return hypot(bar[0]-p.wrist[0],bar[1]-p.wrist[1]) <= .70*p.shin


def phases_for_side(cfg, samples):
    complete, pose_only = [], []
    state, last = {}, None
    for p, bar in samples:
        if p and p.arm_overhead:
            pose_only.append(p.t)
        if not p or not bar or not near_hand(p,bar):
            state, last = {}, None
            continue
        if last is not None and not 0 < p.t-last <= 320:
            state = {}
        last = p.t
        if state and p.t-state["start"] > 9000:
            state = {}
        if (setup_matches(cfg,p,bar) and (not state.get("ready") or
                abs(bar[1]-state["y"]) <= .13*state["scale"])):
            if (not state or "pull" in state or
                    abs(bar[1]-state["y"]) > .13*p.shin):
                state = {"start":p.t, "y":bar[1], "x":bar[0], "ready":False, "scale":p.shin}
            if p.t-state["start"] >= cfg.min_setup_ms:
                state["ready"] = True
            continue
        if not state.get("ready"):
            state = {}
            continue
        k = state["scale"]
        if "pull" not in state:
            if (state["y"]-bar[1] >= cfg.min_pull*k and bar[1] <= p.hip[1]+.45*k
                    and p.arm_straightness >= .87 and bar[1] >= p.shoulder[1]+.28*k):
                state["pull"] = p.t
            continue
        if "turn" not in state:
            if (bar[1] <= p.shoulder[1]+.36*k and p.arm_straightness < .86
                    and p.elbow[1] < p.hip[1] and not p.arm_overhead):
                state["turn"], state["tall_hip"] = p.t, p.hip[1]-p.ankle[1]
            continue
        if "catch" not in state:
            if p.t-state["turn"] > 650:
                state = {}  # Do not treat a front-rack pause followed by a press as turnover.
                continue
            hip_level = p.hip[1]-p.ankle[1]
            deep_enough_to_receive = hip_level-state["tall_hip"] >= .20*k
            high = p.knee[1]-p.hip[1] >= .15*k
            if (p.arm_overhead and bar[1] < p.shoulder[1]-.60*k and deep_enough_to_receive
                    and (high or not cfg.high_catch)):
                state["catch"], state["catch_hip"] = p.t, hip_level
                state["bar_x_at_catch"] = bar[0]
            elif bar[1] > p.hip[1]+.6*k or p.arm_overhead:
                state = {}
            continue
        if not p.arm_overhead or bar[1] >= p.shoulder[1]-.6*k:
            state = {}  # Lost overhead position; don't splice on a later recovery.
            continue
        if cfg.high_catch and p.knee[1]-p.hip[1] < .15*k:
            state = {}
            continue
        standing = (state["catch_hip"]-(p.hip[1]-p.ankle[1]) >= .18*k
                    and p.knee[1]-p.hip[1] >= .70*k and p.arm_overhead)
        if not standing:
            state.pop("standing",None)
            continue
        state.setdefault("standing", p.t)
        if p.t-state["standing"] >= cfg.min_recovery_ms:
            complete.append((state,p.t))
            state = {}
    return complete, pose_only


def check(name, confidence, message, t):
    return {"id":name, "confidence":confidence, "message":message, "timestamp_ms":t}


def analyze_snatch(cfg, frames, *, view, equipment):
    frames = list(frames)
    t = frames[0]["timestamp_ms"] if frames else None
    bar = {v["timestamp_ms"]:(v["x"],v["y"]) for v in observed_equipment(equipment).get("barbell",[])}
    candidates = []
    if view == "side":
        for side in ("left","right"):
            candidates.append(phases_for_side(cfg,[(pose(f,side),bar.get(f["timestamp_ms"])) for f in frames]))
    complete, overhead = max(candidates,key=lambda r:(len(r[0]),len(r[1])),default=([],[]))
    reps, checks = [], []
    for s, end in complete:
        names = (cfg.setup+"_setup","pull","turnover",cfg.catch_name,"recovery")
        edges = (s["start"],s["pull"],s["turn"],s["catch"],s["standing"],end)
        reps.append({"start_ms":edges[0],"end_ms":end,"phases":[
            {"name":n,"start_ms":a,"end_ms":b} for n,a,b in zip(names,edges,edges[1:])]})
        checks.extend([
            check("setup_position","reliable",("The bar started in the low-shin region." if cfg.setup == "floor" else
                                             "The bar paused above the knee before the pull."),s["start"]),
            check("turnover","reliable","The observed bar rose toward the shoulder as the projected arm bent.",s["turn"]),
            check("overhead_catch","reliable",("The hip remained visibly above the knee at the overhead catch." if cfg.high_catch
                                              else "The hip lowered beneath the observed overhead bar."),s["catch"]),
            check("catch_bar_offset","reliable",
                  f"Bar at catch was {abs(s['bar_x_at_catch']-s['x'])/s['scale']:.2f} visible shin lengths from its starting horizontal position.",s["catch"]),
            check("overhead_recovery","reliable","Standing recovery with the visible arm extended overhead was sustained.",end)])
    if not complete:
        reason = ("Record a side view to review snatch phases." if view != "side" else
                  "No continuous setup, pull, turnover, overhead catch and standing recovery were confirmed. Keep the bar and full side in frame.")
        checks.extend(check(n,"unreliable",reason,t) for n in
                      ("setup_position","turnover","overhead_catch","catch_bar_offset","overhead_recovery"))
        if overhead:
            checks.append(check("visible_arm","limited","The visible arm reached overhead; this alone does not establish a bar catch or completed lift.",overhead[0]))
    return {"reps":reps,"checks":checks}
