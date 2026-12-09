from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import RequestResponseEndpoint

from app.api.ai import router as ai_router
from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.billing import router as billing_router
from app.api.health import router as health_router
from app.api.integrations import router as integrations_router
from app.api.m7 import router as m7_router
from app.api.organizations import router as organization_router
from app.api.v1 import router as api_router
from app.api.webhooks import router as webhooks_router
from app.core.config import settings
from app.db.session import engine
from app.modules.m8_api import router as m8_router
from app.api.operations import router as operations_router
from app.modules.observability import RequestObservabilityMiddleware
from app.modules.urban_threads_client import UrbanThreadsClient
from app.modules.widget_cors import WidgetCorsMiddleware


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
    settings.validate_production_security()

    raise RuntimeError(
        "Production mode remains disabled until subscription management, "
        "tenant-aware integrations, AI execution controls, deployment "
        "security and the complete production-readiness review are finished."
    )


app = FastAPI(
    title=settings.app_name,
    version="0.5.0",
    description=(
        "AI automation orchestration API with identity and organization "
        "foundations. Development environment only."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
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
        "X-CSRF-Token",
    ],
    expose_headers=["X-Request-ID"],
)


# Widget origins are checked against each tenant's exact registered origin list.
app.add_middleware(WidgetCorsMiddleware)
app.add_middleware(RequestObservabilityMiddleware)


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
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

    if settings.is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    return response


app.include_router(health_router, prefix="/health")
app.include_router(auth_router)
app.include_router(api_router)
app.include_router(organization_router)
app.include_router(audit_router)
app.include_router(billing_router)
app.include_router(integrations_router)
app.include_router(webhooks_router)
app.include_router(ai_router)
app.include_router(m7_router)
app.include_router(m8_router)
app.include_router(operations_router)
