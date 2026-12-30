"""End-to-end checks across the explicit offline runner and the six pressing entries."""
import pytest
from app.analysis.modular_lifts.runner import analyze_experimental
from press_motion_fixtures import motion, direct_tracks


@pytest.mark.parametrize("lift,from_top", [
    ("dumbbell_bench_press", True),
    ("incline_dumbbell_bench_press", True),
    ("dumbbell_shoulder_press", False),
    ("seated_shoulder_press", False),
    ("push_press", False),
    ("dips", True),
])
def test_experimental_press_public_gate_evidence_and_result_contract(lift, from_top):
    angles = [165, 135, 95, 125, 163] if from_top else [90, 125, 164, 125, 90]
    result = analyze_experimental(lift, motion(angles), aspect_ratio=16/9)
    assert result["family"] == "press"
    assert result["public_coaching"] is False
    assert result["availability"] == "experimental"
    rep, = result["reps"]
    assert (rep["start_ms"], rep["end_ms"]) == (0, 400)
    assert len(rep["phases"]) == 2
    obscured = analyze_experimental(lift, [{"timestamp_ms": 0, "landmarks": {}}])
    assert not obscured["reps"]
    assert all(c["confidence"] == "unreliable" and c.get("assessment") is None
               for c in obscured["checks"])


def test_runner_filters_wrist_proxy_without_losing_body_cycle():
    real = direct_tracks([.2,.35,.55,.36,.20])
    proxy = direct_tracks([.2,.35,.55,.36,.20], source="wrist_proxy")
    result = analyze_experimental("dumbbell bench press", motion([165,135,95,125,163]),
                                  equipment={"left_dumbbell":real, "right_dumbbell":proxy})
    checks = {c["id"]:c for c in result["checks"]}
    assert len(result["reps"]) == 1
    assert checks["bench_trunk"]["confidence"] == "limited"
    assert checks["independent_dumbbell_timing"]["confidence"] == "unreliable"
