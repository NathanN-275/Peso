"""Experimental pull up rule; no public release or exercise identification."""
from ..pull import PullRule, analyze_pull


RULE = {"slug": "pull_up", "family": "pull", "version": "1.0.0"}
CONFIG = PullRule(
    slug=RULE["slug"], mode="bodyweight", extended=150, flexed=94,
    excursion=0.38, torso_swing=15,
    phases=("ascent", "top", "descent"),
    peak_message="The shoulder and hip rose beneath a nearly stationary hand.",
    tracks=(),
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_pull(CONFIG, frames, view=view, equipment=equipment)
