import pytest
from app.analysis.modular_lifts.olympic_snatch import SnatchRule, analyze_snatch
from snatch_pose_examples import example


@pytest.mark.parametrize("setup,high", [("floor",False),("floor",True),("hang",False)])
def test_snatch_complete_and_setup_specific(setup,high):
    rule = SnatchRule("fixture",setup,high,120,140,.50,"catch")
    frames, bar = example(setup,high)
    out = analyze_snatch(rule, frames, view="side", equipment=bar)
    assert len(out["reps"]) == 1
    frames,bar = example("floor" if setup == "hang" else "hang",high)
    assert not analyze_snatch(rule,frames,view="side",equipment=bar)["reps"]


def test_power_does_not_accept_deep_catch_then_rising_through_high_position():
    frames,bar = example(high=False)
    rule = SnatchRule("fixture","floor",True,120,140,.50,"catch")
    assert not analyze_snatch(rule,frames,view="side",equipment=bar)["reps"]
