from app.analysis.modular_lifts.rules.dumbbell_shoulder_press import RULE, analyze
from press_motion_fixtures import motion


def test_experimental_rule_entry_and_complete_two_phase_cycle():
    assert RULE == {"slug":"dumbbell_shoulder_press","family":"press","version":"0.1.0"}
    out=analyze(motion([90,125,164,125,90]))
    assert [(r["start_ms"],r["end_ms"]) for r in out["reps"]]==[(0,400)]
    assert [p["name"] for p in out["reps"][0]["phases"]]==["pressing","lowering"]
    assert all(c["confidence"] in {"limited","unreliable"} for c in out["checks"])
    assert analyze(motion([120]*8))["reps"]==[]


def test_overhead_finish_uses_visible_wrist_not_inferred_equipment():
    frames = motion([90,124,162,130,95])
    # Reverse the arm vectors for the overhead configuration (fixture initially points down).
    for f in frames:
        joints=f["landmarks"]
        for name in ("left_elbow","left_wrist"):
            joints[name]["y"]=2*joints["left_shoulder"]["y"]-joints[name]["y"]
    checks = {c["id"]:c for c in analyze(frames)["checks"]}
    assert "was above the shoulder" in checks["overhead_finish"]["message"]
    assert checks["independent_dumbbell_timing"]["confidence"]=="unreliable"
