"""Owner-only ASGI entry point for the hosted staging product API."""
from __future__ import annotations

import os
import re

import jwt
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import _product_api as product
from .services.config import SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT

_STAGING_API_HOST = "api-staging.usepeso.com"
_STAGING_WEB_ORIGIN = "https://staging.usepeso.com"
_ACCESS_HEADER = "cf-access-jwt-assertion"
_NO_STORE = {"Cache-Control": "no-store"}


def create_staging_api() -> ASGIApp:
  """Guard the normal product routes without altering legacy or production apps."""
  settings = product.settings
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
      return claims["type"] == "app" and bool(claims["sub"]) and claims["email"] == owner_email
    except (jwt.PyJWTError, ValueError, TypeError, OSError):
      # Do not expose the token, claims or provider errors.
      return False

  async def guarded(scope: Scope, receive: Receive, send: Send) -> None:
    if scope["type"] == "lifespan":
      await product.app(scope, receive, send)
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
    tokens = headers.getlist(_ACCESS_HEADER)
    # Cloudflare answers the configured browser preflight at the edge. Do not
    # exempt anonymous OPTIONS (or any product path) at the origin.
    if (
      headers.getlist("host") != [_STAGING_API_HOST]
      or len(tokens) != 1
      or not 1 <= len(tokens[0]) <= 8192
      or not await run_in_threadpool(authorized, tokens[0])
    ):
      await JSONResponse({"detail": "Staging access required."}, status_code=403,
                         headers=_NO_STORE)(scope, receive, send)
      return
    await product.app(scope, receive, send)

  return guarded
