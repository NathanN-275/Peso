"""Experimental barbell row rule; no public release or exercise identification."""
from ..pull import PullRule, analyze_pull


RULE = {"slug": "barbell_row", "family": "pull", "version": "1.0.0"}
CONFIG = PullRule(
    slug=RULE["slug"], mode="weighted_row", extended=148, flexed=100,
    excursion=0.3, torso_swing=15,
    phases=("row", "top", "lower"),
    peak_message="The elbow bent as the hands moved upward toward the torso.",
    tracks=("barbell",),
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_pull(CONFIG, frames, view=view, equipment=equipment)
