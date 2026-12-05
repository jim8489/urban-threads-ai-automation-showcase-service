
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


pytestmark = pytest.mark.usefixtures("test_session_factory")


@pytest.fixture
def captured_emails(
    monkeypatch: pytest.MonkeyPatch,
) -> list[dict[str, str]]:
    """Capture verification and organization invitation emails."""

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

    monkeypatch.setattr(
        "app.api.organizations.send_auth_email",
        capture_email,
    )

    return messages


def extract_token(message: dict[str, str]) -> str:
    """Extract a token from an action URL in a captured email."""

    action_url = next(
        (
            line.strip()
            for line in message["body"].splitlines()
            if line.strip().startswith(("http://", "https://"))
        ),
        None,
    )

    assert action_url is not None

    values = parse_qs(urlparse(action_url).query).get("token")

    assert values

    return values[0]


def get_email_token(
    messages: list[dict[str, str]],
    *,
    recipient: str,
    subject_fragment: str,
) -> str:
    """Get the most recent matching action token."""

    message = next(
        (
            item
            for item in reversed(messages)
            if item["recipient"] == recipient.lower()
            and subject_fragment.lower() in item["subject"].lower()
        ),
        None,
    )

    assert message is not None

    return extract_token(message)


def csrf_headers(client: TestClient) -> dict[str, str]:
    """Return the session-bound CSRF header."""

    token = client.cookies.get(settings.csrf_cookie_name)

    assert token is not None

    return {"X-CSRF-Token": token}


def register_and_login(
    client: TestClient,
    *,
    email: str,
    captured_emails: list[dict[str, str]],
) -> dict:
    """Register, verify and authenticate a new user."""

    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Strong-Test-Password-2026!",
            "display_name": "Organization Test User",
            "organization_name": f"{email.split('@')[0]} Workspace",
        },
    )

    assert registration.status_code == 201, registration.text

    verification_token = get_email_token(
        captured_emails,
        recipient=email,
        subject_fragment="verify",
    )

    verification = client.post(
        "/api/v1/auth/verify-email",
        json={"token": verification_token},
    )

    assert verification.status_code == 200, verification.text

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "Strong-Test-Password-2026!",
        },
    )

    assert login.status_code == 200, login.text

    return login.json()


def create_invitation(
    client: TestClient,
    *,
    organization_id: str,
    email: str,
    role: str,
) -> dict:
    """Create an organization invitation using the logged-in owner."""

    response = client.post(
        f"/api/v1/organizations/{organization_id}/invitations",
        headers=csrf_headers(client),
        json={
            "email": email,
            "role": role,
        },
    )

    assert response.status_code == 201, response.text

    return response.json()


def accept_invitation(
    client: TestClient,
    token: str,
) -> object:
    """Submit an invitation token using an authenticated session."""

    return client.post(
        "/api/v1/invitations/accept",
        headers=csrf_headers(client),
        json={"token": token},
    )


def test_invitation_acceptance_requires_matching_verified_email(
    captured_emails: list[dict[str, str]],
) -> None:
    owner_email = "owner@example.com"
    invited_email = "invitee@example.com"

    with TestClient(app) as owner_client:
        owner_login = register_and_login(
            owner_client,
            email=owner_email,
            captured_emails=captured_emails,
        )

        organization_id = owner_login["memberships"][0]["organization"]["id"]

        invitation = create_invitation(
            owner_client,
            organization_id=organization_id,
            email=invited_email,
            role="agent",
        )

        token = get_email_token(
            captured_emails,
            recipient=invited_email,
            subject_fragment="invitation to join",
        )

        assert invitation["email"] == invited_email
        assert invitation["role"] == "agent"
        assert "token" not in invitation

        # A different verified user must not be allowed to accept it.
        with TestClient(app) as outsider_client:
            register_and_login(
                outsider_client,
                email="outsider@example.com",
                captured_emails=captured_emails,
            )

            outsider_response = accept_invitation(
                outsider_client,
                token,
            )

            assert outsider_response.status_code == 403

        # The intended recipient can accept the same invitation.
        with TestClient(app) as invitee_client:
            register_and_login(
                invitee_client,
                email=invited_email,
                captured_emails=captured_emails,
            )

            acceptance = accept_invitation(
                invitee_client,
                token,
            )

            assert acceptance.status_code == 200, acceptance.text
            assert acceptance.json()["organization_id"] == organization_id

            # An invitation token is single-use.
            repeated_acceptance = accept_invitation(
                invitee_client,
                token,
            )

            assert repeated_acceptance.status_code == 400

        members_response = owner_client.get(
            f"/api/v1/organizations/{organization_id}/members"
        )

        assert members_response.status_code == 200

        member_emails = {
            item["user"]["email"]
            for item in members_response.json()
        }

        assert owner_email in member_emails
        assert invited_email in member_emails


