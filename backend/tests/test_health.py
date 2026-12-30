from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient


with patch.dict(
  os.environ,
  {
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_SERVICE_ROLE_KEY": "service-role",
    "SUPABASE_JWT_SECRET": "secret",
    "CLEANUP_JOB_TOKEN": "cleanup-secret",
  },
  clear=False,
):
  from app import _product_api as main
  from app.services.config import SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT


class HealthRoutesTest(unittest.TestCase):
  def setUp(self) -> None:
    self.client = TestClient(main.app)

  def tearDown(self) -> None:
    self.client.close()

  def test_api_responses_have_restrictive_security_headers(self) -> None:
    response = self.client.get("/health")
    self.assertEqual(response.headers["x-content-type-options"], "nosniff")
    self.assertEqual(response.headers["referrer-policy"], "no-referrer")
    self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])
    self.assertEqual(response.headers["x-frame-options"], "DENY")

  @patch("app._product_api.AnalysisJobRepository")
  def test_readiness_succeeds_when_queue_schema_is_available(self, repository_type) -> None:
    response = self.client.get("/health/ready")

    self.assertEqual(response.status_code, 200)
    self.assertEqual(response.json(), {"status": "ready"})
    self.assertEqual(response.headers["cache-control"], "no-store")
    repository_type.return_value.check_readiness.assert_called_once_with()

  @patch("app._product_api.AnalysisJobRepository")
  def test_readiness_returns_safe_503_when_queue_schema_is_missing(self, repository_type) -> None:
    repository_type.return_value.check_readiness.side_effect = RuntimeError("column missing")

    response = self.client.get("/health/ready")

    self.assertEqual(response.status_code, 503)
    self.assertEqual(response.json(), {"detail": "Analysis queue schema is not ready."})
    self.assertEqual(response.headers["cache-control"], "no-store")


@patch("app._product_api.AnalysisJobRepository")
@patch(
  "app._product_api.settings",
  backend_env="production",
  runtime_profile="web-mvp",
  supabase_url=SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["production"],
  private_media_enabled=False,
  upload_reservations_enabled=False,
  analysis_intake_enabled=False,
  cors_allow_private_network=False,
)
class PrivateApiStartupTest(unittest.TestCase):
  def test_checks_schema_before_returning_app(self, settings, repo) -> None:
    self.assertIsNot(main.create_private_api(), main.app)
    repo.return_value.check_readiness.assert_called_once_with(require_closed_upload_admission=True)

  def test_only_two_get_routes_and_no_redirects_or_cors_preflight(self, settings, repo) -> None:
    pilot = main.create_private_api()
    self.assertCountEqual(
      [(route.path, route.methods) for route in pilot.routes],
      [("/health", {"GET"}), ("/health/ready", {"GET"})],
    )
    with TestClient(pilot, follow_redirects=False) as client:
      for path in ("/health", "/health/ready"):
        with self.subTest(path=path):
          self.assertEqual(client.get(path).status_code, 200)
          self.assertEqual(client.get(path + "/").status_code, 404)
          for method in ("HEAD", "POST", "PUT", "PATCH", "DELETE", "TRACE", "OPTIONS"):
            with self.subTest(method=method):
              response = client.request(method, path, headers={
                "Origin": "https://owner.example.invalid",
                "Access-Control-Request-Method": "GET",
              })
              self.assertEqual(response.status_code, 405)
              self.assertNotIn("access-control-allow-origin", response.headers)
              self.assertNotIn("access-control-allow-private-network", response.headers)

  def test_private_readiness_fails_closed_if_durable_gate_drifts_after_start(self, settings, repo) -> None:
    with TestClient(main.create_private_api()) as client:
      check = repo.return_value.check_readiness
      check.reset_mock()
      check.side_effect = RuntimeError("synthetic-only admission failure")
      result = client.get("/health/ready")
      self.assertEqual(result.status_code, 503)
      self.assertNotIn("synthetic-only", result.text)
      self.assertEqual(result.headers["cache-control"], "no-store")
      check.assert_called_once_with(require_closed_upload_admission=True)

  def test_factory_does_not_change_general_application_routes(self, settings, repo) -> None:
    # The legacy product API has its own routes; the pilot must not change those.
    main.create_private_api()
    with TestClient(main.app) as client:
      for method, path in (
        ("GET", "/videos/11111111-1111-4111-8111-111111111111/playback-url"),
        ("DELETE", "/account"),
        ("POST", "/upload-reservations/11111111-1111-4111-8111-111111111111/complete"),
      ):
        with self.subTest(path=path):
          self.assertEqual(client.request(method, path).status_code, 401)

  def test_missing_schema_prevents_startup(self, settings, repo) -> None:
    from fastapi import HTTPException
    repo.return_value.check_readiness.side_effect = RuntimeError("missing queue")
    with self.assertRaises(HTTPException) as failure:
      main.create_private_api()
    self.assertEqual(failure.exception.status_code, 503)

  def test_rejects_unexpected_settings_before_database_access(self, settings, repo) -> None:
    for key, value in (
      ("backend_env", "development"),
      ("runtime_profile", "legacy"),
      ("supabase_url", SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["student"]),
      ("private_media_enabled", True),
      ("upload_reservations_enabled", True),
      ("analysis_intake_enabled", True),
    ):
      with self.subTest(setting=key), patch.object(settings, key, value), self.assertRaises(RuntimeError):
        main.create_private_api()
    repo.assert_not_called()


if __name__ == "__main__":
  unittest.main()
