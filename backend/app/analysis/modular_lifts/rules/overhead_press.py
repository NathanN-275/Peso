"""Experimental overhead press analysis; never selects the legacy camera analyzer."""
from ..phase1_motion import run

RULE = {
    "slug": "overhead_press",
    "family": "press",
    "version": "0.1.0",
    "status": "experimental",
    "posture": "upright",
    "motion_thresholds": (108.0, 153.0),
    "start_flexed": True,
    "phase_names": ("press", "lowering"),
    "motion_check": "overhead_press_cycle",
    "motion_message": "The arm extended overhead and returned to the starting bend.",
    "feature": "wrist_shoulder_offset",
    "feature_boundary": "A wrist landmark cannot confirm barbell lockout, balance, or a strict press.",
    "equipment_track": "barbell",
    "equipment_message": "A continuously observed barbell track is needed to describe its motion.",
}


def analyze(frames, *, view="side", equipment=None):
    return run(RULE, frames, view=view, equipment=equipment)
