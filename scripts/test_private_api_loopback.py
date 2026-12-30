"""Offline API rehearsal. Run alone with the backend runtime Python; never deploy this fixture."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection, HTTPSConnection, RemoteDisconnected
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import MagicMock, patch

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
RESOURCE = "11111111-1111-4111-8111-111111111111"
RESERVE_BODY = json.dumps({"file_name": "fixture.mp4", "content_type": "video/mp4", "size_bytes": 8,
                           "exercise_type": "Squat", "view_type": "Side"})


def certificates(directory):
  # Ephemeral private test CA, DNS SAN localhost only. No trust-store installation.
  now = datetime.now(timezone.utc)
  def cert(name, issuer, key, signer, ca):
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer or subject)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if not ca:
      builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
    return builder.sign(signer, hashes.SHA256())
  ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
  ca = cert("Peso disposable test CA", None, ca_key, ca_key, True)
  key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
  leaf = cert("localhost", ca.subject, key, ca_key, False)
  pem = serialization.Encoding.PEM
  (directory / "ca.pem").write_bytes(ca.public_bytes(pem))
  (directory / "leaf.pem").write_bytes(leaf.public_bytes(pem))
  (directory / "key.pem").write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8,
                                                        serialization.NoEncryption()))


class PrivateApiLoopback(unittest.TestCase):
  def test_dedicated_staging_default_command_refuses_to_load(self):
    # Check Uvicorn's import seam only; never start a listener or contact a provider.
    for marker in ({"RENDER_SERVICE_NAME": "peso-public-beta-staging-api"},
                   {"BACKEND_CORS_ORIGINS": "https://staging.usepeso.com"},
                   {"PESO_STAGING_ACCESS_ISSUER": ""},
                   {"PESO_STAGING_ACCESS_AUDIENCE": ""},
                   {"PESO_STAGING_ACCESS_OWNER_EMAIL": ""}):
      with self.subTest(marker=tuple(marker)):
        checked = subprocess.run(
          [sys.executable, "-IB", "-c", """
import sys
from uvicorn.importer import import_from_string
sys.path.insert(0, sys.argv[1])
try:
  import_from_string("app.main:app")
except RuntimeError as error:
  assert "app.staging_origin:create_staging_api" in str(error), error
else:
  raise AssertionError("Dedicated staging must not load the generic Docker entry point")
""", str(BACKEND)], cwd=str(BACKEND), capture_output=True, text=True, timeout=15,
          env={"BACKEND_ENV": "production", "PESO_RUNTIME_PROFILE": "web-mvp",
               "PESO_DEPLOYMENT_ENVIRONMENT": "student",
               "SUPABASE_URL": "https://iseqgaewjpjcxrndibep.supabase.co",
               "SUPABASE_SERVICE_ROLE_KEY": "synthetic-only", "CLEANUP_JOB_TOKEN": "synthetic-only",
               "BUDGET_SHUTDOWN_TOKEN": "x" * 32, "UPLOAD_RESERVATIONS_ENABLED": "false",
               "BACKEND_CORS_ORIGINS": "https://owner.example.invalid", **marker},
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)

  def test_guarded_staging_factory_starts_in_fresh_process(self):
    checked = subprocess.run(
      [sys.executable, "-IB", "-c", """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
from uvicorn.importer import import_from_string
with patch("socket.socket.connect", side_effect=AssertionError("Unexpected network connection")):
  factory = import_from_string("app.staging_origin:create_staging_api")
  with TestClient(factory()) as client:
    assert client.get("/health").status_code == 200
    assert client.get("/health/ready").status_code == 403
""", str(BACKEND)], cwd=str(BACKEND), capture_output=True, text=True, timeout=15,
      env={"BACKEND_ENV": "production", "PESO_RUNTIME_PROFILE": "web-mvp", "PESO_DEPLOYMENT_ENVIRONMENT": "student",
           "RENDER_SERVICE_NAME": "peso-public-beta-staging-api",
           "SUPABASE_URL": "https://iseqgaewjpjcxrndibep.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "synthetic-only",
           "CLEANUP_JOB_TOKEN": "synthetic-only", "BUDGET_SHUTDOWN_TOKEN": "x" * 32,
           "BACKEND_CORS_ORIGINS": "https://staging.usepeso.com", "UPLOAD_RESERVATIONS_ENABLED": "false",
           "ANALYSIS_INTAKE_ENABLED": "false", "PESO_STAGING_ACCESS_ISSUER": "https://fixture.cloudflareaccess.com",
           "PESO_STAGING_ACCESS_AUDIENCE": "1" * 64, "PESO_STAGING_ACCESS_OWNER_EMAIL": "owner@example.invalid"},
    )
    self.assertEqual(checked.returncode, 0, checked.stderr)

  def test_general_production_api_starts_with_its_existing_entrypoint(self):
    checked = subprocess.run(
      [sys.executable, "-IB", "-c", """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
