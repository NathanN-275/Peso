"""Exercise the real server dispatcher instead of just constructing a rule."""
import unittest
from app.analysis.pipeline import _analyze_squat_result


class ModularDispatchTests(unittest.TestCase):
  def test_unreleased_lifts_remain_saveable_limited_without_guessed_reps(self):
    for name in ("bulgarian split squat", "clean and jerk", "deadlift", "totally unknown"):
      for view in ("side", "front", "diagonal"):
        with self.subTest(name=name, view=view):
          result = _analyze_squat_result(video_id="test",video={"exercise_type":name,"view_type":view},
                                        estimation={"frames":[{"timestamp_ms":0,"landmarks":{}}]})
          self.assertTrue(result["analysis_limited"])
          self.assertEqual(result["reps"], [])
          self.assertNotIn("error", result)
