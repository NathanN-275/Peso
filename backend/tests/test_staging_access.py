"""Offline HTTP contracts for the staged origin. No cloud credentials or services."""
from dataclasses import replace
import os
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt

from app import _product_api as main, staging_origin


ORIGIN = "https://api-staging.usepeso.com"
WEB_ORIGIN = "https://staging.usepeso.com"
STAGING_URL = "https://iseqgaewjpjcxrndibep.supabase.co"
ISSUER = "https://peso-fixture.cloudflareaccess.com"
AUDIENCE = "1" * 64
OWNER = "owner@example.invalid"
TEST_ENV = {
  "PESO_DEPLOYMENT_ENVIRONMENT": "student",
  "ANALYSIS_INTAKE_ENABLED": "false",
  "PESO_STAGING_ACCESS_ISSUER": ISSUER,
  "PESO_STAGING_ACCESS_AUDIENCE": AUDIENCE,
  "PESO_STAGING_ACCESS_OWNER_EMAIL": OWNER,
}


class StagingFixture(unittest.TestCase):
  def setUp(self):
    self.enterContext(patch.dict(os.environ, TEST_ENV))
    settings = replace(main.settings, backend_env="production", runtime_profile="web-mvp",
                       supabase_url=STAGING_URL, upload_reservations_enabled=False,
                       analysis_intake_enabled=False, private_media_enabled=False,
                       cors_origins=(WEB_ORIGIN,), cors_origin_regex=None, cors_allow_private_network=False)
    self.enterContext(patch.object(main, "settings", settings))
    self.db = self.enterContext(patch.object(main, "AnalysisJobRepository"))

  @classmethod
  def setUpClass(cls):
    cls.signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(cls.signer.public_key(), as_dict=True)
    cls.jwk = jwt.PyJWK.from_dict({**public_jwk, "kid": "test-key", "alg": "RS256"})

  def access_headers(self, **overrides):
    now = int(time.time())
    claims = {"aud": [AUDIENCE], "iss": ISSUER, "iat": now - 2, "nbf": now - 2,
              "exp": now + 60, "sub": "staging-owner", "email": OWNER, "type": "app",
              **overrides}
    return {"Cf-Access-Jwt-Assertion": jwt.encode(
      claims, self.signer, algorithm="RS256", headers={"kid": "test-key"})}


