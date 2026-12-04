
import httpx
from fastapi.testclient import TestClient

from app.api.dependencies import get_urban_threads_client
from app.main import app
from app.modules.integration_schemas import (
    UpstreamReadiness,
    UrbanThreadsProductPage,
)
from app.modules.urban_threads_client import UpstreamContractError

PRODUCT_PAGE = {
    "count": 1,
    "next": None,
    "previous": None,
    "results": [
        {
            "id": "11111111-1111-4111-8111-111111111111",
            "sku": "UT-TEE-001",
            "slug": "classic-tee",
            "name": "Classic Tee",
            "description": "Everyday cotton tee.",
            "price": "650.00",
            "currency": "BDT",
            "status": "active",
            "image_url": "",
            "attributes": {
                "material": "cotton",
            },
            "category": {
                "id": 1,
                "name": "T-Shirts",
                "slug": "t-shirts",
                "description": "",
            },
            "inventory": {
                "available_quantity": 8,
                "in_stock": True,
            },
        }
    ],
}


class StubUrbanThreadsClient:
    """A predictable fake of the Urban Threads HTTP client."""

    def __init__(
        self,
        *,
        product_error: Exception | None = None,
        readiness_error: Exception | None = None,
    ) -> None:
        self.product_error = product_error
        self.readiness_error = readiness_error
        self.last_search: str | None = None

    async def list_public_products(
        self,
        search: str | None = None,
    ) -> UrbanThreadsProductPage:
        self.last_search = search

        if self.product_error is not None:
            raise self.product_error

        return UrbanThreadsProductPage.model_validate(PRODUCT_PAGE)

    async def check_readiness(self) -> UpstreamReadiness:
        if self.readiness_error is not None:
            raise self.readiness_error

        return UpstreamReadiness(
            status="ready",
            checks={
                "database": "connected",
            },
        )


def get_response(
    path: str,
    stub: StubUrbanThreadsClient,
) -> httpx.Response:
    """Call an API route using a temporary mocked integration client."""

    app.dependency_overrides[get_urban_threads_client] = lambda: stub

    try:
        with TestClient(app) as client:
            response = client.get(path)

        return response

    finally:
        app.dependency_overrides.pop(
            get_urban_threads_client,
            None,
        )


# ---------------------------------------------------------------------------
# Product catalog route tests
# ---------------------------------------------------------------------------


def test_catalog_route_returns_validated_product_payload() -> None:
    stub = StubUrbanThreadsClient()

    response = get_response(
        "/api/v1/integrations/urban-threads/products",
        stub,
    )

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["results"][0]["name"] == "Classic Tee"
    assert response.json()["results"][0]["sku"] == "UT-TEE-001"


def test_catalog_route_passes_search_parameter() -> None:
    stub = StubUrbanThreadsClient()

    response = get_response(
        "/api/v1/integrations/urban-threads/products?search=tee",
        stub,
    )

    assert response.status_code == 200
    assert stub.last_search == "tee"


def test_catalog_route_maps_timeout_to_504() -> None:
    stub = StubUrbanThreadsClient(
        product_error=httpx.ReadTimeout("Upstream timed out"),
    )

    response = get_response(
        "/api/v1/integrations/urban-threads/products",
        stub,
    )

    assert response.status_code == 504
    assert response.json()["detail"] == "Urban Threads catalog timed out"


def test_catalog_route_maps_connection_error_to_502() -> None:
    stub = StubUrbanThreadsClient(
        product_error=httpx.ConnectError("Upstream unavailable"),
    )

    response = get_response(
        "/api/v1/integrations/urban-threads/products",
        stub,
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "Urban Threads catalog is unavailable"


def test_catalog_route_maps_contract_error_to_502() -> None:
    stub = StubUrbanThreadsClient(
        product_error=UpstreamContractError("Invalid catalog payload"),
    )

    response = get_response(
        "/api/v1/integrations/urban-threads/products",
        stub,
    )

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "Urban Threads returned an invalid catalog response"
    )


# ---------------------------------------------------------------------------
# Integration readiness route tests
# ---------------------------------------------------------------------------


def test_integration_status_route_reports_connected() -> None:
    stub = StubUrbanThreadsClient()

    response = get_response(
        "/api/v1/integrations/urban-threads/status",
        stub,
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "connected",
        "service": "urban-threads-business-api",
    }


def test_integration_status_route_maps_timeout_to_504() -> None:
    stub = StubUrbanThreadsClient(
        readiness_error=httpx.ReadTimeout("Readiness check timed out"),
    )

    response = get_response(
        "/api/v1/integrations/urban-threads/status",
        stub,
    )

    assert response.status_code == 504


def test_integration_status_route_maps_connection_error_to_503() -> None:
    stub = StubUrbanThreadsClient(
        readiness_error=httpx.ConnectError("Business API unavailable"),
    )

    response = get_response(
        "/api/v1/integrations/urban-threads/status",
        stub,
    )

    assert response.status_code == 503


def test_integration_status_route_maps_contract_error_to_502() -> None:
    stub = StubUrbanThreadsClient(
        readiness_error=UpstreamContractError("Invalid readiness payload"),
    )

    response = get_response(
        "/api/v1/integrations/urban-threads/status",
        stub,
    )

    assert response.status_code == 502
