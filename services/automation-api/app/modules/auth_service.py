
import re
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.security import (
    dummy_password_hash,
    hash_password,
    password_hash_needs_rehash,
    verify_password,
)
from app.modules.identity_models import OrganizationMembership, User
from app.modules.models import Organization
from app.modules.auth_schemas import RegistrationRequest


class EmailAlreadyRegistered(Exception):
    """Raised when an account already exists for an email address."""


class InvalidCredentials(Exception):
    """Raised when authentication credentials are invalid."""


def normalize_email(email: str) -> str:
    """Normalize email addresses for consistent account lookup."""

    return email.strip().lower()


def create_organization_slug(name: str) -> str:
    """Create a readable, unique-looking slug for a new workspace."""

    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    base = base[:65].strip("-") or "workspace"

    suffix = secrets.token_hex(3)

    return f"{base}-{suffix}"


async def register_user(
    session: AsyncSession,
    payload: RegistrationRequest,
) -> tuple[User, Organization]:
    """Create a user and their first organization with Owner membership.

    The caller owns the transaction and must commit or roll it back.
    """

    email = normalize_email(str(payload.email))

    existing_user = await session.scalar(
        select(User).where(User.email == email)
    )

    if existing_user is not None:
        raise EmailAlreadyRegistered

    password_hash = await run_in_threadpool(
        hash_password,
        payload.password,
    )

    user = User(
        email=email,
        display_name=payload.display_name,
        password_hash=password_hash,
        is_active=True,
        email_verified_at=None,
    )

    organization = Organization(
        name=payload.organization_name,
        slug=create_organization_slug(payload.organization_name),
    )

    session.add_all([user, organization])

    await session.flush()

    membership = OrganizationMembership(
        user_id=user.id,
        organization_id=organization.id,
        role="owner",
        status="active",
    )

    session.add(membership)

    await session.flush()

    return user, organization


async def authenticate_user(
    session: AsyncSession,
    email: str,
    password: str,
) -> User:
    """Authenticate a user without disclosing whether the email exists."""

    normalized_email = normalize_email(email)

    user = await session.scalar(
        select(User).where(User.email == normalized_email)
    )

    stored_hash = (
        user.password_hash
        if user is not None
        else dummy_password_hash()
    )

    password_valid = await run_in_threadpool(
        verify_password,
        stored_hash,
        password,
    )
    if (
        user is None
        or not user.is_active
        or user.email_verified_at is None
        or not password_valid
    ):
        raise InvalidCredentials

    if password_hash_needs_rehash(user.password_hash):
        user.password_hash = await run_in_threadpool(
            hash_password,
            password,
        )

    return user
