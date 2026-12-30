from app.analysis.modular_lifts.rules.dumbbell_bench_press import RULE, analyze
from press_motion_fixtures import motion, direct_tracks


def test_experimental_rule_entry_and_complete_two_phase_cycle():
    assert RULE == {"slug":"dumbbell_bench_press","family":"press","version":"0.1.0"}
    out=analyze(motion([165,135,95,125,163]))
    assert [(r["start_ms"],r["end_ms"]) for r in out["reps"]]==[(0,400)]
    assert [p["name"] for p in out["reps"][0]["phases"]]==["lowering","pressing"]
    assert all(c["confidence"] in {"limited","unreliable"} for c in out["checks"])
    assert analyze(motion([120]*8))["reps"]==[]


def test_independent_dumbbell_excursion_and_timing():
    angles = [165,135,96,120,165,135,96,120,165]
    left = direct_tracks([.2,.36,.56,.36,.2,.34,.51,.32,.2])
    right = direct_tracks([.2,.31,.41,.54,.2,.34,.51,.32,.2])
    out = analyze(motion(angles),equipment={"left_dumbbell":left,"right_dumbbell":right})
    db = [c for c in out["checks"] if c["id"] == "independent_dumbbell_timing"]
    assert len(db)==2 and "100 ms" in db[0]["message"]
    assert abs(db[0]["left_image_excursion"]-.36)<1e-6
    assert next(c for c in out["checks"] if c["id"]=="dumbbell_excursion_consistency")["timestamp_ms"]==600
