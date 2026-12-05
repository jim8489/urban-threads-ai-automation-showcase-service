from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


def test_integration_registry_requires_authentication() -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/organizations/{uuid4()}/integrations")
    assert response.status_code == 401


def test_webhook_management_requires_authentication() -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/organizations/{uuid4()}/webhooks/inbound-endpoints")
    assert response.status_code == 401


def test_inbound_webhook_rejects_jsonp_media_type() -> None:
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/webhooks/inbound/{uuid4()}",
            content=b"{}",
            headers={"Content-Type": "application/jsonp"},
        )
    assert response.status_code == 415


def test_inbound_webhook_rejects_compressed_content_encoding() -> None:
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/webhooks/inbound/{uuid4()}",
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                "Content-Encoding": "gzip",
            },
        )
    assert response.status_code == 415
