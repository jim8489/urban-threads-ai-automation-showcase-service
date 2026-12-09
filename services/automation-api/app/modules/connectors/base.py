"""Shared, safe HTTP behavior for integration providers."""

import asyncio
import json
from typing import Any, Protocol, runtime_checkable
from urllib.parse import unquote, urlsplit

import httpx

from app.modules.connector_schemas import (
    NormalizedCustomer,
    NormalizedOrder,
    SupportTicketCreate,
    SupportTicketResult,
)
from app.modules.integration_models import IntegrationConnection
from app.modules.integration_schemas import UrbanThreadsProductPage
from app.modules.observability import request_id_context


class ConnectorError(RuntimeError):
    """Safe connector failure; response bodies and credentials are never exposed."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@runtime_checkable
class IntegrationConnector(Protocol):
    async def health_check(self) -> dict[str, Any]: ...
    async def list_products(self, search: str | None = None) -> UrbanThreadsProductPage: ...
    async def find_customers(self, search: str) -> list[NormalizedCustomer]: ...
    async def find_orders(self, search: str) -> list[NormalizedOrder]: ...
    async def get_order(self, order_id: str) -> NormalizedOrder: ...
    async def list_shipments(self, search: str) -> list[dict[str, Any]]: ...
    async def create_lead(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def create_lead_activity(
        self, lead_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]: ...
    async def find_suppliers(self, search: str) -> list[dict[str, Any]]: ...
    async def find_purchase_orders(self, search: str) -> list[dict[str, Any]]: ...
    async def create_invoice_draft(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def approve_invoice_draft(
        self, draft_id: str, *, actor_user_id: str, review_note: str
    ) -> dict[str, Any]: ...
    async def reject_invoice_draft(self, draft_id: str, *, review_note: str) -> dict[str, Any]: ...
    async def business_analytics(self, start: str, end: str) -> dict[str, Any]: ...
    async def create_support_ticket(self, payload: SupportTicketCreate) -> SupportTicketResult: ...
    async def request_order_verification(self, order_number: str, email: str) -> None: ...
    async def verify_order_verification(
        self, order_number: str, email: str, code: str
    ) -> NormalizedOrder: ...
    async def aclose(self) -> None: ...


class BaseHttpConnector:
    provider = "base"

    def __init__(
        self,
        connection: IntegrationConnection,
        credentials: dict[str, str],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.connection = connection
        self.credentials = credentials
        self.config = connection.config_json or {}
        self._transport = transport
        self._client = httpx.AsyncClient(
            base_url=connection.base_url.rstrip("/"),
            timeout=httpx.Timeout(10.0, connect=3.0, pool=3.0),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={
                "Accept": "application/json",
                "User-Agent": "AutomationPlatform-Connector/1.0",
            },
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _validate_path(path: str) -> str:
        if not path.startswith("/") or path.startswith("//"):
            raise ConnectorError("invalid_path", "Connector endpoint path is invalid.")
        parsed = urlsplit(path)
        decoded_path = parsed.path
        for _ in range(8):
            decoded_path = unquote(decoded_path)
        if (
            parsed.scheme
            or parsed.netloc
            or parsed.query
            or parsed.fragment
            or decoded_path.startswith("//")
            or "\\" in decoded_path
            or any(part in {".", ".."} for part in decoded_path.split("/"))
            or any(ord(character) < 32 or ord(character) == 127 for character in decoded_path)
        ):
            raise ConnectorError("invalid_path", "Connector endpoint path is invalid.")
        return path

    def _auth_headers(self) -> dict[str, str]:
        return {}

    async def _request_headers(self) -> dict[str, str]:
        return self._auth_headers()

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        """Send a bounded JSON request with safe retries and no redirects."""
        safe_path = self._validate_path(path)
        headers = await self._request_headers()
        request_id = request_id_context.get()
        if request_id != "-":
            headers["X-Request-ID"] = request_id
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        attempts = 3 if method.upper() == "GET" else 1
        max_response_bytes = 2 * 1024 * 1024
        for attempt in range(attempts):
            try:
                request = self._client.build_request(
                    method.upper(),
                    safe_path,
                    params=params,
                    json=json_body,
                    headers=headers,
                )
                response = await self._client.send(request, stream=True)
                try:
                    response_status = response.status_code
                    if response_status in {429, 500, 502, 503, 504} and attempt + 1 < attempts:
                        await asyncio.sleep(0.15 * (attempt + 1))
                        continue
                    if 300 <= response_status < 400:
                        raise ConnectorError(
                            "redirect_disallowed",
                            "The connected service attempted an HTTP redirect.",
                        )
                    if response_status >= 400:
                        retryable = response_status == 429 or response_status >= 500
                        raise ConnectorError(
                            f"upstream_http_{response_status}",
                            "The connected service rejected the request.",
                            retryable=retryable,
                        )
                    if response_status == 204:
                        return {}

                    content_length = response.headers.get("Content-Length")
                    if (
                        content_length
                        and content_length.isdigit()
                        and int(content_length) > max_response_bytes
                    ):
                        raise ConnectorError(
                            "response_too_large",
                            "The connected service returned an oversized response.",
                        )

                    response_body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(response_body) + len(chunk) > max_response_bytes:
                            raise ConnectorError(
                                "response_too_large",
                                "The connected service returned an oversized response.",
                            )
                        response_body.extend(chunk)
                    try:
                        return json.loads(bytes(response_body))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ConnectorError(
                            "invalid_json",
                            "The connected service returned invalid JSON.",
                        ) from exc
                finally:
                    await response.aclose()
            except ConnectorError:
                raise
            except httpx.TimeoutException as exc:
                if attempt + 1 < attempts:
                    await asyncio.sleep(0.15 * (attempt + 1))
                    continue
                raise ConnectorError(
                    "upstream_timeout",
                    "The connected service timed out.",
                    retryable=True,
                ) from exc
            except httpx.HTTPError as exc:
                if attempt + 1 < attempts:
                    await asyncio.sleep(0.15 * (attempt + 1))
                    continue
                raise ConnectorError(
                    "upstream_connection_error",
                    "The connected service could not be reached.",
                    retryable=True,
                ) from exc

        raise ConnectorError(
            "upstream_unavailable",
            "The connected service is unavailable.",
            retryable=True,
        )

    async def health_check(self) -> dict[str, Any]:
        data = await self._request_json("GET", self.health_path())
        if not isinstance(data, dict) or data.get("status") != "ready":
            raise ConnectorError("not_ready", "The connected service is not ready.")
        return {"status": "connected", "provider": self.provider}

    def health_path(self) -> str:
        return str(self.config.get("health_path", "/health/ready"))

    async def list_products(self, search: str | None = None) -> UrbanThreadsProductPage:
        raise NotImplementedError

    async def find_customers(self, search: str) -> list[NormalizedCustomer]:
        raise NotImplementedError

    async def find_orders(self, search: str) -> list[NormalizedOrder]:
        raise NotImplementedError

    async def get_order(self, order_id: str) -> NormalizedOrder:
        raise NotImplementedError

    async def list_shipments(self, search: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def create_lead(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    async def create_lead_activity(self, lead_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    async def find_suppliers(self, search: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def find_purchase_orders(self, search: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def create_invoice_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    async def approve_invoice_draft(
        self, draft_id: str, *, actor_user_id: str, review_note: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    async def reject_invoice_draft(self, draft_id: str, *, review_note: str) -> dict[str, Any]:
        raise NotImplementedError

    async def business_analytics(self, start: str, end: str) -> dict[str, Any]:
        raise NotImplementedError

    async def create_support_ticket(self, payload: SupportTicketCreate) -> SupportTicketResult:
        raise NotImplementedError

    async def request_order_verification(self, order_number: str, email: str) -> None:
        raise NotImplementedError

    async def verify_order_verification(
        self, order_number: str, email: str, code: str
    ) -> NormalizedOrder:
        raise NotImplementedError
