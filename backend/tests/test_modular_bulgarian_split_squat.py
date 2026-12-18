from app.analysis.modular_lifts.rules.bulgarian_split_squat import RULE, analyze
from app.analysis.modular_lifts.runner import analyze_experimental
from leg_rule_fixtures import lunge_fixture


def test_bulgarian_split_squat_rule_requires_visibility_and_complete_motion():
  frames = lunge_fixture(RULE["slug"])
  assert len(analyze(frames)["reps"]) == 1
  assert not analyze(frames[:-1])["reps"]
  assert not analyze(frames,view="front")["reps"]
  for frame in frames:
    frame["landmarks"]["right_foot_index"]["visibility"] = .2
  missing = analyze(frames)
  assert not missing["reps"]
  assert missing["checks"][0]["confidence"] == "unreliable"
  assert missing["checks"][0]["timestamp_ms"] is None


def test_bulgarian_split_squat_runner_handles_mirrored_view_without_releasing():
  result = analyze_experimental(RULE["slug"],lunge_fixture(RULE["slug"], mirror=True))
  assert not result["public_coaching"]
  assert result["family"] == "single_leg"
  [rep] = result["reps"]
  assert rep["side"] == "left"
  assert [phase["name"] for phase in rep["phases"]] == ["lower","rise"]
  assert result["checks"][0]["timestamp_ms"] in (240,360)
  assert result["checks"][0]["confidence"] == "limited"


def test_bulgarian_split_squat_rejects_another_single_leg_setup():
  for other in ("bulgarian_split_squat","reverse_lunge","walking_lunge"):
    if other != RULE["slug"]:
      assert not analyze(lunge_fixture(other))["reps"]
