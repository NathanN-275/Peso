"""Experimental dumbbell shoulder press. Not enabled for public coaching."""
from ..press import Press, analyze_press

RULE = {"slug": "dumbbell_shoulder_press", "family": "press", "version": "0.1.0"}
_CONFIG = Press(RULE["slug"], flexed=102, extended=152, starts_extended=False,
                context="overhead_finish", equipment="dumbbells")


def analyze(frames, *, view="side", equipment=None):
    return analyze_press(frames, _CONFIG, view=view, equipment=equipment)