from uvicorn.importer import import_from_string
with patch("socket.socket.connect", side_effect=AssertionError("Unexpected network connection")):
  application = import_from_string("app.main:app")
  with TestClient(application) as client:
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 404
""", str(BACKEND)], cwd=str(BACKEND), capture_output=True, text=True, timeout=15,
      env={"BACKEND_ENV": "production", "PESO_RUNTIME_PROFILE": "web-mvp", "PESO_DEPLOYMENT_ENVIRONMENT": "production",
           "SUPABASE_URL": "https://jfgiydtrskpqxyorvvbc.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "synthetic-only",
           "CLEANUP_JOB_TOKEN": "synthetic-only", "BUDGET_SHUTDOWN_TOKEN": "x" * 32,
           "BACKEND_CORS_ORIGINS": "https://usepeso.com", "UPLOAD_RESERVATIONS_ENABLED": "false"},
    )
    self.assertEqual(checked.returncode, 0, checked.stderr)

  def test_legacy_student_boots_general_entrypoint_with_legacy_completion(self):
    # Fresh interpreter because app.main binds its ASGI app and settings at import time.
    # No credentials, networking, requests to providers or cross-test settings caches.
    checked = subprocess.run(
      [sys.executable, "-IB", "-c", """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
from app import _product_api as product, main
settings = product.settings
assert settings.backend_env == "production" and settings.upload_reservations_enabled and settings.analysis_intake_enabled
with patch.object(product, "AnalysisJobRepository") as repo:
  try:
    main.create_private_api()
  except RuntimeError:
    pass
  else:
    raise AssertionError("Student deployment accepted the private production factory")
  repo.assert_not_called()
  with TestClient(main.app) as client:
    assert client.get("/health/ready").status_code == 200
    repo.return_value.check_readiness.assert_called_once_with()
    for method, path in [
      ("DELETE", "/account"), ("GET", "/videos/11111111-1111-4111-8111-111111111111/playback-url"),
      ("POST", "/upload-reservations/11111111-1111-4111-8111-111111111111/complete"),
    ]:
      assert client.request(method, path).status_code == 401
