"""Experimental incline barbell bench press analysis; never selects the legacy camera analyzer."""
from ..phase1_motion import run

RULE = {
    "slug": "incline_barbell_bench_press",
    "family": "press",
    "version": "0.1.0",
    "status": "experimental",
    "posture": "incline",
    "motion_thresholds": (108.0, 153.0),
    "start_flexed": False,
    "phase_names": ("lowering", "press"),
    "motion_check": "incline_press_cycle",
    "motion_message": "The projected elbow bent then extended with the shoulder above the hip.",
    "feature": "wrist_elbow_offset",
    "feature_boundary": "This does not measure bench incline or locate the bar on the chest.",
    "equipment_track": "barbell",
    "equipment_message": "A continuously observed barbell track is needed to describe its motion.",
}


def analyze(frames, *, view="side", equipment=None):
    return run(RULE, frames, view=view, equipment=equipment)
