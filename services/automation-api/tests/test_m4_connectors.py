from uuid import uuid4

import httpx
import pytest

from app.modules.connectors.base import BaseHttpConnector, ConnectorError
from app.modules.connectors.custom_rest import CustomRestConnector
from app.modules.connectors.urban_threads import UrbanThreadsConnector
from app.modules.integration_models import IntegrationConnection

PRODUCT_PAGE = {
    "count": 1, "next": None, "previous": None,
    "results": [{
        "id": "11111111-1111-4111-8111-111111111111", "sku": "UT-TEE-001",
        "slug": "classic-tee", "name": "Classic Tee", "description": "Cotton tee",
        "price": "650.00", "currency": "BDT", "status": "active",
        "image_url": "", "attributes": {},
        "category": {"id": 1, "name": "T-Shirts", "slug": "t-shirts", "description": ""},
        "inventory": {"available_quantity": 8, "in_stock": True},
    }],
}


def connection(provider: str, config: dict[str, object] | None = None) -> IntegrationConnection:
    return IntegrationConnection(
        id=uuid4(), organization_id=uuid4(), provider=provider, name="test",
        base_url="https://store.example.test", config_json=config or {}, status="pending",
    )


@pytest.mark.asyncio
async def test_urban_threads_connector_uses_tenant_service_token() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/products/"
        assert request.headers["X-Service-Token"] == "tenant-service-token"
        return httpx.Response(200, json=PRODUCT_PAGE)
    connector = UrbanThreadsConnector(connection("urban_threads"), {"service_token": "tenant-service-token"}, transport=httpx.MockTransport(handler))
    try:
        page = await connector.list_products("tee")
    finally:
        await connector.aclose()
    assert page.count == 1
    assert page.results[0].name == "Classic Tee"


@pytest.mark.asyncio
async def test_custom_rest_connector_supports_bearer_auth_and_standard_contract() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer api-token"
        assert request.url.path == "/health/ready"
        return httpx.Response(200, json={"status": "ready"})
    connector = CustomRestConnector(connection("custom_rest", {"auth_mode": "bearer"}), {"token": "api-token"}, transport=httpx.MockTransport(handler))
    try:
        result = await connector.health_check()
    finally:
        await connector.aclose()
    assert result["status"] == "connected"



@pytest.mark.asyncio
async def test_custom_rest_connector_supports_oauth_client_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/oauth/token":
            assert request.method == "POST"
            assert request.content.decode().find("grant_type=client_credentials") >= 0
            return httpx.Response(200, json={
                "access_token": "short-lived-access-token",
                "token_type": "Bearer",
                "expires_in": 600,
            })
        assert request.url.path == "/health/ready"
        assert request.headers["Authorization"] == "Bearer short-lived-access-token"
        return httpx.Response(200, json={"status": "ready"})

    transport = httpx.MockTransport(handler)
    conn = connection("custom_rest", {
        "auth_mode": "oauth2_client_credentials",
        "client_id": "demo-client",
        "token_url": "https://oauth.example.test/oauth/token",
    })
    from app.core.config import settings
    monkeypatch.setattr(settings, "integration_allowed_hosts_raw", "store.example.test,oauth.example.test")
    connector = CustomRestConnector(conn, {"client_secret": "client-secret"}, transport=transport)
    try:
        result = await connector.health_check()
    finally:
        await connector.aclose()
    assert result["status"] == "connected"
    assert calls == ["/oauth/token", "/health/ready"]

@pytest.mark.asyncio
async def test_connector_does_not_follow_redirects() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://attacker.example/"})
    connector = CustomRestConnector(connection("custom_rest", {"auth_mode": "none"}), {}, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ConnectorError):
            await connector.health_check()
    finally:
        await connector.aclose()


@pytest.mark.asyncio
async def test_custom_rest_oauth_token_response_is_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 70000)

    conn = connection("custom_rest", {
        "auth_mode": "oauth2_client_credentials",
        "client_id": "demo-client",
        "token_url": "https://oauth.example.test/oauth/token",
    })
    transport = httpx.MockTransport(handler)
    from app.core.config import settings
    monkeypatch.setattr(settings, "integration_allowed_hosts_raw", "oauth.example.test")
    connector = CustomRestConnector(conn, {"client_secret": "client-secret"}, transport=transport)
    try:
        with pytest.raises(ConnectorError) as captured:
            await connector.health_check()
        assert captured.value.code == "oauth_response_too_large"
    finally:
        await connector.aclose()


def test_connector_rejects_percent_encoded_path_traversal() -> None:
    with pytest.raises(ConnectorError):
        BaseHttpConnector._validate_path("/api/%2e%2e/admin/")
