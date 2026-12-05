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
    items: list[dict[str, Any]] = Field(default_factory=list)


class SupportTicketCreate(ConnectorModel):
    customer_id: str = Field(min_length=1, max_length=80)
    subject: str = Field(min_length=3, max_length=180)
    description: str = Field(min_length=3, max_length=10000)


class SupportTicketResult(ConnectorModel):
    external_id: str
    status: str


class ConnectorHealth(ConnectorModel):
    status: str
    provider: str
    checked_at: str
