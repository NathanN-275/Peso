import pytest
from app.analysis.modular_lifts.runner import analyze_experimental
from snatch_pose_examples import example


def test_power_snatch_experimental_dispatch_and_ordered_phases():
    first, bar1 = example("floor", high=True)
    second, bar2 = example("floor", high=True, offset=1700)
    result = analyze_experimental("power snatch", first+second, equipment={"barbell":bar1["barbell"]+bar2["barbell"]})
    assert result["lift"] == "power_snatch" and result["public_coaching"] is False
    assert result["availability"] == "experimental" and result["family"] == "olympic"
    assert len(result["reps"]) == 2
    for rep in result["reps"]:
        phase = rep["phases"]
        assert [p["name"] for p in phase] == ["floor_setup","pull","turnover","high_overhead_catch","recovery"]
        assert phase[0]["start_ms"] == rep["start_ms"] and phase[-1]["end_ms"] == rep["end_ms"]
        assert all(a["end_ms"] == b["start_ms"] for a,b in zip(phase,phase[1:]))


@pytest.mark.parametrize("failure", ["proxy","no_bar","weak","missing_bar","timing_gap","non_side"])
def test_power_snatch_dispatcher_withholds_uncertain_checks(failure):
    frames, bar = example("floor", high=True)
    view = "diagonal" if failure == "non_side" else "side"
    if failure == "proxy":
        for p in bar["barbell"]:
            p["source"] = "pose_wrist_proxy"
    elif failure == "no_bar":
        bar = {}
    elif failure == "weak":
        for p in bar["barbell"]:
            p["confidence"] = .49
    elif failure == "missing_bar":
        del bar["barbell"][3]
    elif failure == "timing_gap":
        for f,p in zip(frames[3:],bar["barbell"][3:]):
            f["timestamp_ms"] += 800
            p["timestamp_ms"] += 800
    out = analyze_experimental("power snatch",frames,view=view,equipment=bar)
    assert not out["reps"]
    assert all(c["confidence"] == "unreliable" for c in out["checks"] if c["id"] != "visible_arm")
    if failure != "non_side":
        assert any(c["id"]=="visible_arm" and c["confidence"]=="limited" for c in out["checks"])
