from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.session import engine

router = APIRouter(tags=["health"])


@router.get("/live", summary="Liveness probe")
async def liveness() -> dict[str, str]:
    return {"status": "alive", "service": "automation-api"}


@router.get("/ready", summary="Readiness probe")
async def readiness() -> Response:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "service": settings.app_name, "checks": {"database": "unavailable"}},
        )
    return {"status": "ready", "service": settings.app_name, "checks": {"database": "connected"}}
