"""Deliver the Urban Threads transactional outbox to the signed Automation API inbox.

Configure AUTOMATION_WEBHOOK_TARGET_URL and AUTOMATION_WEBHOOK_SIGNING_SECRET
in the root runtime environment. The signing secret is the one-time secret from
POST /api/v1/organizations/{organization_id}/webhooks/inbound-endpoints.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from commerce.models import BusinessOutboxEvent


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def sign_payload(secret: str, timestamp: int, event_id: str, event_type: str, body: bytes) -> str:
    metadata = json.dumps(
        [str(timestamp), event_id, event_type],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), metadata + b"\n" + body, hashlib.sha256).hexdigest()
    return f"v1={digest}"


class Command(BaseCommand):
    help = "Deliver pending Urban Threads business events to the Automation API."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Deliver one due batch and exit")
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--interval", type=float, default=5.0)

    def handle(self, *args, **options):
        limit = options["limit"]
        interval = options["interval"]
        if not 1 <= limit <= 200:
            raise ValueError("--limit must be between 1 and 200")
        if not 0.5 <= interval <= 300:
            raise ValueError("--interval must be between 0.5 and 300 seconds")
        target = getattr(settings, "AUTOMATION_WEBHOOK_TARGET_URL", "").strip()
        secret = getattr(settings, "AUTOMATION_WEBHOOK_SIGNING_SECRET", "")
        if not target or not secret:
            self.stdout.write(
                "Business outbox is inactive: webhook target/secret "
                "are not configured. Waiting."
            )
            if options["once"]:
                return
            while True:
                time.sleep(interval)
        parsed_target = urlsplit(target)
        if (
            parsed_target.scheme not in {"http", "https"}
            or not parsed_target.hostname
            or parsed_target.username
            or parsed_target.password
            or parsed_target.fragment
        ):
            raise ValueError(
                "AUTOMATION_WEBHOOK_TARGET_URL must be an absolute HTTP(S) URL "
                "without credentials or fragments"
            )
        while True:
            processed = self.dispatch_batch(limit, target, secret)
            if options["once"] or processed == 0:
                if options["once"]:
                    self.stdout.write(f"Processed {processed} business outbox event(s).")
                    return
                time.sleep(interval)

    def dispatch_batch(self, limit: int, target: str, secret: str) -> int:
        now = timezone.now()
        with transaction.atomic():
            rows = list(
                BusinessOutboxEvent.objects.select_for_update(skip_locked=True)
                .filter(next_attempt_at__lte=now)
                .filter(
                    Q(status="pending")
                    | Q(status="processing", locked_until__lt=now)
                    | Q(status="processing", locked_until__isnull=True)
                )
                .order_by("next_attempt_at", "created_at")[:limit]
            )
            for row in rows:
                row.status = "processing"
                row.attempt_count += 1
                row.locked_until = now + timedelta(seconds=90)
                row.save(update_fields=["status", "attempt_count", "locked_until", "updated_at"])
            claimed = [str(row.id) for row in rows]

        for event_id in claimed:
            row = BusinessOutboxEvent.objects.get(pk=event_id)
            body = json.dumps(
                row.payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            timestamp = int(time.time())
            signature = sign_payload(secret, timestamp, str(row.id), row.event_type, body)
            request = urllib.request.Request(
                target,
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "X-Webhook-Event-Id": str(row.id),
                    "X-Webhook-Event-Type": row.event_type,
                    "X-Webhook-Timestamp": str(timestamp),
                    "X-Webhook-Signature": signature,
                },
            )
            error_code = "delivery_failed"
            try:
                opener = urllib.request.build_opener(NoRedirect())
                with opener.open(request, timeout=10) as response:
                    if not 200 <= response.status < 300:
                        raise urllib.error.HTTPError(
                            target, response.status, "Webhook rejected", response.headers, None
                        )
                    response.read(4096)
                BusinessOutboxEvent.objects.filter(pk=event_id, status="processing").update(
                    status="delivered",
                    delivered_at=timezone.now(),
                    locked_until=None,
                    last_error_code="",
                )
            except urllib.error.HTTPError as exc:
                error_code = f"http_{exc.code}"
                self._reschedule(row, error_code)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                self._reschedule(row, error_code)
        return len(claimed)

    @staticmethod
    def _reschedule(row: BusinessOutboxEvent, error_code: str) -> None:
        now = timezone.now()
        if row.attempt_count >= 10:
            BusinessOutboxEvent.objects.filter(pk=row.pk, status="processing").update(
                status="dead_letter",
                last_error_code=error_code,
                locked_until=None,
            )
            return
        delay = min(3600, 30 * (2 ** max(0, row.attempt_count - 1)))
        BusinessOutboxEvent.objects.filter(pk=row.pk, status="processing").update(
            status="pending",
            last_error_code=error_code,
            locked_until=None,
            next_attempt_at=now + timedelta(seconds=delay),
        )
