
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field
from typing import Literal

InvitationRole = Literal["admin", "manager", "agent", "analyst"]
MembershipStatus = Literal["active", "suspended"]


class OrganizationMemberUserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    display_name: str
    email_verified_at: datetime | None


class OrganizationMemberRead(BaseModel):
    membership_id: UUID
    role: str
    status: str
    created_at: datetime
    user: OrganizationMemberUserRead


class InvitationCreateRequest(BaseModel):
    email: EmailStr
    role: InvitationRole


class InvitationCreateResponse(BaseModel):
    id: UUID
    email: EmailStr
    role: InvitationRole
    expires_at: datetime
    message: str


class InvitationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    role: InvitationRole
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime

class InvitationAcceptRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)


class InvitationActionResponse(BaseModel):
    message: str
    organization_id: UUID | None = None


class MembershipUpdateRequest(BaseModel):
    role: InvitationRole | None = None
    status: MembershipStatus | None = None


class MembershipActionResponse(BaseModel):
    message: str
    membership_id: UUID
    role: str
    status: str
