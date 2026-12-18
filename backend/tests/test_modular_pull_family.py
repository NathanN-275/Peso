import pytest
from app.analysis.modular_lifts.pull import PullRule, analyze_pull, angle, sample
from pull_pose_examples import pull_cycle


@pytest.mark.parametrize("mode", ["weighted_row","horizontal_row","bodyweight","pulldown"])
def test_family_rejects_broken_coverage_and_accepts_continuous_motion(mode):
    rule = PullRule("fixture",mode,146,100,.24,18,("reach","pull","return"),"Visible pull.")
    frames = pull_cycle(mode)
    assert len(analyze_pull(rule, frames, view="side", equipment=None)["reps"]) == 1
    frames[2]["landmarks"] = {}
    assert not analyze_pull(rule, frames, view="side", equipment=None)["reps"]


def test_zero_length_and_nonfinite_points_are_not_angles():
    assert angle((1,1),(1,1),(2,2)) is None
    frames = pull_cycle("bodyweight")
    frames[0]["landmarks"]["left_wrist"]["x"] = float("nan")
    assert sample(frames[0], "left") is None
