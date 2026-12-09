"""M8 API boundaries. All external text and JSON are size-limited and validated."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class LeadCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    phone: str | None = Field(default=None, max_length=40)
    company: str | None = Field(default=None, max_length=160)
    source: str = Field(default="console", min_length=2, max_length=60)
    consent_to_contact: bool

    @field_validator("full_name", "source")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return " ".join(value.split())


class LeadRead(BaseModel):
    id: UUID
    email: str
    full_name: str
    phone: str | None
    company: str | None
    source: str
    consent_at: datetime
    sync_status: str
    external_lead_id: str | None
    sync_attempts: int
    last_sync_error: str | None
    created_at: datetime


class DocumentRead(BaseModel):
    id: UUID
    filename: str
    content_type: str
    sha256: str
    extracted_fields: dict[str, Any]
    validation_issues: list[str]
    status: str
    error_code: str | None
    erp_invoice_draft_id: str | None
    created_at: datetime
    updated_at: datetime


class WorkflowDefinitionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    slug: str
    name: str
    version: int
    trigger_event: str
    is_active: bool
    steps_json: list[dict[str, Any]]


class WorkflowRunCreate(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=128)
    event_payload: dict[str, Any] = Field(max_length=40)


class WorkflowRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    definition_id: UUID
    status: str
    attempt_count: int
    last_error_code: str | None
    event_payload: dict[str, Any]
    result_json: dict[str, Any] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AgentOrderInvestigationCreate(BaseModel):
    order_number: str = Field(min_length=5, max_length=32)

    @field_validator("order_number")
    @classmethod
    def normalize_order_number(cls, value: str) -> str:
        return value.strip().upper()


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    agent_type: str
    status: str
    input_json: dict[str, Any]
    result_json: dict[str, Any] | None
    budget_json: dict[str, Any]
    step_count: int
    error_code: str | None
    started_at: datetime
    finished_at: datetime | None


class AnalyticsSummaryRead(BaseModel):
    organization_id: UUID
    period_start: datetime
    period_end: datetime
    generated_at: datetime
    automation: dict[str, int]
    business: dict[str, Any] | None
    integration: dict[str, Any]
    provenance: list[str]
