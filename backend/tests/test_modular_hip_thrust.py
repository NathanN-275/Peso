from app.analysis.modular_lifts.rules.hip_thrust import RULE, analyze
from app.analysis.modular_lifts.runner import analyze_experimental
from leg_rule_fixtures import motion_fixture


def test_hip_thrust_counts_a_complete_projected_cycle_only():
  frames = motion_fixture(RULE["slug"])
  assert len(analyze(frames)["reps"]) == 1
  assert not analyze(frames[:-1])["reps"]
  assert not analyze(motion_fixture("calf_raise"))["reps"]
  assert not analyze(frames,view="front")["reps"]
  frames[2]["landmarks"]["left_hip"]["visibility"] = .35
  assert not analyze(frames)["reps"]


def test_hip_thrust_experimental_runner_qualifies_visible_motion_not_load():
  result = analyze_experimental(RULE["slug"],motion_fixture(RULE["slug"]))
  assert result["availability"] == "experimental"
  assert not result["public_coaching"]
  assert result["family"] == "legs"
  [rep] = result["reps"]
  assert [phase["name"] for phase in rep["phases"]] == ["extend_hips","lower_hips"]
  assert result["checks"][0]["confidence"] == "limited"
  assert result["checks"][0]["timestamp_ms"] in (240,360)
  assert result["checks"][1]["confidence"] == "unreliable"
  assert result["checks"][1]["timestamp_ms"] is None
