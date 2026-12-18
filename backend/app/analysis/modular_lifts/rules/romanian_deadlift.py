"""Experimental romanian deadlift rules. Not enabled in production."""
from ..hinge import HingeRule, analyze_hinge

RULE = {"slug": "romanian_deadlift", "family": "hinge", "version": "0.1.0"}
_CONFIG = HingeRule(
    slug=RULE["slug"], top_start=True, folded_hip=126, extended_hip=157,
    extended_knee=152, min_folded_knee=126,
    setup_description="The hip folded from standing and reopened after the reversal. The bottom is not defined by contact with the floor.",
    path_target="Tracked barbell point",
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_hinge(_CONFIG, frames, view=view, equipment=equipment)

