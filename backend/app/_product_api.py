from __future__ import annotations

from contextlib import asynccontextmanager
import logging

from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from .routes.videos import router as videos_router
from .routes.private_media import router as private_media_router, MediaAwareGZipMiddleware, PrivateMediaHeadersMiddleware
from .routes.analysis_runs import router as analysis_runs_router
from .routes.saved_lift_exports import router as saved_lift_exports_router
from .routes.upload_reservations import router as upload_reservations_router
from .routes.budget_admission import router as budget_admission_router
from .routes.profile import router as profile_router
from .services.security_logging import configure_security_logging
from .services.config import SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT, get_settings
from .services.http_client import close_pooled_async_http_client, close_pooled_http_client
from .services.analysis_job_repository import AnalysisJobRepository


configure_security_logging()

settings = get_settings()
is_production = settings.backend_env in {"production", "prod"}
app = FastAPI(
  title="Peso Video Analysis API",
  version="1.0.0",
  docs_url=None if is_production else "/docs",
  redoc_url=None if is_production else "/redoc",
  openapi_url=None if is_production else "/openapi.json",
)


class LocalDevPrivateNetworkMiddleware(BaseHTTPMiddleware):
  async def dispatch(self, request, call_next):
    response = await call_next(request)

    response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
    # Interactive documentation is development-only and loads its own assets.
    if is_production or request.url.path not in {"/docs", "/redoc", "/docs/oauth2-redirect"}:
      response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
    if settings.backend_env in {"production", "prod"}:
      response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    if settings.cors_allow_private_network:
      response.headers["Access-Control-Allow-Private-Network"] = "true"

    return response

app.add_middleware(
  CORSMiddleware,
  allow_origins=list(settings.cors_origins),
  allow_origin_regex=settings.cors_origin_regex,
  allow_credentials=True,
  allow_methods=["*"],
  allow_headers=["*"],
  expose_headers=["Content-Range", "Accept-Ranges", "Content-Length", "Content-Disposition"],
)
app.add_middleware(MediaAwareGZipMiddleware, minimum_size=1024)
app.add_middleware(LocalDevPrivateNetworkMiddleware)
app.add_middleware(PrivateMediaHeadersMiddleware)

app.include_router(videos_router)
app.include_router(private_media_router)
app.include_router(analysis_runs_router)
app.include_router(saved_lift_exports_router)
app.include_router(upload_reservations_router)
app.include_router(budget_admission_router)
app.include_router(profile_router)


@app.get("/health")
def healthcheck() -> dict[str, str]:
  return {"status": "ok"}


def _require_readiness(*, require_closed_admission: bool = False) -> None:
  try:
    repository = AnalysisJobRepository()
    if require_closed_admission:
      repository.check_readiness(require_closed_upload_admission=True)
    else:
      repository.check_readiness()
  except Exception as error:
    logging.exception("Analysis queue readiness check failed.")
    raise HTTPException(
      status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
      detail="Analysis queue schema is not ready.",
    ) from error


@app.get("/health/ready")
def readinesscheck() -> dict[str, str]:
  _require_readiness()
  return {"status": "ready"}


def create_private_api() -> FastAPI:
  """Construct the health-only pilot after all private startup gates pass."""
  if (
    settings.backend_env != "production"
    or settings.runtime_profile != "web-mvp"
    or settings.supabase_url != SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT["production"]
    or settings.analysis_intake_enabled is not False
    or settings.private_media_enabled
    or settings.upload_reservations_enabled is not False
  ):
    raise RuntimeError("Private API requires the production web profile with private media, uploads and analysis intake disabled.")
  _require_readiness(require_closed_admission=True)
  # Do not mount the general app, its CORS preflight, or any current/future product routers.
  # Owner/device authorization is an independent private ingress requirement.
  pilot = FastAPI(
    title="Peso Private Connectivity Pilot",
    docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False,
    lifespan=_pilot_lifespan,
  )
  pilot.add_middleware(LocalDevPrivateNetworkMiddleware)
  pilot.add_api_route("/health", healthcheck, methods=["GET"])

  @pilot.get("/health/ready")
  def private_readinesscheck() -> dict[str, str]:
    _require_readiness(require_closed_admission=True)
    return {"status": "ready"}

  return pilot


@asynccontextmanager
async def _pilot_lifespan(_: FastAPI):
  try:
    yield
  finally:
    await shutdown_http_clients()


@app.on_event("shutdown")
async def shutdown_http_clients() -> None:
  try:
    await close_pooled_async_http_client()
  finally:
    close_pooled_http_client()
