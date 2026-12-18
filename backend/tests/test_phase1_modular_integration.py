"""Local Phase 1 gate: tests the framework's actual public Python entry point."""
from importlib import import_module

import pytest

from app.analysis.modular_lifts.runner import analyze_experimental
from app.analysis.modular_lifts.phase1_motion import observed_drift, point

CASES = [
    ("back_squat", "TestBackSquat"),
    ("front_squat", "TestFrontSquat"),
    ("goblet_squat", "TestGobletSquat"),
    ("box_squat", "TestBoxSquat"),
    ("zercher_squat", "TestZercherSquat"),
    ("barbell_bench_press", "TestBarbellBenchPress"),
    ("incline_barbell_bench_press", "TestInclineBarbellBenchPress"),
    ("overhead_press", "TestOverheadPress"),
]


@pytest.mark.parametrize(("slug", "case"), CASES)
def test_routed_lift_is_experimental_with_two_evidenced_cycles(slug, case):
    fixture = getattr(import_module("test_modular_" + slug), case)()
    frames = fixture.clip()
    result = analyze_experimental(slug, frames, view="side")
    assert result["lift"] == slug and result["rule_version"] == fixture.rule["version"]
    assert result["availability"] == "experimental" and result["public_coaching"] is False
    assert [(rep["start_ms"], rep["end_ms"]) for rep in result["reps"]] == [(0, 500), (500, 1000)]
    assert result["angle_advisory"]["used_for_dispatch"] is False
    for frame in frames:
        for p in frame["landmarks"].values():
            p["visibility"] = .1
    poor = analyze_experimental(slug, frames)
    assert not poor["reps"] and {c["confidence"] for c in poor["checks"]} == {"unreliable"}


@pytest.mark.parametrize("mutate", [{"visibility": float("nan")}, {"x": float("inf")}, {"x": -0.4}, {"y": 1.1},
                                   {"tracking_state": "estimated"}, {"chain_valid": False},
                                   {"visual_only": True}, {"accepted_source": "gap"}])
def test_pose_point_rejects_non_measurements(mutate):
    p = {"x": .5, "y": .5, "visibility": .95, **mutate}
    assert point({"landmarks": {"left_knee": p}}, "left", "knee") is None


@pytest.mark.parametrize("bad", [
    {"source": "kinematic_coast"}, {"source": "pose_wrist_proxy"}, {"confidence": .64},
    {"x": -1}, {"y": float("nan")}, {"timestamp_ms": 0}])
def test_bad_equipment_sample_withholds_horizontal_range(bad):
    points = [{"timestamp_ms": t, "x": .5, "y": .5, "source": "observed", "confidence": .9}
              for t in (0, 250, 500)]
    points[1].update(bad)
    assert observed_drift({"barbell": points}, "barbell", 0, 500) is None

def test_horizontal_elbow_extension_is_not_an_overhead_press():
    fixture = import_module("test_modular_overhead_press").TestOverheadPress()
    frames = fixture.clip()[:3]
    # Racked -> sideways extension at shoulder height -> racked is not an overhead reach.
    frames[1]["landmarks"]["left_elbow"].update(x=.54, y=.5)
    frames[1]["landmarks"]["left_wrist"].update(x=.68, y=.5)
    assert not analyze_experimental("overhead_press", frames)["reps"]