class TestStagingOrigin(StagingFixture):
  def client(self):
    return TestClient(staging_origin.create_staging_api(), base_url=ORIGIN, follow_redirects=False)

  def test_only_shallow_liveness_is_anonymous(self):
    with self.client() as client:
      health = client.get("/health")
      self.assertEqual(health.status_code, 200)
      self.assertEqual(health.json(), {"status": "ok"})
      self.assertEqual(health.headers["cache-control"], "no-store")
      for method, path in (("GET", "/health/ready"), ("HEAD", "/health/ready"),
                           ("GET", "/videos"), ("OPTIONS", "/videos"),
                           ("POST", "/upload-reservations"), ("GET", "/health/")):
        with self.subTest(method=method, path=path):
          result = client.request(method, path, headers={"Origin": WEB_ORIGIN})
          self.assertEqual(result.status_code, 403)
          self.assertEqual(result.headers["cache-control"], "no-store")
          self.assertNotIn("Access-Control-Allow-Origin", result.headers)
      self.db.assert_not_called()

  def test_browser_health_uses_access_and_credentialed_cors_without_readiness(self):
    # main builds CORS at import time, before setUp installs the staging settings.
    cors = next(m for m in main.app.user_middleware if m.cls is main.CORSMiddleware)
    self.enterContext(patch.dict(cors.kwargs, allow_origins=[WEB_ORIGIN], allow_origin_regex=None))
    self.enterContext(patch.object(main.app, "middleware_stack", None))
    owner = {"Origin": WEB_ORIGIN, **self.access_headers()}
    with patch.object(jwt.PyJWKClient, "get_signing_keys", return_value=[self.jwk]), self.client() as client:
      health = client.get("/health", headers=owner)
      self.assertEqual(health.status_code, 200)
      self.assertEqual(health.json(), {"status": "ok"})
      self.assertEqual(health.headers.get("access-control-allow-origin"), WEB_ORIGIN)
      self.assertEqual(health.headers.get("access-control-allow-credentials"), "true")
      self.assertEqual(health.headers["cache-control"], "no-store")
      foreign = client.get("/health", headers={**owner, "Origin": "https://other.example.invalid"})
      self.assertNotIn("access-control-allow-origin", foreign.headers)
      self.db.assert_not_called()

  def test_browser_health_cannot_use_the_platform_probe_exception(self):
    with patch.object(jwt.PyJWKClient, "get_signing_keys", return_value=[self.jwk]), self.client() as client:
      for headers in ({"Origin": WEB_ORIGIN}, {"Origin": "null"}, {"Origin": ""},
                      {"Origin": WEB_ORIGIN, **self.access_headers(email="other@example.invalid")},
                      {"Origin": WEB_ORIGIN, "Host": "test.onrender.com", **self.access_headers()}):
        result = client.get("/health", headers=headers)
        self.assertEqual(result.status_code, 403)
        self.assertNotIn("access-control-allow-origin", result.headers)
      self.assertEqual(client.options("/health", headers={"Origin": WEB_ORIGIN}).status_code, 403)
      self.db.assert_not_called()

  def test_access_identity_does_not_replace_the_peso_bearer(self):
    with patch.object(jwt.PyJWKClient, "get_signing_keys", return_value=[self.jwk]), self.client() as client:
      result = client.get("/health/ready", headers=self.access_headers())
      self.assertEqual(result.status_code, 200)
      self.assertEqual(result.json(), {"status": "ready"})
      self.db.return_value.check_readiness.assert_called_once_with()
      self.assertEqual(client.get("/videos/storage-usage", headers=self.access_headers()).status_code, 401)

  def test_stale_wrong_app_and_wrong_person_sessions_cannot_reach_readiness(self):
    with patch.object(jwt.PyJWKClient, "get_signing_keys", return_value=[self.jwk]), self.client() as client:
      for overrides in ({"exp": int(time.time()) - 1}, {"aud": ["2" * 64]},
                        {"iss": "https://other.cloudflareaccess.com"},
                        {"email": "not-owner@example.invalid"}, {"type": "org"},
                        {"nbf": int(time.time()) + 60}):
        with self.subTest(overrides=overrides):
          self.assertEqual(client.get("/health/ready", headers=self.access_headers(**overrides)).status_code, 403)
      self.db.assert_not_called()

  def test_platform_probe_and_product_routes_use_different_host_policy(self):
    with patch.object(jwt.PyJWKClient, "get_signing_keys", return_value=[self.jwk]), self.client() as client:
      direct = {"Host": "held-staging-service.onrender.com", **self.access_headers()}
      self.assertEqual(client.get("/health", headers=direct).status_code, 200)
      self.assertEqual(client.get("/health/ready", headers=direct).status_code, 403)
      self.db.assert_not_called()

  def test_provider_key_unavailability_leaves_product_routes_closed(self):
    with patch.object(jwt.PyJWKClient, "get_signing_keys", side_effect=jwt.PyJWKClientConnectionError), self.client() as client:
      self.assertEqual(client.get("/health/ready", headers=self.access_headers()).status_code, 403)
      self.db.assert_not_called()

  def test_factory_requires_explicit_analysis_intake_matching_loaded_settings(self):
    for value in (None, "", "   ", "1", "on", "yes", "invalid", "true"):
      with self.subTest(value=value), patch.dict(os.environ):
        if value is None:
          os.environ.pop("ANALYSIS_INTAKE_ENABLED", None)
        else:
          os.environ["ANALYSIS_INTAKE_ENABLED"] = value
        with self.assertRaisesRegex(RuntimeError, "ANALYSIS_INTAKE_ENABLED"):
          staging_origin.create_staging_api()

    for enabled in (False, True):
      settings = replace(main.settings, analysis_intake_enabled=enabled)
      with self.subTest(enabled=enabled), patch.object(main, "settings", settings):
        with patch.dict(os.environ, {"ANALYSIS_INTAKE_ENABLED": str(enabled).lower()}), self.client() as client:
          self.assertEqual(client.get("/health").status_code, 200)

  def test_factory_refuses_unconfigured_and_non_staging_settings(self):
    for key, value in (("PESO_DEPLOYMENT_ENVIRONMENT", "production"),
                       ("PESO_STAGING_ACCESS_ISSUER", ""),
                       ("PESO_STAGING_ACCESS_AUDIENCE", ""),
                       ("PESO_STAGING_ACCESS_OWNER_EMAIL", "")):
      with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(RuntimeError):
        staging_origin.create_staging_api()
    for changes in ({"supabase_url": "https://jfgiydtrskpqxyorvvbc.supabase.co"},
                    {"cors_origins": (WEB_ORIGIN, "https://wrong.example.invalid")},
                    {"cors_allow_private_network": True}):
      with self.subTest(changes=changes), patch.object(main, "settings", replace(main.settings, **changes)), self.assertRaises(RuntimeError):
        staging_origin.create_staging_api()


