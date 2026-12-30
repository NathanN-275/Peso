import pytest

from app.analysis.modular_lifts.rules.clean import analyze
from olympic_clean_fixtures import CLEAN_DEEP, CLEAN_HANG, CLEAN_HIGH, dispatched, observation


@pytest.mark.parametrize("sequence", [CLEAN_HIGH, CLEAN_DEEP])
def test_floor_clean_counts_completed_high_or_deep_catch(sequence):
    frames, equipment = observation(sequence)
    result = analyze(frames, equipment=equipment)
    rep, = result["reps"]
    assert [p["name"] for p in rep["phases"]] == ["pull", "turnover", "catch", "recovery"]
    assert (rep["start_ms"], rep["end_ms"]) == (100, 600)
    assert result["checks"][0]["timestamp_ms"] == 400


def test_clean_dispatch_declines_hang_front_and_incomplete_recordings():
    assert dispatched("clean", CLEAN_HIGH)["rule_version"] == "1"
    for seq, view in [(CLEAN_HANG, "side"), (CLEAN_HIGH, "front"),
                      (CLEAN_HIGH, "diagonal"), (CLEAN_HIGH[:-1], "side")]:
        r = dispatched("clean", seq, view=view)
        assert not r["reps"] and r["checks"][0]["confidence"] == "unreliable"


@pytest.mark.parametrize("problem", ["wrist_proxy", "low_confidence", "missing_joint", "long_gap",
                                     "bar_on_other_side", "wrong_track"])
def test_unobserved_critical_phase_never_counted(problem):
    frames, equipment = observation(CLEAN_HIGH)
    if problem == "wrist_proxy":
        equipment["barbell"][3]["source"] = "pose_wrist_proxy"
    elif problem == "low_confidence":
        equipment["barbell"][3]["confidence"] = .49
    elif problem == "missing_joint":
        frames[3]["landmarks"]["left_elbow"]["visibility"] = .4
    elif problem == "long_gap":
        for f, p in zip(frames[3:], equipment["barbell"][3:]):
            f["timestamp_ms"] += 400
            p["timestamp_ms"] += 400
    elif problem == "bar_on_other_side":
        equipment["barbell"][4]["x"] = 0
    else:
        equipment["left_dumbbell"] = equipment.pop("barbell")
    result = analyze(frames, equipment=equipment)
    assert result["reps"] == []
    assert result["checks"] == [{
        "id": "clean_catch", "confidence": "unreliable",
        "message": "Not enough visible evidence to assess this lift.", "timestamp_ms": None,
    }]
