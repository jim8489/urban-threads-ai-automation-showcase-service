
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import csrf_token_matches
from app.db.session import get_db_session
from app.modules.identity_models import AuthSession, User
from app.modules.session_service import get_active_auth_session
from app.modules.urban_threads_client import UrbanThreadsClient


DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_db_session),
]


@dataclass(frozen=True, slots=True)
class AuthenticatedIdentity:
    """Authenticated user identity and active session."""

    user: User
    auth_session: AuthSession


async def get_urban_threads_client(
    request: Request,
) -> UrbanThreadsClient:
    """Return the application-scoped Urban Threads HTTP client."""

    client = request.app.state.urban_threads_client
    return cast(UrbanThreadsClient, client)

async def get_current_identity(
    request: Request,
    session: DatabaseSession,
) -> AuthenticatedIdentity:
    """Authenticate the request using its session cookie."""

    raw_token = request.cookies.get(settings.auth_cookie_name)

    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    auth_session = await get_active_auth_session(
        session,
        raw_token,
    )

    if auth_session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or expired",
        )

    user = await session.get(User, auth_session.user_id)

    if (
        user is None
        or not user.is_active
        or user.email_verified_at is None
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is unavailable",
        )

    now = datetime.now(UTC)
    last_seen_at = auth_session.last_seen_at

    # SQLite does not reliably preserve timezone information for
    # DateTime(timezone=True). Normalize naive values to UTC before
    # comparing them. PostgreSQL-aware values remain unchanged.
    if last_seen_at is not None and last_seen_at.tzinfo is None:
        last_seen_at = last_seen_at.replace(tzinfo=UTC)

    if (
        last_seen_at is None
        or (now - last_seen_at).total_seconds() >= 300
    ):
        auth_session.last_seen_at = now
        await session.commit()

    return AuthenticatedIdentity(
        user=user,
        auth_session=auth_session,
    )
    
async def require_csrf(
    request: Request,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(get_current_identity),
    ],
) -> AuthenticatedIdentity:
    """Enforce session-bound CSRF protection for mutation endpoints."""

    csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
    csrf_header = request.headers.get("X-CSRF-Token")

    valid = csrf_token_matches(
        csrf_cookie,
        csrf_header,
        identity.auth_session.csrf_token_hash,
    )

    if not valid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing CSRF token",
        )

    return identity


CurrentIdentity = Annotated[
    AuthenticatedIdentity,
    Depends(get_current_identity),
]

CsrfProtectedIdentity = Annotated[
    AuthenticatedIdentity,
    Depends(require_csrf),
]
