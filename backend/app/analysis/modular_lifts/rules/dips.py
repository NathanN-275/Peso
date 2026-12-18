"""Experimental dips. Not enabled for public coaching."""
from ..press import Press, analyze_press

RULE = {"slug": "dips", "family": "press", "version": "0.1.0"}
_CONFIG = Press(RULE["slug"], flexed=100, extended=151, starts_extended=True,
                context="dip_depth", equipment="")


def analyze(frames, *, view="side", equipment=None):
    return analyze_press(frames, _CONFIG, view=view, equipment=equipment)
