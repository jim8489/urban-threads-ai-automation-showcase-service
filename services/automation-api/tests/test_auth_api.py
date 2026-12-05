import asyncio

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import pytest

from app.core.config import settings
from app.core.security import hash_token
from app.main import app
from app.modules.identity_models import (
    AuthSession,
    OrganizationMembership,
    User,
)
pytestmark = pytest.mark.usefixtures("test_session_factory")

def register_account(
    client: TestClient,
    email: str = "owner@example.com",
) -> httpx.Response:
    """Register a user and create their first workspace."""

    return client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Strong-Test-Password-2026!",
            "display_name": "Test Owner",
            "organization_name": "Test Workspace",
        },
    )


def csrf_headers(client: TestClient) -> dict[str, str]:
    """Build the CSRF header from the client's readable CSRF cookie."""

    token = client.cookies.get(settings.csrf_cookie_name)
    assert token is not None

    return {"X-CSRF-Token": token}


def test_registration_creates_owner_and_hashed_session(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    with TestClient(app) as client:
        response = register_account(client)

        assert response.status_code == 201, response.text

        payload = response.json()

        assert payload["user"]["email"] == "owner@example.com"
        assert payload["user"]["display_name"] == "Test Owner"
        assert "password_hash" not in payload["user"]

        assert len(payload["memberships"]) == 1
        assert payload["memberships"][0]["role"] == "owner"
        assert payload["memberships"][0]["status"] == "active"
        assert payload["memberships"][0]["organization"]["name"] == (
            "Test Workspace"
        )

        session_token = client.cookies.get(settings.auth_cookie_name)
        csrf_cookie = client.cookies.get(settings.csrf_cookie_name)

        assert session_token is not None
        assert csrf_cookie is not None
        assert csrf_cookie == payload["csrf_token"]

        cookie_headers = response.headers.get_list("set-cookie")

        auth_cookie_header = next(
            header.lower()
            for header in cookie_headers
            if header.startswith(f"{settings.auth_cookie_name}=")
        )

        csrf_cookie_header = next(
            header.lower()
            for header in cookie_headers
            if header.startswith(f"{settings.csrf_cookie_name}=")
        )

        assert "httponly" in auth_cookie_header
        assert "samesite=lax" in auth_cookie_header
        assert "httponly" not in csrf_cookie_header

        async def inspect_database() -> tuple[str, str, str]:
            async with test_session_factory() as session:
                user = await session.scalar(
                    select(User).where(
                        User.email == "owner@example.com",
                    )
                )
                assert user is not None

                membership = await session.scalar(
                    select(OrganizationMembership).where(
                        OrganizationMembership.user_id == user.id,
                    )
                )
                assert membership is not None

                auth_session = await session.scalar(
                    select(AuthSession).where(
                        AuthSession.user_id == user.id,
                    )
                )
                assert auth_session is not None

                return (
                    user.password_hash,
                    membership.role,
                    auth_session.token_hash,
                )

        password_hash, role, stored_token_hash = asyncio.run(
            inspect_database()
        )

        assert password_hash.startswith("$argon2id$")
        assert role == "owner"
        assert stored_token_hash == hash_token(session_token)
        assert stored_token_hash != session_token


def test_registration_rejects_duplicate_email() -> None:
    with TestClient(app) as client:
        first_response = register_account(
            client,
            "owner@example.com",
        )
        assert first_response.status_code == 201

        second_response = register_account(
            client,
            "OWNER@example.com",
        )

        assert second_response.status_code == 409


def test_registration_rejects_untrusted_origin() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/register",
            headers={"Origin": "https://attacker.example"},
            json={
                "email": "attacker@example.com",
                "password": "Strong-Test-Password-2026!",
                "display_name": "Attacker",
                "organization_name": "Attacker Workspace",
            },
        )

        assert response.status_code == 403


def test_login_rejects_invalid_password_and_accepts_valid_credentials() -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        invalid_response = client.post(
            "/api/v1/auth/login",
            json={
                "email": "owner@example.com",
                "password": "Incorrect-Password-2026!",
            },
        )

        assert invalid_response.status_code == 401
        assert invalid_response.json()["detail"] == (
            "Invalid email or password"
        )

        login_response = client.post(
            "/api/v1/auth/login",
            json={
                "email": "owner@example.com",
                "password": "Strong-Test-Password-2026!",
            },
        )

        assert login_response.status_code == 200
        assert login_response.json()["user"]["email"] == "owner@example.com"
        assert client.cookies.get(settings.auth_cookie_name) is not None
        assert client.cookies.get(settings.csrf_cookie_name) == (
            login_response.json()["csrf_token"]
        )

        me_response = client.get("/api/v1/auth/me")

        assert me_response.status_code == 200
        assert me_response.json()["user"]["email"] == "owner@example.com"
        assert len(me_response.json()["memberships"]) == 1


def test_me_requires_authentication() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/auth/me")

        assert response.status_code == 401


