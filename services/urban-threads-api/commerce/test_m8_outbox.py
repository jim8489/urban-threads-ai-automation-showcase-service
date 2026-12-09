"""M8 business outbox idempotency and source-transaction contract tests."""

import pytest

from commerce.models import BusinessOutboxEvent
from commerce.outbox import enqueue_business_event


@pytest.mark.django_db
def test_business_event_is_idempotent_and_payload_immutable():
    first = enqueue_business_event(
        event_type="order.created",
        aggregate_type="order",
        aggregate_id="order-1",
        idempotency_key="test-order-event-0001",
        payload={"order_number": "UT-TEST-0001", "total": "650.00", "currency": "BDT"},
    )
    second = enqueue_business_event(
        event_type="order.created",
        aggregate_type="order",
        aggregate_id="order-1",
        idempotency_key="test-order-event-0001",
        payload={"order_number": "UT-TEST-0001", "total": "650.00", "currency": "BDT"},
    )
    assert first.id == second.id
    assert BusinessOutboxEvent.objects.count() == 1


@pytest.mark.django_db
def test_business_event_rejects_reused_key_with_different_payload():
    enqueue_business_event(
        event_type="order.created",
        aggregate_type="order",
        aggregate_id="order-2",
        idempotency_key="test-order-event-0002",
        payload={"order_number": "UT-TEST-0002"},
    )
    with pytest.raises(ValueError):
        enqueue_business_event(
            event_type="order.created",
            aggregate_type="order",
            aggregate_id="order-2",
            idempotency_key="test-order-event-0002",
            payload={"order_number": "UT-OTHER"},
        )
