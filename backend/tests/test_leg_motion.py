import pytest

from app.analysis.modular_lifts.leg_motion import angle, complete_cycles, evidence, rep


def test_cycle_must_have_persistent_peak_return_and_continuity():
  feature = lambda frame: (frame["v"], {}) if frame["v"] is not None else None
  run = lambda values: list(complete_cycles([{"timestamp_ms": i*120,"v":v}
                     for i,v in enumerate(values)],feature,start_level=25,peak_level=75))
  full = [0,40,80,80,40,5]
  [cycle] = run(full)
  assert rep(cycle,"first","second")["phases"] == [
    {"name":"first","start_ms":0,"end_ms":240},{"name":"second","start_ms":240,"end_ms":600}]
  for rejected in ([40,80,80,40,5],[0,40,80,30,40,5],full[:-1],[0,40,80,80,None,5]):
    assert not run(rejected)


@pytest.mark.parametrize("value", [None,float("nan"),0.99,-.1])
def test_invisible_or_offscreen_joint_is_missing(value):
  assert evidence({"landmarks":{"left_heel":{"x":value,"y":.5,"visibility":.96}}},
                  ["left_heel"]) is None


def test_degenerate_angle_is_not_valid_evidence():
  assert angle((.5,.5),(.5,.5),(.65,.65)) is None
