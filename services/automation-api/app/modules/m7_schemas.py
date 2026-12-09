"""Typed M7 Console/support API contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConversationAssignmentUpdate(BaseModel):
    assignee_user_id: UUID


class ConversationAssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    conversation_id: UUID
    assigned_user_id: UUID
    assigned_by_user_id: UUID
    created_at: datetime
    updated_at: datetime


class ConversationPrivateNoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=4000)

    @field_validator("body")
    @classmethod
    def normalize_body(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("A private note cannot be empty.")
        return normalized


class ConversationPrivateNoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    conversation_id: UUID
    author_user_id: UUID
    body: str
    created_at: datetime


class ConsoleSummaryRead(BaseModel):
    organization_id: UUID
    conversations_total: int
    conversations_open: int
    conversations_handed_off: int
    knowledge_sources: int
    integrations_total: int
    integrations_connected: int
    pending_approvals: int
    failed_webhook_deliveries: int
    generated_at: datetime


class ConsoleMemberRead(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    display_name: str
    role: str
    status: str


class SupportHandoffTicketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    conversation_id: UUID
    created_from_message_id: UUID | None
    status: str
    reason: str
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