def test_csrf_protection_rejects_missing_and_invalid_tokens() -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        organization_payload = {
            "name": "Second Workspace",
            "slug": "second-workspace",
        }

        missing_token_response = client.post(
            "/api/v1/organizations",
            json=organization_payload,
        )

        assert missing_token_response.status_code == 403

        invalid_token_response = client.post(
            "/api/v1/organizations",
            headers={"X-CSRF-Token": "invalid-token"},
            json=organization_payload,
        )

        assert invalid_token_response.status_code == 403

        valid_token_response = client.post(
            "/api/v1/organizations",
            headers=csrf_headers(client),
            json=organization_payload,
        )

        assert valid_token_response.status_code == 201
        assert valid_token_response.json()["slug"] == "second-workspace"


def test_csrf_refresh_rotates_the_session_token() -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        old_token = client.cookies.get(settings.csrf_cookie_name)
        assert old_token is not None

        refresh_response = client.get("/api/v1/auth/csrf")

        assert refresh_response.status_code == 200

        new_token = refresh_response.json()["csrf_token"]

        assert new_token != old_token
        assert client.cookies.get(settings.csrf_cookie_name) == new_token

        organization_payload = {
            "name": "Rotated Token Workspace",
            "slug": "rotated-token-workspace",
        }

        old_token_response = client.post(
            "/api/v1/organizations",
            headers={"X-CSRF-Token": old_token},
            json=organization_payload,
        )

        assert old_token_response.status_code == 403

        new_token_response = client.post(
            "/api/v1/organizations",
            headers={"X-CSRF-Token": new_token},
            json=organization_payload,
        )

        assert new_token_response.status_code == 201


def test_logout_revokes_session_and_clears_cookies() -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        logout_response = client.post(
            "/api/v1/auth/logout",
            headers=csrf_headers(client),
        )

        assert logout_response.status_code == 204
        assert client.cookies.get(settings.auth_cookie_name) is None
        assert client.cookies.get(settings.csrf_cookie_name) is None

        me_response = client.get("/api/v1/auth/me")

        assert me_response.status_code == 401


def test_user_cannot_access_another_organizations_data() -> None:
    with TestClient(app) as owner_client:
        owner_registration = register_account(
            owner_client,
            "owner@example.com",
        )

        assert owner_registration.status_code == 201

        owner_organization_id = (
            owner_registration.json()["memberships"][0]["organization"]["id"]
        )

        conversation_response = owner_client.post(
            "/api/v1/conversations",
            headers=csrf_headers(owner_client),
            json={
                "organization_id": owner_organization_id,
                "channel": "web",
                "visitor_reference": "test-visitor-001",
            },
        )

        assert conversation_response.status_code == 201

        conversation_id = conversation_response.json()["id"]

        with TestClient(app) as other_client:
            other_registration = register_account(
                other_client,
                "other@example.com",
            )

            assert other_registration.status_code == 201

            other_organization_id = (
                other_registration.json()["memberships"][0]["organization"]["id"]
            )

            assert other_organization_id != owner_organization_id

            own_organizations = other_client.get(
                "/api/v1/organizations"
            )

            assert own_organizations.status_code == 200
            assert len(own_organizations.json()) == 1
            assert (
                own_organizations.json()[0]["id"]
                == other_organization_id
            )

            read_response = other_client.get(
                f"/api/v1/conversations/{conversation_id}/messages"
            )

            assert read_response.status_code == 404

            write_response = other_client.post(
                f"/api/v1/conversations/{conversation_id}/messages",
                headers=csrf_headers(other_client),
                json={
                    "role": "user",
                    "content": "Unauthorized cross-tenant message",
                },
            )

            assert write_response.status_code == 404

            create_response = other_client.post(
                "/api/v1/conversations",
                headers=csrf_headers(other_client),
                json={
                    "organization_id": owner_organization_id,
                    "channel": "web",
                },
            )

            assert create_response.status_code == 404
            
def test_login_rate_limit_returns_429(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "auth_login_email_limit", 2)

    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        login_payload = {
            "email": "owner@example.com",
            "password": "Incorrect-Password-2026!",
        }

        first_attempt = client.post(
            "/api/v1/auth/login",
            json=login_payload,
        )
        second_attempt = client.post(
            "/api/v1/auth/login",
            json=login_payload,
        )

        assert first_attempt.status_code == 401
        assert second_attempt.status_code == 401

        blocked_attempt = client.post(
            "/api/v1/auth/login",
            json=login_payload,
        )

        assert blocked_attempt.status_code == 429
        assert blocked_attempt.json()["detail"] == (
            "Too many requests. Please try again later."
        )
        assert int(blocked_attempt.headers["retry-after"]) > 0


def test_registration_rate_limit_returns_429(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "auth_registration_ip_limit", 2)

    with TestClient(app) as client:
        first = register_account(
            client,
            "first@example.com",
        )
        second = register_account(
            client,
            "second@example.com",
        )
        third = register_account(
            client,
            "third@example.com",
        )

        assert first.status_code == 201
        assert second.status_code == 201
        assert third.status_code == 429
        assert int(third.headers["retry-after"]) > 0