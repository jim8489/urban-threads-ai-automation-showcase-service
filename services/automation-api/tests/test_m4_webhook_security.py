import pytest

from app.modules.webhook_security import WebhookSignatureError, signature_for_payload, verify_webhook_signature


def test_webhook_signature_accepts_valid_body() -> None:
    body = b'{"id":"evt-1","type":"order.created"}'
    timestamp = 1_800_000_000
    signature = signature_for_payload("shared-secret", timestamp, body)
    verify_webhook_signature(secret="shared-secret", timestamp_header=str(timestamp),
        signature_header=signature, body=body, now=timestamp)


def test_webhook_signature_rejects_tampered_body() -> None:
    timestamp = 1_800_000_000
    signature = signature_for_payload("shared-secret", timestamp, b'{"value":1}')
    with pytest.raises(WebhookSignatureError):
        verify_webhook_signature(secret="shared-secret", timestamp_header=str(timestamp),
            signature_header=signature, body=b'{"value":2}', now=timestamp)


def test_webhook_signature_rejects_replayed_timestamp() -> None:
    timestamp = 1_800_000_000
    body = b'{"value":1}'
    signature = signature_for_payload("shared-secret", timestamp, body)
    with pytest.raises(WebhookSignatureError):
        verify_webhook_signature(secret="shared-secret", timestamp_header=str(timestamp),
            signature_header=signature, body=body, now=timestamp + 10000)


def test_webhook_signature_binds_event_id_and_type() -> None:
    timestamp = 1_800_000_000
    body = b'{"id":"evt-1"}'
    signature = signature_for_payload(
        "shared-secret", timestamp, body,
        event_id="evt-1", event_type="order.created",
    )
    with pytest.raises(WebhookSignatureError):
        verify_webhook_signature(
            secret="shared-secret", timestamp_header=str(timestamp),
            signature_header=signature, body=body, now=timestamp,
            event_id="evt-1", event_type="customer.updated",
        )
