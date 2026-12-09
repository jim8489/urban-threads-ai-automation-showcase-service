from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.modules.observability import metrics_registry
from app.db.session import engine

router = APIRouter(tags=["health"])


@router.get("/metrics", summary="Low-cardinality process metrics")
async def process_metrics() -> dict[str, object]:
    """Return bounded process-local counters; no tenant labels or request data."""

    return metrics_registry.snapshot()


@router.get("/live", summary="Liveness probe")
async def liveness() -> dict[str, str]:
    """Check whether the Automation API process is alive."""

    return {
        "status": "alive",
        "service": "automation-api",
    }


@router.get("/ready", summary="Readiness probe")
async def readiness() -> Response:
    """Check whether the Automation API can access its database."""

    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "service": settings.app_name,
                "checks": {
                    "database": "unavailable",
                },
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "ready",
            "service": settings.app_name,
            "checks": {
                "database": "connected",
            },
        },
    )