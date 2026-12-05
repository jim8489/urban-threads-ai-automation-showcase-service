
import pytest
from fastapi.testclient import TestClient

from app.main import app


pytestmark = pytest.mark.usefixtures("test_session_factory")


@pytest.fixture
def captured_emails(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []

    async def capture_email(
        *,
        recipient: str,
        subject: str,
        body: str,
    ) -> None:
        messages.append(
            {
                "recipient": recipient,
                "subject": subject,
                "body": body,
            }
        )

    monkeypatch.setattr(
        "app.api.auth.send_auth_email",
        capture_email,
    )

    return messages


def register_owner(
    client: TestClient,
    captured_emails: list[dict[str, str]],
) -> str:
    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "Strong-Test-Password-2026!",
            "display_name": "Test Owner",
            "organization_name": "Audit Workspace",
        },
    )

    assert registration.status_code == 201

    email = next(
        item
        for item in captured_emails
        if item["recipient"] == "owner@example.com"
        and "verify" in item["subject"].lower()
    )

    from urllib.parse import parse_qs, urlparse

    action_url = next(
        line.strip()
        for line in email["body"].splitlines()
        if line.strip().startswith(("http://", "https://"))
    )

    token = parse_qs(urlparse(action_url).query)["token"][0]

    verification = client.post(
        "/api/v1/auth/verify-email",
        json={"token": token},
    )

    assert verification.status_code == 200

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "owner@example.com",
            "password": "Strong-Test-Password-2026!",
        },
    )

    assert login.status_code == 200

    return login.json()["memberships"][0]["organization"]["id"]


def test_organization_owner_can_read_scoped_audit_logs(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        organization_id = register_owner(
            client,
            captured_emails,
        )

        response = client.get(
            f"/api/v1/organizations/{organization_id}/audit-logs"
        )

        assert response.status_code == 200

        actions = {
            item["action"]
            for item in response.json()
        }

        assert "auth.register" in actions
        assert "auth.email_verified" in actions
        assert all(
            item["organization_id"] == organization_id
            for item in response.json()
        )


def test_audit_logs_are_not_visible_across_organizations(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as owner_client:
        organization_id = register_owner(
            owner_client,
            captured_emails,
        )

        with TestClient(app) as other_client:
            other_registration = other_client.post(
                "/api/v1/auth/register",
                json={
                    "email": "other@example.com",
                    "password": "Strong-Test-Password-2026!",
                    "display_name": "Other User",
                    "organization_name": "Other Workspace",
                },
            )

            assert other_registration.status_code == 201

            other_email = next(
                item
                for item in captured_emails
                if item["recipient"] == "other@example.com"
                and "verify" in item["subject"].lower()
            )

            from urllib.parse import parse_qs, urlparse

            action_url = next(
                line.strip()
                for line in other_email["body"].splitlines()
                if line.strip().startswith(("http://", "https://"))
            )

            token = parse_qs(urlparse(action_url).query)["token"][0]

            verification = other_client.post(
                "/api/v1/auth/verify-email",
                json={"token": token},
            )

            assert verification.status_code == 200

            login = other_client.post(
                "/api/v1/auth/login",
                json={
                    "email": "other@example.com",
                    "password": "Strong-Test-Password-2026!",
                },
            )

            assert login.status_code == 200

            response = other_client.get(
                f"/api/v1/organizations/{organization_id}/audit-logs"
            )

            assert response.status_code == 404
