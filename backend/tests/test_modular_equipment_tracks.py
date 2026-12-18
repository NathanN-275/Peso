"""Synthetic association tests (not a detector accuracy or identity benchmark)."""
import pytest

from app.analysis.modular_lifts.equipment_tracks import build_observed_tracks
from app.analysis.modular_lifts.evidence import observed_equipment


def pose(t=0, left=.20, right=.80, **overrides):
    lm = {s + "_wrist": {"x": x, "y": .50, "visibility": .91}
          for s, x in (("left", left), ("right", right)) if x is not None}
    lm.update(overrides)
    return {"timestamp_ms": t, "landmarks": lm}


def obj(x, *, label="dumbbell", **updates):
    return {"label": label, "source": "detected", "detector": "synthetic-test-detector",
            "confidence": .94, "x": x, "y": .52, **updates}


def batch(t, *ds):
    return {"timestamp_ms": t, "detections": list(ds)}


def test_independent_anatomical_objects_keep_detector_coords_confidence_and_source():
    frames = [pose(0), pose(100)]
    tracks = build_observed_tracks(frames, [batch(t, obj(.81, track_id="R"), obj(.22, track_id="L"))
                                           for t in (0, 100)])
    assert observed_equipment(tracks) == tracks
    assert {s: [p["x"] for p in pts] for s, pts in tracks.items()} == {
        "left_dumbbell": [.22, .22], "right_dumbbell": [.81, .81]}
    assert tracks["left_dumbbell"][0] == {"timestamp_ms": 0, "x": .22, "y": .52,
        "confidence": .91, "source": "detector", "detector": "synthetic-test-detector", "track_id": "L"}
    mirrored = build_observed_tracks([pose(left=.80, right=.20)], [batch(0, obj(.81))])
    assert set(mirrored) == {"left_dumbbell"}


def test_single_object_is_not_fabricated_into_a_pair_and_multiple_contenders_abstain():
    assert set(build_observed_tracks([pose()], [batch(0, obj(.81))])) == {"right_dumbbell"}
    assert set(build_observed_tracks([pose()], [batch(0, obj(.21), obj(.23), obj(.81))])) == {"right_dumbbell"}
    assert not build_observed_tracks([pose(left=.45, right=.55)], [batch(0, obj(.5))])
    assert not build_observed_tracks([pose()], [batch(0, obj(.2, track_id=3), obj(.8, track_id=3))])


def test_identity_conflict_and_crossing_withhold_until_separated_again():
    frames = [pose(0), pose(100, left=.48, right=.52), pose(200, left=.8, right=.2),
              pose(300), pose(400)]
    tracks = build_observed_tracks(frames, [
        batch(t, obj(x1, track_id=l), obj(x2, track_id=r)) for t, x1, x2, l, r in [
            (0, .21, .81, "L", "R"), (100, .49, .51, "L", "R"),
            (200, .81, .21, "L", "R"), (300, .21, .81, "R", "L"),
            (400, .21, .81, "L", "R")]])
    assert all([p["timestamp_ms"] for p in trail] == [0, 400] for trail in tracks.values())
    assert set(tracks) == {"left_dumbbell", "right_dumbbell"}


def test_single_wrist_requires_previously_confirmed_same_object_not_guess():
    frames = [pose(0), pose(100, right=None), pose(200, right=None), pose(800, right=None)]
    batches = [batch(0, obj(.21, track_id="L")), batch(100, obj(.21, track_id="L")),
               batch(200, obj(.21)), batch(800, obj(.21, track_id="L"))]
    assert [p["timestamp_ms"] for p in build_observed_tracks(frames, batches)["left_dumbbell"]] == [0, 100]
    assert not build_observed_tracks(frames[1:], batches[1:])


def test_visible_crossed_shoulders_reject_even_first_frame():
    sh = lambda x: {"x": x, "y": .3, "visibility": .99}
    frame = pose(left=.8, right=.2, left_shoulder=sh(.2), right_shoulder=sh(.8))
    assert not build_observed_tracks([frame], [batch(0, obj(.81), obj(.21))])


def test_barbell_track_does_not_depend_on_wrists_and_never_fills_gaps():
    frames = [pose(t, left=None, right=None) for t in (0, 100, 200, 300)]
    tracks = build_observed_tracks(frames, [batch(0, obj(.55, label="barbell")),
        batch(99, obj(.52, label="barbell")), batch(200, obj(.55, label="barbell"), obj(.8, label="barbell")),
        batch(300, obj(.51, label="barbell"))])
    assert set(tracks) == {"barbell"}
    assert [(p["timestamp_ms"], p["x"]) for p in tracks["barbell"]] == [(0, .55), (300, .51)]


@pytest.mark.parametrize("override", [{"source": "pose_wrist_proxy"}, {"source": "manual"},
    {"detector": ""}, {"source": "predicted"}, {"occluded": True}, {"interpolated": True},
    {"confidence": .45}, {"x": 1.01}, {"y": float("nan")}, {"track_id": True}])
def test_non_observations_produce_no_equipment_even_with_perfect_wrists(override):
    detection = obj(.21, label="barbell")
    detection.update(override)
    assert not build_observed_tracks([pose()], [batch(0, detection)])


def test_no_evidence_unaligned_detections_and_bad_wrist_sources():
    assert not build_observed_tracks([pose()], [batch(12, obj(.2))])
    assert not build_observed_tracks([pose()], [])
    frame = pose()
    frame["landmarks"]["left_wrist"]["tracking_state"] = "estimated"
    assert not build_observed_tracks([frame], [batch(0, obj(.2))])


def test_aspect_ratio_distance_and_timestamp_validation():
    frames, observations = [pose()], [batch(0, obj(.28))]
    assert set(build_observed_tracks(frames, observations)) == {"left_dumbbell"}
    assert not build_observed_tracks(frames, observations, aspect_ratio=2)
    with pytest.raises(ValueError, match="timestamps"):
        build_observed_tracks(frames, observations*2)
    with pytest.raises(ValueError, match="aspect_ratio"):
        build_observed_tracks(frames, observations, aspect_ratio=0)
