"""Transactional business-event outbox helpers."""

from __future__ import annotations

from typing import Any

from django.db import IntegrityError, transaction

from commerce.models import BusinessOutboxEvent


@transaction.atomic
def enqueue_business_event(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    idempotency_key: str,
    payload: dict[str, Any],
) -> BusinessOutboxEvent:
    """Persist one bounded event in the caller's current business transaction.

    An idempotency conflict is accepted only when its immutable event payload
    matches. Reusing a key for another payload is treated as a hard conflict.
    """
    if not event_type or len(event_type) > 100:
        raise ValueError("Invalid event type")
    if not aggregate_type or len(aggregate_type) > 60:
        raise ValueError("Invalid aggregate type")
    if not aggregate_id or len(aggregate_id) > 100:
        raise ValueError("Invalid aggregate identifier")
    if not idempotency_key or len(idempotency_key) > 180:
        raise ValueError("Invalid event idempotency key")
    if len(str(payload).encode("utf-8")) > 32_768:
        raise ValueError("Business event payload is too large")

    try:
        row, created = BusinessOutboxEvent.objects.get_or_create(
            idempotency_key=idempotency_key,
            defaults={
                "event_type": event_type,
                "aggregate_type": aggregate_type,
                "aggregate_id": aggregate_id,
                "payload": payload,
            },
        )
    except IntegrityError:
        row = BusinessOutboxEvent.objects.get(idempotency_key=idempotency_key)
        created = False

    if not created and (
        row.event_type != event_type
        or row.aggregate_type != aggregate_type
        or row.aggregate_id != aggregate_id
        or row.payload != payload
    ):
        raise ValueError("Business event idempotency key was reused with different content")
    return row
