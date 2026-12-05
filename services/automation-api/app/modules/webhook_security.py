"""HMAC signatures and replay protection for platform webhooks."""
import hashlib
import hmac
import json
import secrets
import time

from app.core.config import settings


class WebhookSignatureError(ValueError):
    """Webhook signature, timestamp or event headers are invalid."""


def generate_webhook_secret() -> str:
    return secrets.token_urlsafe(32)


def signature_for_payload(
    secret: str, timestamp: int, body: bytes, *,
    event_id: str = "", event_type: str = "",
) -> str:
    """Sign timestamp, event identity, event type and exact raw body bytes."""
    metadata = json.dumps(
        [str(timestamp), event_id, event_type],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    signed = metadata + b"\n" + body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"v1={digest}"


def verify_webhook_signature(
    *, secret: str, timestamp_header: str, signature_header: str,
    body: bytes, now: int | None = None,
    event_id: str = "", event_type: str = "",
) -> None:
    try:
        timestamp = int(timestamp_header)
    except (TypeError, ValueError) as exc:
        raise WebhookSignatureError("Webhook timestamp is invalid.") from exc
    current = int(time.time()) if now is None else now
    tolerance = settings.webhook_signature_tolerance_seconds
    if abs(current - timestamp) > tolerance:
        raise WebhookSignatureError("Webhook timestamp is outside the allowed replay window.")
    expected = signature_for_payload(
        secret, timestamp, body, event_id=event_id, event_type=event_type
    )
    if not hmac.compare_digest(expected, signature_header.strip()):
        raise WebhookSignatureError("Webhook signature is invalid.")
