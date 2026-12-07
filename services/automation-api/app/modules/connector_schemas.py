"""Normalized data contracts shared by all commerce connectors."""
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ConnectorModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class NormalizedCustomer(ConnectorModel):
    external_id: str
    email: str
    first_name: str = ""
    last_name: str = ""


class NormalizedOrder(ConnectorModel):
    external_id: str
    order_number: str
    status: str
    currency: str = Field(min_length=3, max_length=3)
    total: Decimal = Field(ge=0)
    customer_id: str | None = None
    customer_email: str | None = None
    tracking_reference: str | None = None
    items: list[dict[str, Any]] = Field(default_factory=list)
    payment_status: str | None = None
    subtotal: Decimal | None = Field(default=None, ge=0)
    shipping_fee: Decimal | None = Field(default=None, ge=0)
    shipping_city: str | None = None


class SupportTicketCreate(ConnectorModel):
    customer_id: str = Field(min_length=1, max_length=80)
    subject: str = Field(min_length=3, max_length=180)
    description: str = Field(min_length=3, max_length=10000)


def normalized_verified_order(data: dict[str, Any], email: str) -> NormalizedOrder:
    """Parse the minimal public response returned only after OTP verification."""
    return NormalizedOrder(
        external_id=str(data["order_number"]),
        order_number=str(data["order_number"]),
        status=str(data["status"]),
        currency=str(data["currency"]),
        total=data["total"],
        customer_id=None,
        customer_email=email,
        items=data.get("items") or [],
        payment_status=data.get("payment_status"),
        subtotal=data.get("subtotal"),
        shipping_fee=data.get("shipping_fee"),
        shipping_city=data.get("shipping_city"),
        tracking_reference=data.get("tracking_reference"),
    )


class SupportTicketResult(ConnectorModel):
    external_id: str
    status: str


class ConnectorHealth(ConnectorModel):
    status: str
    provider: str
    checked_at: str
