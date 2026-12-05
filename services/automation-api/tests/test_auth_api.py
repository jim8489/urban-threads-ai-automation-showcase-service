import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.security import hash_token
from app.main import app
from app.modules.identity_models import (
    AuthActionToken,
    AuthSession,
    OrganizationMembership,
    User,
)


pytestmark = pytest.mark.usefixtures("test_session_factory")


@pytest.fixture
def captured_emails(
    monkeypatch: pytest.MonkeyPatch,
) -> list[dict[str, str]]:
    """Capture authentication emails without using an external provider."""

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


def register_account(
    client: TestClient,
    email: str = "owner@example.com",
) -> httpx.Response:
    """Register an account without automatically authenticating it."""

    return client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Strong-Test-Password-2026!",
            "display_name": "Test Owner",
            "organization_name": "Test Workspace",
        },
    )


def extract_email_token(message: dict[str, str]) -> str:
    """Extract a one-time token from a captured frontend action URL."""

    action_url = next(
        (
            line.strip()
            for line in message["body"].splitlines()
            if line.strip().startswith(("http://", "https://"))
        ),
        None,
    )

    assert action_url is not None, "Email does not contain an action URL"

    token_values = parse_qs(urlparse(action_url).query).get("token")

    assert token_values, "Action URL does not contain a token"

    return token_values[0]


def latest_email_token(
    messages: list[dict[str, str]],
    *,
    recipient: str,
    subject_fragment: str,
) -> str:
    """Return the latest token sent to a recipient for a given action."""

    message = next(
        (
            item
            for item in reversed(messages)
            if item["recipient"] == recipient
            and subject_fragment.lower() in item["subject"].lower()
        ),
        None,
    )

    assert message is not None, (
        f"No matching email found for {recipient}: {subject_fragment}"
    )

    return extract_email_token(message)


def verify_account(
    client: TestClient,
    *,
    email: str,
    captured_emails: list[dict[str, str]],
) -> httpx.Response:
    """Verify an account using its captured email token."""

    token = latest_email_token(
        captured_emails,
        recipient=email.lower(),
        subject_fragment="verify",
    )

    return client.post(
        "/api/v1/auth/verify-email",
        json={"token": token},
    )


def register_and_verify(
    client: TestClient,
    *,
    email: str,
    captured_emails: list[dict[str, str]],
) -> httpx.Response:
    """Register an account and complete email verification."""

    registration = register_account(client, email)
    assert registration.status_code == 201, registration.text

    verification = verify_account(
        client,
        email=email,
        captured_emails=captured_emails,
    )

    assert verification.status_code == 200, verification.text

    return verification


def create_verified_login(
    client: TestClient,
    *,
    email: str,
    captured_emails: list[dict[str, str]],
    password: str = "Strong-Test-Password-2026!",
) -> httpx.Response:
    """Register, verify, and authenticate an account."""

    registration = register_account(client, email)
    assert registration.status_code == 201, registration.text

    verification = verify_account(
        client,
        email=email,
        captured_emails=captured_emails,
    )
    assert verification.status_code == 200, verification.text

    login_response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": password,
        },
    )

    assert login_response.status_code == 200, login_response.text

    return login_response


def csrf_headers(client: TestClient) -> dict[str, str]:
    """Build the CSRF header from the readable CSRF cookie."""

    token = client.cookies.get(settings.csrf_cookie_name)
    assert token is not None

    return {"X-CSRF-Token": token}


