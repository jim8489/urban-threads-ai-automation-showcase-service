"""Validated API contracts for integration health and operations alerts."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class IntegrationHealthCheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    integration_id: UUID
    status: str
    duration_ms: int
    error_code: str | None
    checked_at: datetime
    created_at: datetime


class OperationsAlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    fingerprint: str
    category: str
    severity: str
    title: str
    message: str
    status: str
    source_type: str
    source_id: str | None
    occurrence_count: int
    first_seen_at: datetime
    last_seen_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by_user_id: UUID | None
    resolved_at: datetime | None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
