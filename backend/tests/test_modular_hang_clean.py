import pytest

from olympic_clean_fixtures import CLEAN_DEEP, CLEAN_HANG, CLEAN_HIGH, dispatched


@pytest.mark.parametrize("catch", ["rack_high", "rack_deep"])
def test_hang_clean_counts_controlled_suspended_start_and_either_catch(catch):
    sequence = CLEAN_HANG[:4] + (catch,) + CLEAN_HANG[5:]
    result = dispatched("hang clean", sequence)
    assert len(result["reps"]) == 1
    assert result["reps"][0]["phases"][0]["name"] == "pull"


@pytest.mark.parametrize("sequence", [CLEAN_HIGH, CLEAN_DEEP, CLEAN_HANG[1:], CLEAN_HANG[:-1]])
def test_hang_clean_needs_confirmed_hang_and_complete_recovery(sequence):
    result = dispatched("hang_clean", sequence)
    assert not result["reps"]
    assert result["checks"][0]["timestamp_ms"] is None