def test_registration_creates_unverified_owner_without_session(
    test_session_factory: async_sessionmaker[AsyncSession],
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        response = register_account(client)

        assert response.status_code == 201, response.text
        assert "verify" in response.json()["message"].lower()

        assert client.cookies.get(settings.auth_cookie_name) is None
        assert client.cookies.get(settings.csrf_cookie_name) is None

        assert len(captured_emails) == 1
        assert captured_emails[0]["recipient"] == "owner@example.com"
        assert "verify" in captured_emails[0]["subject"].lower()

        raw_token = extract_email_token(captured_emails[0])

        async def inspect_database() -> tuple[
            User,
            OrganizationMembership,
            AuthSession | None,
            AuthActionToken | None,
        ]:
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

                action_token = await session.scalar(
                    select(AuthActionToken).where(
                        AuthActionToken.user_id == user.id,
                        AuthActionToken.purpose == "email_verification",
                    )
                )

                return (
                    user,
                    membership,
                    auth_session,
                    action_token,
                )

        user, membership, auth_session, action_token = asyncio.run(
            inspect_database()
        )

        assert user.email == "owner@example.com"
        assert user.is_active is True
        assert user.email_verified_at is None
        assert user.password_hash.startswith("$argon2id$")

        assert membership.role == "owner"
        assert membership.status == "active"

        assert auth_session is None
        assert action_token is not None
        assert action_token.token_hash == hash_token(raw_token)
        assert action_token.token_hash != raw_token


def test_registration_rejects_duplicate_email(
    captured_emails: list[dict[str, str]],
) -> None:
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
        assert len(captured_emails) == 1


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


def test_login_rejects_unverified_account_then_accepts_verified_account(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        login_payload = {
            "email": "owner@example.com",
            "password": "Strong-Test-Password-2026!",
        }

        unverified_login = client.post(
            "/api/v1/auth/login",
            json=login_payload,
        )

        assert unverified_login.status_code == 401
        assert unverified_login.json()["detail"] == (
            "Invalid email or password"
        )

        verification = verify_account(
            client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        assert verification.status_code == 200

        login_response = client.post(
            "/api/v1/auth/login",
            json=login_payload,
        )

        assert login_response.status_code == 200
        assert (
            login_response.json()["user"]["email"]
            == "owner@example.com"
        )
        assert client.cookies.get(settings.auth_cookie_name) is not None
        assert client.cookies.get(settings.csrf_cookie_name) == (
            login_response.json()["csrf_token"]
        )


def test_email_verification_token_can_only_be_used_once(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        token = latest_email_token(
            captured_emails,
            recipient="owner@example.com",
            subject_fragment="verify",
        )

        first_response = client.post(
            "/api/v1/auth/verify-email",
            json={"token": token},
        )

        assert first_response.status_code == 200

        second_response = client.post(
            "/api/v1/auth/verify-email",
            json={"token": token},
        )

        assert second_response.status_code == 400


def test_expired_email_verification_token_is_rejected(
    test_session_factory: async_sessionmaker[AsyncSession],
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        token = latest_email_token(
            captured_emails,
            recipient="owner@example.com",
            subject_fragment="verify",
        )

        async def expire_token() -> None:
            async with test_session_factory() as session:
                await session.execute(
                    update(AuthActionToken)
                    .where(
                        AuthActionToken.token_hash == hash_token(token)
                    )
                    .values(
                        expires_at=datetime.now(UTC) - timedelta(seconds=1)
                    )
                )
                await session.commit()

        asyncio.run(expire_token())

        response = client.post(
            "/api/v1/auth/verify-email",
            json={"token": token},
        )

        assert response.status_code == 400
        assert "expired" in response.json()["detail"].lower()


def test_resend_verification_uses_generic_response(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        known_response = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": "owner@example.com"},
        )

        unknown_response = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": "unknown@example.com"},
        )

        assert known_response.status_code == 200
        assert unknown_response.status_code == 200
        assert known_response.json() == unknown_response.json()

        assert len(captured_emails) == 2
        assert captured_emails[-1]["recipient"] == "owner@example.com"

        old_token = extract_email_token(captured_emails[0])
        new_token = extract_email_token(captured_emails[1])

        assert old_token != new_token

        old_token_response = client.post(
            "/api/v1/auth/verify-email",
            json={"token": old_token},
        )

        new_token_response = client.post(
            "/api/v1/auth/verify-email",
            json={"token": new_token},
        )

        assert old_token_response.status_code == 400
        assert new_token_response.status_code == 200


def test_forgot_password_uses_generic_response(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        register_and_verify(
            client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )
        known_response = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "owner@example.com"},
        )

        unknown_response = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "unknown@example.com"},
        )

        assert known_response.status_code == 200
        assert unknown_response.status_code == 200
        assert known_response.json() == unknown_response.json()

        reset_emails = [
            message
            for message in captured_emails
            if "reset" in message["subject"].lower()
        ]

        assert len(reset_emails) == 1
        assert reset_emails[0]["recipient"] == "owner@example.com"


def test_password_reset_changes_password_and_revokes_all_sessions(
    test_session_factory: async_sessionmaker[AsyncSession],
    captured_emails: list[dict[str, str]],
) -> None:
    new_password = "New-Strong-Password-2026!"

    with TestClient(app) as first_client:
        create_verified_login(
            first_client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        # A second browser creates another active session for the same user.
        with TestClient(app) as second_client:
            second_login = second_client.post(
                "/api/v1/auth/login",
                json={
                    "email": "owner@example.com",
                    "password": "Strong-Test-Password-2026!",
                },
            )
            assert second_login.status_code == 200

            reset_request = first_client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "owner@example.com"},
            )

            assert reset_request.status_code == 200

            reset_token = latest_email_token(
                captured_emails,
                recipient="owner@example.com",
                subject_fragment="reset",
            )

            reset_response = first_client.post(
                "/api/v1/auth/reset-password",
                json={
                    "token": reset_token,
                    "new_password": new_password,
                },
            )

            assert reset_response.status_code == 200
            assert "reset" in reset_response.json()["message"].lower()

            # The requesting browser's cookies are cleared.
            assert first_client.cookies.get(settings.auth_cookie_name) is None

            # The other browser's server-side session is also revoked.
            assert first_client.get("/api/v1/auth/me").status_code == 401
            assert second_client.get("/api/v1/auth/me").status_code == 401

            # The one-time reset token cannot be reused.
            reuse_response = first_client.post(
                "/api/v1/auth/reset-password",
                json={
                    "token": reset_token,
                    "new_password": "Another-Strong-Password-2026!",
                },
            )

            assert reuse_response.status_code == 400


        async def inspect_sessions() -> list[datetime | None]:
            async with test_session_factory() as session:
                user_id = await session.scalar(
                    select(User.id).where(
                        User.email == "owner@example.com"
                    )
                )
                assert user_id is not None

                sessions = (
                    await session.scalars(
                        select(AuthSession).where(
                            AuthSession.user_id == user_id
                        )
                    )
                ).all()

                return [item.revoked_at for item in sessions]

        revoked_timestamps = asyncio.run(inspect_sessions())

        assert len(revoked_timestamps) >= 2
        assert all(timestamp is not None for timestamp in revoked_timestamps)

        # The previous password no longer works.
        old_password_login = first_client.post(
            "/api/v1/auth/login",
            json={
                "email": "owner@example.com",
                "password": "Strong-Test-Password-2026!",
            },
        )

        assert old_password_login.status_code == 401

        # The new password works and creates a fresh session.
        new_password_login = first_client.post(
            "/api/v1/auth/login",
            json={
                "email": "owner@example.com",
                "password": new_password,
            },
        )

        assert new_password_login.status_code == 200



