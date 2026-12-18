"""Experimental sumo deadlift rules. Not enabled in production."""
from ..hinge import HingeRule, analyze_hinge

RULE = {"slug": "sumo_deadlift", "family": "hinge", "version": "0.1.0"}
_CONFIG = HingeRule(
    slug=RULE["slug"], top_start=False, folded_hip=127, extended_hip=157,
    extended_knee=152, min_folded_knee=0,
    setup_description="The visible hip opened from the sumo setup. Side view alone cannot assess stance width or knee tracking across the feet.",
    path_target="Tracked barbell point",
)


def analyze(frames, *, view="side", equipment=None):
    return analyze_hinge(_CONFIG, frames, view=view, equipment=equipment)

