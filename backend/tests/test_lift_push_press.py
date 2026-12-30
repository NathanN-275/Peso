from app.analysis.modular_lifts.rules.push_press import RULE, analyze
from press_motion_fixtures import motion, direct_tracks


def test_experimental_rule_entry_and_complete_two_phase_cycle():
    assert RULE == {"slug":"push_press","family":"press","version":"0.1.0"}
    out=analyze(motion([90,125,164,125,90]))
    assert [(r["start_ms"],r["end_ms"]) for r in out["reps"]]==[(0,400)]
    assert [p["name"] for p in out["reps"][0]["phases"]]==["pressing","lowering"]
    assert all(c["confidence"] in {"limited","unreliable"} for c in out["checks"])
    assert analyze(motion([120]*8))["reps"]==[]


def test_push_press_knee_sequence_and_bar_track_are_independent():
    elbows=[89,90,92,120,160,127,90]
    frames=motion(elbows,knees=[165,130,153,164,165,165,165])
    out=analyze(frames)
    knee,bar=out["checks"]
    assert knee["timestamp_ms"]==100 and "re-extension" in knee["message"]
    assert bar["confidence"]=="unreliable"
    tracked=analyze(frames,equipment={"barbell":direct_tracks([.6,.58,.6,.4,.2,.4,.6])})
    assert tracked["checks"][1]["confidence"]=="limited"
    assert analyze(motion(elbows,knees=[160]*7))["checks"][0]["confidence"]=="unreliable"
