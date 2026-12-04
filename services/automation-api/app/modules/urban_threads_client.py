import httpx
from pydantic import ValidationError

from app.core.config import settings
from app.modules.integration_schemas import (
    UpstreamReadiness,
    UrbanThreadsProductPage,
)


class UpstreamContractError(RuntimeError):
    """Raised when an upstream response violates the agreed API contract."""


class UrbanThreadsClient:
    """
    HTTP client for the Urban Threads Business API.

    This client accesses business data through Django HTTP endpoints.
    It never connects directly to the Urban Threads database.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=(
                base_url or settings.urban_threads_api_base_url
            ).rstrip("/"),
            timeout=httpx.Timeout(
                8.0,
                connect=2.0,
                pool=2.0,
            ),
            limits=httpx.Limits(
                max_connections=20,
                max_keepalive_connections=10,
            ),
            transport=transport or httpx.AsyncHTTPTransport(retries=2),
            headers={
                "Accept": "application/json",
                "User-Agent": "UrbanThreads-AutomationAPI/0.2",
            },
        )

    async def aclose(self) -> None:
        """Close the underlying HTTP connection pool."""
        await self._http.aclose()

    async def list_public_products(
        self,
        search: str | None = None,
    ) -> UrbanThreadsProductPage:
        """Retrieve and validate the public Urban Threads product catalog."""

        response = await self._http.get(
            "/api/v1/products/",
            params={"search": search} if search else None,
        )

        response.raise_for_status()

        try:
            return UrbanThreadsProductPage.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise UpstreamContractError(
                "Urban Threads returned a product payload outside the catalog contract."
            ) from exc

    async def check_readiness(self) -> UpstreamReadiness:
        """Check whether the upstream business API and its database are ready."""

        response = await self._http.get("/health/ready")
        response.raise_for_status()

        try:
            status = UpstreamReadiness.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise UpstreamContractError(
                "Urban Threads returned an invalid readiness response."
            ) from exc

        if status.status != "ready":
            raise UpstreamContractError(
                "Urban Threads Business API is not ready."
            )

        return status