class TestHealthOnlyRehearsal(StagingFixture):
  def setUp(self):
    super().setUp()
    self.enterContext(patch.dict(os.environ, UPLOAD_RESERVATIONS_ENABLED="false", PRIVATE_MEDIA_ENABLED="false"))
    self.enterContext(patch.object(jwt.PyJWKClient, "get_signing_keys", return_value=[self.jwk]))
    self.enterContext(patch.object(staging_origin, "get_settings", side_effect=lambda: main.settings))
    self.enterContext(patch.object(staging_origin, "configure_security_logging"))
    self.db = self.enterContext(patch.object(staging_origin, "get_supabase_admin_client"))
    self.product = self.enterContext(patch.object(main, "app", side_effect=AssertionError("product called")))

  def client(self):
    return TestClient(staging_origin.create_staging_rehearsal(), base_url=ORIGIN, follow_redirects=False)

  def test_no_product_dispatch_even_for_owner(self):
    with self.client() as client:
      for method, path in (("GET", "/videos"), ("POST", "/upload-reservations"),
                           ("DELETE", "/account"), ("GET", "/openapi.json"), ("GET", "/health/ready/"),
                           ("OPTIONS", "/health/ready"), ("HEAD", "/health"), ("POST", "/health/ready")):
        with self.subTest(method=method, path=path):
          self.assertEqual(client.request(method, path, headers=self.access_headers()).status_code, 403)
    self.product.assert_not_called()
    self.db.assert_not_called()

  def test_no_readiness_without_owner(self):
    with self.client() as client:
      self.assertEqual(client.get("/health").json(), {"status":"ok"})
      for headers in ({}, self.access_headers(email="other@example.invalid"),
                      {**self.access_headers(), "Host":"test.onrender.com"}):
        self.assertEqual(client.get("/health/ready", headers=headers).status_code, 403)
      self.assertEqual(client.get("/health", headers={"Origin": WEB_ORIGIN}).status_code, 403)
    self.db.assert_not_called()

  def test_rehearsal_rejects_unexpected_browser_origins_before_database_access(self):
    with self.client() as client:
      for origins in (["null"], [""], ["https://other.example.invalid"],
                      [WEB_ORIGIN, WEB_ORIGIN], [WEB_ORIGIN, "https://other.example.invalid"]):
        with self.subTest(origins=origins):
          headers = list(self.access_headers().items()) + [("Origin", value) for value in origins]
          result = client.get("/health/ready", headers=headers)
          self.assertEqual(result.status_code, 403)
          self.assertEqual(result.headers["Cache-Control"], "no-store")
          self.assertNotIn("Access-Control-Allow-Origin", result.headers)
    self.db.assert_not_called()

  def test_owner_requires_closed_durable_gate(self):
    with self.client() as client, patch.object(staging_origin, "check_queue_readiness") as check:
      headers = {**self.access_headers(), "Origin": WEB_ORIGIN}
      result = client.get("/health/ready", headers=headers)
      self.assertEqual(result.json(), {"status":"ready"})
      self.assertEqual(result.headers["Access-Control-Allow-Origin"], WEB_ORIGIN)
      check.assert_called_once_with(self.db.return_value, uploads_enabled=False,
                                    require_closed_upload_admission=True, schema_head_only=True)
      check.side_effect = RuntimeError("sensitive fixture")
      failed = client.get("/health/ready", headers=headers)
      self.assertEqual(failed.status_code, 503)
      self.assertNotIn("sensitive", failed.text)
      self.assertEqual(failed.headers["Cache-Control"], "no-store")

  def test_owner_email_match_is_case_insensitive_and_requires_string(self):
    with self.client() as client, patch.object(staging_origin, "check_queue_readiness"):
      mixed = client.get("/health/ready", headers=self.access_headers(email=OWNER.upper()))
      self.assertEqual(mixed.status_code, 200)
      self.assertEqual(mixed.json(), {"status": "ready"})
      for bad_email in (None, 123, [OWNER]):
        with self.subTest(bad_email=bad_email):
          rejected = client.get("/health/ready", headers=self.access_headers(email=bad_email))
          self.assertEqual(rejected.status_code, 403)
          self.assertEqual(rejected.headers["Cache-Control"], "no-store")

  def test_staging_api_host_parameterization_and_validation(self):
    custom_host = "api-staging-rehearsal.usepeso.com"
    with patch.dict(os.environ, {"STAGING_API_HOST": custom_host}), self.client() as client, patch.object(
      staging_origin, "check_queue_readiness"
    ):
      allowed = client.get("/health/ready", headers={**self.access_headers(), "Host": custom_host})
      self.assertEqual(allowed.status_code, 200)
      default_rejected = client.get("/health/ready", headers=self.access_headers())
      self.assertEqual(default_rejected.status_code, 403)
    for bad_host in (
      "",
      " ",
      "*.usepeso.com",
      "https://api-staging.usepeso.com",
      "api-staging.usepeso.com:443",
      "api-staging.usepeso.com/health",
      "api-staging.usepeso.com?x=1",
      "API-STAGING.usepeso.com",
      "api-staging.usepeso.com.",
      "localhost",
      "127.0.0.1",
      "peso-rehearsal.onrender.com",
      "api staging.usepeso.com",
    ):
      with self.subTest(bad_host=bad_host), patch.dict(os.environ, {"STAGING_API_HOST": bad_host}):
        with self.assertRaisesRegex(RuntimeError, "STAGING_API_HOST"):
          staging_origin.create_staging_rehearsal()

  def test_flags_are_mandatory_and_must_match(self):
    for key in ("ANALYSIS_INTAKE_ENABLED", "PRIVATE_MEDIA_ENABLED", "UPLOAD_RESERVATIONS_ENABLED"):
      for value in (None, "true", "0", ""):
        with patch.dict(os.environ), self.subTest(key=key,value=value), self.assertRaises(RuntimeError):
          if value is None:
            os.environ.pop(key)
          else:
            os.environ[key] = value
          staging_origin.create_staging_rehearsal()
      with patch.object(main, "settings", replace(main.settings, **{key.lower():True})), self.assertRaises(RuntimeError):
        staging_origin.create_staging_rehearsal()

  def test_rehearsal_transport_reads_only_gate_values(self):
    import httpx
    from postgrest import SyncPostgrestClient

    requests = []
    def respond(request):
      requests.append((request.method, request.url.path))
      if request.url.path == "/upload_admission_control":
        self.assertEqual(request.url.params["select"], "id,enabled")
        self.assertEqual(request.url.params["id"], "eq.1")
        return httpx.Response(200, json={"id": 1, "enabled": False})
      self.assertEqual(request.method, "HEAD")
      self.assertEqual(request.url.params["limit"], "1")
      return httpx.Response(200)

    origin = "https://fixture.invalid"
    with SyncPostgrestClient(origin) as db, httpx.Client(
        base_url=origin, transport=httpx.MockTransport(respond)) as transport:
      with patch.object(db, "session", transport):
        self.db.return_value = db
        with self.client() as client:
          result = client.get("/health/ready", headers=self.access_headers())
          self.assertEqual(result.status_code, 200)
    self.assertEqual(requests, [
      ("HEAD", "/video_deletion_outbox"), ("HEAD", "/saved_lift_deletion_receipts"),
      ("HEAD", "/analysis_jobs"), ("HEAD", "/upload_reservations"),
      ("GET", "/upload_admission_control"),
    ])
