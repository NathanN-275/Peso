"""Offline entry-point and boundary tests for trap_bar_deadlift."""
import pytest
from app.analysis.modular_lifts.rules.trap_bar_deadlift import RULE, analyze
from hinge_examples import bar, checks_by_id, clip, occlude


def test_entry_point_with_evidence_and_without_equipment():
    frames = clip()
    assert RULE["slug"] == "trap_bar_deadlift"
    result = analyze(frames)
    assert len(result["reps"]) == 1
    rep = result["reps"][0]
    assert rep["start_ms"] < rep["end_ms"]
    assert [p["name"] for p in rep["phases"]] == ["low_setup", "ascent", "standing_finish"]
    assert all(rep["start_ms"] <= p["start_ms"] <= p["end_ms"] <= rep["end_ms"]
               for p in rep["phases"])
    checks = checks_by_id(result)
    assert set(checks) == {"bar_path", "hip_hinge", "torso_position", "lockout"}
    assert checks["bar_path"]["confidence"] == "unreliable"
    assert checks["bar_path"]["timestamp_ms"] is None
    for key in ("hip_hinge", "torso_position", "lockout"):
        assert checks[key]["confidence"] == "limited"
        assert rep["start_ms"] <= checks[key]["timestamp_ms"] <= rep["end_ms"]
    with_bar = analyze(frames, equipment=bar(frames))
    assert with_bar["reps"] == result["reps"]
    assert checks_by_id(with_bar)["bar_path"]["confidence"] == "limited"


@pytest.mark.parametrize("view", ["front", "diagonal", "unknown"])
def test_unsupported_view_withholds_independently(view):
    result = analyze(clip(), view=view)
    assert not result["reps"]
    assert all(c["confidence"] == "unreliable" for c in result["checks"])


def test_occluded_cycle_is_not_bridged():
    assert not analyze(occlude(clip()))["reps"]


def test_low_confidence_bar_does_not_suppress_body_analysis():
    frames = clip()
    checks = checks_by_id(analyze(frames, equipment=bar(frames, confidence=.1)))
    assert checks["bar_path"]["confidence"] == "unreliable"
    assert checks["hip_hinge"]["confidence"] == "limited"


def test_high_handle_setup_may_be_shallower_but_still_needs_visible_motion():
    result = analyze(clip(sequence=(.36,.36,.54,.67,.8,.95,1,1)))
    assert len(result["reps"]) == 1
    assert "Handle height" in checks_by_id(result)["hip_hinge"]["message"]


def test_incomplete_bar_coverage_withholds_not_body_checks():
    frames = clip()
    equipment = bar(frames)
    equipment["barbell"] = equipment["barbell"][:3]
    result = checks_by_id(analyze(frames, equipment=equipment))
    assert result["bar_path"]["confidence"] == "unreliable"
    assert result["lockout"]["confidence"] == "limited"

