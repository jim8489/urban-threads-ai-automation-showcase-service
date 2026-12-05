"""Re-encrypt tenant secrets after the active key changes."""
import argparse
import asyncio
from typing import Any

from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.modules.integration_models import (
    InboundWebhookEndpoint,
    InboundWebhookEvent,
    IntegrationConnection,
    OutboundWebhookSubscription,
    WebhookDelivery,
)
from app.modules.integration_security import decrypt_secret_map, encrypt_secret_map
from app.modules.webhook_service import decrypt_webhook_payload, encrypt_webhook_payload


async def _rotate_rows(
    model: Any,
    *,
    key_field: str,
    nonce_field: str,
    ciphertext_field: str,
    purpose: str,
    batch_size: int,
) -> int:
    rotated = 0
    while True:
        async with SessionLocal() as session:
            key_column = getattr(model, key_field)
            statement = (
                select(model)
                .where(key_column.is_not(None), key_column != settings.integration_active_encryption_key_id)
                .order_by(model.id)
                .limit(batch_size)
                .with_for_update()
            )
            rows: list[Any] = list((await session.scalars(statement)).all())
            if not rows:
                break
            for row in rows:
                organization_id = str(row.organization_id)
                resource_id = str(row.id)
                values = decrypt_secret_map(
                    key_id=getattr(row, key_field),
                    nonce_b64=getattr(row, nonce_field),
                    ciphertext_b64=getattr(row, ciphertext_field),
                    organization_id=organization_id,
                    resource_id=resource_id,
                    purpose=purpose,
                )
                key_id, nonce, ciphertext = encrypt_secret_map(
                    values,
                    organization_id=organization_id,
                    resource_id=resource_id,
                    purpose=purpose,
                )
                setattr(row, key_field, key_id)
                setattr(row, nonce_field, nonce)
                setattr(row, ciphertext_field, ciphertext)
                row.version += 1
                rotated += 1
            await session.commit()
    return rotated


async def _rotate_payload_rows(model: Any, *, purpose: str, batch_size: int) -> int:
    rotated = 0
    last_id: Any = None
    while True:
        async with SessionLocal() as session:
            statement = select(model).order_by(model.id).limit(batch_size)
            if last_id is not None:
                statement = statement.where(model.id > last_id)
            rows: list[Any] = list((await session.scalars(statement.with_for_update())).all())
            if not rows:
                break
            for row in rows:
                last_id = row.id
                envelope = row.payload_json
                if not isinstance(envelope, dict):
                    raise RuntimeError("A persisted webhook payload envelope is invalid.")
                key_id = envelope.get("key_id")
                if key_id == settings.integration_active_encryption_key_id:
                    continue
                payload = decrypt_webhook_payload(
                    envelope, organization_id=row.organization_id,
                    resource_id=row.id, purpose=purpose,
                )
                row.payload_json = encrypt_webhook_payload(
                    payload, organization_id=row.organization_id,
                    resource_id=row.id, purpose=purpose,
                )
                rotated += 1
            await session.commit()
    return rotated


