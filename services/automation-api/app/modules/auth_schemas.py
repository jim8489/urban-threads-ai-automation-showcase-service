
from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)


class RegistrationRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    display_name: str = Field(min_length=2, max_length=120)
    organization_name: str = Field(min_length=2, max_length=160)

    @field_validator("display_name", "organization_name")
    @classmethod
    def validate_nonblank(cls, value: str) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError("This field cannot be blank.")

        return normalized


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class EmailActionRequest(BaseModel):
    email: EmailStr


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)


class PasswordResetRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)


class RegistrationResponse(BaseModel):
    message: str


class EmailActionResponse(BaseModel):
    message: str


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    display_name: str
    is_active: bool
    email_verified_at: datetime | None


class OrganizationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str


class MembershipRead(BaseModel):
    id: UUID
    role: str
    status: str
    organization: OrganizationSummary


class AuthResponse(BaseModel):
    user: UserRead
    memberships: list[MembershipRead]
    csrf_token: str


class MeResponse(BaseModel):
    user: UserRead
    memberships: list[MembershipRead]


class CsrfResponse(BaseModel):
    csrf_token: str
