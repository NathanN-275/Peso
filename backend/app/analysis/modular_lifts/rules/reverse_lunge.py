"""Unvalidated, offline side-view rule for the reverse lunge."""
from ..lunge_motion import analyze_variant

RULE = {"slug":"reverse_lunge", "family":"single_leg", "version":"1.0.0",
        "supported_views":("side",)}


def analyze(frames, *, view="side", equipment=None):
  return analyze_variant(frames,view=view,lift=RULE["slug"],start_level=25,peak_level=70,
                         phases=("step_back_and_lower","rise_and_return"),check_id="step_back_and_return",
                         guidance="Record from the side with both feet visible from the starting stance to the backward step and return.",
                         message="The rear foot moved back and returned while the visible front foot stayed in place.")
