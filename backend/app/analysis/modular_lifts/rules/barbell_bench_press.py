"""Experimental barbell bench press analysis; never selects the legacy camera analyzer."""
from ..phase1_motion import run

RULE = {
    "slug": "barbell_bench_press",
    "family": "press",
    "version": "0.1.0",
    "status": "experimental",
    "posture": "flat",
    "motion_thresholds": (108.0, 153.0),
    "start_flexed": False,
    "phase_names": ("lowering", "press"),
    "motion_check": "bench_press_cycle",
    "motion_message": "The projected elbow bent then extended with the torso in a bench-like position.",
    "feature": "wrist_elbow_offset",
    "feature_boundary": "A 2-D wrist position is not a grip-width or bar-touch assessment.",
    "equipment_track": "barbell",
    "equipment_message": "A continuously observed barbell track is needed to describe its motion.",
}


def analyze(frames, *, view="side", equipment=None):
    return run(RULE, frames, view=view, equipment=equipment)
