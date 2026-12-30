"""Experimental cable row rule; no public release or exercise identification."""
from ..pull import PullRule, analyze_pull


RULE = {"slug": "cable_row", "family": "pull", "version": "1.0.0"}
CONFIG = PullRule(
    slug=RULE["slug"], mode="horizontal_row", extended=147, flexed=100,
    excursion=0.34, torso_swing=13,
    phases=("draw", "contracted", "return"),
    peak_message="The hand moved horizontally toward the shoulder as the elbow bent.",
    tracks=(),
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_pull(CONFIG, frames, view=view, equipment=equipment)
