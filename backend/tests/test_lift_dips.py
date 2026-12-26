from app.analysis.modular_lifts.rules.dips import RULE, analyze
from press_motion_fixtures import motion


def test_experimental_rule_entry_and_complete_two_phase_cycle():
    assert RULE == {"slug":"dips","family":"press","version":"0.1.0"}
    out=analyze(motion([165,135,95,125,163]))
    assert [(r["start_ms"],r["end_ms"]) for r in out["reps"]]==[(0,400)]
    assert [p["name"] for p in out["reps"][0]["phases"]]==["lowering","pressing"]
    assert all(c["confidence"] in {"limited","unreliable"} for c in out["checks"])
    assert analyze(motion([120]*8))["reps"]==[]


def test_bodyweight_dip_without_equipment_and_partial_dip_rejection():
    frames=motion([163,135,95,121,160])
    out=analyze(frames)
    assert [c["id"] for c in out["checks"]]==["dip_depth"]
    assert "does not prescribe a target depth" in out["checks"][0]["message"]
    assert analyze(motion([163,147,125,145,162]))["reps"]==[]
    front=analyze(frames,view="front")
    assert len(front["reps"])==1 and front["checks"][0]["confidence"]=="unreliable"
