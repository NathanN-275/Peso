"""Unvalidated pose-only leg extension with stable thigh evidence."""
from ..leg_motion import angle, check, distance, side_analysis

RULE = {"slug":"leg_extension","family":"legs","version":"1.0.0","supported_views":("side",)}


def _feature(p):
  return angle(p["hip"],p["knee"],p["ankle"])


def _verify(cycle):
  a,b = cycle.start.points,cycle.peak.points
  thigh = distance(b["hip"],b["knee"])
  return (thigh >= .12 and abs(b["knee"][0]-b["hip"][0]) >= .70*thigh
          and distance(a["ankle"],b["ankle"]) >= .48*thigh
          and all(distance(a[joint],s.points[joint]) <= .22*thigh
                  for s in cycle.samples for joint in ("hip","knee")))


def analyze(frames, *, view="side", equipment=None):
  return side_analysis(frames,view=view,identifier="projected_knee_extension",
    guidance="Record the seated leg from the side with the thigh, knee, and ankle in frame throughout.",
    names=("hip","knee","ankle"),feature=_feature,verify=_verify,phases=("extend_knee","return_to_flexion"),
    start_level=116,peak_level=148,message=lambda _: "The visible knee straightened while the thigh stayed relatively still.",
    boundaries=[check("extension_pad_alignment","The ankle pad, seat contact and resistance are not measured from pose.")])
