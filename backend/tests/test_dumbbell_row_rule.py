from app.analysis.modular_lifts.rules.dumbbell_row import CONFIG, RULE, analyze
from pull_pose_examples import pull_cycle, evidence


def test_dumbbell_row_contract_and_thresholds():
    assert RULE == {"slug": "dumbbell_row", "family": "pull", "version": "1.0.0"}
    assert CONFIG.extended > CONFIG.flexed and CONFIG.excursion > 0
    assert CONFIG.mode == "weighted_row"


def test_dumbbell_row_requires_motion_not_just_bending_elbow():
    frames = pull_cycle(CONFIG.mode)
    for frame in frames:
        frame["landmarks"]["left_wrist"] = dict(frames[0]["landmarks"]["left_wrist"])
    assert not analyze(frames)["reps"]


def test_dumbbell_row_withholds_paths_for_wrist_proxies_sparse_and_low_confidence():
    frames = pull_cycle(CONFIG.mode)
    for bad_track in (evidence("pose_wrist_proxy"), evidence(confidence=.3), evidence()[1:3]):
        out = analyze(frames, equipment={CONFIG.tracks[0]:bad_track})
        assert len(out["reps"]) == 1
        paths = [c for c in out["checks"] if c["id"].endswith("_path")]
        assert paths and all(c["confidence"] == "unreliable" for c in paths)
