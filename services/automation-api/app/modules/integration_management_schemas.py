"""Safe public schemas for tenant integration management."""
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.integration_models import IntegrationConnection


class IntegrationCreateRequest(BaseModel):
    provider: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=2, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    config: dict[str, object] = Field(default_factory=dict)
    credentials: dict[str, str] = Field(default_factory=dict, max_length=20)

    @field_validator("provider")
    @classmethod
    def normalize_provider(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("credentials")
    @classmethod
    def validate_credentials(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not key.strip() or not secret or len(key) > 80 or len(secret) > 8192 for key, secret in value.items()):
            raise ValueError("Credential names and values must be non-empty and within size limits.")
        return value


class IntegrationCredentialsUpdate(BaseModel):
    credentials: dict[str, str] = Field(min_length=1, max_length=20)

    @field_validator("credentials")
    @classmethod
    def validate_credentials(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not key.strip() or not secret or len(key) > 80 or len(secret) > 8192 for key, secret in value.items()):
            raise ValueError("Credential names and values must be non-empty and within size limits.")
        return value


class IntegrationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    base_url: str | None = Field(default=None, min_length=8, max_length=500)
    config: dict[str, object] | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value is not None else None


class IntegrationRead(BaseModel):
    """Allow-listed response schema; never serialize credential ciphertext."""
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    provider: str
    name: str
    base_url: str
    status: str
    config_json: dict[str, object]
    version: int
    credentials_configured: bool
    last_connected_at: datetime | None
    last_checked_at: datetime | None
    last_error_code: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_connection(cls, connection: IntegrationConnection) -> "IntegrationRead":
        return cls(
            id=connection.id, organization_id=connection.organization_id,
            provider=connection.provider, name=connection.name,
            base_url=connection.base_url, status=connection.status,
            config_json=connection.config_json, version=connection.version,
            credentials_configured=connection.credentials_ciphertext is not None,
            last_connected_at=connection.last_connected_at,
            last_checked_at=connection.last_checked_at,
            last_error_code=connection.last_error_code,
            created_at=connection.created_at, updated_at=connection.updated_at,
        )


class IntegrationOperationResponse(BaseModel):
    integration: IntegrationRead
    message: str