def test_unverified_user_cannot_reuse_an_existing_session(
    test_session_factory: async_sessionmaker[AsyncSession],
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        login_response = create_verified_login(
            client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        assert login_response.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 200

        async def remove_verification_timestamp() -> None:
            async with test_session_factory() as session:
                await session.execute(
                    update(User)
                    .where(User.email == "owner@example.com")
                    .values(email_verified_at=None)
                )
                await session.commit()

        asyncio.run(remove_verification_timestamp())

        me_response = client.get("/api/v1/auth/me")

        assert me_response.status_code == 401


def test_me_requires_authentication() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/auth/me")

        assert response.status_code == 401


def test_csrf_protection_rejects_missing_and_invalid_tokens(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        create_verified_login(
            client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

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


def test_csrf_refresh_rotates_the_session_token(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        create_verified_login(
            client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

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


def test_logout_revokes_session_and_clears_cookies(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as client:
        create_verified_login(
            client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        logout_response = client.post(
            "/api/v1/auth/logout",
            headers=csrf_headers(client),
        )

        assert logout_response.status_code == 204
        assert client.cookies.get(settings.auth_cookie_name) is None
        assert client.cookies.get(settings.csrf_cookie_name) is None

        me_response = client.get("/api/v1/auth/me")

        assert me_response.status_code == 401


def test_user_cannot_access_another_organizations_data(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as owner_client:
        owner_registration = register_account(
            owner_client,
            "owner@example.com",
        )
        assert owner_registration.status_code == 201

        owner_verification = verify_account(
            owner_client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )
        assert owner_verification.status_code == 200

        owner_login = owner_client.post(
            "/api/v1/auth/login",
            json={
                "email": "owner@example.com",
                "password": "Strong-Test-Password-2026!",
            },
        )
        assert owner_login.status_code == 200

        owner_organization_id = (
            owner_login.json()["memberships"][0]["organization"]["id"]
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

            other_verification = verify_account(
                other_client,
                email="other@example.com",
                captured_emails=captured_emails,
            )
            assert other_verification.status_code == 200

            other_login = other_client.post(
                "/api/v1/auth/login",
                json={
                    "email": "other@example.com",
                    "password": "Strong-Test-Password-2026!",
                },
            )
            assert other_login.status_code == 200

            other_organization_id = (
                other_login.json()["memberships"][0]["organization"]["id"]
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
    captured_emails: list[dict[str, str]],
) -> None:
    monkeypatch.setattr(settings, "auth_login_email_limit", 2)

    with TestClient(app) as client:
        register_and_verify(
            client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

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
    captured_emails: list[dict[str, str]],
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

        assert len(captured_emails) == 2
def test_email_verification_attempts_are_rate_limited(
    monkeypatch: pytest.MonkeyPatch,
    captured_emails: list[dict[str, str]],
) -> None:
    monkeypatch.setattr(
        settings,
        "auth_email_action_ip_limit",
        1,
    )

    with TestClient(app) as client:
        registration = register_account(client)
        assert registration.status_code == 201

        invalid_attempt = client.post(
            "/api/v1/auth/verify-email",
            json={"token": "x" * 32},
        )

        assert invalid_attempt.status_code == 400

        blocked_attempt = client.post(
            "/api/v1/auth/verify-email",
            json={
                "token": latest_email_token(
                    captured_emails,
                    recipient="owner@example.com",
                    subject_fragment="verify",
                )
            },
        )

        assert blocked_attempt.status_code == 429
        assert int(blocked_attempt.headers["retry-after"]) > 0