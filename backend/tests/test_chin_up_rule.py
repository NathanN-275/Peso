from app.analysis.modular_lifts.rules.chin_up import CONFIG, RULE, analyze
from pull_pose_examples import pull_cycle


def test_chin_up_contract_and_thresholds():
    assert RULE == {"slug": "chin_up", "family": "pull", "version": "1.0.0"}
    assert CONFIG.extended > CONFIG.flexed and CONFIG.excursion > 0
    assert CONFIG.mode == "bodyweight"


def test_chin_up_requires_motion_not_just_bending_elbow():
    frames = pull_cycle(CONFIG.mode)
    for frame in frames:
        frame["landmarks"]["left_wrist"] = dict(frames[0]["landmarks"]["left_wrist"])
        for joint in ("shoulder", "hip"):
            frame["landmarks"]["left_"+joint] = dict(frames[0]["landmarks"]["left_"+joint])
    assert not analyze(frames)["reps"]


def test_chin_up_separates_machine_from_body_motion_and_never_infers_grip():
    assert not analyze(pull_cycle("pulldown"))["reps"]
    grip, = [c for c in analyze(pull_cycle(CONFIG.mode))["checks"] if c["id"] == "grip_orientation"]
    assert grip["confidence"] == "unreliable"
