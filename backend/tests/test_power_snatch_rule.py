import pytest
from app.analysis.modular_lifts.rules.power_snatch import CONFIG, analyze
from snatch_pose_examples import example


def test_power_snatch_distinguishes_start_position():
    frames, bar = example("hang", high=True)
    assert not analyze(frames, equipment=bar)["reps"]


@pytest.mark.parametrize("failure", ["missed_pull","missed_turnover","aborted_catch","short_recovery","occluded_foot","side_switch","bar_unrelated"])
def test_power_snatch_requires_observed_phases_without_splicing(failure):
    frames,bar = example(CONFIG.setup, high=True)
    if failure in ("missed_pull","missed_turnover"):
        idx = 2 if failure == "missed_pull" else 3
        del frames[idx]
        del bar["barbell"][idx]
    elif failure == "aborted_catch":
        frames[5]["landmarks"]["left_elbow"]["y"] = .7
    elif failure == "short_recovery":
        frames.pop()
    elif failure == "occluded_foot":
        frames[3]["landmarks"]["left_ankle"]["visibility"] = .4
    elif failure == "side_switch":
        for f in frames[3:]:
            f["landmarks"] = {k.replace("left","right"):v for k,v in f["landmarks"].items()}
    else:
        bar["barbell"][4]["x"] = .9
    assert not analyze(frames, equipment=bar)["reps"]


def test_power_snatch_rejects_catch_at_or_below_knee_even_after_recovery():
    frames,bar = example("floor", high=False)
    assert not analyze(frames,equipment=bar)["reps"]
