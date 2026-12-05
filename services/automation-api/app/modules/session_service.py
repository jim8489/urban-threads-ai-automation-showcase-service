
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import generate_token, hash_token
from app.modules.identity_models import AuthSession


@dataclass(frozen=True, slots=True)
class SessionCredentials:
    """Raw credentials returned only when a session is created."""

    auth_session: AuthSession
    session_token: str
    csrf_token: str


async def create_auth_session(
    session: AsyncSession,
    user_id: UUID,
    user_agent: str | None = None,
) -> SessionCredentials:
    """Create a server-managed authentication session."""

    session_token = generate_token()
    csrf_token = generate_token()

    now = datetime.now(UTC)
    expires_at = now + timedelta(
        seconds=settings.auth_session_ttl_seconds
    )

    auth_session = AuthSession(
        user_id=user_id,
        token_hash=hash_token(session_token),
        csrf_token_hash=hash_token(csrf_token),
        expires_at=expires_at,
        user_agent=user_agent[:512] if user_agent else None,
    )

    session.add(auth_session)
    await session.flush()

    return SessionCredentials(
        auth_session=auth_session,
        session_token=session_token,
        csrf_token=csrf_token,
    )


async def get_active_auth_session(
    session: AsyncSession,
    session_token: str,
) -> AuthSession | None:
    """Return a non-revoked, non-expired session."""

    now = datetime.now(UTC)

    statement = select(AuthSession).where(
        AuthSession.token_hash == hash_token(session_token),
        AuthSession.revoked_at.is_(None),
        AuthSession.expires_at > now,
    )

    return await session.scalar(statement)


def revoke_auth_session(auth_session: AuthSession) -> None:
    """Mark a session as revoked."""

    if auth_session.revoked_at is None:
        auth_session.revoked_at = datetime.now(UTC)
