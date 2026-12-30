from app.analysis.modular_lifts.rules.cable_row import CONFIG, RULE, analyze
from pull_pose_examples import pull_cycle


def test_cable_row_contract_and_thresholds():
    assert RULE == {"slug": "cable_row", "family": "pull", "version": "1.0.0"}
    assert CONFIG.extended > CONFIG.flexed and CONFIG.excursion > 0
    assert CONFIG.mode == "horizontal_row"


def test_cable_row_requires_motion_not_just_bending_elbow():
    frames = pull_cycle(CONFIG.mode)
    for frame in frames:
        frame["landmarks"]["left_wrist"] = dict(frames[0]["landmarks"]["left_wrist"])
    assert not analyze(frames)["reps"]


def test_cable_row_does_not_count_vertical_row_or_need_a_machine_track():
    assert not analyze(pull_cycle("weighted_row"))["reps"]
    assert len(analyze(pull_cycle("horizontal_row"))["reps"]) == 1
