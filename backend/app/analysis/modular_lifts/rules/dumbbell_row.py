"""Experimental dumbbell row rule; no public release or exercise identification."""
from ..pull import PullRule, analyze_pull


RULE = {"slug": "dumbbell_row", "family": "pull", "version": "1.0.0"}
CONFIG = PullRule(
    slug=RULE["slug"], mode="weighted_row", extended=145, flexed=98,
    excursion=0.27, torso_swing=18,
    phases=("draw", "top", "lower"),
    peak_message="The visible pulling arm bent as its hand moved upward toward the torso.",
    tracks=("left_dumbbell", "right_dumbbell"),
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_pull(CONFIG, frames, view=view, equipment=equipment)
