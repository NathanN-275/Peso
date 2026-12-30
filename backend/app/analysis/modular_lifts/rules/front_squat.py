"""Experimental front squat analysis; never selects the legacy camera analyzer."""
from ..phase1_motion import run

RULE = {
    "slug": "front_squat",
    "family": "squat",
    "version": "0.1.0",
    "status": "experimental",
    "posture": "standing",
    "motion_thresholds": (0.28, 0.65),
    "start_flexed": False,
    "phase_names": ("descent", "ascent"),
    "motion_check": "front_squat_reversal",
    "motion_message": "The working side completed a lowering and rising cycle.",
    "feature": "front_elbow_height",
    "feature_boundary": "An elbow height observation does not verify the front-rack grip or load position.",
    "equipment_track": "barbell",
    "equipment_message": "A continuously observed barbell track is needed to describe its motion.",
}


def analyze(frames, *, view="side", equipment=None):
    return run(RULE, frames, view=view, equipment=equipment)
