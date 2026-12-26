"""Public Uvicorn entry points for the general API and private production pilot."""
import os


# The legacy Student runtime and the dedicated owner-only staging runtime share
# a project. Use dedicated staging markers, not the Student project alone.
# Render supplies the service name independently of operator-managed settings.
_STAGING_WEB = "https://staging.usepeso.com"
_staging_origins = {origin.strip().rstrip("/").lower()
                    for origin in os.getenv("BACKEND_CORS_ORIGINS", "").split(",")}
if (os.getenv("RENDER_SERVICE_NAME") in {"peso-public-beta-staging-api", "peso-public-beta-staging-worker"}
    or _STAGING_WEB in _staging_origins
    or any(key.startswith("PESO_STAGING_ACCESS_") for key in os.environ)):
  raise RuntimeError(
    "The general API cannot start with dedicated staging configuration. "
    "Use app.staging_origin:create_staging_api --factory for the API."
  )

from ._product_api import app, create_private_api

__all__ = ["app", "create_private_api"]
