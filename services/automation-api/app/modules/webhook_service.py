"""Durable inbound webhook inbox and transactional outbound webhook outbox."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.modules.integration_models import (
    InboundWebhookEndpoint,
    InboundWebhookEvent,
    OutboundWebhookSubscription,
    WebhookDelivery,
)
from app.modules.integration_security import (
    IntegrationEncryptionError,
    decrypt_secret_map,
    encrypt_secret_map,
)
from app.modules.integration_service import (
    IntegrationConfigurationError,
    IntegrationQuotaExceeded,
    prepare_integration_capacity,
    validate_base_url,
)
from app.modules.webhook_security import (
    WebhookSignatureError,
    generate_webhook_secret,
    signature_for_payload,
    verify_webhook_signature,
)


class WebhookNotFound(Exception):
    pass


class WebhookConfigurationError(Exception):
    pass


class WebhookRateLimitExceeded(Exception):
    pass


def _encrypt_webhook_secret(
    secret: str, organization_id: UUID, resource_id: UUID, purpose: str
) -> tuple[str, str, str]:
    return encrypt_secret_map(
        {"secret": secret},
        organization_id=str(organization_id),
        resource_id=str(resource_id),
        purpose=purpose,
    )


def _decrypt_webhook_secret(
    key_id: str, nonce: str, ciphertext: str, organization_id: UUID, resource_id: UUID, purpose: str
) -> str:
    values = decrypt_secret_map(
        key_id=key_id,
        nonce_b64=nonce,
        ciphertext_b64=ciphertext,
        organization_id=str(organization_id),
        resource_id=str(resource_id),
        purpose=purpose,
    )
    secret = values.get("secret")
    if not secret:
        raise WebhookConfigurationError("Webhook signing secret is unavailable.")
    return secret


def encrypt_webhook_payload(
    payload: dict[str, Any], *, organization_id: UUID, resource_id: UUID, purpose: str
) -> dict[str, str]:
    """Encrypt JSON payloads before persisting inbox/outbox records."""
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    key_id, nonce, ciphertext = encrypt_secret_map(
        {"payload": serialized},
        organization_id=str(organization_id),
        resource_id=str(resource_id),
        purpose=purpose,
    )
    return {
        "envelope": "aes-256-gcm-v1",
        "key_id": key_id,
        "nonce": nonce,
        "ciphertext": ciphertext,
    }


def decrypt_webhook_payload(
    envelope: dict[str, Any], *, organization_id: UUID, resource_id: UUID, purpose: str
) -> dict[str, Any]:
    """Authenticate and decrypt a persisted webhook payload envelope."""
    if (
        envelope.get("envelope") != "aes-256-gcm-v1"
        or not isinstance(envelope.get("key_id"), str)
        or not isinstance(envelope.get("nonce"), str)
        or not isinstance(envelope.get("ciphertext"), str)
    ):
        raise WebhookConfigurationError("Webhook payload envelope is invalid.")
    values = decrypt_secret_map(
        key_id=envelope["key_id"],
        nonce_b64=envelope["nonce"],
        ciphertext_b64=envelope["ciphertext"],
        organization_id=str(organization_id),
        resource_id=str(resource_id),
        purpose=purpose,
    )
    serialized = values.get("payload")
    if serialized is None:
        raise WebhookConfigurationError("Webhook payload is unavailable.")
    try:
        payload: Any = json.loads(serialized)
    except json.JSONDecodeError as exc:
        raise WebhookConfigurationError("Decrypted webhook payload is invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise WebhookConfigurationError("Decrypted webhook payload must be a JSON object.")
    return payload


def read_inbound_event_payload(event: InboundWebhookEvent) -> dict[str, Any]:
    payload = decrypt_webhook_payload(
        event.payload_json,
        organization_id=event.organization_id,
        resource_id=event.id,
        purpose="inbound-webhook-payload",
    )
    return {} if payload.get("_platform_payload_pruned") is True else payload


async def create_inbound_endpoint(
    session: AsyncSession,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    name: str,
    provider: str,
) -> tuple[InboundWebhookEndpoint, str]:
    await prepare_integration_capacity(session, organization_id, additional=1)
    normalized_name = " ".join(name.split())
    normalized_provider = provider.strip().lower()
    if not 2 <= len(normalized_name) <= 120 or not 2 <= len(normalized_provider) <= 60:
        raise WebhookConfigurationError("Webhook endpoint name or provider is invalid.")
    endpoint = InboundWebhookEndpoint(
        id=uuid4(),
        organization_id=organization_id,
        name=normalized_name,
        provider=normalized_provider,
        status="active",
        version=1,
        created_by_user_id=actor_user_id,
    )
    secret = generate_webhook_secret()
    key_id, nonce, ciphertext = _encrypt_webhook_secret(
        secret, organization_id, endpoint.id, "inbound-webhook-secret"
    )
    endpoint.secret_key_id = key_id
    endpoint.secret_nonce = nonce
    endpoint.secret_ciphertext = ciphertext
    session.add(endpoint)
    await session.flush()
    return endpoint, secret


async def create_outbound_subscription(
    session: AsyncSession,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    name: str,
    target_url: str,
    event_types: list[str],
) -> tuple[OutboundWebhookSubscription, str]:
    await prepare_integration_capacity(session, organization_id, additional=1)
    normalized_name = " ".join(name.split())
    if not 2 <= len(normalized_name) <= 120:
        raise WebhookConfigurationError("Webhook subscription name is invalid.")
    if not event_types or len(event_types) > 50:
        raise WebhookConfigurationError("Select between one and fifty event types.")
    normalized_events = sorted(set(item.strip() for item in event_types if item.strip()))
    if not normalized_events or any(
        len(item) > 160 or any(ord(character) < 32 or ord(character) == 127 for character in item)
        for item in normalized_events
    ):
        raise WebhookConfigurationError("Webhook event types are invalid.")
    try:
        normalized_url = validate_base_url(target_url, allow_path=True)
    except IntegrationConfigurationError as exc:
        raise WebhookConfigurationError(str(exc)) from exc
    subscription = OutboundWebhookSubscription(
        id=uuid4(),
        organization_id=organization_id,
        name=normalized_name,
        target_url=normalized_url,
        event_types=normalized_events,
        status="active",
        version=1,
        created_by_user_id=actor_user_id,
    )
    secret = generate_webhook_secret()
    key_id, nonce, ciphertext = _encrypt_webhook_secret(
        secret, organization_id, subscription.id, "outbound-webhook-secret"
    )
    subscription.secret_key_id = key_id
    subscription.secret_nonce = nonce
    subscription.secret_ciphertext = ciphertext
    session.add(subscription)
    await session.flush()
    return subscription, secret


async def disable_inbound_endpoint(
    session: AsyncSession, *, organization_id: UUID, endpoint_id: UUID
) -> InboundWebhookEndpoint:
    endpoint = await session.scalar(
        select(InboundWebhookEndpoint)
        .where(
            InboundWebhookEndpoint.id == endpoint_id,
            InboundWebhookEndpoint.organization_id == organization_id,
        )
        .with_for_update()
    )
    if endpoint is None:
        raise WebhookNotFound("Inbound webhook endpoint not found.")
    endpoint.status = "disabled"
    endpoint.version += 1
    await session.flush()
    return endpoint


async def disable_outbound_subscription(
    session: AsyncSession, *, organization_id: UUID, subscription_id: UUID
) -> OutboundWebhookSubscription:
    subscription = await session.scalar(
        select(OutboundWebhookSubscription)
        .where(
            OutboundWebhookSubscription.id == subscription_id,
            OutboundWebhookSubscription.organization_id == organization_id,
        )
        .with_for_update()
    )
    if subscription is None:
        raise WebhookNotFound("Outbound webhook subscription not found.")
    subscription.status = "disabled"
    subscription.version += 1
    await session.flush()
    return subscription


async def accept_inbound_event(
    session: AsyncSession,
    *,
    endpoint_id: UUID,
    provider_event_id: str,
    event_type: str,
    timestamp_header: str,
    signature_header: str,
    raw_body: bytes,
    now: datetime | None = None,
) -> tuple[InboundWebhookEvent | None, bool]:
    """Verify, bind to tenant and persist an encrypted event idempotently.

    Unauthenticated requests never acquire the endpoint row lock. After a
    valid signature, the row is locked and the signature is rechecked if a
    concurrent secret rotation changed the endpoint version.
    """
    if len(raw_body) > settings.webhook_max_payload_bytes:
        raise WebhookConfigurationError("Webhook payload exceeds the configured size limit.")
    if (
        not provider_event_id
        or len(provider_event_id) > 200
        or any(ord(character) < 32 or ord(character) == 127 for character in provider_event_id)
    ):
        raise WebhookSignatureError("Webhook event ID is invalid.")
    if (
        not event_type
        or len(event_type) > 160
        or any(ord(character) < 32 or ord(character) == 127 for character in event_type)
    ):
        raise WebhookSignatureError("Webhook event type is invalid.")
    try:
        payload: Any = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookSignatureError("Webhook body must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise WebhookSignatureError("Webhook body must be a JSON object.")

    endpoint = await session.get(InboundWebhookEndpoint, endpoint_id)
    if endpoint is None or endpoint.status != "active":
        raise WebhookNotFound("Webhook endpoint not found.")

    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)

    initial_version = endpoint.version
    secret = _decrypt_webhook_secret(
        endpoint.secret_key_id,
        endpoint.secret_nonce,
        endpoint.secret_ciphertext,
        endpoint.organization_id,
        endpoint.id,
        "inbound-webhook-secret",
    )
    verify_webhook_signature(
        secret=secret,
        timestamp_header=timestamp_header,
        signature_header=signature_header,
        body=raw_body,
        now=int(current_time.timestamp()),
        event_id=provider_event_id,
        event_type=event_type,
    )

    locked_endpoint = await session.scalar(
        select(InboundWebhookEndpoint)
        .where(InboundWebhookEndpoint.id == endpoint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked_endpoint is None or locked_endpoint.status != "active":
        raise WebhookNotFound("Webhook endpoint not found.")

    if locked_endpoint.version != initial_version:
        rotated_secret = _decrypt_webhook_secret(
            locked_endpoint.secret_key_id,
            locked_endpoint.secret_nonce,
            locked_endpoint.secret_ciphertext,
            locked_endpoint.organization_id,
            locked_endpoint.id,
            "inbound-webhook-secret",
        )
        verify_webhook_signature(
            secret=rotated_secret,
            timestamp_header=timestamp_header,
            signature_header=signature_header,
            body=raw_body,
            now=int(current_time.timestamp()),
            event_id=provider_event_id,
            event_type=event_type,
        )
    endpoint = locked_endpoint

    duplicate_id = await session.scalar(
        select(InboundWebhookEvent.id).where(
            InboundWebhookEvent.endpoint_id == endpoint.id,
            InboundWebhookEvent.provider_event_id == provider_event_id,
        )
    )
    if duplicate_id is not None:
        existing_event = await session.get(InboundWebhookEvent, duplicate_id)
        if existing_event is None:
            return None, True
        if existing_event.event_type != event_type:
            raise WebhookSignatureError(
                "The provider reused an event ID for a different event type."
            )
        stored_payload = read_inbound_event_payload(existing_event)
        if stored_payload and stored_payload != payload:
            raise WebhookSignatureError(
                "The provider reused an event ID for different event content."
            )
        return None, True

    recent_count = await session.scalar(
        select(func.count(InboundWebhookEvent.id)).where(
            InboundWebhookEvent.endpoint_id == endpoint.id,
            InboundWebhookEvent.received_at >= current_time - timedelta(minutes=1),
        )
    )
    if int(recent_count or 0) >= settings.webhook_ingress_rate_limit_per_minute:
        raise WebhookRateLimitExceeded("Webhook endpoint rate limit exceeded.")

    event_id = uuid4()
    encrypted_payload = encrypt_webhook_payload(
        payload,
        organization_id=endpoint.organization_id,
        resource_id=event_id,
        purpose="inbound-webhook-payload",
    )
    values = dict(
        id=event_id,
        organization_id=endpoint.organization_id,
        endpoint_id=endpoint.id,
        provider_event_id=provider_event_id,
        event_type=event_type,
        payload_json=encrypted_payload,
        status="received",
        attempt_count=0,
        received_at=current_time,
    )
    dialect = session.get_bind().dialect.name
    insert_fn: Any
    if dialect == "postgresql":
        insert_fn = pg_insert
    elif dialect == "sqlite":
        insert_fn = sqlite_insert
    else:
        raise RuntimeError(f"Webhook inbox does not support database dialect {dialect!r}.")
    statement = (
        insert_fn(InboundWebhookEvent)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[InboundWebhookEvent.endpoint_id, InboundWebhookEvent.provider_event_id]
        )
        .returning(InboundWebhookEvent.id)
    )
    inserted_id = await session.scalar(statement)
    if inserted_id is None:
        return None, True
    event = await session.get(InboundWebhookEvent, inserted_id)
    return event, False


async def enqueue_webhook_event(
    session: AsyncSession,
    *,
    organization_id: UUID,
    event_type: str,
    payload: dict[str, Any],
    idempotency_key: str,
) -> int:
    """Add matching outgoing deliveries in the same transaction as the caller."""
    if not idempotency_key or len(idempotency_key) > 180:
        raise ValueError("A valid webhook idempotency key is required.")
    try:
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Webhook payload must be JSON serializable.") from exc
    if len(serialized.encode()) > settings.webhook_max_payload_bytes * 2:
        raise ValueError("Webhook event payload exceeds the configured outbox limit.")
    result = await session.scalars(
        select(OutboundWebhookSubscription).where(
            OutboundWebhookSubscription.organization_id == organization_id,
            OutboundWebhookSubscription.status == "active",
        )
    )
    subscriptions = [
        item for item in result.all() if "*" in item.event_types or event_type in item.event_types
    ]
    created = 0
    for subscription in subscriptions:
        dialect = session.get_bind().dialect.name
        insert_fn: Any
        if dialect == "postgresql":
            insert_fn = pg_insert
        elif dialect == "sqlite":
            insert_fn = sqlite_insert
        else:
            insert_fn = None
        if insert_fn is None:
            raise RuntimeError(f"Webhook outbox does not support database dialect {dialect!r}.")
        delivery_id = uuid4()
        outbound_payload = {"id": idempotency_key, "type": event_type, "data": payload}
        encrypted_payload = encrypt_webhook_payload(
            outbound_payload,
            organization_id=organization_id,
            resource_id=delivery_id,
            purpose="outbound-webhook-payload",
        )
        statement = (
            insert_fn(WebhookDelivery)
            .values(
                id=delivery_id,
                organization_id=organization_id,
                subscription_id=subscription.id,
                event_id=idempotency_key,
                event_type=event_type,
                idempotency_key=idempotency_key,
                payload_json=encrypted_payload,
                status="pending",
                attempt_count=0,
                next_attempt_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(
                index_elements=[WebhookDelivery.subscription_id, WebhookDelivery.idempotency_key]
            )
            .returning(WebhookDelivery.id)
        )
        inserted_id = await session.scalar(statement)
        if inserted_id is not None:
            created += 1
        else:
            existing_delivery = await session.scalar(
                select(WebhookDelivery).where(
                    WebhookDelivery.subscription_id == subscription.id,
                    WebhookDelivery.idempotency_key == idempotency_key,
                )
            )
            if existing_delivery is None:
                raise RuntimeError("Webhook idempotency conflict could not be resolved.")
            existing_payload = decrypt_webhook_payload(
                existing_delivery.payload_json,
                organization_id=existing_delivery.organization_id,
                resource_id=existing_delivery.id,
                purpose="outbound-webhook-payload",
            )
            if (
                existing_delivery.event_type != event_type
                or existing_payload.get("data") != payload
                or existing_payload.get("type") != event_type
            ):
                raise WebhookConfigurationError(
                    "A webhook idempotency key was reused for a different event."
                )
    await session.flush()
    return created


async def process_inbound_inbox(session: AsyncSession, *, limit: int = 100) -> int:
    """Process authenticated inbox events with bounded retry scheduling.

    The inbox state transition and outbox fanout share one database
    transaction. If the process crashes, the transaction rolls back and the
    event remains eligible for processing. Known payload/configuration errors
    are recorded with a bounded retry schedule instead of blocking the batch.
    """
    if not 1 <= limit <= 500:
        raise ValueError("Inbox batch limit must be between 1 and 500.")
    now = datetime.now(UTC)
    result = await session.scalars(
        select(InboundWebhookEvent)
        .where(
            InboundWebhookEvent.status == "received",
            InboundWebhookEvent.next_attempt_at <= now,
        )
        .order_by(InboundWebhookEvent.next_attempt_at, InboundWebhookEvent.received_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    events = list(result.all())
    processed = 0
    for event in events:
        event.status = "processing"
        event.attempt_count += 1
        try:
            endpoint = await session.get(InboundWebhookEndpoint, event.endpoint_id)
            provider = endpoint.provider if endpoint is not None else "unknown"
            await prepare_integration_capacity(
                session,
                event.organization_id,
                additional=0,
                lock_organization=False,
            )
            # Route only known event types into versioned deterministic workflows.
            workflow_payload = read_inbound_event_payload(event)
            event_to_workflow = {
                "order.created": ("new-order-follow-up", ("order_number", "total", "currency")),
                "inventory.low_stock": (
                    "low-stock-alert",
                    ("product_name", "available_quantity", "reorder_level"),
                ),
                "shipment.delayed": ("delayed-shipment-escalation", ("order_number", "delay_days")),
                "invoice.received": ("supplier-invoice-review", ("document_id",)),
                "purchase_order.created": (
                    "purchase-order-created",
                    ("purchase_order_number", "supplier", "total", "currency"),
                ),
            }
            mapping = event_to_workflow.get(event.event_type)
            if mapping is not None:
                from app.modules.workflow_service import (
                    create_workflow_run,
                    ensure_workflow_catalog,
                )

                slug, allowed_fields = mapping
                source_payload = (
                    workflow_payload.get("data", workflow_payload)
                    if isinstance(workflow_payload, dict)
                    else {}
                )
                if isinstance(source_payload, dict) and all(
                    key in source_payload for key in allowed_fields
                ):
                    definitions = await ensure_workflow_catalog(session)
                    definition = next((item for item in definitions if item.slug == slug), None)
                    if definition is not None:
                        safe_payload = {key: source_payload[key] for key in allowed_fields}
                        safe_payload["event_type"] = event.event_type
                        await create_workflow_run(
                            session,
                            organization_id=event.organization_id,
                            definition=definition,
                            actor_user_id=None,
                            idempotency_key=f"inbound:{event.id}:{slug}",
                            event_payload=safe_payload,
                        )
            await enqueue_webhook_event(
                session,
                organization_id=event.organization_id,
                event_type="integration.inbound.received",
                payload={
                    "provider": provider,
                    "event_type": event.event_type,
                    "provider_event_id": event.provider_event_id,
                    "inbound_event_id": str(event.id),
                    "payload": read_inbound_event_payload(event),
                },
                idempotency_key=f"inbound:{event.id}",
            )
            event.status = "processed"
            event.processed_at = now
            event.last_error_code = None
            processed += 1
        except (
            IntegrationEncryptionError,
            IntegrationConfigurationError,
            IntegrationQuotaExceeded,
            WebhookConfigurationError,
            ValueError,
        ):
            event.last_error_code = "inbound_processing_failed"
            if event.attempt_count >= settings.webhook_max_attempts:
                event.status = "failed"
                event.processed_at = now
            else:
                event.status = "received"
                delay = min(
                    settings.webhook_retry_base_seconds * (2 ** max(0, event.attempt_count - 1)),
                    3600,
                )
                event.next_attempt_at = now + timedelta(seconds=delay)
    await session.commit()
    return processed


async def _claim_deliveries(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    limit: int,
) -> list[UUID]:
    now = datetime.now(UTC)
    async with session_factory() as session:
        result = await session.scalars(
            select(WebhookDelivery)
            .where(
                or_(
                    and_(
                        WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now
                    ),
                    and_(
                        WebhookDelivery.status == "processing", WebhookDelivery.locked_until <= now
                    ),
                )
            )
            .order_by(WebhookDelivery.next_attempt_at, WebhookDelivery.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = list(result.all())
        for row in rows:
            row.status = "processing"
            row.attempt_count += 1
            row.locked_until = now + timedelta(seconds=settings.webhook_worker_lease_seconds)
        await session.commit()
        return [row.id for row in rows]


async def deliver_due_webhooks(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    limit: int = 50,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, int]:
    """Deliver due outbox records and schedule bounded exponential retries."""
    per_delivery_budget = settings.webhook_outbound_timeout_seconds + 2.0
    lease_capacity = max(1, int(settings.webhook_worker_lease_seconds // per_delivery_budget))
    safe_claim_limit = min(limit, lease_capacity, 8)
    ids = await _claim_deliveries(session_factory, limit=safe_claim_limit)
    result = {"claimed": len(ids), "delivered": 0, "retried": 0, "dead_letter": 0}
    for delivery_id in ids:
        async with session_factory() as session:
            delivery = await session.get(WebhookDelivery, delivery_id)
            if delivery is None or delivery.status != "processing":
                continue
            subscription = await session.get(OutboundWebhookSubscription, delivery.subscription_id)
            if subscription is None or subscription.status != "active":
                delivery.status = "dead_letter"
                delivery.last_error_code = "subscription_disabled"
                delivery.locked_until = None
                result["dead_letter"] += 1
                await session.commit()
                continue
            try:
                target = validate_base_url(subscription.target_url, allow_path=True)
                secret = _decrypt_webhook_secret(
                    subscription.secret_key_id,
                    subscription.secret_nonce,
                    subscription.secret_ciphertext,
                    subscription.organization_id,
                    subscription.id,
                    "outbound-webhook-secret",
                )
                await prepare_integration_capacity(session, delivery.organization_id, additional=0)
                payload = decrypt_webhook_payload(
                    delivery.payload_json,
                    organization_id=delivery.organization_id,
                    resource_id=delivery.id,
                    purpose="outbound-webhook-payload",
                )
                body = json.dumps(
                    payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode()
                timestamp = int(datetime.now(UTC).timestamp())
                signature = signature_for_payload(
                    secret,
                    timestamp,
                    body,
                    event_id=delivery.event_id,
                    event_type=delivery.event_type,
                )
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(settings.webhook_outbound_timeout_seconds, connect=3.0),
                    follow_redirects=False,
                    trust_env=False,
                    transport=transport,
                ) as client:
                    outgoing_request = client.build_request(
                        "POST",
                        target,
                        content=body,
                        headers={
                            "Content-Type": "application/json",
                            "User-Agent": "AutomationPlatform-Webhooks/1.0",
                            "X-Webhook-Id": delivery.event_id,
                            "X-Webhook-Event": delivery.event_type,
                            "X-Webhook-Timestamp": str(timestamp),
                            "X-Webhook-Signature": signature,
                        },
                    )
                    response = await client.send(outgoing_request, stream=True)
                    response_status = response.status_code
                    response_headers = dict(response.headers)
                    await response.aclose()
                delivery.last_status_code = response_status
                if 200 <= response_status < 300:
                    delivery.status = "delivered"
                    delivery.delivered_at = datetime.now(UTC)
                    delivery.last_error_code = None
                    result["delivered"] += 1
                else:
                    permanent = 300 <= response_status < 400 or (
                        400 <= response_status < 500 and response_status not in {408, 425, 429}
                    )
                    retry_after: int | None = None
                    header_value = next(
                        (
                            value
                            for key, value in response_headers.items()
                            if key.lower() == "retry-after"
                        ),
                        None,
                    )
                    if header_value and header_value.isdigit():
                        retry_after = min(max(int(header_value), 1), 3600)
                    await _schedule_retry(
                        delivery,
                        permanent=permanent,
                        code=f"http_{response_status}",
                        retry_after_seconds=retry_after,
                    )
                    result["dead_letter" if delivery.status == "dead_letter" else "retried"] += 1
            except httpx.TimeoutException:
                await _schedule_retry(delivery, permanent=False, code="timeout")
                result["dead_letter" if delivery.status == "dead_letter" else "retried"] += 1
            except httpx.HTTPError:
                await _schedule_retry(delivery, permanent=False, code="network_error")
                result["dead_letter" if delivery.status == "dead_letter" else "retried"] += 1
            except IntegrationQuotaExceeded:
                await _schedule_retry(
                    delivery,
                    permanent=False,
                    code="subscription_entitlement_unavailable",
                    retry_after_seconds=300,
                )
                result["dead_letter" if delivery.status == "dead_letter" else "retried"] += 1
            except (
                IntegrationEncryptionError,
                IntegrationConfigurationError,
                WebhookConfigurationError,
            ):
                await _schedule_retry(delivery, permanent=True, code="delivery_configuration_error")
                result["dead_letter"] += 1
            finally:
                # Unexpected exceptions leave the previously committed lease
                # intact; another worker can recover it after lease expiry.
                if delivery.status != "processing":
                    delivery.locked_until = None
                    await session.commit()
    return result


async def _schedule_retry(
    delivery: WebhookDelivery, *, permanent: bool, code: str, retry_after_seconds: int | None = None
) -> None:
    delivery.last_error_code = code
    if permanent or delivery.attempt_count >= settings.webhook_max_attempts:
        delivery.status = "dead_letter"
        return
    exponential = min(
        settings.webhook_retry_base_seconds * (2 ** max(0, delivery.attempt_count - 1)), 3600
    )
    delay = retry_after_seconds if retry_after_seconds is not None else exponential
    delivery.status = "pending"
    delivery.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)


async def rotate_inbound_secret(
    session: AsyncSession, *, organization_id: UUID, endpoint_id: UUID
) -> tuple[InboundWebhookEndpoint, str]:
    endpoint = await session.scalar(
        select(InboundWebhookEndpoint)
        .where(
            InboundWebhookEndpoint.id == endpoint_id,
            InboundWebhookEndpoint.organization_id == organization_id,
        )
        .with_for_update()
    )
    if endpoint is None:
        raise WebhookNotFound("Inbound webhook endpoint not found.")
    secret = generate_webhook_secret()
    key_id, nonce, ciphertext = _encrypt_webhook_secret(
        secret, organization_id, endpoint.id, "inbound-webhook-secret"
    )
    endpoint.secret_key_id, endpoint.secret_nonce, endpoint.secret_ciphertext = (
        key_id,
        nonce,
        ciphertext,
    )
    endpoint.version += 1
    await session.flush()
    return endpoint, secret


async def rotate_outbound_secret(
    session: AsyncSession, *, organization_id: UUID, subscription_id: UUID
) -> tuple[OutboundWebhookSubscription, str]:
    subscription = await session.scalar(
        select(OutboundWebhookSubscription)
        .where(
            OutboundWebhookSubscription.id == subscription_id,
            OutboundWebhookSubscription.organization_id == organization_id,
        )
        .with_for_update()
    )
    if subscription is None:
        raise WebhookNotFound("Outbound webhook subscription not found.")
    secret = generate_webhook_secret()
    key_id, nonce, ciphertext = _encrypt_webhook_secret(
        secret, organization_id, subscription.id, "outbound-webhook-secret"
    )
    subscription.secret_key_id, subscription.secret_nonce, subscription.secret_ciphertext = (
        key_id,
        nonce,
        ciphertext,
    )
    subscription.version += 1
    await session.flush()
    return subscription, secret


async def retry_dead_letter_delivery(
    session: AsyncSession,
    *,
    organization_id: UUID,
    delivery_id: UUID,
) -> WebhookDelivery:
    delivery = await session.scalar(
        select(WebhookDelivery)
        .where(
            WebhookDelivery.id == delivery_id,
            WebhookDelivery.organization_id == organization_id,
        )
        .with_for_update()
    )
    if delivery is None:
        raise WebhookNotFound("Webhook delivery not found.")
    if delivery.status != "dead_letter":
        raise WebhookConfigurationError("Only dead-letter deliveries can be replayed.")
    retained_payload = decrypt_webhook_payload(
        delivery.payload_json,
        organization_id=delivery.organization_id,
        resource_id=delivery.id,
        purpose="outbound-webhook-payload",
    )
    if retained_payload.get("_platform_payload_pruned") is True:
        raise WebhookConfigurationError(
            "This delivery payload has expired under the configured retention policy."
        )
    delivery.status = "pending"
    delivery.attempt_count = 0
    delivery.next_attempt_at = datetime.now(UTC)
    delivery.locked_until = None
    delivery.last_error_code = None
    delivery.last_status_code = None
    await session.flush()
    return delivery


async def enable_inbound_endpoint(
    session: AsyncSession, *, organization_id: UUID, endpoint_id: UUID
) -> InboundWebhookEndpoint:
    endpoint = await session.scalar(
        select(InboundWebhookEndpoint)
        .where(
            InboundWebhookEndpoint.id == endpoint_id,
            InboundWebhookEndpoint.organization_id == organization_id,
        )
        .with_for_update()
    )
    if endpoint is None:
        raise WebhookNotFound("Inbound webhook endpoint not found.")
    if endpoint.status != "active":
        await prepare_integration_capacity(session, organization_id, additional=1)
    endpoint.status = "active"
    endpoint.version += 1
    await session.flush()
    return endpoint


async def enable_outbound_subscription(
    session: AsyncSession, *, organization_id: UUID, subscription_id: UUID
) -> OutboundWebhookSubscription:
    subscription = await session.scalar(
        select(OutboundWebhookSubscription)
        .where(
            OutboundWebhookSubscription.id == subscription_id,
            OutboundWebhookSubscription.organization_id == organization_id,
        )
        .with_for_update()
    )
    if subscription is None:
        raise WebhookNotFound("Outbound webhook subscription not found.")
    if subscription.status != "active":
        await prepare_integration_capacity(session, organization_id, additional=1)
    subscription.status = "active"
    subscription.version += 1
    await session.flush()
    return subscription


async def retry_inbound_event(
    session: AsyncSession, *, organization_id: UUID, event_id: UUID
) -> InboundWebhookEvent:
    event = await session.scalar(
        select(InboundWebhookEvent)
        .where(
            InboundWebhookEvent.id == event_id,
            InboundWebhookEvent.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if event is None:
        raise WebhookNotFound("Inbound webhook event not found.")
    if event.status != "failed":
        raise WebhookConfigurationError("Only failed inbound events can be replayed.")
    retained_payload = decrypt_webhook_payload(
        event.payload_json,
        organization_id=event.organization_id,
        resource_id=event.id,
        purpose="inbound-webhook-payload",
    )
    if retained_payload.get("_platform_payload_pruned") is True:
        raise WebhookConfigurationError(
            "This event payload has expired under the configured retention policy."
        )
    event.status = "received"
    event.attempt_count = 0
    event.next_attempt_at = datetime.now(UTC)
    event.last_error_code = None
    event.processed_at = None
    await session.flush()
    return event
