"""Urban Threads Django REST Framework adapter."""

from typing import Any
from urllib.parse import quote

from pydantic import ValidationError

from app.modules.connector_schemas import (
    NormalizedCustomer,
    NormalizedOrder,
    SupportTicketCreate,
    SupportTicketResult,
    normalized_verified_order,
)
from app.modules.connectors.base import BaseHttpConnector, ConnectorError
from app.modules.integration_schemas import UrbanThreadsProductPage


class UrbanThreadsConnector(BaseHttpConnector):
    provider = "urban_threads"

    def _auth_headers(self) -> dict[str, str]:
        token = self.credentials.get("service_token")
        if not token:
            raise ConnectorError(
                "credentials_missing", "Urban Threads service credentials are not configured."
            )
        return {"X-Service-Token": token}

    async def list_products(self, search: str | None = None) -> UrbanThreadsProductPage:
        data = await self._request_json(
            "GET", "/api/v1/products/", params={"search": search} if search else None
        )
        try:
            return UrbanThreadsProductPage.model_validate(data)
        except (ValidationError, ValueError) as exc:
            raise ConnectorError(
                "product_contract_invalid", "Urban Threads returned an invalid product catalog."
            ) from exc

    async def find_orders(self, search: str) -> list[NormalizedOrder]:
        if not search or len(search) > 100:
            raise ConnectorError("invalid_order_search", "The order search is invalid.")
        data = await self._request_json("GET", "/api/v1/orders/", params={"search": search})
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise ConnectorError(
                "order_contract_invalid", "Urban Threads returned an invalid order search response."
            )
        normalized: list[NormalizedOrder] = []
        for item in results:
            if not isinstance(item, dict):
                raise ConnectorError(
                    "order_contract_invalid", "Urban Threads returned an invalid order record."
                )
            customer = item.get("customer") or {}
            if not isinstance(customer, dict):
                customer = {}
            try:
                normalized.append(
                    NormalizedOrder(
                        external_id=str(item["id"]),
                        order_number=str(item["order_number"]),
                        status=str(item["status"]),
                        currency=str(item["currency"]),
                        total=item["total"],
                        customer_id=str(customer.get("id")) if customer.get("id") else None,
                        customer_email=customer.get("email"),
                        items=item.get("items") or [],
                        tracking_reference=item.get("tracking_reference"),
                    )
                )
            except (KeyError, TypeError, ValidationError) as exc:
                raise ConnectorError(
                    "order_contract_invalid", "Urban Threads returned an invalid order record."
                ) from exc
        return normalized

    async def list_shipments(self, search: str) -> list[dict[str, Any]]:
        data = await self._request_json(
            "GET",
            "/api/v1/shipping/shipments/",
            params={"search": search[:100]} if search else None,
        )
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list) or any(not isinstance(item, dict) for item in results):
            raise ConnectorError(
                "shipment_contract_invalid", "Urban Threads returned invalid shipment data."
            )
        return results

    async def find_customers(self, search: str) -> list[NormalizedCustomer]:
        data = await self._request_json("GET", "/api/v1/customers/", params={"search": search})
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ConnectorError(
                "customer_contract_invalid", "Urban Threads returned an invalid customer response."
            )
        normalized: list[NormalizedCustomer] = []
        for item in data["results"]:
            try:
                normalized.append(
                    NormalizedCustomer(
                        external_id=str(item["id"]),
                        email=str(item["email"]),
                        first_name=str(item.get("first_name", "")),
                        last_name=str(item.get("last_name", "")),
                    )
                )
            except (KeyError, TypeError, ValidationError) as exc:
                raise ConnectorError(
                    "customer_contract_invalid",
                    "Urban Threads returned an invalid customer record.",
                ) from exc
        return normalized

    async def get_order(self, order_id: str) -> NormalizedOrder:
        if not order_id or len(order_id) > 100:
            raise ConnectorError("invalid_order_id", "The order identifier is invalid.")
        data = await self._request_json("GET", f"/api/v1/orders/{quote(order_id, safe='')}/")
        try:
            customer = data.get("customer") or {}
            return NormalizedOrder(
                external_id=str(data["id"]),
                order_number=str(data["order_number"]),
                status=str(data["status"]),
                currency=str(data["currency"]),
                total=data["total"],
                customer_id=str(customer.get("id")) if customer.get("id") else None,
                customer_email=customer.get("email"),
                items=data.get("items") or [],
                tracking_reference=data.get("tracking_reference"),
            )
        except (KeyError, TypeError, ValidationError) as exc:
            raise ConnectorError(
                "order_contract_invalid", "Urban Threads returned an invalid order record."
            ) from exc

    async def request_order_verification(self, order_number: str, email: str) -> None:
        await self._request_json(
            "POST",
            "/api/v1/store/orders/verification/request/",
            json_body={"order_number": order_number, "email": email},
        )

    async def verify_order_verification(
        self, order_number: str, email: str, code: str
    ) -> NormalizedOrder:
        data = await self._request_json(
            "POST",
            "/api/v1/store/orders/verification/confirm/",
            json_body={"order_number": order_number, "email": email, "code": code},
        )
        try:
            return normalized_verified_order(data, email)
        except (KeyError, TypeError, ValueError) as exc:
            raise ConnectorError(
                "verified_order_contract_invalid",
                "Urban Threads returned an invalid verified order response.",
            ) from exc

    async def create_lead(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = await self._request_json("POST", "/api/v1/crm/leads/", json_body=payload)
        if not isinstance(data, dict) or not data.get("id"):
            raise ConnectorError(
                "lead_contract_invalid", "Urban Threads returned an invalid CRM lead response."
            )
        return data

    async def create_lead_activity(self, lead_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = await self._request_json(
            "POST", f"/api/v1/crm/leads/{quote(lead_id, safe='')}/activities/", json_body=payload
        )
        if not isinstance(data, dict) or not data.get("id"):
            raise ConnectorError(
                "lead_activity_contract_invalid",
                "Urban Threads returned an invalid CRM activity response.",
            )
        return data

    async def find_suppliers(self, search: str) -> list[dict[str, Any]]:
        data = await self._request_json(
            "GET", "/api/v1/erp/suppliers/", params={"search": search[:100]}
        )
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise ConnectorError(
                "supplier_contract_invalid", "Urban Threads returned invalid supplier data."
            )
        return [item for item in results if isinstance(item, dict)]

    async def find_purchase_orders(self, search: str) -> list[dict[str, Any]]:
        data = await self._request_json(
            "GET", "/api/v1/erp/purchase-orders/", params={"search": search[:100]}
        )
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise ConnectorError(
                "purchase_order_contract_invalid",
                "Urban Threads returned invalid purchase-order data.",
            )
        return [item for item in results if isinstance(item, dict)]

    async def create_invoice_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = await self._request_json(
            "POST",
            "/api/v1/erp/invoice-drafts/",
            json_body=payload,
            idempotency_key=str(payload.get("source_document_sha256", ""))[:128],
        )
        if not isinstance(data, dict) or not data.get("id") or data.get("status") != "draft":
            raise ConnectorError(
                "invoice_draft_contract_invalid",
                "Urban Threads did not create a valid invoice draft.",
            )
        return data

    async def approve_invoice_draft(
        self, draft_id: str, *, actor_user_id: str, review_note: str
    ) -> dict[str, Any]:
        data = await self._request_json(
            "POST",
            f"/api/v1/erp/invoice-drafts/{quote(draft_id, safe='')}/approve/",
            json_body={"actor_user_id": actor_user_id, "review_note": review_note},
            idempotency_key=f"approve:{draft_id}",
        )
        if not isinstance(data, dict) or data.get("status") != "approved":
            raise ConnectorError(
                "invoice_approval_contract_invalid",
                "Urban Threads did not confirm the invoice approval.",
            )
        return data

    async def reject_invoice_draft(self, draft_id: str, *, review_note: str) -> dict[str, Any]:
        data = await self._request_json(
            "POST",
            f"/api/v1/erp/invoice-drafts/{quote(draft_id, safe='')}/reject/",
            json_body={"review_note": review_note},
            idempotency_key=f"reject:{draft_id}",
        )
        if not isinstance(data, dict) or data.get("status") != "rejected":
            raise ConnectorError(
                "invoice_rejection_contract_invalid",
                "Urban Threads did not confirm the invoice rejection.",
            )
        return data

    async def business_analytics(self, start: str, end: str) -> dict[str, Any]:
        data = await self._request_json(
            "GET", "/api/v1/analytics/summary/", params={"start": start[:40], "end": end[:40]}
        )
        if not isinstance(data, dict):
            raise ConnectorError(
                "analytics_contract_invalid",
                "Urban Threads returned an invalid analytics response.",
            )
        return data

    async def create_support_ticket(self, payload: SupportTicketCreate) -> SupportTicketResult:
        data: Any = await self._request_json(
            "POST",
            "/api/v1/tickets/",
            json_body={
                "customer": payload.customer_id,
                "subject": payload.subject,
                "description": payload.description,
            },
        )
        try:
            return SupportTicketResult(external_id=str(data["id"]), status=str(data["status"]))
        except (KeyError, TypeError, ValidationError) as exc:
            raise ConnectorError(
                "ticket_contract_invalid",
                "Urban Threads returned an invalid support ticket response.",
            ) from exc
