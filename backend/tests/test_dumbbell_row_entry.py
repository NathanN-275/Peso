from app.analysis.modular_lifts.rules.dumbbell_row import CONFIG, RULE, analyze
from pull_pose_examples import pull_cycle, evidence


def test_dumbbell_row_entry_returns_two_discrete_cycles_with_timed_phases():
    frames = pull_cycle(CONFIG.mode, "right") + pull_cycle(CONFIG.mode, "right", 1200)
    out = analyze(frames, equipment={CONFIG.tracks[0]: evidence()})
    assert len(out["reps"]) == 2
    first, second = out["reps"]
    assert first["end_ms"] < second["start_ms"]
    for rep in out["reps"]:
        phases = rep["phases"]
        assert [p["name"] for p in phases] == list(CONFIG.phases)
        assert rep["start_ms"] <= phases[1]["start_ms"] <= rep["end_ms"]
    assert len([c for c in out["checks"] if c["id"] == "elbow_excursion" and c["confidence"] == "reliable"]) == 2
    checks = [c for c in out["checks"] if c["id"] == CONFIG.tracks[0]+"_path"]
    assert [c["confidence"] for c in checks] == ["reliable","unreliable"]
    assert all(c["confidence"] == "unreliable" for c in out["checks"] if c["id"] == "right_dumbbell_path")


def test_dumbbell_row_entry_withholds_unsupported_view_and_interrupted_pose():
    for view in ("front","diagonal","unknown"):
        out = analyze(pull_cycle(CONFIG.mode), view=view)
        assert not out["reps"] and all(c["confidence"] == "unreliable" for c in out["checks"])
    frames = pull_cycle(CONFIG.mode)
    frames[2]["landmarks"]["left_elbow"]["visibility"] = .1
    assert not analyze(frames)["reps"]
    frames = pull_cycle(CONFIG.mode)
    for f in frames[2:]:
        f["timestamp_ms"] += 1200
    assert not analyze(frames)["reps"]
