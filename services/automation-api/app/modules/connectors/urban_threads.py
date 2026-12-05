"""Urban Threads Django REST Framework adapter."""
from typing import Any
from urllib.parse import quote

from pydantic import ValidationError

from app.modules.connector_schemas import NormalizedCustomer, NormalizedOrder, SupportTicketCreate, SupportTicketResult
from app.modules.connectors.base import BaseHttpConnector, ConnectorError
from app.modules.integration_schemas import UrbanThreadsProductPage


class UrbanThreadsConnector(BaseHttpConnector):
    provider = "urban_threads"

    def _auth_headers(self) -> dict[str, str]:
        token = self.credentials.get("service_token")
        if not token:
            raise ConnectorError("credentials_missing", "Urban Threads service credentials are not configured.")
        return {"X-Service-Token": token}

    async def list_products(self, search: str | None = None) -> UrbanThreadsProductPage:
        data = await self._request_json(
            "GET", "/api/v1/products/", params={"search": search} if search else None
        )
        try:
            return UrbanThreadsProductPage.model_validate(data)
        except (ValidationError, ValueError) as exc:
            raise ConnectorError("product_contract_invalid", "Urban Threads returned an invalid product catalog.") from exc

    async def find_customers(self, search: str) -> list[NormalizedCustomer]:
        data = await self._request_json("GET", "/api/v1/customers/", params={"search": search})
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ConnectorError("customer_contract_invalid", "Urban Threads returned an invalid customer response.")
        normalized: list[NormalizedCustomer] = []
        for item in data["results"]:
            try:
                normalized.append(NormalizedCustomer(
                    external_id=str(item["id"]), email=str(item["email"]),
                    first_name=str(item.get("first_name", "")),
                    last_name=str(item.get("last_name", "")),
                ))
            except (KeyError, TypeError, ValidationError) as exc:
                raise ConnectorError("customer_contract_invalid", "Urban Threads returned an invalid customer record.") from exc
        return normalized

    async def get_order(self, order_id: str) -> NormalizedOrder:
        if not order_id or len(order_id) > 100:
            raise ConnectorError("invalid_order_id", "The order identifier is invalid.")
        data = await self._request_json("GET", f"/api/v1/orders/{quote(order_id, safe='')}/")
        try:
            customer = data.get("customer") or {}
            return NormalizedOrder(
                external_id=str(data["id"]), order_number=str(data["order_number"]),
                status=str(data["status"]), currency=str(data["currency"]),
                total=data["total"], customer_id=str(customer.get("id")) if customer.get("id") else None,
                customer_email=customer.get("email"), items=data.get("items") or [],
            )
        except (KeyError, TypeError, ValidationError) as exc:
            raise ConnectorError("order_contract_invalid", "Urban Threads returned an invalid order record.") from exc

    async def create_support_ticket(self, payload: SupportTicketCreate) -> SupportTicketResult:
        data: Any = await self._request_json(
            "POST", "/api/v1/tickets/",
            json_body={
                "customer": payload.customer_id,
                "subject": payload.subject,
                "description": payload.description,
            },
        )
        try:
            return SupportTicketResult(external_id=str(data["id"]), status=str(data["status"]))
        except (KeyError, TypeError, ValidationError) as exc:
            raise ConnectorError("ticket_contract_invalid", "Urban Threads returned an invalid support ticket response.") from exc
