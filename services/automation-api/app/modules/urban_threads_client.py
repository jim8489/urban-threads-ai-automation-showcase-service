from typing import Any

import httpx

from app.core.config import settings


class UrbanThreadsClient:
    """Server-to-server client; all business data is accessed through the Django API."""

    def __init__(self, timeout_seconds: float = 10.0) -> None:
        self._base_url = settings.urban_threads_api_base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout_seconds, connect=3.0)

    async def list_public_products(self, search: str | None = None) -> dict[str, Any]:
        params = {"search": search} if search else None
        async with httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout) as client:
            response = await client.get("/api/v1/products/", params=params)
            response.raise_for_status()
            return response.json()
