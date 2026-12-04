from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class IntegrationResponse(BaseModel):
    """Base schema for external API responses."""

    model_config = ConfigDict(extra="ignore")


class UrbanThreadsCategory(IntegrationResponse):
    id: int
    name: str
    slug: str
    description: str = ""


class UrbanThreadsInventory(IntegrationResponse):
    available_quantity: int = Field(ge=0)
    in_stock: bool


class UrbanThreadsProduct(IntegrationResponse):
    id: UUID
    sku: str
    slug: str
    name: str
    description: str = ""
    price: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    status: str
    image_url: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)
    category: UrbanThreadsCategory
    inventory: UrbanThreadsInventory | None = None


class UrbanThreadsProductPage(IntegrationResponse):
    """Django REST Framework paginated product response."""

    count: int = Field(ge=0)
    next: str | None = None
    previous: str | None = None
    results: list[UrbanThreadsProduct]


class UpstreamReadiness(IntegrationResponse):
    status: str
    checks: dict[str, str] = Field(default_factory=dict)


class IntegrationStatus(IntegrationResponse):
    status: str
    service: str