def test_resending_invitation_rotates_the_token(
    captured_emails: list[dict[str, str]],
) -> None:
    invited_email = "resend@example.com"

    with TestClient(app) as owner_client:
        owner_login = register_and_login(
            owner_client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        organization_id = owner_login["memberships"][0]["organization"]["id"]

        invitation = create_invitation(
            owner_client,
            organization_id=organization_id,
            email=invited_email,
            role="manager",
        )

        original_token = get_email_token(
            captured_emails,
            recipient=invited_email,
            subject_fragment="invitation to join",
        )

        resend_response = owner_client.post(
            (
                f"/api/v1/organizations/{organization_id}/invitations/"
                f"{invitation['id']}/resend"
            ),
            headers=csrf_headers(owner_client),
        )

        assert resend_response.status_code == 200

        new_token = get_email_token(
            captured_emails,
            recipient=invited_email,
            subject_fragment="invitation to join",
        )

        assert original_token != new_token

        with TestClient(app) as invitee_client:
            register_and_login(
                invitee_client,
                email=invited_email,
                captured_emails=captured_emails,
            )

            old_token_response = accept_invitation(
                invitee_client,
                original_token,
            )

            assert old_token_response.status_code == 400

            new_token_response = accept_invitation(
                invitee_client,
                new_token,
            )

            assert new_token_response.status_code == 200


def test_admin_cannot_invite_or_manage_another_admin(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as owner_client:
        owner_login = register_and_login(
            owner_client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        organization_id = owner_login["memberships"][0]["organization"]["id"]

        invitation = create_invitation(
            owner_client,
            organization_id=organization_id,
            email="admin@example.com",
            role="admin",
        )

        admin_token = get_email_token(
            captured_emails,
            recipient="admin@example.com",
            subject_fragment="invitation to join",
        )

        with TestClient(app) as admin_client:
            register_and_login(
                admin_client,
                email="admin@example.com",
                captured_emails=captured_emails,
            )

            acceptance = accept_invitation(
                admin_client,
                admin_token,
            )

            assert acceptance.status_code == 200

            # Admin cannot appoint another administrator.
            denied_invitation = admin_client.post(
                f"/api/v1/organizations/{organization_id}/invitations",
                headers=csrf_headers(admin_client),
                json={
                    "email": "another-admin@example.com",
                    "role": "admin",
                },
            )

            assert denied_invitation.status_code == 403

            # Admin cannot change or remove the organization owner.
            owner_members = owner_client.get(
                f"/api/v1/organizations/{organization_id}/members"
            )

            assert owner_members.status_code == 200

            owner_membership = next(
                item
                for item in owner_members.json()
                if item["user"]["email"] == "owner@example.com"
            )

            denied_update = admin_client.patch(
                (
                    f"/api/v1/organizations/{organization_id}/members/"
                    f"{owner_membership['membership_id']}"
                ),
                headers=csrf_headers(admin_client),
                json={"status": "suspended"},
            )

            assert denied_update.status_code == 403

        # Only the owner can change the administrator's role or status.
        admin_members = owner_client.get(
            f"/api/v1/organizations/{organization_id}/members"
        )

        admin_membership = next(
            item
            for item in admin_members.json()
            if item["user"]["email"] == "admin@example.com"
        )

        suspend_response = owner_client.patch(
            (
                f"/api/v1/organizations/{organization_id}/members/"
                f"{admin_membership['membership_id']}"
            ),
            headers=csrf_headers(owner_client),
            json={"status": "suspended"},
        )

        assert suspend_response.status_code == 200
        assert suspend_response.json()["status"] == "suspended"

        remove_response = owner_client.delete(
            (
                f"/api/v1/organizations/{organization_id}/members/"
                f"{admin_membership['membership_id']}"
            ),
            headers=csrf_headers(owner_client),
        )

        assert remove_response.status_code == 200
        assert remove_response.json()["status"] == "removed"


def test_manager_cannot_invite_members(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as owner_client:
        owner_login = register_and_login(
            owner_client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        organization_id = owner_login["memberships"][0]["organization"]["id"]

        create_invitation(
            owner_client,
            organization_id=organization_id,
            email="manager@example.com",
            role="manager",
        )

        token = get_email_token(
            captured_emails,
            recipient="manager@example.com",
            subject_fragment="invitation to join",
        )

        with TestClient(app) as manager_client:
            register_and_login(
                manager_client,
                email="manager@example.com",
                captured_emails=captured_emails,
            )

            acceptance = accept_invitation(
                manager_client,
                token,
            )

            assert acceptance.status_code == 200

            denied_invitation = manager_client.post(
                f"/api/v1/organizations/{organization_id}/invitations",
                headers=csrf_headers(manager_client),
                json={
                    "email": "agent@example.com",
                    "role": "agent",
                },
            )

            assert denied_invitation.status_code == 403


def test_owner_cannot_remove_own_membership(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as owner_client:
        owner_login = register_and_login(
            owner_client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        organization_id = owner_login["memberships"][0]["organization"]["id"]

        members_response = owner_client.get(
            f"/api/v1/organizations/{organization_id}/members"
        )

        assert members_response.status_code == 200

        owner_membership = members_response.json()[0]

        remove_response = owner_client.delete(
            (
                f"/api/v1/organizations/{organization_id}/members/"
                f"{owner_membership['membership_id']}"
            ),
            headers=csrf_headers(owner_client),
        )

        assert remove_response.status_code == 409


def test_cross_organization_member_access_is_rejected(
    captured_emails: list[dict[str, str]],
) -> None:
    with TestClient(app) as owner_client:
        owner_login = register_and_login(
            owner_client,
            email="owner@example.com",
            captured_emails=captured_emails,
        )

        owner_organization_id = (
            owner_login["memberships"][0]["organization"]["id"]
        )

        with TestClient(app) as other_client:
            other_login = register_and_login(
                other_client,
                email="other@example.com",
                captured_emails=captured_emails,
            )

            other_organization_id = (
                other_login["memberships"][0]["organization"]["id"]
            )

            assert other_organization_id != owner_organization_id

            own_response = other_client.get(
                f"/api/v1/organizations/{other_organization_id}/members"
            )

            foreign_response = other_client.get(
                f"/api/v1/organizations/{owner_organization_id}/members"
            )

            assert own_response.status_code == 200
            assert foreign_response.status_code == 404
