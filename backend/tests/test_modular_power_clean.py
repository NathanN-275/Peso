import pytest

from olympic_clean_fixtures import CLEAN_DEEP, CLEAN_HANG, CLEAN_HIGH, dispatched


def test_power_clean_detects_high_catch_above_knees_from_floor():
    result = dispatched("Power Clean", CLEAN_HIGH)
    assert len(result["reps"]) == 1
    assert result["checks"][0]["timestamp_ms"] == 400


@pytest.mark.parametrize("sequence", [CLEAN_DEEP, CLEAN_HANG, CLEAN_HIGH[:4] + ("rack_undecided",) + CLEAN_HIGH[5:]])
def test_power_clean_withholds_for_deep_hang_or_borderline_catch(sequence):
    result = dispatched("power_clean", sequence)
    assert not result["reps"]
    assert result["checks"][0]["confidence"] == "unreliable"
