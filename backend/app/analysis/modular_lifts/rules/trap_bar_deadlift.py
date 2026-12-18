"""Experimental trap bar deadlift rules. Not enabled in production."""
from ..hinge import HingeRule, analyze_hinge

RULE = {"slug": "trap_bar_deadlift", "family": "hinge", "version": "0.1.0"}
_CONFIG = HingeRule(
    slug=RULE["slug"], top_start=False, folded_hip=135, extended_hip=155,
    extended_knee=150, min_folded_knee=0,
    setup_description="The visible hip opened from a low trap-bar setup. Handle height and ground contact cannot be determined from body landmarks.",
    path_target="Tracked trap-bar point",
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_hinge(_CONFIG, frames, view=view, equipment=equipment)

