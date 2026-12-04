from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import RequestResponseEndpoint

from app.api.health import router as health_router
from app.api.v1 import router as api_router
from app.core.config import settings
from app.db.session import engine
from app.modules.urban_threads_client import UrbanThreadsClient


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage shared application resources."""

    urban_threads_client = UrbanThreadsClient()
    app.state.urban_threads_client = urban_threads_client

    try:
        yield
    finally:
        try:
            await urban_threads_client.aclose()
        finally:
            await engine.dispose()


if settings.is_production:
    raise RuntimeError(
        "Production mode is intentionally disabled until platform authentication, "
        "RBAC, and tenant-scoped authorization are implemented."
    )


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "Tenant-aware AI automation orchestration API. "
        "This is a development foundation; authentication and authorization "
        "are required before production use."
    ),
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "OPTIONS",
    ],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Request-ID",
        "X-Service-Token",
    ],
)


@app.middleware("http")
async def security_headers(
    request: Request,
    call_next: RequestResponseEndpoint,
) -> Response:
    """Add security-related HTTP response headers."""

    response = await call_next(request)

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=()"
    )

    if settings.is_production:
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )

    return response


app.include_router(health_router, prefix="/health")
app.include_router(api_router)