"""Generic REST connector using the platform's published commerce contract.

Any technology stack can integrate by implementing the documented HTTP/JSON
contract. Provider-specific adapters can be added without changing callers.
"""
import json
import time
from typing import Any
from urllib.parse import quote

import httpx

from pydantic import ValidationError

from app.modules.connector_schemas import NormalizedCustomer, NormalizedOrder, SupportTicketCreate, SupportTicketResult, normalized_verified_order
from app.modules.connectors.base import BaseHttpConnector, ConnectorError
from app.modules.integration_schemas import UrbanThreadsProductPage
from app.modules.integration_service import validate_base_url


_DEFAULT_PATHS = {
    "health": "/health/ready", "products": "/api/v1/products/",
    "customers": "/api/v1/customers/", "orders": "/api/v1/orders/",
    "tickets": "/api/v1/tickets/",
    "order_verification_request": "/api/v1/store/orders/verification/request/",
    "order_verification_confirm": "/api/v1/store/orders/verification/confirm/",
}


class CustomRestConnector(BaseHttpConnector):
    provider = "custom_rest"

    def __init__(self, connection: Any, credentials: dict[str, str], *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(connection, credentials, transport=transport)
        self._oauth_access_token: str | None = None
        self._oauth_expires_at = 0.0

    def _path(self, key: str) -> str:
        paths = self.config.get("paths", {})
        value = paths.get(key, _DEFAULT_PATHS[key]) if isinstance(paths, dict) else _DEFAULT_PATHS[key]
        if not isinstance(value, str):
            raise ConnectorError("invalid_config", "The custom REST endpoint configuration is invalid.")
        return self._validate_path(value)

    def health_path(self) -> str:
        return self._path("health")

    def _auth_headers(self) -> dict[str, str]:
        mode = self.config.get("auth_mode", "bearer")
        if mode == "none" or mode == "oauth2_client_credentials":
            return {}
        if mode == "bearer":
            token = self.credentials.get("token")
            if not token:
                raise ConnectorError("credentials_missing", "The REST bearer token is not configured.")
            return {"Authorization": f"Bearer {token}"}
        if mode == "api_key_header":
            api_key = self.credentials.get("api_key")
            header = self.config.get("auth_header_name", "X-API-Key")
            if not api_key or not isinstance(header, str) or not header.replace("-", "").isalnum():
                raise ConnectorError("credentials_missing", "The REST API key configuration is invalid.")
            if (
                header.lower() in {
                    "host", "content-length", "connection", "authorization",
                    "cookie", "set-cookie", "proxy-authorization",
                    "transfer-encoding", "forwarded", "expect", "upgrade",
                    "te", "trailer", "keep-alive",
                }
                or header.lower().startswith(("proxy-", "x-forwarded-"))
            ):
                raise ConnectorError("invalid_config", "The configured API key header is not permitted.")
            return {header: api_key}
        raise ConnectorError("invalid_config", "Unsupported REST authentication mode.")

    async def _request_headers(self) -> dict[str, str]:
        mode = self.config.get("auth_mode", "bearer")
        if mode != "oauth2_client_credentials":
            return self._auth_headers()
        if self._oauth_access_token and time.monotonic() < self._oauth_expires_at:
            return {"Authorization": f"Bearer {self._oauth_access_token}"}
        token_url = self.config.get("token_url")
        client_id = self.config.get("client_id")
        client_secret = self.credentials.get("client_secret")
        scope = self.config.get("scope")
        if not isinstance(token_url, str) or not isinstance(client_id, str) or not client_secret:
            raise ConnectorError("oauth_configuration_invalid", "OAuth client credentials are not configured.")
        try:
            validate_base_url(token_url, allow_path=True)
        except Exception as exc:
            raise ConnectorError("oauth_configuration_invalid", "The OAuth token endpoint is not approved.") from exc
        form = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}
        if isinstance(scope, str) and scope.strip():
            form["scope"] = scope.strip()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(8.0, connect=3.0), follow_redirects=False,
                trust_env=False, transport=self._transport,
            ) as token_client:
                token_request = token_client.build_request(
                    "POST", token_url, data=form,
                    headers={"Accept": "application/json"},
                )
                response = await token_client.send(token_request, stream=True)
                try:
                    if 300 <= response.status_code < 400:
                        raise ConnectorError(
                            "oauth_redirect_disallowed",
                            "The OAuth provider attempted an HTTP redirect.",
                        )
                    if response.status_code >= 400:
                        raise ConnectorError(
                            "oauth_token_request_failed",
                            "The OAuth provider rejected client authentication.",
                            retryable=response.status_code == 429 or response.status_code >= 500,
                        )
                    content_length = response.headers.get("Content-Length")
                    if content_length and content_length.isdigit() and int(content_length) > 65536:
                        raise ConnectorError(
                            "oauth_response_too_large",
                            "The OAuth provider returned an oversized response.",
                        )
                    response_body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(response_body) + len(chunk) > 65536:
                            raise ConnectorError(
                                "oauth_response_too_large",
                                "The OAuth provider returned an oversized response.",
                            )
                        response_body.extend(chunk)
                    try:
                        token_data = json.loads(bytes(response_body))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ConnectorError(
                            "oauth_response_invalid", "The OAuth provider returned invalid JSON."
                        ) from exc
                finally:
                    await response.aclose()
        except ConnectorError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise ConnectorError(
                "oauth_provider_unavailable",
                "The OAuth provider could not be reached.",
                retryable=True,
            ) from exc
        token = token_data.get("access_token") if isinstance(token_data, dict) else None
        token_type = token_data.get("token_type", "Bearer") if isinstance(token_data, dict) else ""
        expires = token_data.get("expires_in", 300) if isinstance(token_data, dict) else 0
        if not isinstance(token, str) or not token or str(token_type).lower() != "bearer":
            raise ConnectorError("oauth_token_invalid", "The OAuth provider returned an invalid access token.")
        try:
            expires_seconds = int(expires)
        except (TypeError, ValueError):
            expires_seconds = 300
        self._oauth_access_token = token
        self._oauth_expires_at = time.monotonic() + max(1, min(expires_seconds - 30, 86400))
        return {"Authorization": f"Bearer {token}"}

    async def list_products(self, search: str | None = None) -> UrbanThreadsProductPage:
        data = await self._request_json("GET", self._path("products"), params={"search": search} if search else None)
        try:
            return UrbanThreadsProductPage.model_validate(data)
        except (ValidationError, ValueError) as exc:
            raise ConnectorError("product_contract_invalid", "The connected REST API returned an invalid product catalog.") from exc

    async def find_customers(self, search: str) -> list[NormalizedCustomer]:
        data = await self._request_json("GET", self._path("customers"), params={"search": search})
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise ConnectorError("customer_contract_invalid", "The connected REST API returned an invalid customer response.")
        try:
            return [NormalizedCustomer(
                external_id=str(item["id"]), email=str(item["email"]),
                first_name=str(item.get("first_name", "")), last_name=str(item.get("last_name", "")),
            ) for item in results]
        except (KeyError, TypeError, ValidationError) as exc:
            raise ConnectorError("customer_contract_invalid", "The connected REST API returned an invalid customer record.") from exc

    async def find_orders(self, search: str) -> list[NormalizedOrder]:
        if not search or len(search) > 100:
            raise ConnectorError("invalid_order_search", "The order search is invalid.")
        data = await self._request_json(
            "GET", self._path("orders"), params={"search": search}
        )
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise ConnectorError("order_contract_invalid", "The connected REST API returned an invalid order search response.")
        normalized: list[NormalizedOrder] = []
        for item in results:
            if not isinstance(item, dict):
                raise ConnectorError("order_contract_invalid", "The connected REST API returned an invalid order record.")
            customer = item.get("customer") or {}
            if not isinstance(customer, dict):
                customer = {}
            try:
                normalized.append(NormalizedOrder(
                    external_id=str(item["id"]), order_number=str(item["order_number"]),
                    status=str(item["status"]), currency=str(item["currency"]),
                    total=item["total"],
                    customer_id=str(customer.get("id")) if customer.get("id") else None,
                    customer_email=customer.get("email"),
                    items=item.get("items") or [],
                    tracking_reference=item.get("tracking_reference"),
                ))
            except (KeyError, TypeError, ValidationError) as exc:
                raise ConnectorError("order_contract_invalid", "The connected REST API returned an invalid order record.") from exc
        return normalized

    async def get_order(self, order_id: str) -> NormalizedOrder:
        if not order_id or len(order_id) > 100:
            raise ConnectorError("invalid_order_id", "The order identifier is invalid.")
        data: Any = await self._request_json("GET", f"{self._path('orders').rstrip('/')}/{quote(order_id, safe='')}/")
        try:
            customer = data.get("customer") or {}
            return NormalizedOrder(
                external_id=str(data["id"]), order_number=str(data["order_number"]),
                status=str(data["status"]), currency=str(data["currency"]), total=data["total"],
                customer_id=str(customer.get("id")) if customer.get("id") else None,
                customer_email=customer.get("email"), items=data.get("items") or [],
                tracking_reference=data.get("tracking_reference"),
            )
        except (KeyError, TypeError, ValidationError) as exc:
            raise ConnectorError("order_contract_invalid", "The connected REST API returned an invalid order record.") from exc

    async def request_order_verification(self, order_number: str, email: str) -> None:
        await self._request_json(
            "POST", self._path("order_verification_request"),
            json_body={"order_number": order_number, "email": email},
        )

    async def verify_order_verification(
        self, order_number: str, email: str, code: str
    ) -> NormalizedOrder:
        data = await self._request_json(
            "POST", self._path("order_verification_confirm"),
            json_body={"order_number": order_number, "email": email, "code": code},
        )
        try:
            return normalized_verified_order(data, email)
        except (KeyError, TypeError, ValueError) as exc:
            raise ConnectorError(
                "verified_order_contract_invalid",
                "The connected REST API returned an invalid verified order response.",
            ) from exc

    async def create_support_ticket(self, payload: SupportTicketCreate) -> SupportTicketResult:
        data: Any = await self._request_json("POST", self._path("tickets"), json_body={
            "customer": payload.customer_id, "subject": payload.subject,
            "description": payload.description,
        })
        try:
            return SupportTicketResult(external_id=str(data["id"]), status=str(data["status"]))
        except (KeyError, TypeError, ValidationError) as exc:
            raise ConnectorError("ticket_contract_invalid", "The connected REST API returned an invalid ticket response.") from exc
