from ..olympic_clean import analyze_olympic

RULE = {"slug": "clean_and_jerk", "family": "olympic", "version": "1"}


def analyze(frames, *, view="side", equipment=None):
    return analyze_olympic(frames, view=view, equipment=equipment, mode=RULE["slug"])
