"""Webhook management and event response schemas."""
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class InboundEndpointCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    provider: str = Field(min_length=2, max_length=60)


class OutboundSubscriptionCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    target_url: str = Field(min_length=8, max_length=500)
    event_types: list[str] = Field(min_length=1, max_length=50)


class InboundEndpointRead(BaseModel):
    id: UUID
    organization_id: UUID
    name: str
    provider: str
    status: str
    version: int
    created_at: datetime


class OutboundSubscriptionRead(BaseModel):
    id: UUID
    organization_id: UUID
    name: str
    target_url: str
    event_types: list[str]
    status: str
    version: int
    created_at: datetime


class InboundEndpointCreated(BaseModel):
    endpoint: InboundEndpointRead
    signing_secret: str
    signing_header: str = "X-Webhook-Signature"
    timestamp_header: str = "X-Webhook-Timestamp"
    event_id_header: str = "X-Webhook-Event-Id"
    event_type_header: str = "X-Webhook-Event-Type"
    message: str


class OutboundSubscriptionCreated(BaseModel):
    subscription: OutboundSubscriptionRead
    signing_secret: str
    signature_header: str = "X-Webhook-Signature"
    timestamp_header: str = "X-Webhook-Timestamp"
    message: str


class WebhookEventRead(BaseModel):
    id: UUID
    endpoint_id: UUID
    provider_event_id: str
    event_type: str
    payload_json: dict[str, Any]
    status: str
    attempt_count: int
    last_error_code: str | None
    received_at: datetime
    next_attempt_at: datetime
    processed_at: datetime | None


class WebhookDeliveryRead(BaseModel):
    id: UUID
    subscription_id: UUID
    event_id: str
    event_type: str
    status: str
    attempt_count: int
    last_status_code: int | None
    last_error_code: str | None
    delivered_at: datetime | None
    created_at: datetime
