"""M5 order-search contract tests for both M4 commerce connectors."""
from types import SimpleNamespace

import httpx
import pytest

from app.modules.connectors.custom_rest import CustomRestConnector
from app.modules.connectors.urban_threads import UrbanThreadsConnector

ORDER_RESPONSE = {
    "count": 1,
    "next": None,
    "previous": None,
    "results": [{
        "id": "order-uuid",
        "order_number": "ORD-100",
        "status": "shipped",
        "currency": "BDT",
        "total": "1490.00",
        "customer": {"id": "customer-uuid", "email": "buyer@example.com"},
        "tracking_reference": "TRACK-100",
        "items": [{"product_name": "Classic Tee", "quantity": 1}],
    }],
}


@pytest.mark.asyncio
async def test_urban_threads_connector_searches_and_normalizes_orders() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/orders/"
        assert request.url.params.get("search") == "ORD-100"
        assert request.headers["X-Service-Token"] == "test-service-token"
        return httpx.Response(200, json=ORDER_RESPONSE)

    connection = SimpleNamespace(base_url="http://127.0.0.1:8001", config_json={})
    connector = UrbanThreadsConnector(
        connection, {"service_token": "test-service-token"},
        transport=httpx.MockTransport(handler),
    )
    try:
        orders = await connector.find_orders("ORD-100")
    finally:
        await connector.aclose()

    assert len(orders) == 1
    assert orders[0].order_number == "ORD-100"
    assert orders[0].customer_email == "buyer@example.com"
    assert orders[0].tracking_reference == "TRACK-100"


@pytest.mark.asyncio
async def test_custom_rest_connector_searches_and_normalizes_orders() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/orders/"
        assert request.url.params.get("search") == "ORD-100"
        assert request.headers["Authorization"] == "Bearer test-token"
        return httpx.Response(200, json=ORDER_RESPONSE)

    connection = SimpleNamespace(
        base_url="http://127.0.0.1:8001",
        config_json={"auth_mode": "bearer"},
    )
    connector = CustomRestConnector(
        connection, {"token": "test-token"}, transport=httpx.MockTransport(handler),
    )
    try:
        orders = await connector.find_orders("ORD-100")
    finally:
        await connector.aclose()

    assert len(orders) == 1
    assert orders[0].order_number == "ORD-100"
    assert orders[0].customer_email == "buyer@example.com"
    assert orders[0].tracking_reference == "TRACK-100"
