"""Experimental goblet squat analysis; never selects the legacy camera analyzer."""
from ..phase1_motion import run

RULE = {
    "slug": "goblet_squat",
    "family": "squat",
    "version": "0.1.0",
    "status": "experimental",
    "posture": "standing",
    "motion_thresholds": (0.28, 0.65),
    "start_flexed": False,
    "phase_names": ("descent", "ascent"),
    "motion_check": "goblet_squat_reversal",
    "motion_message": "The hip lowered and returned relative to the visible knee.",
    "feature": "goblet_hand_height",
    "feature_boundary": "A hand landmark does not locate the goblet or assess how it is held.",
    "equipment_track": None,
    "equipment_message": "The goblet is not tracked separately; hand position is not equipment position.",
}


def analyze(frames, *, view="side", equipment=None):
    return run(RULE, frames, view=view, equipment=equipment)