async def rotate_encryption_keys(batch_size: int = 100) -> dict[str, int]:
    """Re-encrypt every old-key row, committing each bounded batch."""
    if not 1 <= batch_size <= 1000:
        raise ValueError("batch_size must be between 1 and 1000")
    _ = settings.integration_active_encryption_key_id
    return {
        "integrations": await _rotate_rows(
            IntegrationConnection,
            key_field="credentials_key_id",
            nonce_field="credentials_nonce",
            ciphertext_field="credentials_ciphertext",
            purpose="integration-credentials",
            batch_size=batch_size,
        ),
        "inbound_endpoints": await _rotate_rows(
            InboundWebhookEndpoint,
            key_field="secret_key_id",
            nonce_field="secret_nonce",
            ciphertext_field="secret_ciphertext",
            purpose="inbound-webhook-secret",
            batch_size=batch_size,
        ),
        "outbound_subscriptions": await _rotate_rows(
            OutboundWebhookSubscription,
            key_field="secret_key_id",
            nonce_field="secret_nonce",
            ciphertext_field="secret_ciphertext",
            purpose="outbound-webhook-secret",
            batch_size=batch_size,
        ),
        "inbound_payloads": await _rotate_payload_rows(
            InboundWebhookEvent, purpose="inbound-webhook-payload",
            batch_size=batch_size,
        ),
        "outbound_payloads": await _rotate_payload_rows(
            WebhookDelivery, purpose="outbound-webhook-payload",
            batch_size=batch_size,
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-encrypt tenant secrets with the active key.")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument(
        "--prune-webhook-payloads", action="store_true",
        help="Replace terminal webhook payload bodies older than the retention period.",
    )
    parser.add_argument(
        "--retention-days", type=int, default=None,
        help="Override WEBHOOK_PAYLOAD_RETENTION_DAYS (minimum 7 days).",
    )
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 1000:
        parser.error("--batch-size must be between 1 and 1000")
    if args.prune_webhook_payloads:
        if args.retention_days is not None and not 7 <= args.retention_days <= 3650:
            parser.error("--retention-days must be between 7 and 3650")
        result = asyncio.run(prune_webhook_payloads(
            retention_days=args.retention_days, batch_size=args.batch_size
        ))
    else:
        if args.retention_days is not None:
            parser.error("--retention-days requires --prune-webhook-payloads")
        result = asyncio.run(rotate_encryption_keys(args.batch_size))
    print(result)



async def prune_webhook_payloads(
    *, retention_days: int | None = None, batch_size: int = 100,
    session_factory: Any = SessionLocal,
) -> dict[str, int]:
    """Replace old terminal payload bodies with encrypted retention markers.

    Event and delivery metadata remains in place so provider-event and
    idempotency uniqueness records continue to protect against duplicates.
    """
    from datetime import UTC, datetime, timedelta

    days = (
        settings.webhook_payload_retention_days
        if retention_days is None
        else retention_days
    )
    if not 7 <= days <= 3650 or not 1 <= batch_size <= 1000:
        raise ValueError("Retention must be 7-3650 days and batch size 1-1000.")
    cutoff = datetime.now(UTC) - timedelta(days=days)
    result = {"inbound_payloads_pruned": 0, "outbound_payloads_pruned": 0}

    async def prune_model(
        model: Any, *, purpose: str, timestamp_column: Any,
        statuses: tuple[str, ...], counter_name: str,
    ) -> None:
        last_id: Any = None
        while True:
            async with session_factory() as session:
                statement = (
                    select(model)
                    .where(model.status.in_(statuses), timestamp_column < cutoff)
                    .order_by(model.id)
                    .limit(batch_size)
                )
                if last_id is not None:
                    statement = statement.where(model.id > last_id)
                rows = list((await session.scalars(statement.with_for_update())).all())
                if not rows:
                    break
                for row in rows:
                    last_id = row.id
                    payload = decrypt_webhook_payload(
                        row.payload_json, organization_id=row.organization_id,
                        resource_id=row.id, purpose=purpose,
                    )
                    if payload.get("_platform_payload_pruned") is not True:
                        row.payload_json = encrypt_webhook_payload(
                            {"_platform_payload_pruned": True}, organization_id=row.organization_id,
                            resource_id=row.id, purpose=purpose,
                        )
                        result[counter_name] += 1
                await session.commit()

    await prune_model(
        InboundWebhookEvent, purpose="inbound-webhook-payload",
        timestamp_column=func.coalesce(
            InboundWebhookEvent.processed_at, InboundWebhookEvent.received_at
        ),
        statuses=("processed", "failed", "ignored"),
        counter_name="inbound_payloads_pruned",
    )
    await prune_model(
        WebhookDelivery, purpose="outbound-webhook-payload",
        timestamp_column=WebhookDelivery.created_at,
        statuses=("delivered", "dead_letter"),
        counter_name="outbound_payloads_pruned",
    )
    return result


if __name__ == "__main__":
    main()