""", str(BACKEND)],
      cwd=str(BACKEND), env={
        "BACKEND_ENV": "production", "PESO_RUNTIME_PROFILE": "web-mvp", "PESO_DEPLOYMENT_ENVIRONMENT": "student",
        "SUPABASE_URL": "https://iseqgaewjpjcxrndibep.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "synthetic-only",
        "CLEANUP_JOB_TOKEN": "synthetic-only", "BUDGET_SHUTDOWN_TOKEN": "x" * 32,
        "BACKEND_CORS_ORIGINS": "https://owner.example.invalid", "UPLOAD_RESERVATIONS_ENABLED": "true",
      }, capture_output=True, timeout=15, text=True,
    )
    self.assertEqual(checked.returncode, 0, checked.stderr)

  def test_real_tls_listener_and_pilot_routes(self):
    with ExitStack() as stack:
      directory = Path(stack.enter_context(TemporaryDirectory()))
      certificates(directory)
      stack.enter_context(patch.dict(os.environ, {
        "BACKEND_ENV": "production", "PESO_RUNTIME_PROFILE": "web-mvp", "PESO_DEPLOYMENT_ENVIRONMENT": "production",
        "SUPABASE_SERVICE_ROLE_KEY": "synthetic-only", "CLEANUP_JOB_TOKEN": "synthetic-only",
        "BACKEND_CORS_ORIGINS": "https://owner.example.invalid", "UPLOAD_RESERVATIONS_ENABLED": "false",
        "ANALYSIS_INTAKE_ENABLED": "false", "PRIVATE_MEDIA_ENABLED": "false",
      }, clear=True))
      # Reject outbound Internet connects and DNS in this process, including accidental SDK calls.
      connect, resolve = socket.socket.connect, socket.getaddrinfo
      def only_local(host):
        if host not in {"localhost", "127.0.0.1", "::1"}:
          raise AssertionError("Unexpected non-loopback destination")
      def local_connect(sock, address):
        only_local(address[0]); return connect(sock, address)
      def local_resolve(host, *args, **kwargs):
        only_local(host); return resolve(host, *args, **kwargs)
      stack.enter_context(patch.object(socket.socket, "connect", local_connect))
      stack.enter_context(patch.object(socket, "getaddrinfo", local_resolve))
      from app.services.config import SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT, get_settings
      os.environ["SUPABASE_URL"] = SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["production"]
      get_settings.cache_clear()
      stack.callback(get_settings.cache_clear)
      from app import _product_api as product, main
      stack.enter_context(patch.object(product, "settings", get_settings()))
      db = MagicMock()
      db.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
        "id": 1, "enabled": False}
      stack.enter_context(patch("app.services.analysis_job_repository.get_supabase_admin_client", return_value=db))
      auth = stack.enter_context(patch("app.services.auth.get_supabase_admin_client")).return_value
      auth.auth.get_user.return_value.user.id = RESOURCE
      reservations = stack.enter_context(patch("app.routes.upload_reservations.UploadReservationRepository"))
      videos = stack.enter_context(patch("app.routes.videos.VideoRepository"))
      jobs = stack.enter_context(patch("app.routes.videos.AnalysisJobRepository"))
      storage = stack.enter_context(patch("app.routes.upload_reservations.StorageService"))

      with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(main.create_private_api, factory=True, loop="asyncio", http="h11",
                                ssl_certfile=str(directory / "leaf.pem"), ssl_keyfile=str(directory / "key.pem"),
                                proxy_headers=False, log_config=None, access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
          deadline = time.monotonic() + 8
          while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.02)
          self.assertTrue(server.started)
          trusted = ssl.create_default_context(cafile=str(directory / "ca.pem"))
          def status(path, method="GET", body=None, owner=False, host="localhost", context=trusted):
            client = HTTPSConnection(host, port, context=context, timeout=3)
            try:
              headers = {"Content-Type": "application/json"}
              if owner:
                headers["Authorization"] = "Bearer synthetic-fixture"
              client.request(method, path, body, headers)
              return client.getresponse().status
            finally:
              client.close()
          self.assertEqual(status("/health"), 200)
          self.assertEqual(status("/health/ready"), 200)
          # Even a bearer which the synthetic owner verifier would accept cannot dispatch product routes.
          # The pilot must not depend on validation, auth rejection or feature flags inside those handlers.
          denied = [
            ("GET", "/openapi.json", None), ("GET", "/docs", None), ("GET", "/redoc", None),
            ("POST", "/auth/v1/signup", "{}"), ("GET", "/rest/v1/videos", None),
            ("GET", "/storage/v1/object/videos/fixture", None),
            ("POST", "/upload-reservations", RESERVE_BODY),
            ("PUT", f"/upload-reservations/{RESOURCE}/content", b"fixture"),
            ("POST", f"/upload-reservations/{RESOURCE}/complete", "{}"),
            ("POST", f"/analyze/{RESOURCE}", None), ("POST", f"/videos/{RESOURCE}/quality-preflight", None),
            ("GET", f"/videos/{RESOURCE}/playback-url", None), ("POST", f"/videos/{RESOURCE}/analyzed-export", None),
            ("POST", "/saved-lift-exports", json.dumps({"lift_ids": [RESOURCE]})),
            ("GET", f"/saved-lift-exports/{RESOURCE}", None),
            ("GET", f"/private-media/video/{RESOURCE}/source", None),
            ("GET", f"/dev/analysis-runs/{RESOURCE}/export", None),
            ("PUT", "/profile", "{}"), ("DELETE", "/account", None),
            ("POST", "/internal/budget-admission/disable", "{}"),
            ("POST", "/videos/cleanup-expired", None),
          ]
          for owner in (False, True):
            for method, path, body in denied:
              with self.subTest(owner=owner, path=path, method=method):
                self.assertEqual(status(path, method, body, owner), 404)
          for method in ("HEAD", "POST", "OPTIONS", "DELETE"):
            with self.subTest(method=method):
              self.assertEqual(status("/health/ready", method, owner=True), 405)
          for dep in (reservations, videos, jobs, storage, db.rpc, auth.auth.get_user):
            dep.assert_not_called()
          # Keep liveness and current readiness distinct after startup.
          db.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
            "id": 1, "enabled": True}
          self.assertEqual(status("/health/ready"), 503)
          self.assertEqual(status("/health"), 200)
          with self.assertRaises(ssl.SSLCertVerificationError):
            status("/health", context=ssl.create_default_context())
          with self.assertRaises(ssl.SSLCertVerificationError):
            status("/health", host="127.0.0.1")
          raw = HTTPConnection("127.0.0.1", port, timeout=3)
          try:
            raw.request("GET", "/health")
            with self.assertRaises((RemoteDisconnected, ConnectionResetError)):
              raw.getresponse()
          finally:
            raw.close()
        finally:
          server.should_exit = True
          thread.join(timeout=5)
          self.assertFalse(thread.is_alive())


if __name__ == "__main__":
  unittest.main()
