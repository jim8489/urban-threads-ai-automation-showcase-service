from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_token, hash_token
from app.modules.identity_models import AuthActionToken


AuthActionPurpose = Literal[
    "email_verification",
    "password_reset",
]


async def issue_action_token(
    session: AsyncSession,
    *,
    user_id: UUID,
    purpose: AuthActionPurpose,
    ttl_seconds: int,
) -> str:
    """Issue a one-time action token and invalidate previous unused tokens."""

    if ttl_seconds < 1:
        raise ValueError("Token lifetime must be positive")

    now = datetime.now(UTC)

    await session.execute(
        update(AuthActionToken)
        .where(
            AuthActionToken.user_id == user_id,
            AuthActionToken.purpose == purpose,
            AuthActionToken.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    raw_token = generate_token()

    action_token = AuthActionToken(
        user_id=user_id,
        purpose=purpose,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(seconds=ttl_seconds),
    )

    session.add(action_token)
    await session.flush()

    return raw_token


async def consume_action_token(
    session: AsyncSession,
    *,
    raw_token: str,
    purpose: AuthActionPurpose,
) -> AuthActionToken | None:
    """Consume a valid, unexpired token exactly once."""

    if not raw_token:
        return None

    now = datetime.now(UTC)

    statement = (
        select(AuthActionToken)
        .where(
            AuthActionToken.token_hash == hash_token(raw_token),
            AuthActionToken.purpose == purpose,
            AuthActionToken.consumed_at.is_(None),
            AuthActionToken.expires_at > now,
        )
        .with_for_update()
    )

    action_token = await session.scalar(statement)

    if action_token is None:
        return None

    action_token.consumed_at = now

    await session.flush()

    return action_token