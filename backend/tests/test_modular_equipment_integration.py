"""Exercise real registered lift modules with synthetic external detector observations."""
from app.analysis.modular_lifts.equipment_tracks import build_observed_tracks
from app.analysis.modular_lifts.runner import analyze_experimental
from press_motion_fixtures import motion
from test_modular_equipment_tracks import obj, batch


def test_external_barbell_measurements_reach_back_squat_without_wrist_proxy():
    frames = []
    batches = []
    for t, hip_y, bar_x in ((0, .43, .5), (250, .70, .55), (500, .43, .5)):
        joints = {"hip": (.44, hip_y), "knee": (.56, .68), "ankle": (.52, .88)}
        frames.append({"timestamp_ms": t, "landmarks": {
            "left_" + j: {"x": x, "y": y, "visibility": .95} for j, (x, y) in joints.items()}})
        batches.append(batch(t, obj(bar_x, label="barbell")))
    result = analyze_experimental("back_squat", frames, equipment=build_observed_tracks(frames, batches))
    assert result["public_coaching"] is False and len(result["reps"]) == 1
    assert any(c["id"] == "equipment_travel" and "5.0%" in c["message"] for c in result["checks"])


def test_aligned_independent_detections_enable_dumbbell_observations_but_one_missing_abstains():
    frames = motion([165, 135, 95, 125, 163])
    batches = []
    for frame in frames:
        lm = frame["landmarks"]
        for p in lm.values():
            p["y"] = 1 - p["y"]
        wrist = lm["left_wrist"]
        lm["right_wrist"] = {**wrist, "x": wrist["x"] + .35}
        # Simulated *external* object centers intentionally differ from the wrist priors.
        left = obj(wrist["x"] + .01, y=wrist["y"] + .01, track_id="l")
        right = obj(wrist["x"] + .34, y=wrist["y"] + .02, track_id="r")
        batches.append(batch(frame["timestamp_ms"], left, right))

    def check(observations):
        tracks = build_observed_tracks(frames, observations)
        report = analyze_experimental("dumbbell_bench_press", frames, equipment=tracks)
        assert report["public_coaching"] is False and len(report["reps"]) == 1
        return next(c for c in report["checks"] if c["id"] == "independent_dumbbell_timing")
    assert check(batches)["confidence"] == "limited"
    assert check([batch(row["timestamp_ms"], row["detections"][0]) for row in batches])["confidence"] == "unreliable"
