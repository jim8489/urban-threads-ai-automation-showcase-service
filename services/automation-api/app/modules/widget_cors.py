"""Dynamic CORS for origins registered on each tenant's widget installation."""
import hashlib
import hmac
from typing import Any, Awaitable, Callable
from uuid import UUID

from sqlalchemy import select

from app.db.session import SessionLocal
from app.modules.ai_models import AIConversation, WidgetInstallation

ASGIApp = Callable[[dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[None]]], Awaitable[None]]


class WidgetCorsMiddleware:
    """Resolve widget CORS from exact tenant origin allowlists, never wildcard CORS."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def _allowed(self, path: str, origin: str) -> bool:
        parts = [part for part in path.split("/") if part]
        async with SessionLocal() as session:
            widget: WidgetInstallation | None = None
            # POST /api/v1/widget/{public_key}/sessions
            if len(parts) == 5 and parts[:3] == ["api", "v1", "widget"] and parts[4] == "sessions":
                key = parts[3]
                if key.startswith("utw_"):
                    widget = await session.scalar(select(WidgetInstallation).where(
                        WidgetInstallation.public_key_prefix == key[:16],
                        WidgetInstallation.is_active.is_(True),
                    ))
                    if widget is not None and not hmac.compare_digest(
                        widget.public_key_hash, hashlib.sha256(key.encode("utf-8")).hexdigest()
                    ):
                        widget = None
            # GET/POST /api/v1/widget/sessions/{conversation_id}/messages
            # POST /api/v1/widget/sessions/{conversation_id}/messages/stream
            elif (
                (len(parts) == 6 and parts[:4] == ["api", "v1", "widget", "sessions"] and parts[5] == "messages")
                or (len(parts) == 7 and parts[:4] == ["api", "v1", "widget", "sessions"] and parts[5:] == ["messages", "stream"])
            ):
                try:
                    conversation_id = UUID(parts[4])
                except ValueError:
                    return False
                widget = await session.scalar(
                    select(WidgetInstallation)
                    .join(AIConversation, AIConversation.widget_id == WidgetInstallation.id)
                    .where(AIConversation.id == conversation_id, WidgetInstallation.is_active.is_(True))
                )
            return bool(widget and origin in widget.allowed_origins)

    async def __call__(
        self, scope: dict[str, Any], receive: Callable[..., Awaitable[Any]],
        send: Callable[..., Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http" or not scope.get("path", "").startswith("/api/v1/widget/"):
            await self.app(scope, receive, send)
            return
        request_headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        origin = request_headers.get("origin")
        if not origin:
            await self.app(scope, receive, send)
            return
        try:
            allowed = await self._allowed(scope.get("path", ""), origin)
        except Exception:
            allowed = False
        if scope.get("method") == "OPTIONS":
            if not allowed:
                await send({"type": "http.response.start", "status": 403, "headers": [(b"content-length", b"0")]})
                await send({"type": "http.response.body", "body": b""})
                return
            await send({"type": "http.response.start", "status": 204, "headers": [
                (b"access-control-allow-origin", origin.encode("latin-1")),
                (b"access-control-allow-methods", b"GET, POST, OPTIONS"),
                (b"access-control-allow-headers", b"content-type, x-widget-session, x-widget-host-origin"),
                (b"access-control-max-age", b"600"), (b"vary", b"Origin"),
                (b"content-length", b"0"),
            ]})
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_with_cors(message: dict[str, Any]) -> None:
            if allowed and message.get("type") == "http.response.start":
                current = [
                    (key, value) for key, value in message.get("headers", [])
                    if key.lower() != b"access-control-allow-origin"
                ]
                current.extend([
                    (b"access-control-allow-origin", origin.encode("latin-1")),
                    (b"vary", b"Origin"),
                ])
                message["headers"] = current
            await send(message)

        await self.app(scope, receive, send_with_cors)
