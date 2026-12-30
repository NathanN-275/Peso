"""Synthetic key poses for isolated Olympic phase and dispatcher contracts."""
from app.analysis.modular_lifts.runner import analyze_experimental
from app.analysis.modular_lifts.olympic_clean import JOINTS


# tuple: hip (x, y), shoulder, knee, elbow, wrist, bar (same x as wrist)
POSE = {
    "floor": ((.43,.56),(.53,.40),(.57,.66),(.51,.64),(.52,.85),.85),
    "hang": ((.45,.49),(.53,.31),(.51,.65),(.51,.44),(.52,.60),.60),
    "pull": ((.49,.49),(.53,.26),(.51,.64),(.55,.32),(.54,.44),.44),
    "turn": ((.49,.49),(.53,.26),(.51,.64),(.53,.36),(.58,.32),.32),
    "rack_high": ((.47,.54),(.53,.30),(.61,.66),(.61,.36),(.59,.30),.30),
    "rack_deep": ((.43,.71),(.53,.43),(.59,.65),(.61,.49),(.59,.44),.44),
    "rack_undecided": ((.46,.62),(.53,.41),(.55,.64),(.61,.46),(.59,.41),.41),
    "rack_stand": ((.50,.45),(.53,.24),(.51,.65),(.61,.29),(.59,.24),.24),
    "rack_dip": ((.46,.52),(.53,.31),(.61,.67),(.61,.37),(.59,.31),.31),
    "jerk_drive": ((.49,.41),(.53,.22),(.51,.63),(.59,.24),(.59,.18),.18),
    "jerk_catch": ((.45,.51),(.53,.32),(.62,.68),(.56,.19),(.56,.07),.07),
    "overhead_stand": ((.50,.45),(.53,.24),(.51,.65),(.55,.15),(.56,.05),.05),
}
CLEAN_HIGH = ("floor", "floor", "pull", "turn", "rack_high", "rack_stand", "rack_stand")
CLEAN_DEEP = ("floor", "floor", "pull", "turn", "rack_deep", "rack_stand", "rack_stand")
CLEAN_HANG = ("hang", "hang", "pull", "turn", "rack_high", "rack_stand", "rack_stand")
JERK = ("rack_stand", "rack_stand", "rack_dip", "jerk_drive", "jerk_catch",
        "overhead_stand", "overhead_stand")


def observation(sequence):
    frames, tracks = [], {"barbell": []}
    for i, pose in enumerate(sequence):
        hip, shoulder, knee, elbow, wrist, bar_y = POSE[pose]
        timestamp = i * 100
        lm = {f"left_{j}": dict(x=x, y=y, visibility=.95)
              for j, (x,y) in zip(JOINTS, ((.51,.91), knee, hip, shoulder, elbow, wrist))}
        frames.append({"timestamp_ms": timestamp, "landmarks": lm})
        tracks["barbell"].append({"timestamp_ms": timestamp, "x": wrist[0], "y": bar_y,
                                  "source": "detected", "confidence": .95})
    return frames, tracks


def dispatched(name, sequence, view="side"):
    frames, tracks = observation(sequence)
    result = analyze_experimental(name, frames, view=view, equipment=tracks)
    assert result["availability"] == "experimental"
    assert not result["public_coaching"]
    assert result["family"] == "olympic"
    return result
