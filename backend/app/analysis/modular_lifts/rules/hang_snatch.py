"""Unreleased offline hang snatch analysis."""
from ..olympic_snatch import SnatchRule, analyze_snatch


RULE = {"slug": "hang_snatch", "family": "olympic", "version": "1.0.0"}
CONFIG = SnatchRule(slug=RULE["slug"], setup="hang", high_catch=False, min_setup_ms=150,
                    min_recovery_ms=140, min_pull=0.46, catch_name="overhead_catch")


def analyze(frames, *, view="side", equipment=None):
    return analyze_snatch(CONFIG, frames, view=view, equipment=equipment)
