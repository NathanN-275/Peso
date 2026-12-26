"""Experimental zercher squat analysis; never selects the legacy camera analyzer."""
from ..phase1_motion import run

RULE = {
    "slug": "zercher_squat",
    "family": "squat",
    "version": "0.1.0",
    "status": "experimental",
    "posture": "standing",
    "motion_thresholds": (0.28, 0.65),
    "start_flexed": False,
    "phase_names": ("descent", "ascent"),
    "motion_check": "zercher_squat_reversal",
    "motion_message": "The working side completed a lowering and rising cycle.",
    "feature": "zercher_elbow_height",
    "feature_boundary": "This does not verify bar contact in the elbow crease.",
    "equipment_track": "barbell",
    "equipment_message": "A continuously observed barbell track is needed to describe its motion.",
}


def analyze(frames, *, view="side", equipment=None):
    return run(RULE, frames, view=view, equipment=equipment)
