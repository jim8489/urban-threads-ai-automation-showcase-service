"""Validated API contracts for AI support, knowledge and the public widget."""
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AISettingsRead(BaseModel):
    id: UUID
    organization_id: UUID
    integration_id: UUID | None
    is_enabled: bool
    assistant_name: str
    welcome_message: str
    system_instructions: str
    updated_at: datetime


class AISettingsUpdate(BaseModel):
    integration_id: UUID | None = None
    is_enabled: bool = True
    assistant_name: str = Field(default="Urban Threads Assistant", min_length=1, max_length=80)
    welcome_message: str = Field(default="Hi! How can I help you today?", min_length=1, max_length=500)
    system_instructions: str = Field(default="", max_length=4000)

    @field_validator("assistant_name", "welcome_message", "system_instructions")
    @classmethod
    def trim_text(cls, value: str) -> str:
        return value.strip()


class KnowledgeDocumentCreate(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    content: str = Field(min_length=20, max_length=100000)

    @field_validator("title", "content")
    @classmethod
    def trim_text(cls, value: str) -> str:
        return value.strip()


class KnowledgeDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    content_sha256: str
    chunk_count: int
    source_filename: str | None = None
    source_content_type: str | None = None
    processing_status: str = "indexed"
    archived_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    source_filename: str | None = None
    source_content_type: str | None = None
    archived_at: datetime | None = None


class WidgetInstallationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    allowed_origins: list[str] = Field(min_length=1, max_length=20)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return " ".join(value.split())


class WidgetInstallationRead(BaseModel):
    id: UUID
    name: str
    key_hint: str
    allowed_origins: list[str]
    is_active: bool
    created_at: datetime
    last_used_at: datetime | None


class WidgetInstallationCreated(WidgetInstallationRead):
    public_key: str
    message: str


class WidgetSessionRead(BaseModel):
    conversation_id: UUID
    visitor_token: str
    welcome_message: str
    assistant_name: str


class WidgetMessageCreate(BaseModel):
    client_message_id: UUID
    message: str = Field(min_length=1, max_length=8000)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Message cannot be empty.")
        return normalized


class WidgetMessageRead(BaseModel):
    message_id: UUID
    conversation_id: UUID
    role: str
    content: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    conversation_status: str
    handed_off: bool = False
    duplicate: bool = False


class WidgetHistoryRead(BaseModel):
    conversation_id: UUID
    conversation_status: str
    messages: list[WidgetMessageRead]


class AIConversationRead(BaseModel):
    id: UUID
    organization_id: UUID
    widget_id: UUID | None
    channel: str
    status: str
    handoff_reason: str | None
    created_at: datetime
    updated_at: datetime
    last_message_at: datetime
    message_count: int


class AIMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    role: str
    content: str
    intent: str | None
    citations_json: list[dict[str, Any]]
    created_at: datetime


class AIActionApprovalRead(BaseModel):
    id: UUID
    conversation_id: UUID
    action_type: str
    status: str
    action_payload: dict[str, Any]
    result_json: dict[str, Any] | None
    last_error_code: str | None
    reviewed_by_user_id: UUID | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AIActionRejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


class AIStaffReplyCreate(BaseModel):
    message: str = Field(min_length=1, max_length=8000)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Message cannot be empty.")
        return normalized
