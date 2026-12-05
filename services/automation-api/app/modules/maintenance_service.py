
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_models import (
    AuthActionToken,
    AuthRateLimitBucket,
    OrganizationInvitation,
)


async def cleanup_auth_artifacts(
    session: AsyncSession,
    *,
    retention_days: int = 30,
) -> dict[str, int]:
    """Remove expired authentication artifacts beyond the retention period.

    The caller controls the transaction and must commit the results.
    Audit logs are deliberately preserved.
    """

    if retention_days < 1:
        raise ValueError("Retention must be at least one day")

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)

    token_result = await session.execute(
        delete(AuthActionToken).where(
            AuthActionToken.expires_at < cutoff,
        )
    )

    rate_limit_result = await session.execute(
        delete(AuthRateLimitBucket).where(
            AuthRateLimitBucket.updated_at < cutoff,
        )
    )

    invitation_result = await session.execute(
        delete(OrganizationInvitation).where(
            OrganizationInvitation.expires_at < cutoff,
        )
    )

    counts = {
      "action_tokens":   int(
        getattr(token_result, "rowcount", 0) or 0),
     "rate_limit_buckets": int(
        getattr(rate_limit_result, "rowcount", 0) or 0),
        "invitations": int(
       getattr(invitation_result, "rowcount", 0) or 0
      )
    }

    await session.commit()

    return counts
