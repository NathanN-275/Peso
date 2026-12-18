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
  from app import main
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

  @patch("app.main.AnalysisJobRepository")
  def test_readiness_succeeds_when_queue_schema_is_available(self, repository_type) -> None:
    response = self.client.get("/health/ready")

    self.assertEqual(response.status_code, 200)
    self.assertEqual(response.json(), {"status": "ready"})
    self.assertEqual(response.headers["cache-control"], "no-store")
    repository_type.return_value.check_readiness.assert_called_once_with()

  @patch("app.main.AnalysisJobRepository")
  def test_readiness_returns_safe_503_when_queue_schema_is_missing(self, repository_type) -> None:
    repository_type.return_value.check_readiness.side_effect = RuntimeError("column missing")

    response = self.client.get("/health/ready")

    self.assertEqual(response.status_code, 503)
    self.assertEqual(response.json(), {"detail": "Analysis queue schema is not ready."})
    self.assertEqual(response.headers["cache-control"], "no-store")


@patch("app.main.AnalysisJobRepository")
@patch(
  "app.main.settings",
  backend_env="production",
  runtime_profile="web-mvp",
  supabase_url=SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["production"],
  private_media_enabled=False,
  upload_reservations_enabled=False,
  analysis_intake_enabled=False,
)
class PrivateApiStartupTest(unittest.TestCase):
  def test_checks_schema_before_returning_app(self, settings, repo) -> None:
    self.assertIs(main.create_private_api(), main.app)
    repo.return_value.check_readiness.assert_called_once_with(require_closed_upload_admission=True)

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
