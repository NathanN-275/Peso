"""Unvalidated, offline side-view rule for the bulgarian split squat."""
from ..lunge_motion import analyze_variant

RULE = {"slug":"bulgarian_split_squat", "family":"single_leg", "version":"1.0.0",
        "supported_views":("side",)}


def analyze(frames, *, view="side", equipment=None):
  return analyze_variant(frames,view=view,lift=RULE["slug"],start_level=25,peak_level=74,
                         phases=("lower","rise"),check_id="front_leg_descent",
                         guidance="Record square to the side with the front foot, rear foot and an elevated rear support visible from start to finish.",
                         message="The visible front leg bent and returned while the rear foot stayed elevated.")
