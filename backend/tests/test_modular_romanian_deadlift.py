"""Offline entry-point and boundary tests for romanian_deadlift."""
import pytest
from app.analysis.modular_lifts.rules.romanian_deadlift import RULE, analyze
from hinge_examples import bar, checks_by_id, clip, occlude


def test_entry_point_with_evidence_and_without_equipment():
    frames = clip(top_start=True, knee_x=.47)
    assert RULE["slug"] == "romanian_deadlift"
    result = analyze(frames)
    assert len(result["reps"]) == 1
    rep = result["reps"][0]
    assert rep["start_ms"] < rep["end_ms"]
    assert [p["name"] for p in rep["phases"]] == ["descent", "ascent", "standing_finish"]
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
    result = analyze(clip(top_start=True, knee_x=.47), view=view)
    assert not result["reps"]
    assert all(c["confidence"] == "unreliable" for c in result["checks"])


def test_occluded_cycle_is_not_bridged():
    assert not analyze(occlude(clip(top_start=True, knee_x=.47)))["reps"]


def test_low_confidence_bar_does_not_suppress_body_analysis():
    frames = clip(top_start=True, knee_x=.47)
    checks = checks_by_id(analyze(frames, equipment=bar(frames, confidence=.1)))
    assert checks["bar_path"]["confidence"] == "unreliable"
    assert checks["hip_hinge"]["confidence"] == "limited"


def test_does_not_count_only_a_floor_to_standing_ascent():
    assert analyze(clip())["reps"] == []


def test_two_top_start_cycles_and_no_deep_knee_bend_substitution():
    from hinge_examples import RDL
    result = analyze(clip(sequence=RDL+RDL[2:], knee_x=.47))
    assert len(result["reps"]) == 2
    assert result["reps"][0]["end_ms"] <= result["reps"][1]["start_ms"]
    assert analyze(clip(top_start=True, knee_x=.72))["reps"] == []

