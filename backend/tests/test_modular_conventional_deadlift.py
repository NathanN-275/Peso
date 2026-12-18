"""Offline entry-point and boundary tests for conventional_deadlift."""
import pytest
from app.analysis.modular_lifts.rules.conventional_deadlift import RULE, analyze
from hinge_examples import bar, checks_by_id, clip, occlude


def test_entry_point_with_evidence_and_without_equipment():
    frames = clip()
    assert RULE["slug"] == "conventional_deadlift"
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


def test_partial_from_mid_pull_does_not_count():
    assert analyze(clip(sequence=(.58,.6,.8,.98,1,1)))["reps"] == []


def test_observed_path_has_displacement_and_timestamp():
    frames = clip()
    entry = checks_by_id(analyze(frames, equipment=bar(frames)))["bar_path"]
    assert entry["confidence"] == "limited"
    assert "frame width" in entry["message"]
    assert entry["timestamp_ms"] == analyze(frames)["reps"][0]["end_ms"]

