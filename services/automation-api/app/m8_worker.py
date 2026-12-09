"""Retry pending tenant CRM lead synchronizations using idempotent external references."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.session import SessionLocal
from app.modules.connector_runtime import resolve_connector
from app.modules.integration_models import IntegrationConnection
from app.modules.m8_models import CRMLead

logger = logging.getLogger("urban_threads.m8_worker")


async def sync_one_lead() -> bool:
    async with SessionLocal() as session:
        now = datetime.now(UTC)
        row = await session.scalar(
            select(CRMLead)
            .where(
                CRMLead.sync_status == "pending",
                (CRMLead.next_sync_at.is_(None)) | (CRMLead.next_sync_at <= now),
            )
            .order_by(CRMLead.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        row.next_sync_at = now + timedelta(seconds=90)
        await session.commit()
        connection = await session.scalar(
            select(IntegrationConnection)
            .where(
                IntegrationConnection.organization_id == row.organization_id,
                IntegrationConnection.provider == "urban_threads",
                IntegrationConnection.status == "connected",
            )
            .order_by(IntegrationConnection.updated_at.desc())
        )
        if connection is None:
            row.sync_attempts += 1
            row.last_sync_error = "crm_integration_unavailable"
            row.sync_status = "failed" if row.sync_attempts >= 10 else "pending"
            row.next_sync_at = (
                None
                if row.sync_status == "failed"
                else datetime.now(UTC)
                + timedelta(seconds=min(3600, 30 * (2 ** min(row.sync_attempts, 6))))
            )
            await session.commit()
            return True
        try:
            _connection, connector = await resolve_connector(
                session, organization_id=row.organization_id, integration_id=connection.id
            )
            try:
                external = await connector.create_lead(
                    {
                        "email": row.email,
                        "full_name": row.full_name,
                        "phone": row.phone or "",
                        "company": row.company or "",
                        "source": row.source,
                        "consent_at": row.consent_at.isoformat(),
                        "external_reference": str(row.id),
                    }
                )
                external_id = str(external.get("id", ""))
                if not external_id:
                    raise RuntimeError("crm_contract_missing_external_id")
                await connector.create_lead_activity(
                    external_id,
                    {
                        "activity_type": "lead_captured",
                        "description": (
                            "Lead captured through the Urban Threads automation console; "
                            "contact consent recorded."
                        ),
                        "external_reference": f"platform-lead:{row.id}:created",
                    },
                )
                row.external_lead_id = external_id
                row.sync_status = "synced"
                row.last_sync_error = None
                row.sync_attempts += 1
                row.next_sync_at = None
            finally:
                await connector.aclose()
        except Exception:
            logger.exception("Tenant lead synchronization failed for CRM lead %s", row.id)
            row.sync_attempts += 1
            row.sync_status = "failed" if row.sync_attempts >= 10 else "pending"
            row.last_sync_error = "crm_sync_unavailable"
            row.next_sync_at = (
                None
                if row.sync_status == "failed"
                else datetime.now(UTC)
                + timedelta(seconds=min(3600, 30 * (2 ** min(row.sync_attempts, 6))))
            )
        await session.commit()
        return True


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    while True:
        did_work = await sync_one_lead()
        if not did_work:
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
