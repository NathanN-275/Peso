"""Experimental seated shoulder press. Not enabled for public coaching."""
from ..press import Press, analyze_press

RULE = {"slug": "seated_shoulder_press", "family": "press", "version": "0.1.0"}
_CONFIG = Press(RULE["slug"], flexed=103, extended=151, starts_extended=False,
                context="seated_trunk", equipment="")


def analyze(frames, *, view="side", equipment=None):
    return analyze_press(frames, _CONFIG, view=view, equipment=equipment)
