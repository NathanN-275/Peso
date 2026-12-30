"""Experimental box squat analysis; never selects the legacy camera analyzer."""
from ..phase1_motion import run

RULE = {
    "slug": "box_squat",
    "family": "squat",
    "version": "0.1.0",
    "status": "experimental",
    "posture": "standing",
    "motion_thresholds": (0.28, 0.65),
    "start_flexed": False,
    "phase_names": ("descent", "ascent"),
    "motion_check": "box_squat_reversal",
    "motion_message": "The hip reversed and returned; contact with a box was not observed.",
    "feature": "hip_knee_height",
    "feature_boundary": "The image does not establish box height, contact, or load transferred to the box.",
    "equipment_track": "barbell",
    "equipment_message": "A continuously observed barbell track is needed to describe its motion.",
}


def analyze(frames, *, view="side", equipment=None):
    return run(RULE, frames, view=view, equipment=equipment)
