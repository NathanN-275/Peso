"""Offline API rehearsal. Run alone with the backend runtime Python; never deploy this fixture."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection, HTTPSConnection, RemoteDisconnected
import json
import os
from pathlib import Path
import socket
import ssl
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
      from app import main
      stack.enter_context(patch.object(main, "settings", get_settings()))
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
          self.assertEqual(status("/openapi.json"), 404)
          self.assertEqual(status("/upload-reservations", "POST", RESERVE_BODY), 401)
          self.assertEqual(status("/upload-reservations", "POST", RESERVE_BODY, True), 503)
          self.assertEqual(status(f"/upload-reservations/{RESOURCE}/content", "PUT", b"fixture", True), 404)
          self.assertEqual(status(f"/analyze/{RESOURCE}", "POST", owner=True), 503)
          self.assertEqual(status(f"/videos/{RESOURCE}/quality-preflight", "POST", owner=True), 503)
          for dep in (reservations, videos, jobs, storage, db.rpc):
            dep.assert_not_called()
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
