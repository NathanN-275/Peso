from copy import deepcopy
import pytest
from app.analysis.modular_lifts.press import Press, analyze_press
from press_motion_fixtures import motion, direct_tracks

BENCH = Press("example", 100, 155, True, "bench_trunk", "dumbbells")
ANGLES = [165,135,96,120,165]


def test_two_complete_cycles_with_timed_phases():
    result = analyze_press(motion(ANGLES+ANGLES[1:]), BENCH)
    assert [(r["start_ms"],r["end_ms"]) for r in result["reps"]] == [(0,400),(400,800)]
    assert result["reps"][0]["phases"][0] == {"name":"lowering","start_ms":0,"end_ms":200}


@pytest.mark.parametrize("corruption", ["gap","elbow_hidden","nonfinite","switched_side","reversed_time","incomplete"])
def test_no_guess_when_evidence_breaks(corruption):
    frames = motion(ANGLES)
    if corruption == "gap":
        for f in frames[2:]: f["timestamp_ms"]+=600
    elif corruption == "elbow_hidden":
        frames[2]["landmarks"]["left_elbow"]["visibility"] = .2
    elif corruption == "nonfinite":
        frames[2]["landmarks"]["left_elbow"]["x"] = float("nan")
    elif corruption == "switched_side":
        for f in frames[2:]:
            f["landmarks"] = {k.replace("left","right"):v for k,v in f["landmarks"].items()}
    elif corruption == "reversed_time": frames[2]["timestamp_ms"] = 50
    else: frames.pop()
    result = analyze_press(frames,BENCH)
    assert result["reps"] == []
    assert result["checks"][0]["confidence"] == "unreliable"


@pytest.mark.parametrize("fault",["wrist_proxy","unknown","low_confidence","one_weight","stale","outside_frame","no_excursion"])
def test_dumbbell_assessment_requires_independent_direct_evidence(fault):
    left = direct_tracks([.2,.35,.55,.36,.20])
    right = deepcopy(left)
    if fault in ("wrist_proxy","unknown"):
        for p in right: p["source"]=fault
    elif fault=="low_confidence":
        for p in right: p["confidence"]=.49
    elif fault=="one_weight": right=[]
    elif fault=="stale":
        for p in right: p["timestamp_ms"]+=700
    elif fault=="outside_frame":
        for p in right:p["x"]=1.2
    else:
        for p in right:p["y"]=.5
    out = analyze_press(motion(ANGLES),BENCH,equipment={"left_dumbbell":left,"right_dumbbell":right})
    check = next(c for c in out["checks"] if c["id"]=="independent_dumbbell_timing")
    assert check["confidence"]=="unreliable"
    assert check.get("assessment") is None


def test_no_observation_for_unknown_view():
    assert analyze_press(motion(ANGLES),BENCH,view="unknown")["reps"] == []
