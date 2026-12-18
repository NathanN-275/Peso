"""Experimental chin up rule; no public release or exercise identification."""
from ..pull import PullRule, analyze_pull


RULE = {"slug": "chin_up", "family": "pull", "version": "1.0.0"}
CONFIG = PullRule(
    slug=RULE["slug"], mode="bodyweight", extended=148, flexed=90,
    excursion=0.36, torso_swing=15,
    phases=("ascent", "top", "descent"),
    peak_message="The trunk rose beneath the hand as the visible elbow bent.",
    tracks=(),
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_pull(CONFIG, frames, view=view, equipment=equipment)
