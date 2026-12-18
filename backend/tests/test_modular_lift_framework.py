"""Compatibility seams and offline contracts; no test here establishes real-video validity."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from app.analysis.modular_lifts.catalog import canonical_slug, LIFTS, UPLOAD_EXERCISES, is_legacy_squat
from app.analysis.modular_lifts.evidence import advisory_angle, observed_equipment
from app.analysis.modular_lifts.runner import analyze_experimental, _validate_result
from app.analysis.versioning import analysis_payload_incomplete


class FrameworkTests(unittest.TestCase):
  def test_catalog_and_legacy_aliases(self):
    self.assertEqual(len(LIFTS), 41)
    self.assertEqual(canonical_slug(" BENCH press "), "barbell_bench_press")
    self.assertEqual(canonical_slug("trap-bar deadlift"), "trap_bar_deadlift")
    self.assertEqual(canonical_slug("Squat"), "back_squat")
    self.assertIsNone(canonical_slug("../../arbitrary"))
    self.assertEqual(len(UPLOAD_EXERCISES), 11)
    self.assertFalse(is_legacy_squat("Bulgarian split squat"))
    self.assertFalse(is_legacy_squat("unknown squat"))

  def test_angle_requires_visibility_aspect_and_consensus(self):
    def frame(width):
      return {"landmarks": {name:{"x": .5+dx, "y": y, "visibility": .95}
              for name, dx, y in [("left_shoulder", -width, .2), ("right_shoulder", width, .2),
                                 ("left_hip", -width, .6), ("right_hip", width, .6)]}}
    frames = [frame(.15)]*8
    advice = advisory_angle(frames, "side", aspect_ratio=1)
    self.assertEqual(advice["suggested_view"], "front_like")
    self.assertEqual(advice["manual_view"], "side")
    self.assertFalse(advice["used_for_dispatch"])
    self.assertIsNone(advisory_angle(frames, "side")["suggested_view"])
    self.assertIsNone(advisory_angle(frames+([{}]*8), "side", aspect_ratio=1)["suggested_view"])
    self.assertIsNone(advisory_angle(frames+[frame(.01)]*8, "side", aspect_ratio=1)["suggested_view"])

  def test_equipment_not_guessed_or_copied_across_sides(self):
    pt = {"x": .5,"y": .4,"confidence": .8,"timestamp_ms": 20,"source": "observed"}
    self.assertEqual(observed_equipment({"left_dumbbell": [pt, pt], "right_dumbbell": [
      {**pt, "source": "pose_wrist_proxy"},{**pt,"confidence": .2},{**pt,"x": float("nan")}]}),
      {"left_dumbbell":[pt]})

  def test_exact_copied_observation_never_counts_as_two_dumbbells(self):
    pt = {"x": .5, "y": .4, "confidence": .8, "timestamp_ms":20, "source":"observed"}
    left = [pt, {**pt, "timestamp_ms":40, "y":.5}]
    right = [{**p, "source":"detected", "confidence":.9} for p in left]
    self.assertEqual(observed_equipment({"left_dumbbell":left, "right_dumbbell":right}), {})
    self.assertEqual(observed_equipment({"left_dumbbell":left, "right_dumbbell":right[1:]}),
                     {"left_dumbbell":[pt]})

  def test_conflicting_detection_id_is_unusable_at_its_timestamp(self):
    pt = {"x": .4, "y": .4, "confidence": .8, "timestamp_ms":20, "source":"detected"}
    left = [{**pt, "detection_id":"1"}]
    right = [{**pt, "x":.6, "detectionId":1}, {**pt, "x":.6,"timestamp_ms":40, "detectionId":"1"}]
    self.assertEqual(observed_equipment({"left_dumbbell":left, "right_dumbbell":right}),
                     {"right_dumbbell":[right[1]]})

  def test_conflicting_tracker_id_is_unusable_across_the_clip(self):
    pt = {"x": .4, "y": .4, "confidence": .8, "timestamp_ms":20, "source":"detected"}
    left = [{**pt, "track_id":"object-1"}]
    right = [{**pt, "x":.6,"timestamp_ms":40,"trackId":"object-1"}]
    self.assertEqual(observed_equipment({"left_dumbbell":left, "right_dumbbell":right}), {})

  def test_runner_receives_only_unilateral_or_independent_observations(self):
    pt = {"x": .4, "y": .4, "confidence": .8, "timestamp_ms":20, "source":"observed"}
    left = [pt]
    right = [{**pt,"x":.6}]
    seen = []
    def run(frames, *, view, equipment):
      seen.append(equipment)
      return {"checks":[], "reps":[]}
    rule = SimpleNamespace(RULE={"slug":"dumbbell_bench_press","version":"1","family":"press"}, analyze=run)
    with patch("app.analysis.modular_lifts.runner.import_module", return_value=rule):
      for equipment in ({"left_dumbbell":left,"right_dumbbell":[dict(pt)]},
                        {"left_dumbbell":left},
                        {"left_dumbbell":left,"right_dumbbell":right}):
        analyze_experimental("dumbbell bench press", [], equipment=equipment)
    self.assertEqual(seen, [{}, {"left_dumbbell":left},
                            {"left_dumbbell":left,"right_dumbbell":right}])

  def test_local_dispatch_loads_rule_and_filters_equipment(self):
    seen = {}
    def run(frames, *, view, equipment):
      seen.update(view=view, equipment=equipment)
      return {"checks": [{"id":"example","confidence":"unreliable","timestamp_ms":None,
                          "message":"Use a side view to see the bar."}], "reps":[],"public_coaching":True}
    rule = SimpleNamespace(RULE={"slug":"clean","version":"1","family":"olympic"}, analyze=run)
    with patch("app.analysis.modular_lifts.runner.import_module", return_value=rule):
      result = analyze_experimental("clean", [], view="oblique", equipment={"barbell":[{}]})
    self.assertEqual(seen, {"view":"oblique","equipment":{}})
    self.assertEqual(result["rule_version"], "1")
    self.assertFalse(result["public_coaching"])

  def test_missing_rule_not_a_dependency_error(self):
    module = "app.analysis.modular_lifts.rules.clean"
    with patch("app.analysis.modular_lifts.runner.import_module", side_effect=ModuleNotFoundError(name=module)):
      self.assertEqual(analyze_experimental("clean", [])["availability"],"not_implemented")
    with patch("app.analysis.modular_lifts.runner.import_module", side_effect=ModuleNotFoundError(name="dependency")):
      with self.assertRaises(ModuleNotFoundError):
        analyze_experimental("clean", [])

  def test_reject_invalid_results(self):
    for result in [{"checks":[], "reps":[{"start_ms":4,"end_ms":1}]},
                   {"reps":[], "checks":[{"id":"bar","confidence":"unreliable","assessment":"wrong",
                                         "timestamp_ms":None, "message":"uncertain"}]}]:
      with self.assertRaises(ValueError):
        _validate_result(result)

  def test_rep_phase_bounds(self):
    checks = []
    rep = {"start_ms": 10, "end_ms": 20,
           "phases":[{"name":"descent","start_ms":10,"end_ms":16},{"name":"ascent","start_ms":16,"end_ms":20}]}
    _validate_result({"reps":[rep], "checks":checks})
    for p in ({"name":"overlap","start_ms":15,"end_ms":18},{"name":"late","start_ms":20,"end_ms":21},
              {"name":"","start_ms":20,"end_ms":20}):
      with self.assertRaises(ValueError):
        _validate_result({"reps":[{**rep, "phases":rep["phases"]+[p]}], "checks":checks})

  def test_invalid_input_time_not_silently_reordered(self):
    with self.assertRaises(ValueError):
      analyze_experimental("clean", [{"timestamp_ms":100}, {"timestamp_ms":99}])

  def test_press_results_do_not_require_squat_depth(self):
    payload = {"exercise":"bench press","pose_backend":"p","landmark_model":"m",
               "diagnostics":{"pressing_analysis":{"signal_point_count":9}},
               "reps":[{"startTime":0,"endTime":1,"confidence":.9}]}
    self.assertFalse(analysis_payload_incomplete(payload))
    self.assertTrue(analysis_payload_incomplete({**payload,"exercise":"squat"}))
    self.assertTrue(analysis_payload_incomplete({**payload,"reps":[{"startTime":0}]}))
