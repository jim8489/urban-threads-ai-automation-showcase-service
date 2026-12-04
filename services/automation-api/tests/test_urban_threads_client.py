
from decimal import Decimal

import httpx
import pytest

from app.modules.urban_threads_client import (
    UpstreamContractError,
    UrbanThreadsClient,
)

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
            "attributes": {"material": "cotton"},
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


@pytest.mark.asyncio
async def test_catalog_client_returns_validated_product_page() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/products/"
        assert request.url.params["search"] == "tee"

        return httpx.Response(200, json=PRODUCT_PAGE)

    client = UrbanThreadsClient(
        base_url="http://business.test",
        transport=httpx.MockTransport(handler),
    )

    try:
        result = await client.list_public_products(search="tee")
    finally:
        await client.aclose()

    assert result.count == 1
    assert result.results[0].name == "Classic Tee"
    assert result.results[0].price == Decimal("650.00")
    assert result.results[0].currency == "BDT"
    assert result.results[0].inventory is not None
    assert result.results[0].inventory.available_quantity == 8


@pytest.mark.asyncio
async def test_catalog_client_rejects_invalid_response_contract() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "count": 1,
                "next": None,
                "previous": None,
                "results": [{"id": "not-a-valid-uuid"}],
            },
        )

    client = UrbanThreadsClient(
        base_url="http://business.test",
        transport=httpx.MockTransport(handler),
    )

    try:
        with pytest.raises(UpstreamContractError):
            await client.list_public_products()
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_catalog_client_propagates_http_status_error() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"detail": "temporarily unavailable"},
        )

    client = UrbanThreadsClient(
        base_url="http://business.test",
        transport=httpx.MockTransport(handler),
    )

    try:
        with pytest.raises(httpx.HTTPStatusError):
            await client.list_public_products()
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_catalog_client_propagates_timeout() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(
            "Upstream request timed out",
            request=request,
        )

    client = UrbanThreadsClient(
        base_url="http://business.test",
        transport=httpx.MockTransport(handler),
    )

    try:
        with pytest.raises(httpx.ReadTimeout):
            await client.list_public_products()
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_readiness_client_accepts_ready_business_api() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/health/ready"

        return httpx.Response(
            200,
            json={
                "status": "ready",
                "checks": {
                    "database": "connected",
                },
            },
        )

    client = UrbanThreadsClient(
        base_url="http://business.test",
        transport=httpx.MockTransport(handler),
    )

    try:
        result = await client.check_readiness()
    finally:
        await client.aclose()

    assert result.status == "ready"
    assert result.checks["database"] == "connected"


@pytest.mark.asyncio
async def test_readiness_client_rejects_not_ready_response() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "not_ready",
                "checks": {
                    "database": "unavailable",
                },
            },
        )

    client = UrbanThreadsClient(
        base_url="http://business.test",
        transport=httpx.MockTransport(handler),
    )

    try:
        with pytest.raises(UpstreamContractError):
            await client.check_readiness()
    finally:
        await client.aclose()
