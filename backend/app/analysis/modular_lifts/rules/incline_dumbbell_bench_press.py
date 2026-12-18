"""Experimental incline dumbbell bench press. Not enabled for public coaching."""
from ..press import Press, analyze_press

RULE = {"slug": "incline_dumbbell_bench_press", "family": "press", "version": "0.1.0"}
_CONFIG = Press(RULE["slug"], flexed=105, extended=150, starts_extended=True,
                context="incline_trunk", equipment="dumbbells")


def analyze(frames, *, view="side", equipment=None):
    return analyze_press(frames, _CONFIG, view=view, equipment=equipment)
