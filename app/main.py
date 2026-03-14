"""FastAPI application entry point for SpringGuard AI.

Demonstrates production-style app factory + lifespan while preserving a
static-only fallback mode when API configuration is missing.
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)

logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    """Shared response model for health/readiness probes."""

    status: str
    version: str
    app: str


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan hook for startup/shutdown orchestration."""
    yield


def _runtime_settings() -> tuple[str, str, bool, str, int]:
    """Load runtime settings safely; fallback defaults keep static UI available."""
    try:
        from app.config import settings

        return (
            settings.app_name,
            settings.app_version,
            settings.debug,
            settings.api_prefix,
            settings.port,
        )
    except Exception as exc:  # pragma: no cover - local fallback path
        logger.warning("Settings unavailable; running with defaults: %s", exc)
        return ("SpringGuard AI", "0.1.0", False, "/api/v1", 8000)


def create_app() -> FastAPI:
    """FastAPI app factory with middleware, routes, probes, and static mount."""
    app_name, app_version, debug, api_prefix, _ = _runtime_settings()

    app = FastAPI(
        title=app_name,
        version=app_version,
        debug=debug,
        lifespan=lifespan,
        description="Multi-agent Spring Boot code review system with LangGraph orchestration.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["ops"], include_in_schema=False)
    def health() -> HealthResponse:
        """Liveness probe used by Docker/k8s and load balancers."""
        return HealthResponse(status="ok", version=app.version, app=app.title)

    @app.get("/ready", tags=["ops"], include_in_schema=False)
    def ready() -> HealthResponse:
        """Readiness probe used for traffic routing decisions."""
        return HealthResponse(status="ok", version=app.version, app=app.title)

    try:
        from app.api.routes import router

        app.include_router(router, prefix=api_prefix)
    except Exception as exc:  # pragma: no cover - startup fallback path
        logger.warning("API routes disabled (static-only mode): %s", exc)

    static_dir = Path(__file__).parent.parent / "static"
    if static_dir.exists():
        # Mount static last so /api/v1/* always wins route priority.
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")

    return app


app = create_app()


if __name__ == "__main__":
    _, _, _, _, port = _runtime_settings()
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=True)
