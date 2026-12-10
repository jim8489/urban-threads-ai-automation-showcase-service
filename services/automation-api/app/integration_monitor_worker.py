"""Periodic, bounded connector health checks and operations alert reconciliation."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.modules.integration_models import IntegrationConnection
from app.modules.models import Organization
from app.modules.operations_service import check_integration_health, reconcile_operations_alerts

logger = logging.getLogger("urban_threads.integration_monitor")


async def run_monitor_cycle() -> dict[str, int]:
    """Run due connector checks and reconcile alert state for every organization."""

    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=settings.integration_health_check_interval_seconds)
    async with SessionLocal() as session:
        due_result = await session.scalars(
            select(IntegrationConnection.id)
            .where(
                IntegrationConnection.status != "disabled",
                or_(
                    IntegrationConnection.last_checked_at.is_(None),
                    IntegrationConnection.last_checked_at <= cutoff,
                ),
            )
            .order_by(IntegrationConnection.last_checked_at.asc().nullsfirst())
            .limit(settings.integration_health_check_batch_size)
        )
        due_ids = list(due_result.all())

    healthy = 0
    unhealthy = 0
    for integration_id in due_ids:
        async with SessionLocal() as session:
            connection = await session.scalar(
                select(IntegrationConnection)
                .where(IntegrationConnection.id == integration_id)
                .with_for_update(skip_locked=True)
            )
            if connection is None or connection.status == "disabled":
                continue
            try:
                row = await check_integration_health(session, connection)
                await session.commit()
                healthy += row.status == "healthy"
                unhealthy += row.status == "unhealthy"
            except Exception as exc:
                await session.rollback()
                logger.error(
                    "Integration health check failed to persist: integration_id=%s error_type=%s",
                    integration_id,
                    type(exc).__name__,
                )

    async with SessionLocal() as session:
        organizations = await session.scalars(select(Organization.id))
        organization_ids: list[UUID] = list(organizations.all())
        totals = {"created_or_updated": 0, "resolved": 0}
        for organization_id in organization_ids:
            alert_result = await reconcile_operations_alerts(session, organization_id)
            totals["created_or_updated"] += alert_result["created_or_updated"]
            totals["resolved"] += alert_result["resolved"]
        await session.commit()

    return {
        "checked": healthy + unhealthy,
        "healthy": healthy,
        "unhealthy": unhealthy,
        "alerts_created_or_updated": totals["created_or_updated"],
        "alerts_resolved": totals["resolved"],
    }


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info(
        "Integration monitor started; interval_seconds=%s",
        settings.integration_health_check_interval_seconds,
    )
    while True:
        try:
            result = await run_monitor_cycle()
            logger.info("Integration monitor cycle completed: %s", result)
        except Exception as exc:
            logger.error("Integration monitor cycle failed: error_type=%s", type(exc).__name__)
        await asyncio.sleep(settings.integration_health_check_interval_seconds)


if __name__ == "__main__":
    asyncio.run(main())
