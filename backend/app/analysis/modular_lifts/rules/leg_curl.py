"""Unvalidated pose-only curl rule for seated and lying leg curls."""
from ..leg_motion import angle, check, distance, side_analysis

RULE = {"slug":"leg_curl","family":"legs","version":"1.0.0","supported_views":("side",)}


def _feature(p):
  bend = angle(p["hip"],p["knee"],p["ankle"])
  return None if bend is None else 180-bend


def _verify(cycle):
  a,b = cycle.start.points,cycle.peak.points
  thigh = distance(b["hip"],b["knee"])
  return (thigh >= .12 and abs(b["knee"][0]-b["hip"][0]) >= .67*thigh
          and distance(a["ankle"],b["ankle"]) >= .48*thigh
          and all(distance(a[joint],s.points[joint]) <= .22*thigh
                  for s in cycle.samples for joint in ("hip","knee")))


def analyze(frames, *, view="side", equipment=None):
  return side_analysis(frames,view=view,identifier="projected_knee_flexion",
    guidance="Record a seated or lying leg curl from the side with the thigh, knee and ankle visible.",
    names=("hip","knee","ankle"),feature=_feature,verify=_verify,phases=("curl","return_to_extension"),
    start_level=27,peak_level=62,message=lambda _: "The visible knee bent while the thigh stayed relatively still.",
    boundaries=[check("curl_pad_alignment","The pad, machine resistance and hip contact were not measured.")])
