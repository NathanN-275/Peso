"""Unvalidated visible heel excursion rule for standing calf raises."""
from ..leg_motion import angle, check, distance, side_analysis

RULE = {"slug":"calf_raise","family":"legs","version":"1.0.0","supported_views":("side",),
        "supported_setups":("standing",)}


def _feature(p):
  heel,toe = p["heel"],p["foot_index"]
  foot = distance(heel,toe)
  knee = angle(p["hip"],p["knee"],p["ankle"])
  if foot < .045 or knee is None or knee < 145:
    return None
  return (toe[1]-heel[1])/foot


def _verify(cycle):
  a,b = cycle.start.points,cycle.peak.points
  foot = distance(a["heel"],a["foot_index"])
  return (a["heel"][1]-b["heel"][1] >= .30*foot
          and all(distance(a["foot_index"],s.points["foot_index"]) <= .28*foot for s in cycle.samples))


def analyze(frames, *, view="side", equipment=None):
  return side_analysis(frames,view=view,identifier="projected_heel_excursion",
    guidance="Use a fixed side view for the standing version, with the heel and forefoot in view at all times.",
    names=("hip","knee","ankle","heel","foot_index"),feature=_feature,verify=_verify,
    phases=("raise_heel","lower_heel"),start_level=.20,peak_level=.44,
    message=lambda _: "The visible heel rose and returned while the forefoot stayed relatively still.",
    boundaries=[check("calf_raise_platform","Foot pressure, support and external load cannot be verified from these landmarks.")])
