from __future__ import annotations

import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import ANY, Mock, patch

import cv2
import numpy as np

from app.analysis.pose_estimator import (
  PoseEstimator,
  PoseEstimatorConfig,
  RTMPoseBackend,
  FallbackBudgetExceeded,
  FallbackModelsMissing,
  empty_landmarks,
  landmarks_from_coco17,
  _scaled_dimensions,
  pose_config_from_env,
)
from app.analysis.analysis_profiles import (
  FAST_PROFILE_ID,
  LEGACY_PROFILE_ID,
  analysis_profile_from_env,
)
from app.analysis.sampling import (
  active_motion_windows,
  coarse_target_fps,
  timestamp_sample_indices,
)


class PoseEstimatorConfigTest(unittest.TestCase):
  def test_fallback_uses_cpu_by_default_and_preserves_explicit_devices(self):
    for device, expected in (("auto", "cpu"), ("cpu", "cpu"), ("cuda", "cuda"), ("mps", "mps")):
      with self.subTest(device=device), patch.dict(os.environ, {"PESO_RUNTIME_PROFILE": "legacy"}), \
           patch.dict("sys.modules", {"rtmlib": Mock()}) as modules:
        RTMPoseBackend(PoseEstimatorConfig(pose_fallback_device=device))
        self.assertEqual(modules["rtmlib"].PoseTracker.call_args.kwargs["device"], expected)

  def test_web_worker_uses_only_local_fallback_models(self):
    from rtmlib import Body
    with tempfile.TemporaryDirectory() as directory, \
         patch.dict(os.environ, {"PESO_RUNTIME_PROFILE": "web-mvp", "TORCH_HOME": directory}), \
         patch("rtmlib.PoseTracker") as tracker:
      root = Path(directory) / "hub" / "checkpoints"
      root.mkdir(parents=True)
      spec = Body.MODE["balanced"]
      for key in ("det", "pose"):
        with self.assertRaises(FallbackModelsMissing):
          RTMPoseBackend(PoseEstimatorConfig())
        tracker.assert_not_called()
        (root / Path(spec[key]).with_suffix(".onnx").name).touch()
      RTMPoseBackend(PoseEstimatorConfig())
      model = tracker.call_args.args[0]
      for key in ("det", "pose"):
        self.assertEqual(Path(model.keywords[key]).parent, root)
        self.assertEqual(model.keywords[key + "_input_size"], spec[key + "_input_size"])

  def test_expired_fallback_discards_partial_frames_and_closes_backend(self):
    estimator = PoseEstimator(config=PoseEstimatorConfig(pose_backend="rtmpose"), deadline=10)
    capture = Mock()
    capture.read.return_value = (True, np.zeros((32, 32, 3), dtype=np.uint8))
    capture.get.return_value = 0
    with patch("app.analysis.pose_estimator.time.monotonic", side_effect=[8, 9, 10]), \
         patch("app.analysis.pose_estimator._create_pose_backend") as create:
      with self.assertRaises(FallbackBudgetExceeded):
        estimator._run_backend(capture=capture, cv2=cv2, fps=12, frame_step=1,
                               processed_width=32, processed_height=32, backend_name="rtmpose")
      create.return_value.process.assert_called_once()
      create.return_value.close.assert_called_once()

  def test_analysis_profile_defaults_to_rollback_profile(self) -> None:
    with patch.dict(os.environ, {}, clear=True):
      profile, mode = analysis_profile_from_env()

    self.assertEqual(mode, "legacy")
    self.assertEqual(profile.id, LEGACY_PROFILE_ID)
    self.assertEqual((profile.target_fps, profile.max_frame_dimension), (18.0, 720))

  def test_candidate_profile_uses_first_benchmark_candidate(self) -> None:
    with patch.dict(os.environ, {
      "ANALYSIS_PROFILE_MODE": "candidate",
      "POSE_TARGET_FPS": "18",
      "POSE_MAX_FRAME_DIMENSION": "720",
    }, clear=True):
      profile, mode = analysis_profile_from_env()
      pose_config = pose_config_from_env()

    self.assertEqual(mode, "candidate")
    self.assertEqual(profile.id, FAST_PROFILE_ID)
    self.assertEqual((profile.target_fps, profile.max_frame_dimension), (12.0, 640))
    self.assertEqual((pose_config.target_fps, pose_config.max_frame_dimension), (12.0, 640))

  def test_timestamp_schedule_does_not_oversample_sixty_fps_video(self) -> None:
    indices = timestamp_sample_indices(
      frame_count=601,
      source_fps=60.0,
      target_fps=18.0,
    )

    self.assertLessEqual(len(indices), 181)
    self.assertEqual(indices[:5], [0, 4, 7, 10, 14])
    self.assertTrue(all(next_index > index for index, next_index in zip(indices, indices[1:])))

  def test_long_clip_coarse_pass_and_refinement_are_capped(self) -> None:
    self.assertEqual(coarse_target_fps(120.0, 12.0), 5.0)
    indices = timestamp_sample_indices(
      frame_count=7200,
      source_fps=60.0,
      target_fps=12.0,
      windows=[(10.0, 50.0)],
      max_samples=360,
    )
    self.assertEqual(len(indices), 360)

  def test_active_motion_windows_merge_adjacent_hip_motion(self) -> None:
    frames = [
      {
        "timestamp_ms": index * 200,
        "landmarks": {
          "left_hip": {"y": y, "visibility": 0.9},
          "right_hip": {"y": y + 0.01, "visibility": 0.9},
        },
      }
      for index, y in enumerate([0.5, 0.5, 0.54, 0.6, 0.61, 0.56, 0.5, 0.5])
    ]

    windows = active_motion_windows(frames)

    self.assertEqual(len(windows), 1)
    self.assertLessEqual(windows[0][0], 0.4)
    self.assertGreaterEqual(windows[0][1], 2.0)

  def test_defaults(self) -> None:
    with patch.dict(os.environ, {}, clear=True):
      config = pose_config_from_env()

    self.assertEqual(config.target_fps, 18.0)
    self.assertEqual(config.max_frame_dimension, 720)
    self.assertEqual(config.model_complexity, 2)
    self.assertEqual(config.min_detection_confidence, 0.6)
    self.assertEqual(config.min_tracking_confidence, 0.6)
    self.assertEqual(config.pose_backend, "hybrid")
    self.assertEqual(config.pose_fallback_enabled, True)
    self.assertEqual(config.pose_fallback_device, "auto")
    self.assertEqual(config.pose_fallback_det_frequency, 3)
    self.assertEqual(config.pose_fallback_mode, "balanced")

  def test_invalid_env_values_fall_back_to_defaults(self) -> None:
    with self.assertLogs("app.analysis.pose_estimator", level="WARNING"):
      with patch.dict(
        os.environ,
        {
          "POSE_TARGET_FPS": "fast",
          "POSE_MAX_FRAME_DIMENSION": "0",
          "POSE_MODEL_COMPLEXITY": "4",
          "POSE_MIN_DETECTION_CONFIDENCE": "2",
          "POSE_MIN_TRACKING_CONFIDENCE": "-0.1",
          "POSE_BACKEND": "slowpose",
          "POSE_FALLBACK_ENABLED": "maybe",
          "POSE_FALLBACK_DEVICE": "tpu",
          "POSE_FALLBACK_DET_FREQUENCY": "0",
          "POSE_FALLBACK_MODE": "turbo",
        },
        clear=True,
      ):
        config = pose_config_from_env()

    self.assertEqual(config, PoseEstimatorConfig())

  def test_custom_env_values(self) -> None:
    with patch.dict(
      os.environ,
      {
        "POSE_TARGET_FPS": "10",
        "POSE_MAX_FRAME_DIMENSION": "640",
        "POSE_MODEL_COMPLEXITY": "2",
        "POSE_MIN_DETECTION_CONFIDENCE": "0.7",
        "POSE_MIN_TRACKING_CONFIDENCE": "0.65",
        "POSE_BACKEND": "rtmpose",
        "POSE_FALLBACK_ENABLED": "true",
        "POSE_FALLBACK_DEVICE": "cpu",
        "POSE_FALLBACK_DET_FREQUENCY": "5",
        "POSE_FALLBACK_MODE": "performance",
        "POSE_DEBUG_LANDMARK_EXPORT_DIR": "/tmp/peso-landmarks",
      },
      clear=True,
    ):
      config = pose_config_from_env()

    self.assertEqual(config.target_fps, 10.0)
    self.assertEqual(config.max_frame_dimension, 640)
    self.assertEqual(config.model_complexity, 2)
    self.assertEqual(config.min_detection_confidence, 0.7)
    self.assertEqual(config.min_tracking_confidence, 0.65)
    self.assertEqual(config.pose_backend, "rtmpose")
    self.assertEqual(config.pose_fallback_enabled, True)
    self.assertEqual(config.pose_fallback_device, "cpu")
    self.assertEqual(config.pose_fallback_det_frequency, 5)
    self.assertEqual(config.pose_fallback_mode, "performance")
    self.assertEqual(config.debug_landmark_export_dir, "/tmp/peso-landmarks")

  def test_scaled_dimensions_preserve_aspect_ratio(self) -> None:
    self.assertEqual(_scaled_dimensions(1920, 1080, 720), (720, 405))
    self.assertEqual(_scaled_dimensions(480, 640, 720), (480, 640))

  def test_constructor_accepts_explicit_config_without_importing_mediapipe(self) -> None:
    estimator = PoseEstimator(
      config=PoseEstimatorConfig(
        target_fps=10.0,
        max_frame_dimension=640,
        model_complexity=0,
        min_detection_confidence=0.4,
        min_tracking_confidence=0.4,
        pose_backend="mediapipe",
      )
    )

    self.assertEqual(estimator.target_fps, 10.0)
    self.assertEqual(estimator.config.max_frame_dimension, 640)

  def test_empty_landmarks_preserves_mediapipe_shape(self) -> None:
    landmarks = empty_landmarks()

    self.assertEqual(len(landmarks), 33)
    self.assertIn("left_hip", landmarks)
    self.assertEqual(landmarks["left_heel"]["visibility"], 0.0)

  def test_rtmpose_coco17_maps_to_mediapipe_names(self) -> None:
    keypoints = [[index * 10.0, index * 5.0] for index in range(17)]
    scores = [0.1 + (index * 0.01) for index in range(17)]

    landmarks = landmarks_from_coco17(keypoints, scores, width=200, height=100)

    self.assertEqual(landmarks["left_shoulder"]["x"], 50 / 200)
    self.assertEqual(landmarks["left_shoulder"]["y"], 25 / 100)
    self.assertEqual(landmarks["left_hip"]["x"], 110 / 200)
    self.assertEqual(landmarks["left_knee"]["visibility"], scores[13])
    self.assertEqual(landmarks["left_heel"]["visibility"], 0.0)
    self.assertEqual(landmarks["left_foot_index"]["visibility"], 0.0)

  def test_backend_uses_decoded_frame_timestamp(self) -> None:
    frame = np.zeros((24, 32, 3), dtype=np.uint8)

    class Capture:
      def __init__(self) -> None:
        self.read_count = 0

      def isOpened(self) -> bool:
        return self.read_count == 0

      def read(self):
        self.read_count += 1
        return True, frame

      def get(self, property_id: int) -> float:
        self.timestamp_property = property_id
        return 123.4

    backend = Mock()
    backend.landmark_model = "test"
    backend.process.return_value = {"left_hip": {"x": 0.5, "y": 0.5, "visibility": 1.0}}
    estimator = PoseEstimator(config=PoseEstimatorConfig(pose_backend="mediapipe"))

    with patch("app.analysis.pose_estimator._create_pose_backend", return_value=backend):
      frames, sampled_count = estimator._run_backend(
        capture=Capture(),
        cv2=cv2,
        fps=30.0,
        frame_step=1,
        processed_width=32,
        processed_height=24,
        backend_name="mediapipe",
      )

    self.assertEqual(sampled_count, 1)
    self.assertEqual(frames[0]["timestamp_ms"], 123)
    backend.process.assert_called_once_with(ANY, 123)
    backend.close.assert_called_once()

  def test_backend_grabs_unsampled_frames_without_decoding(self) -> None:
    frame = np.zeros((24, 32, 3), dtype=np.uint8)

    class Capture:
      def __init__(self) -> None:
        self.position = 0
        self.read_count = 0
        self.grab_count = 0
        self.last_decoded_index = 0

      def isOpened(self) -> bool:
        return self.position < 5

      def grab(self) -> bool:
        if self.position >= 5:
          return False
        self.grab_count += 1
        self.position += 1
        return True

      def read(self):
        if self.position >= 5:
          return False, None
        self.read_count += 1
        self.last_decoded_index = self.position
        self.position += 1
        return True, frame

      def get(self, property_id: int) -> float:
        self.timestamp_property = property_id
        return self.last_decoded_index * 100.0

    capture = Capture()
    backend = Mock()
    backend.landmark_model = "test"
    backend.process.return_value = {"left_hip": {"x": 0.5, "y": 0.5, "visibility": 1.0}}
    estimator = PoseEstimator(config=PoseEstimatorConfig(pose_backend="mediapipe"))

    with patch("app.analysis.pose_estimator._create_pose_backend", return_value=backend):
      frames, sampled_count = estimator._run_backend(
        capture=capture,
        cv2=cv2,
        fps=30.0,
        frame_step=3,
        processed_width=32,
        processed_height=24,
        backend_name="mediapipe",
      )

    self.assertEqual(capture.read_count, 2)
    self.assertEqual(capture.grab_count, 3)
    self.assertEqual(sampled_count, 2)
    self.assertEqual([frame["source_frame_index"] for frame in frames], [0, 3])
    self.assertEqual([frame["timestamp_ms"] for frame in frames], [0, 300])
    self.assertEqual(backend.process.call_count, 2)
    backend.close.assert_called_once()


if __name__ == "__main__":
  unittest.main()
