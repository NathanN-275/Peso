import pytest

from olympic_clean_fixtures import CLEAN_DEEP, CLEAN_HANG, CLEAN_HIGH, dispatched


def test_squat_clean_counts_observed_full_depth_followed_by_rack_recovery():
    r = dispatched("Squat Clean", CLEAN_DEEP)
    rep, = r["reps"]
    assert rep["phases"][2]["name"] == "catch"
    assert r["checks"][0]["confidence"] == "reliable"


def test_squat_clean_can_catch_high_and_descend_before_standing():
    seq = CLEAN_HIGH[:5] + ("rack_deep",) + CLEAN_HIGH[5:]
    assert len(dispatched("squat_clean", seq)["reps"]) == 1


@pytest.mark.parametrize("sequence", [CLEAN_HIGH, CLEAN_HANG[:4] + CLEAN_DEEP[4:],
                                      CLEAN_DEEP[:4] + ("rack_undecided",) + CLEAN_DEEP[5:]])
def test_squat_clean_withholds_without_floor_and_clear_squat_depth(sequence):
    assert not dispatched("squat_clean", sequence)["reps"]
