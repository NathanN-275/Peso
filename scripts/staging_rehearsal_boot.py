"""Isolated staging startup test. Run with python -IB in a disposable process."""
from pathlib import Path
import os
import shlex
import sys
import time
from unittest.mock import patch


def offline(event, args):
  if event in {"socket.connect", "socket.bind", "socket.getaddrinfo"}:
    raise AssertionError("Network use during offline staging startup")


def check_owner(client):
  """Exercise the real guard and query builder with an ephemeral signer and in-memory DB."""
  import httpx
  import jwt
  from cryptography.hazmat.primitives.asymmetric import rsa
  from postgrest import SyncPostgrestClient
  from app import staging_origin

  key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
  public = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
  jwk = jwt.PyJWK.from_dict({**public, "kid": "test-key", "alg": "RS256"})
  now = int(time.time())
  claims = dict(iss=os.environ["PESO_STAGING_ACCESS_ISSUER"], aud=os.environ["PESO_STAGING_ACCESS_AUDIENCE"],
                exp=now+120, iat=now-2, nbf=now-2, sub="test-owner", type="app")

  def headers(email):
    token = jwt.encode(dict(claims, email=email), key, algorithm="RS256", headers={"kid": "test-key"})
    return {"Cf-Access-Jwt-Assertion": token, "Origin": "https://staging.usepeso.com"}

  requests = []
  enabled = False

  def respond(request):
    requests.append((request.method, request.url.path))
    if request.url.path == "/upload_admission_control":
      assert dict(request.url.params) == {"select": "id,enabled", "id": "eq.1"}
      return httpx.Response(200, json={"id": 1, "enabled": enabled})
    return httpx.Response(200)

  owner = headers(os.environ["PESO_STAGING_ACCESS_OWNER_EMAIL"])
  expected = [("HEAD", "/video_deletion_outbox"), ("HEAD", "/saved_lift_deletion_receipts"),
              ("HEAD", "/analysis_jobs"), ("HEAD", "/upload_reservations"), ("GET", "/upload_admission_control")]
  origin = "https://fixture.invalid"
  with SyncPostgrestClient(origin) as db, httpx.Client(
      base_url=origin, transport=httpx.MockTransport(respond)) as transport, patch.object(
      db, "session", transport), patch.object(staging_origin, "get_supabase_admin_client", return_value=db), patch.object(
      jwt.PyJWKClient, "get_signing_keys", return_value=[jwk]):
    assert client.get("/health/ready", headers=headers("other@example.invalid")).status_code == 403
    assert client.get("/videos", headers=owner).status_code == 403
    assert client.post("/upload-reservations", headers=owner).status_code == 403
    assert not requests
    assert client.get("/health/ready", headers=owner).status_code == 200
    assert requests == expected
    enabled = True
    assert client.get("/health/ready", headers=owner).status_code == 503
    assert requests == expected * 2
    assert client.get("/health").status_code == 200


def main():
  if not sys.flags.isolated or not __debug__:
    raise SystemExit("Run this test with python -IB and assertions enabled.")
  sys.addaudithook(offline)
  scripts = Path(__file__).resolve().parent
  root = scripts.parent
  if sys.argv[1:] == ["--rehearsal-image"]:
    assert os.getuid() == os.getgid() == 10001
    assert os.environ.get("PESO_RUNTIME_PROFILE") == "web-mvp"
    backend = Path("/app")
  elif not sys.argv[1:]:
    backend = root / "backend"
  else:
    raise SystemExit("Unexpected arguments")
  os.environ.clear()
  import yaml
  from fastapi.testclient import TestClient
  from uvicorn import Config
  sys.path[:0] = [str(backend), str(scripts)]
  from check_staging_activation import REHEARSAL_COMMAND
  if sys.argv[1:] == ["--rehearsal-image"]:
    from check_rehearsal_package import check_files
    check_files(backend)

  blueprint = yaml.safe_load((root / "render-public-beta-staging.yaml").read_text())
  api, = [s for s in blueprint["services"] if s["type"] == "web"]
  assert api["healthCheckPath"] == "/health", "Unexpected staging health path"
  for service in blueprint["services"]:
    assert service.get("preDeployCommand", "") == "", "Unexpected staging pre-deploy command"
  os.environ.update({item["key"]: str(item["value"]) for item in api["envVars"] if "value" in item})
  os.environ.update(RENDER="true", RENDER_SERVICE_NAME=api["name"],
                    PESO_STAGING_ACCESS_ISSUER="https://peso-fixture.cloudflareaccess.com",
                    PESO_STAGING_ACCESS_AUDIENCE="1"*64, PESO_STAGING_ACCESS_OWNER_EMAIL="owner@example.invalid",
                    SUPABASE_URL="https://iseqgaewjpjcxrndibep.supabase.co",
                    SUPABASE_SERVICE_ROLE_KEY="synthetic-test", CLEANUP_JOB_TOKEN="synthetic-cleanup")
  args = shlex.split(REHEARSAL_COMMAND)
  assert args[:4] == ["python", "-m", "uvicorn", "app.staging_origin:create_staging_rehearsal"]
  assert args[4:] == ["--factory", "--host", "0.0.0.0", "--port", "10000", "--no-proxy-headers"]
  config = Config(args[3], factory=True, host=args[6], port=int(args[8]), proxy_headers=False)
  config.load()
  assert Path(sys.modules["app.staging_origin"].__file__).resolve() == backend / "app/staging_origin.py"
  assert not any(module in sys.modules for module in ("app._product_api", "app.jobs", "app.routes"))
  with TestClient(config.loaded_app, base_url="https://api-staging.usepeso.com") as client:
    live = client.get("/health", headers={"Host": "probe.invalid"})
    assert live.status_code == 200 and live.json() == {"status":"ok"}
    assert client.get("/health/ready").status_code == 403
    assert client.post("/upload-reservations").status_code == 403
    assert client.get("/videos").status_code == 403
    check_owner(client)
  print("Staging startup, owner access, route denial and closed upload admission passed offline.")


if __name__ == "__main__":
  main()
