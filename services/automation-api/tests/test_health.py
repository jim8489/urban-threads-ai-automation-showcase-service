from fastapi.testclient import TestClient

from app.main import app


def test_liveness_is_independent_of_database() -> None:
    with TestClient(app) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "alive"


def test_security_headers_are_present() -> None:
    with TestClient(app) as client:
        response = client.get("/health/live")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
