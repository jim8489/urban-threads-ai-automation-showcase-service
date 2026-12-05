
import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.identity_models import (
    AuthActionToken,
    AuthRateLimitBucket,
    User,
)
from app.modules.maintenance_service import cleanup_auth_artifacts


pytestmark = pytest.mark.usefixtures("test_session_factory")


def test_cleanup_removes_old_authentication_artifacts(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async def run_test() -> None:
        async with test_session_factory() as session:
            now = datetime.now(UTC)
            old = now - timedelta(days=45)

            user = User(
                email="cleanup@example.com",
                display_name="Cleanup User",
                password_hash="test-hash",
                is_active=True,
            )

            session.add(user)
            await session.flush()

            action_token = AuthActionToken(
                user_id=user.id,
                purpose="password_reset",
                token_hash="a" * 64,
                expires_at=old,
            )

            rate_bucket = AuthRateLimitBucket(
                key_hash="b" * 64,
                request_count=2,
                window_started_at=old,
                updated_at=old,
            )

            session.add_all([action_token, rate_bucket])
            await session.commit()

            counts = await cleanup_auth_artifacts(
                session,
                retention_days=30,
            )

            assert counts == {
                "action_tokens": 1,
                "rate_limit_buckets": 1,
                "invitations": 0,
            }

            remaining_tokens = await session.scalar(
                select(AuthActionToken).where(
                    AuthActionToken.user_id == user.id,
                )
            )

            remaining_buckets = await session.scalar(
                select(AuthRateLimitBucket).where(
                    AuthRateLimitBucket.key_hash == "b" * 64,
                )
            )

            assert remaining_tokens is None
            assert remaining_buckets is None

    asyncio.run(run_test())
