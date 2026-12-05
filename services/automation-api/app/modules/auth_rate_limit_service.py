
import hashlib
import hmac
import math
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.identity_models import AuthRateLimitBucket


class AuthRateLimitExceeded(Exception):
    """Raised when an authentication rate-limit bucket is exhausted."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("Authentication rate limit exceeded")
        self.retry_after = max(1, retry_after)


def hash_rate_limit_key(scope: str, identifier: str) -> str:
    """Create a stable HMAC without storing raw identifiers."""

    message = (
        f"urban-threads-auth-rate-limit:{scope}:{identifier}"
    ).encode("utf-8")

    return hmac.new(
        settings.rate_limit_hash_key,
        message,
        hashlib.sha256,
    ).hexdigest()


def _normalize_utc(value: datetime) -> datetime:
    """Normalize database timestamps to timezone-aware UTC."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


async def enforce_fixed_window_rate_limit(
    session: AsyncSession,
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
) -> None:
    """Atomically consume one request from a persistent fixed window.

    PostgreSQL and SQLite both use atomic upsert operations. The counter
    is committed before raising so rejected requests remain counted.
    """

    if limit < 1 or window_seconds < 1:
        raise ValueError("Rate-limit settings must be positive")

    key_hash = hash_rate_limit_key(scope, identifier)
    now = datetime.now(UTC)
    reset_before = now - timedelta(seconds=window_seconds)

    values = {
        "key_hash": key_hash,
        "request_count": 1,
        "window_started_at": now,
        "updated_at": now,
    }

    dialect = session.get_bind().dialect.name
    statement: Any

    if dialect == "postgresql":
        statement = pg_insert(AuthRateLimitBucket).values(**values)
    elif dialect == "sqlite":
        statement = sqlite_insert(AuthRateLimitBucket).values(**values)
    else:
        raise RuntimeError(
            f"Unsupported database dialect for rate limiting: {dialect}"
        )

    window_expired = (
        AuthRateLimitBucket.window_started_at <= reset_before
    )

    statement = statement.on_conflict_do_update(
        index_elements=[AuthRateLimitBucket.key_hash],
        set_={
            "request_count": case(
                (window_expired, 1),
                else_=AuthRateLimitBucket.request_count + 1,
            ),
            "window_started_at": case(
                (window_expired, now),
                else_=AuthRateLimitBucket.window_started_at,
            ),
            "updated_at": now,
        },
    ).returning(
        AuthRateLimitBucket.request_count,
        AuthRateLimitBucket.window_started_at,
    )

    result = await session.execute(statement)
    bucket = result.one()

    # Commit rejected attempts too, so requests cannot evade the limit
    # by repeatedly rolling back their surrounding transaction.
    await session.commit()

    request_count = bucket.request_count
    window_started_at = _normalize_utc(
        bucket.window_started_at
    )

    if request_count > limit:
        window_ends_at = (
            window_started_at + timedelta(seconds=window_seconds)
        )

        retry_after = math.ceil(
            (window_ends_at - datetime.now(UTC)).total_seconds()
        )

        raise AuthRateLimitExceeded(
            retry_after=max(1, retry_after)
        )
