"""Experimental push press. Not enabled for public coaching."""
from ..press import Press, analyze_press

RULE = {"slug": "push_press", "family": "press", "version": "0.1.0"}
_CONFIG = Press(RULE["slug"], flexed=105, extended=155, starts_extended=False,
                context="leg_drive_sequence", equipment="barbell")


def analyze(frames, *, view="side", equipment=None):
    return analyze_press(frames, _CONFIG, view=view, equipment=equipment)
