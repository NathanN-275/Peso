"""Unvalidated, offline side-view rule for the walking lunge."""
from ..lunge_motion import analyze_variant

RULE = {"slug":"walking_lunge", "family":"single_leg", "version":"1.0.0",
        "supported_views":("side",)}


def analyze(frames, *, view="side", equipment=None):
  return analyze_variant(frames,view=view,lift=RULE["slug"],start_level=25,peak_level=69,
                         phases=("step_and_lower","rise_and_step_through"),check_id="forward_step_and_return",
                         guidance="Record from the side with both feet in view, including the forward step and the trailing foot coming through.",
                         message="The visible lead foot stepped forward, the front leg bent, and the other foot followed.")
