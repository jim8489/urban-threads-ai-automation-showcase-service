"""M6 one-time order verification connector contract tests."""
import httpx
import pytest
from types import SimpleNamespace

from app.modules.connectors.custom_rest import CustomRestConnector
from app.modules.connectors.urban_threads import UrbanThreadsConnector

VERIFIED_ORDER = {
    "order_number": "UT-260606-ABC123",
    "status": "shipped",
    "payment_status": "demo_pending",
    "currency": "BDT",
    "subtotal": "650.00",
    "shipping_fee": "80.00",
    "total": "730.00",
    "shipping_city": "Rangpur",
    "tracking_reference": "DEMO-TRACK-1",
    "items": [{"product_name": "Classic Tee", "quantity": 1, "unit_price": "650.00"}],
    "created_at": "2026-06-06T10:00:00Z",
}


@pytest.mark.asyncio
async def test_urban_threads_connector_requests_and_confirms_email_code() -> None:
    calls: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/request/"):
            return httpx.Response(202, json={"message": "If the order details match, a code was sent."})
        assert request.url.path.endswith("/confirm/")
        assert request.headers["X-Service-Token"] == "service-token"
        assert request.read()
        return httpx.Response(200, json=VERIFIED_ORDER)

    connector = UrbanThreadsConnector(
        SimpleNamespace(base_url="http://127.0.0.1:8001", config_json={}),
        {"service_token": "service-token"},
        transport=httpx.MockTransport(handler),
    )
    try:
        await connector.request_order_verification("UT-260606-ABC123", "buyer@example.test")
        order = await connector.verify_order_verification(
            "UT-260606-ABC123", "buyer@example.test", "042781",
        )
    finally:
        await connector.aclose()

    assert len(calls) == 2
    assert order.order_number == "UT-260606-ABC123"
    # The public verified-order endpoint deliberately omits internal IDs.
    assert order.external_id == "UT-260606-ABC123"
    assert order.customer_id is None
    assert order.customer_email == "buyer@example.test"
    assert order.tracking_reference == "DEMO-TRACK-1"


@pytest.mark.asyncio
async def test_custom_rest_connector_uses_configurable_verification_paths() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer connector-token"
        if request.url.path == "/custom/verify/request":
            return httpx.Response(202, json={"message": "Accepted"})
        if request.url.path == "/custom/verify/confirm":
            return httpx.Response(200, json=VERIFIED_ORDER)
        return httpx.Response(404)

    connector = CustomRestConnector(
        SimpleNamespace(
            base_url="http://127.0.0.1:8001",
            config_json={
                "auth_mode": "bearer",
                "paths": {
                    "order_verification_request": "/custom/verify/request",
                    "order_verification_confirm": "/custom/verify/confirm",
                },
            },
        ),
        {"token": "connector-token"},
        transport=httpx.MockTransport(handler),
    )
    try:
        await connector.request_order_verification("UT-260606-ABC123", "buyer@example.test")
        order = await connector.verify_order_verification(
            "UT-260606-ABC123", "buyer@example.test", "042781",
        )
    finally:
        await connector.aclose()

    assert order.external_id == "UT-260606-ABC123"
    assert order.customer_id is None
    assert order.status == "shipped"
