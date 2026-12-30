"""Unvalidated pose-only leg press evidence; no estimate of sled loading or safety."""
from ..leg_motion import angle, check, distance, side_analysis

RULE = {"slug":"leg_press","family":"legs","version":"1.0.0","supported_views":("side",)}


def _feature(p):
  bend = angle(p["hip"],p["knee"],p["ankle"])
  return None if bend is None else 180-bend


def _verify(cycle):
  a,b = cycle.start.points,cycle.peak.points
  thigh = distance(b["hip"],b["knee"])
  return (thigh >= .10 and distance(a["knee"],b["knee"]) >= .30*thigh
          and distance(a["hip"],a["ankle"])-distance(b["hip"],b["ankle"]) > .5*thigh
          and all(distance(a["hip"],s.points["hip"]) < .25*thigh for s in cycle.samples))


def analyze(frames, *, view="side", equipment=None):
  return side_analysis(frames,view=view,identifier="projected_press_range",
    guidance="Use a fixed side view with the hip, knee and ankle visible as the foot platform moves.",
    names=("hip","knee","ankle"),feature=_feature,verify=_verify,phases=("lower_platform","press_platform"),
    start_level=24,peak_level=66,message=lambda _: "The visible knee flexed as the ankle moved closer to the hip.",
    boundaries=[check("sled_position","Pose alone cannot verify the platform, seat contact, sled travel or load.")])
