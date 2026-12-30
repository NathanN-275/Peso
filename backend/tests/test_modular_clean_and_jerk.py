import pytest

from olympic_clean_fixtures import CLEAN_DEEP, CLEAN_HANG, JERK, dispatched, observation
from app.analysis.modular_lifts.runner import analyze_experimental


def test_clean_and_jerk_counts_one_floor_to_overhead_combination():
    result = dispatched("Clean and Jerk", CLEAN_DEEP + JERK)
    rep, = result["reps"]
    assert (rep["start_ms"], rep["end_ms"]) == (100, 1300)
    assert [p["name"] for p in rep["phases"]] == [
        "clean_pull", "clean_turnover", "clean_catch", "clean_recovery",
        "jerk_dip", "jerk_drive", "jerk_catch", "jerk_recovery",
    ]
    assert [c["id"] for c in result["checks"]] == ["clean_catch", "jerk_catch"]
    assert [c["timestamp_ms"] for c in result["checks"]] == [400, 1100]


@pytest.mark.parametrize("sequence", [CLEAN_DEEP, JERK, JERK + CLEAN_DEEP, CLEAN_HANG + JERK,
                                      CLEAN_DEEP + JERK[:-1], CLEAN_DEEP + ("floor",) + JERK,
                                      CLEAN_DEEP + ("rack_stand",)*35 + JERK])
def test_clean_and_jerk_does_not_pair_separate_attempts_wrong_order_or_hang(sequence):
    result = dispatched("clean and jerk", sequence)
    assert not result["reps"]
    assert all(c["confidence"] == "unreliable" and c["timestamp_ms"] is None
               for c in result["checks"])


def test_clean_and_jerk_does_not_join_across_occlusion():
    frames, equipment = observation(CLEAN_DEEP + JERK)
    frames[len(CLEAN_DEEP)]["landmarks"] = {}
    r = analyze_experimental("clean_and_jerk", frames, equipment=equipment)
    assert not r["reps"]
