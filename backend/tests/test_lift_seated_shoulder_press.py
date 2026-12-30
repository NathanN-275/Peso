from app.analysis.modular_lifts.rules.seated_shoulder_press import RULE, analyze
from press_motion_fixtures import motion


def test_experimental_rule_entry_and_complete_two_phase_cycle():
    assert RULE == {"slug":"seated_shoulder_press","family":"press","version":"0.1.0"}
    out=analyze(motion([90,125,164,125,90]))
    assert [(r["start_ms"],r["end_ms"]) for r in out["reps"]]==[(0,400)]
    assert [p["name"] for p in out["reps"][0]["phases"]]==["pressing","lowering"]
    assert all(c["confidence"] in {"limited","unreliable"} for c in out["checks"])
    assert analyze(motion([120]*8))["reps"]==[]


def test_visible_trunk_variation_does_not_claim_seat_contact():
    frames = motion([91,122,161,127,93])
    frames[2]["landmarks"]["left_hip"]["x"] += .09
    observation = analyze(frames)["checks"][0]
    assert "seat contact cannot be confirmed" in observation["message"]
    assert "changed by 0°" not in observation["message"]
    assert analyze(frames,view="front")["checks"][0]["confidence"]=="unreliable"
