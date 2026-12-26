"""Unvalidated hip extension evidence from a side-view hip-thrust cycle."""
from ..leg_motion import angle, check, distance, side_analysis

RULE = {"slug":"hip_thrust","family":"legs","version":"1.0.0","supported_views":("side",)}


def _feature(pts):
  return angle(pts["shoulder"],pts["hip"],pts["knee"])


def _verify(cycle):
  a,b = cycle.start.points,cycle.peak.points
  thigh = distance(b["hip"],b["knee"])
  torso = distance(b["hip"],b["shoulder"])
  return (thigh >= .12 and torso >= .12 and a["hip"][1]-b["hip"][1] >= .34*thigh
          and all(distance(a["ankle"],s.points["ankle"]) <= .18*thigh for s in cycle.samples)
          and all(distance(a["shoulder"],s.points["shoulder"]) <= .40*torso for s in cycle.samples))


def analyze(frames, *, view="side", equipment=None):
  return side_analysis(frames,view=view,identifier="projected_hip_extension",
    guidance="Record square to the side with the shoulder, hip, knee and planted foot visible throughout.",
    names=("shoulder","hip","knee","ankle"),feature=_feature,verify=_verify,phases=("extend_hips","lower_hips"),
    start_level=115,peak_level=152,message=lambda _: "The visible hip rose as the torso and thigh aligned more closely.",
    boundaries=[check("hip_thrust_support","This pose-only check does not verify the bench contact or the load.")])
