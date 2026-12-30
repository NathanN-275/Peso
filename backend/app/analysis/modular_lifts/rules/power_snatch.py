"""Unreleased offline power snatch analysis."""
from ..olympic_snatch import SnatchRule, analyze_snatch


RULE = {"slug": "power_snatch", "family": "olympic", "version": "1.0.0"}
CONFIG = SnatchRule(slug=RULE["slug"], setup="floor", high_catch=True, min_setup_ms=120,
                    min_recovery_ms=140, min_pull=0.58, catch_name="high_overhead_catch")


def analyze(frames, *, view="side", equipment=None):
    return analyze_snatch(CONFIG, frames, view=view, equipment=equipment)
