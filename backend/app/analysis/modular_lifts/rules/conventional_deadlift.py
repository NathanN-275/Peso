"""Experimental conventional deadlift rules. Not enabled in production."""
from ..hinge import HingeRule, analyze_hinge

RULE = {"slug": "conventional_deadlift", "family": "hinge", "version": "0.1.0"}
_CONFIG = HingeRule(
    slug=RULE["slug"], top_start=False, folded_hip=115, extended_hip=156,
    extended_knee=152, min_folded_knee=0,
    setup_description="The visible hip opened from the low conventional setup. Plate contact with the floor is not inferred from pose.",
    path_target="Tracked barbell point",
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_hinge(_CONFIG, frames, view=view, equipment=equipment)

