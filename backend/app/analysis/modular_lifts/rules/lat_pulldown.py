"""Experimental lat pulldown rule; no public release or exercise identification."""
from ..pull import PullRule, analyze_pull


RULE = {"slug": "lat_pulldown", "family": "pull", "version": "1.0.0"}
CONFIG = PullRule(
    slug=RULE["slug"], mode="pulldown", extended=150, flexed=100,
    excursion=0.36, torso_swing=12,
    phases=("pull_down", "bottom", "return"),
    peak_message="The hand descended from overhead while the hip remained relatively stationary.",
    tracks=(),
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_pull(CONFIG, frames, view=view, equipment=equipment)
