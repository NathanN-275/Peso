from app.analysis.modular_lifts.rules.incline_dumbbell_bench_press import RULE, analyze
from press_motion_fixtures import motion


def test_experimental_rule_entry_and_complete_two_phase_cycle():
    assert RULE == {"slug":"incline_dumbbell_bench_press","family":"press","version":"0.1.0"}
    out=analyze(motion([165,135,95,125,163]))
    assert [(r["start_ms"],r["end_ms"]) for r in out["reps"]]==[(0,400)]
    assert [p["name"] for p in out["reps"][0]["phases"]]==["lowering","pressing"]
    assert all(c["confidence"] in {"limited","unreliable"} for c in out["checks"])
    assert analyze(motion([120]*8))["reps"]==[]


def test_incline_not_inferred_from_bench_or_obscured_hip():
    frames = motion([165,138,103,130,161])
    assert "not the bench angle" in analyze(frames)["checks"][0]["message"]
    frames[2]["landmarks"]["left_hip"]["visibility"] = .1
    result = analyze(frames)
    assert len(result["reps"])==1
    assert result["checks"][0]["confidence"]=="unreliable"
    assert analyze(motion([165,138,103,130,161]),view="front")["checks"][0]["confidence"]=="unreliable"
