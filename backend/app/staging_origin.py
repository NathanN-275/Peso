"""Owner-only ASGI entry point for the hosted staging product API."""
from __future__ import annotations

import os
import re

import jwt
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .services.config import SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT, Settings, get_settings
from .services.queue_readiness import check_queue_readiness
from .services.security_logging import configure_security_logging
from .services.supabase_client import get_supabase_admin_client

_DEFAULT_STAGING_API_HOST = "api-staging.usepeso.com"
_STAGING_API_HOST_PATTERN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_STAGING_WEB_ORIGIN = "https://staging.usepeso.com"
_ACCESS_HEADER = "cf-access-jwt-assertion"
_NO_STORE = {"Cache-Control": "no-store"}


def _resolve_staging_api_host() -> str:
  """Return the exact allowed Host header; default to api-staging.usepeso.com."""
  if "STAGING_API_HOST" not in os.environ:
    return _DEFAULT_STAGING_API_HOST
  raw = os.environ["STAGING_API_HOST"]
  if (
    not raw
    or len(raw) > 253
    or not _STAGING_API_HOST_PATTERN.fullmatch(raw)
    or raw.endswith(".onrender.com")
  ):
    raise RuntimeError("STAGING_API_HOST must be a bare lowercase DNS hostname.")
  return raw


def create_staging_api() -> ASGIApp:
  """Guard the normal product routes without altering legacy or production apps."""
  # The health-only image deliberately excludes the product application.
  from . import _product_api as product
  return _guard(product.app, product.settings)


def create_staging_rehearsal() -> ASGIApp:
  """Health-only staging check. Never dispatch to product endpoints."""
  configure_security_logging()
  settings = get_settings()
  for key, flag in (
    ("UPLOAD_RESERVATIONS_ENABLED", settings.upload_reservations_enabled),
    ("ANALYSIS_INTAKE_ENABLED", settings.analysis_intake_enabled),
    ("PRIVATE_MEDIA_ENABLED", settings.private_media_enabled),
  ):
    if os.getenv(key) != "false" or flag is not False:
      raise RuntimeError("Staging rehearsal requires explicit closed flags.")

  probe = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
  probe.add_middleware(CORSMiddleware, allow_origins=[_STAGING_WEB_ORIGIN],
                       allow_credentials=True, allow_methods=["GET"])

  @probe.get("/health")
  def health():
    return JSONResponse({"status": "ok"}, headers=_NO_STORE)

  @probe.get("/health/ready")
  def ready():
    try:
      check_queue_readiness(
        get_supabase_admin_client(), uploads_enabled=settings.upload_reservations_enabled,
        require_closed_upload_admission=True, schema_head_only=True,
      )
    except Exception:
      # Never emit database errors, row contents or credentials.
      return JSONResponse({"detail": "Not ready."}, status_code=503, headers=_NO_STORE)
    return JSONResponse({"status": "ready"}, headers=_NO_STORE)

  return _guard(probe, settings, health_only=True)


def _guard(app: ASGIApp, settings: Settings, *, health_only: bool = False) -> ASGIApp:
  if (
    os.getenv("PESO_DEPLOYMENT_ENVIRONMENT") != "student"
    or settings.supabase_url != SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["student"]
    or settings.backend_env != "production"
    or settings.runtime_profile != "web-mvp"
    or tuple(settings.cors_origins) != (_STAGING_WEB_ORIGIN,)
    or settings.cors_origin_regex is not None
    or settings.cors_allow_private_network
  ):
    raise RuntimeError("Staging Access requires the isolated staging web API configuration.")

  # The shared API defaults to open intake when the flag is absent. Staging
  # must declare its intended state and agree with the loaded configuration.
  intake = os.getenv("ANALYSIS_INTAKE_ENABLED", "").strip().lower()
  if intake not in {"true", "false"} or settings.analysis_intake_enabled != (intake == "true"):
    raise RuntimeError("Staging requires ANALYSIS_INTAKE_ENABLED=true or false matching the loaded settings.")

  api_host = _resolve_staging_api_host()
  issuer = os.getenv("PESO_STAGING_ACCESS_ISSUER", "")
  audience = os.getenv("PESO_STAGING_ACCESS_AUDIENCE", "")
  owner_email = os.getenv("PESO_STAGING_ACCESS_OWNER_EMAIL", "")
  if (
    not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.cloudflareaccess\.com", issuer)
    or not re.fullmatch(r"[a-f0-9]{64}", audience)
    or not re.fullmatch(r"[^@\s]+@[^@\s]+", owner_email)
  ):
    raise RuntimeError("Staging Access issuer, audience, and owner email must be configured.")

  jwks = jwt.PyJWKClient(f"{issuer}/cdn-cgi/access/certs", timeout=2, lifespan=60)

  def authorized(token: str) -> bool:
    try:
      header = jwt.get_unverified_header(token)
      key_id = header.get("kid")
      if header.get("alg") != "RS256" or not isinstance(key_id, str) or not key_id:
        return False
      # Use the bounded JWKS cache; an unknown kid cannot force a refresh.
      key = jwks.match_kid(jwks.get_signing_keys(), key_id)
      if key is None:
        return False
      claims = jwt.decode(
        token, key.key, algorithms=["RS256"], issuer=issuer, audience=audience,
        options={"require": ["iss", "aud", "exp", "iat", "nbf", "sub", "email", "type"],
                 "enforce_minimum_key_length": True},
      )
      return (
        claims["type"] == "app"
        and bool(claims["sub"])
        and isinstance(claims["email"], str)
        and claims["email"].casefold() == owner_email.casefold()
      )
    except (jwt.PyJWTError, ValueError, TypeError, OSError):
      # Do not expose the token, claims or provider errors.
      return False

  async def guarded(scope: Scope, receive: Receive, send: Send) -> None:
    if scope["type"] == "lifespan":
      await app(scope, receive, send)
      return
    if scope["type"] == "websocket":
      await send({"type": "websocket.close", "code": 1008})
      return
    if scope["type"] != "http":
      return
    headers = Headers(scope=scope)
    # Render sends no Origin. Browser requests need the owner check and the
    # product app's credentialed CORS response before an upload can start.
    if scope["method"] == "GET" and scope["path"] == "/health" and "origin" not in headers:
      await JSONResponse({"status": "ok"}, headers=_NO_STORE)(scope, receive, send)
      return
    # CORS alone only affects which responses a browser can read. Reject
    # unexpected browser origins before dispatching a rehearsal database probe.
    if health_only and (
      scope["method"] != "GET" or scope["path"] not in {"/health", "/health/ready"}
      or headers.getlist("origin") not in ([], [_STAGING_WEB_ORIGIN])
    ):
      await JSONResponse({"detail": "Unavailable."}, status_code=403, headers=_NO_STORE)(scope, receive, send)
      return
    tokens = headers.getlist(_ACCESS_HEADER)
    # Cloudflare answers the configured browser preflight at the edge. Do not
    # exempt anonymous OPTIONS (or any product path) at the origin.
    if (
      headers.getlist("host") != [api_host]
      or len(tokens) != 1
      or not 1 <= len(tokens[0]) <= 8192
      or not await run_in_threadpool(authorized, tokens[0])
    ):
      await JSONResponse({"detail": "Staging access required."}, status_code=403,
                         headers=_NO_STORE)(scope, receive, send)
      return
    await app(scope, receive, send)

  return guarded
