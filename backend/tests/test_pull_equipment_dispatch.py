import pytest

from app.analysis.modular_lifts.runner import analyze_experimental
from pull_pose_examples import evidence, pull_cycle


def path(out, prefix):
    record, = [c for c in out["checks"] if c["id"] == f"{prefix}_path"]
    return record


@pytest.mark.parametrize("source", ["observed", "manual_barbell", "detected"])
def test_barbell_path_accepts_associated_observed_motion(source):
    out = analyze_experimental("barbell row", pull_cycle("weighted_row"),
                               equipment={"barbell": evidence(source)})
    assert path(out, "barbell")["confidence"] == "reliable"


@pytest.mark.parametrize("failure", ["static_corner", "moving_corner", "static_near", "missing_mid",
                                     "offset_time", "reverse_motion"])
def test_barbell_path_withholds_unassociated_or_incomplete_tracks(failure):
    frames = pull_cycle("weighted_row")
    # Small enough movement for a static point to remain close to the wrist throughout.
    if failure == "static_near":
        for frame in frames:
            wrist = frame["landmarks"]["left_wrist"]
            wrist["y"] = .56 + .45 * (wrist["y"] - .50)
    track = evidence()
    if failure == "static_corner":
        track = [dict(p, x=.97, y=.02) for p in track]
    elif failure == "moving_corner":
        track = [dict(p, x=.97) for p in track]
    elif failure == "static_near":
        track = [dict(p, x=.52, y=.605) for p in track]
    elif failure == "missing_mid":
        del track[2]
    elif failure == "offset_time":
        track = [dict(p, timestamp_ms=p["timestamp_ms"]+30) for p in track]
    else:
        track = [dict(p, y=1.2-p["y"]) for p in track]
    out = analyze_experimental("barbell row", frames, equipment={"barbell": track})
    assert len(out["reps"]) == 1  # Body analysis independent of equipment.
    assert path(out, "barbell")["confidence"] == "unreliable"


def test_barbell_path_can_associate_with_center_of_two_hands():
    frames = pull_cycle("weighted_row", "left")
    second = pull_cycle("weighted_row", "right")
    center_track = evidence("manual_barbell")
    for l, r, item in zip(frames, second, center_track):
        for point in r["landmarks"].values():
            point["x"] += .20
        l["landmarks"].update(r["landmarks"])
        w1, w2 = (l["landmarks"][f"{side}_wrist"] for side in ("left", "right"))
        item["x"] = (w1["x"] + w2["x"]) / 2
        item["y"] = (w1["y"] + w2["y"]) / 2
    out = analyze_experimental("barbell row", frames, equipment={"barbell": center_track})
    assert path(out, "barbell")["confidence"] == "reliable"


def test_dumbbell_path_uses_named_working_wrist_not_visible_opposite_wrist():
    frames = pull_cycle("weighted_row", "right")
    out = analyze_experimental("dumbbell row", frames, equipment={"left_dumbbell": evidence()})
    assert len(out["reps"]) == 1
    assert path(out, "left_dumbbell")["confidence"] == "unreliable"
    out = analyze_experimental("dumbbell row", frames, equipment={"right_dumbbell": evidence()})
    assert path(out, "right_dumbbell")["confidence"] == "reliable"


def test_dumbbell_path_withholds_when_both_hands_overlap_in_projection():
    frames = pull_cycle("weighted_row", "left")
    for frame, other in zip(frames, pull_cycle("weighted_row", "right")):
        frame["landmarks"].update(other["landmarks"])
    out = analyze_experimental("dumbbell row", frames, equipment={"left_dumbbell": evidence()})
    assert len(out["reps"]) == 1
    assert path(out, "left_dumbbell")["confidence"] == "unreliable"


def test_distinct_visible_dumbbells_have_independent_paths():
    frames = pull_cycle("weighted_row", "left")
    other = pull_cycle("weighted_row", "right")
    tracks = {"left_dumbbell": evidence(), "right_dumbbell": evidence()}
    for left, right, lt, rt in zip(frames, other, *tracks.values()):
        for point in right["landmarks"].values():
            point["x"] += .20
        left["landmarks"].update(right["landmarks"])
        for side, track in (("left", lt), ("right", rt)):
            wrist = left["landmarks"][f"{side}_wrist"]
            track.update(x=wrist["x"], y=wrist["y"])
    out = analyze_experimental("dumbbell row", frames, equipment=tracks)
    assert path(out, "left_dumbbell")["confidence"] == "reliable"
    assert path(out, "right_dumbbell")["confidence"] == "reliable"
