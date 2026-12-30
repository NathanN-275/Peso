import pytest

from olympic_clean_fixtures import JERK, dispatched, observation
from app.analysis.modular_lifts.runner import analyze_experimental


def test_rack_jerk_requires_body_redip_to_catch_the_observed_bar_then_recover():
    result = dispatched("jerk", JERK)
    rep, = result["reps"]
    assert [p["name"] for p in rep["phases"]] == ["dip", "drive", "catch", "recovery"]
    assert (rep["start_ms"], rep["end_ms"]) == (100, 600)
    assert result["checks"][0]["timestamp_ms"] == 400


@pytest.mark.parametrize("sequence", [
    JERK[:4] + ("overhead_stand",)*3,  # push press/upward drive without catch rebend
    JERK[:-1],                         # no brief confirmed standing recovery
    JERK[:2] + ("rack_stand",) + JERK[3:],  # no dip
    JERK[:3] + ("rack_stand",) + JERK[4:],  # insufficient drive from dip
])
def test_jerk_does_not_count_incomplete_or_other_overhead_motions(sequence):
    r = dispatched("jerk", sequence)
    assert not r["reps"]
    assert r["checks"][0]["confidence"] == "unreliable"


def test_jerk_abstains_on_front_view_or_missing_observed_bar_at_catch():
    assert not dispatched("jerk", JERK, view="front")["reps"]
    frames, equipment = observation(JERK)
    equipment["barbell"][4]["source"] = "interpolated"
    assert not analyze_experimental("jerk", frames, equipment=equipment)["reps"]
