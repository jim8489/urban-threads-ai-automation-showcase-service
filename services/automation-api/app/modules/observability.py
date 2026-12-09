"""Low-cardinality request correlation and in-process latency/error metrics."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("urban_threads.http")
request_id_context: ContextVar[str] = ContextVar("request_id", default="-")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def normalize_request_id(value: str | None) -> str:
    """Preserve a bounded safe correlation ID or issue a new random identifier."""

    candidate = (value or "").strip()
    return candidate if _REQUEST_ID_RE.fullmatch(candidate) else uuid4().hex


def _safe_route(scope: Scope) -> str:
    route = scope.get("route")
    template = getattr(route, "path", None)
    if isinstance(template, str) and template:
        return template[:180]
    # An unmatched path may contain caller-controlled identifiers or personal data.
    # Do not log raw path segments when the router has no safe route template.
    return "<unmatched>"


class RequestMetrics:
    """Thread-safe bounded metric window; totals are process-local, not a time series DB."""

    def __init__(self, sample_limit: int = 2000) -> None:
        self._lock = threading.Lock()
        self._durations: deque[float] = deque(maxlen=sample_limit)
        self._request_count = 0
        self._error_count = 0
        self._status_counts: dict[str, int] = {}

    def record(self, *, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self._request_count += 1
            self._error_count += status_code >= 500
            self._status_counts[str(status_code // 100) + "xx"] = (
                self._status_counts.get(str(status_code // 100) + "xx", 0) + 1
            )
            self._durations.append(max(0.0, duration_ms))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            values = sorted(self._durations)
            request_count = self._request_count
            error_count = self._error_count
            status_counts = dict(self._status_counts)
        def percentile(fraction: float) -> float:
            if not values:
                return 0.0
            index = min(len(values) - 1, max(0, round((len(values) - 1) * fraction)))
            return round(values[index], 2)
        return {
            "scope": "current_process",
            "requests_total": request_count,
            "server_errors_total": error_count,
            "status_classes": status_counts,
            "sample_window_size": len(values),
            "latency_ms": {
                "p50": percentile(0.50),
                "p95": percentile(0.95),
            },
            "generated_at": datetime.now(UTC).isoformat(),
        }


metrics_registry = RequestMetrics()


class RequestObservabilityMiddleware:
    """ASGI middleware that logs safe request metadata and exposes a response ID."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        supplied_id = headers.get(b"x-request-id", b"").decode("latin-1")
        request_id = normalize_request_id(supplied_id)
        token = request_id_context.set(request_id)
        started = time.perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
                response_headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                response_headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": response_headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000
            metrics_registry.record(status_code=500, duration_ms=duration_ms)
            logger.error(
                json.dumps(
                    {
                        "event": "http.request.failed",
                        "request_id": request_id,
                        "method": scope.get("method", ""),
                        "route": _safe_route(scope),
                        "status_code": 500,
                        "duration_ms": round(duration_ms, 2),
                    },
                    separators=(",", ":"),
                )
            )
            raise
        else:
            duration_ms = (time.perf_counter() - started) * 1000
            metrics_registry.record(status_code=status_code, duration_ms=duration_ms)
            logger.info(
                json.dumps(
                    {
                        "event": "http.request.completed",
                        "request_id": request_id,
                        "method": scope.get("method", ""),
                        "route": _safe_route(scope),
                        "status_code": status_code,
                        "duration_ms": round(duration_ms, 2),
                    },
                    separators=(",", ":"),
                )
            )
        finally:
            request_id_context.reset(token)
