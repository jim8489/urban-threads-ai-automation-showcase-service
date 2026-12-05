
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import (
    CurrentIdentity,
    CsrfProtectedIdentity,
    DatabaseSession,
)
from app.core.config import settings
from app.core.security import generate_token, hash_token
from app.modules.audit_service import record_audit_event
from app.modules.auth_rate_limit_service import (
    AuthRateLimitExceeded,
    enforce_fixed_window_rate_limit,
)
from app.modules.email_service import (
    EmailDeliveryError,
    send_auth_email,
)
from app.modules.identity_models import (
    OrganizationInvitation,
    OrganizationMembership,
    User,
)
from app.modules.membership_schemas import (
    InvitationAcceptRequest,
    InvitationActionResponse,
    InvitationCreateRequest,
    InvitationCreateResponse,
    InvitationRead,
    MembershipActionResponse,
    MembershipUpdateRequest,
    OrganizationMemberRead,
    OrganizationMemberUserRead,
)
from app.modules.membership_service import (
    can_administer,
    can_invite_role,
    can_manage_member,
    can_read,
    get_active_membership,
)
from app.modules.models import Organization


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1",
    tags=["organization membership"],
)


def ensure_allowed_origin(request: Request) -> None:
    """Reject browser requests from origins outside the configured allowlist."""

    origin = request.headers.get("Origin")

    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )


def normalize_email(email: str) -> str:
    """Normalize email addresses for case-insensitive comparison."""

    return email.strip().lower()


async def get_organization_actor(
    session: DatabaseSession,
    user_id: UUID,
    organization_id: UUID,
    *,
    lock_organization: bool = False,
) -> tuple[Organization, OrganizationMembership]:
    """Load an organization and verify the caller has active membership."""

    statement = select(Organization).where(
        Organization.id == organization_id,
    )

    if lock_organization:
        statement = statement.with_for_update()

    organization = await session.scalar(statement)

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    actor_membership = await get_active_membership(
        session,
        user_id,
        organization_id,
    )

    if actor_membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    return organization, actor_membership


def require_administrator(
    membership: OrganizationMembership,
) -> None:
    """Require an owner or organization administrator."""

    if not can_administer(membership.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization administrator privileges are required",
        )


def build_invitation_url(token: str) -> str:
    """Build the frontend invitation-acceptance URL."""

    base_url = settings.auth_frontend_base_url.rstrip("/")
    query = urlencode({"token": token})

    return f"{base_url}/accept-invitation?{query}"


async def deliver_invitation_email(
    *,
    email: str,
    organization_name: str,
    role: str,
    token: str,
) -> None:
    """Send an invitation after the database transaction has committed."""

    invitation_url = build_invitation_url(token)

    body = (
        f"You have been invited to join {organization_name}.\n\n"
        f"Your organization role will be: {role}.\n\n"
        "To accept the invitation, sign in using the invited email "
        "address, verify it, and open this link:\n\n"
        f"{invitation_url}\n\n"
        "If you do not already have an account, register first using "
        "the same email address.\n\n"
        "If you were not expecting this invitation, you can ignore it."
    )

    try:
        await send_auth_email(
            recipient=email,
            subject=f"Invitation to join {organization_name}",
            body=body,
        )
    except EmailDeliveryError:
        # Invitation state remains committed. An administrator can resend.
        # Never log the raw invitation token or URL.
        logger.error("Organization invitation email delivery failed")


async def get_pending_invitation(
    session: DatabaseSession,
    organization_id: UUID,
    invitation_id: UUID,
    *,
    lock: bool = False,
) -> OrganizationInvitation:
    """Retrieve a pending invitation belonging to the specified organization."""

    statement = select(OrganizationInvitation).where(
        OrganizationInvitation.id == invitation_id,
        OrganizationInvitation.organization_id == organization_id,
        OrganizationInvitation.accepted_at.is_(None),
        OrganizationInvitation.revoked_at.is_(None),
    )

    if lock:
        statement = statement.with_for_update()

    invitation = await session.scalar(statement)

    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pending invitation not found",
        )

    return invitation


async def count_active_owners(
    session: DatabaseSession,
    organization_id: UUID,
) -> int:
    """Count active owners in an organization."""

    count = await session.scalar(
        select(func.count(OrganizationMembership.id)).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.role == "owner",
            OrganizationMembership.status == "active",
        )
    )

    return int(count or 0)


async def apply_invitation_ip_rate_limit(
    session: DatabaseSession,
    request: Request,
    *,
    scope: str,
) -> None:
    """Apply an independent invitation rate limit per client IP."""

    client_ip = (
        request.client.host
        if request.client is not None
        else "unknown"
    )

    try:
        await enforce_fixed_window_rate_limit(
            session,
            scope=scope,
            identifier=client_ip,
            limit=settings.auth_email_action_ip_limit,
            window_seconds=settings.auth_email_action_rate_window_seconds,
        )
    except AuthRateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many invitation requests. Please try again later.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


async def apply_invitation_rate_limit(
    session: DatabaseSession,
    request: Request,
    *,
    scope: str,
    organization_id: UUID,
) -> None:
    """Apply independent IP and organization invitation limits."""

    await apply_invitation_ip_rate_limit(
        session,
        request,
        scope=f"{scope}-ip",
    )

    try:
        await enforce_fixed_window_rate_limit(
            session,
            scope=f"{scope}-organization",
            identifier=str(organization_id),
            limit=settings.auth_email_action_email_limit,
            window_seconds=settings.auth_email_action_rate_window_seconds,
        )
    except AuthRateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many invitation requests. Please try again later.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


async def protect_last_owner(
    session: DatabaseSession,
    organization_id: UUID,
    target: OrganizationMembership,
    *,
    new_role: str,
    new_status: str,
) -> None:
    """Prevent an organization from losing its last active owner."""

    is_active_owner = (
        target.role == "owner"
        and target.status == "active"
    )

    remains_active_owner = (
        new_role == "owner"
        and new_status == "active"
    )

    if not is_active_owner or remains_active_owner:
        return

    owner_count = await count_active_owners(
        session,
        organization_id,
    )

    if owner_count <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The organization must retain at least one active owner",
        )


@router.get(
    "/organizations/{organization_id}/members",
    response_model=list[OrganizationMemberRead],
)
async def list_organization_members(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[OrganizationMemberRead]:
    """List members of an organization the caller belongs to."""

    _, actor_membership = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
    )

    if not can_read(actor_membership.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your organization role cannot read members",
        )

    result = await session.execute(
        select(OrganizationMembership, User)
        .join(
            User,
            User.id == OrganizationMembership.user_id,
        )
        .where(
            OrganizationMembership.organization_id == organization_id,
        )
        .order_by(
            OrganizationMembership.created_at,
            User.email,
        )
    )

    return [
        OrganizationMemberRead(
            membership_id=membership.id,
            role=membership.role,
            status=membership.status,
            created_at=membership.created_at,
            user=OrganizationMemberUserRead.model_validate(user),
        )
        for membership, user in result.all()
    ]


@router.post(
    "/organizations/{organization_id}/invitations",
    response_model=InvitationCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_organization_invitation(
    organization_id: UUID,
    payload: InvitationCreateRequest,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> InvitationCreateResponse:
    """Invite a verified or unregistered email address to an organization."""

    ensure_allowed_origin(request)

    # Authorize before consuming invitation rate-limit capacity.
    _, initial_actor = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
    )

    require_administrator(initial_actor)

    # Both limits commit independently. Do not hold the organization lock
    # while applying them.
    await apply_invitation_rate_limit(
        session,
        request,
        scope="organization-invitation",
        organization_id=organization_id,
    )

    # Reload and lock the organization after rate limiting.
    organization, actor_membership = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
        lock_organization=True,
    )

    require_administrator(actor_membership)

    email = normalize_email(str(payload.email))

    if not can_invite_role(actor_membership.role, payload.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot invite members with that role",
        )

    existing_membership = await session.scalar(
        select(OrganizationMembership)
        .join(
            User,
            User.id == OrganizationMembership.user_id,
        )
        .where(
            OrganizationMembership.organization_id == organization_id,
            User.email == email,
        )
    )

    if existing_membership is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user already has an organization membership",
        )

    now = datetime.now(UTC)

    # Invalidate any earlier outstanding invitation for the same email.
    previous_invitations = await session.scalars(
        select(OrganizationInvitation)
        .where(
            OrganizationInvitation.organization_id == organization_id,
            OrganizationInvitation.email == email,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
        )
        .with_for_update()
    )

    for previous in previous_invitations.all():
        previous.revoked_at = now

    raw_token = generate_token()

    invitation = OrganizationInvitation(
        organization_id=organization_id,
        email=email,
        role=payload.role,
        token_hash=hash_token(raw_token),
        invited_by_user_id=identity.user.id,
        expires_at=now + timedelta(
            seconds=settings.auth_invitation_ttl_seconds,
        ),
    )

    session.add(invitation)

    record_audit_event(
        session,
        action="organization.invitation.created",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="organization_invitation",
        request_id=request.headers.get("X-Request-ID"),
        details={
            "email": email,
            "role": payload.role,
        },
    )

    try:
        await session.commit()
        await session.refresh(invitation)
    except IntegrityError as exc:
        await session.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An invitation for this email already exists",
        ) from exc

    await deliver_invitation_email(
        email=email,
        organization_name=organization.name,
        role=payload.role,
        token=raw_token,
    )

    return InvitationCreateResponse(
        id=invitation.id,
        email=invitation.email,
        role=payload.role,
        expires_at=invitation.expires_at,
        message=(
            "The invitation was created. The recipient must sign in "
            "with the invited email address to accept it."
        ),
    )


@router.get(
    "/organizations/{organization_id}/invitations",
    response_model=list[InvitationRead],
)
async def list_organization_invitations(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[InvitationRead]:
    """List outstanding invitations for organization administrators."""

    _, actor_membership = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
    )

    require_administrator(actor_membership)

    result = await session.scalars(
        select(OrganizationInvitation)
        .where(
            OrganizationInvitation.organization_id == organization_id,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
        )
        .order_by(OrganizationInvitation.created_at.desc())
    )

    return [
        InvitationRead.model_validate(item)
        for item in result.all()
    ]


@router.post(
    "/organizations/{organization_id}/invitations/{invitation_id}/resend",
    response_model=InvitationActionResponse,
)
async def resend_organization_invitation(
    organization_id: UUID,
    invitation_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> InvitationActionResponse:
    """Rotate an outstanding invitation token and resend its email."""

    ensure_allowed_origin(request)

    # Preflight authorization without holding a lock across rate-limit commits.
    _, initial_actor = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
    )

    require_administrator(initial_actor)

    # Verify the invitation belongs to this organization.
    initial_invitation = await get_pending_invitation(
        session,
        organization_id,
        invitation_id,
    )

    if not can_invite_role(initial_actor.role, initial_invitation.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot resend this invitation",
        )

    await apply_invitation_rate_limit(
        session,
        request,
        scope="organization-invitation-resend",
        organization_id=organization_id,
    )

    # Acquire the organization lock only after rate limiting.
    organization, actor_membership = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
        lock_organization=True,
    )

    require_administrator(actor_membership)

    invitation = await get_pending_invitation(
        session,
        organization_id,
        invitation_id,
        lock=True,
    )

    if not can_invite_role(actor_membership.role, invitation.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot resend this invitation",
        )

    raw_token = generate_token()
    now = datetime.now(UTC)

    invitation.token_hash = hash_token(raw_token)
    invitation.expires_at = now + timedelta(
        seconds=settings.auth_invitation_ttl_seconds,
    )

    email = invitation.email
    role = invitation.role
    organization_name = organization.name
    organization_id_result = organization.id
    invitation_id_result = invitation.id

    record_audit_event(
        session,
        action="organization.invitation.resent",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="organization_invitation",
        resource_id=str(invitation.id),
        request_id=request.headers.get("X-Request-ID"),
    )

    await session.commit()

    await deliver_invitation_email(
        email=email,
        organization_name=organization_name,
        role=role,
        token=raw_token,
    )

    return InvitationActionResponse(
        message="The invitation has been resent.",
        organization_id=organization_id_result,
    )


@router.delete(
    "/organizations/{organization_id}/invitations/{invitation_id}",
    response_model=InvitationActionResponse,
)
async def revoke_organization_invitation(
    organization_id: UUID,
    invitation_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> InvitationActionResponse:
    """Revoke an outstanding organization invitation."""

    ensure_allowed_origin(request)

    _, actor_membership = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
        lock_organization=True,
    )

    require_administrator(actor_membership)

    invitation = await get_pending_invitation(
        session,
        organization_id,
        invitation_id,
        lock=True,
    )

    if not can_invite_role(actor_membership.role, invitation.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot revoke this invitation",
        )

    invitation.revoked_at = datetime.now(UTC)

    record_audit_event(
        session,
        action="organization.invitation.revoked",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="organization_invitation",
        resource_id=str(invitation.id),
        request_id=request.headers.get("X-Request-ID"),
    )

    await session.commit()

    return InvitationActionResponse(
        message="The invitation has been revoked.",
        organization_id=organization_id,
    )


@router.post(
    "/invitations/accept",
    response_model=InvitationActionResponse,
)
async def accept_organization_invitation(
    payload: InvitationAcceptRequest,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> InvitationActionResponse:
    """Accept an invitation using the verified account's matching email."""

    ensure_allowed_origin(request)

    # Acceptance has an IP limit because the organization is not known
    # until the invitation token has been resolved.
    await apply_invitation_ip_rate_limit(
        session,
        request,
        scope="organization-invitation-acceptance-ip",
    )

    token_hash = hash_token(payload.token)

    # First read: discover the organization without locking the invitation.
    invitation_preview = await session.scalar(
        select(OrganizationInvitation).where(
            OrganizationInvitation.token_hash == token_hash,
        )
    )

    if invitation_preview is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The invitation is invalid or has expired",
        )

    # Lock the organization first, matching the lock order used by
    # invitation creation, resend, revoke and membership mutations.
    organization = await session.scalar(
        select(Organization)
        .where(
            Organization.id == invitation_preview.organization_id,
        )
        .with_for_update()
    )

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The invitation organization no longer exists",
        )

    # Reload and lock the invitation after obtaining the organization lock.
    invitation = await session.scalar(
        select(OrganizationInvitation)
        .where(
            OrganizationInvitation.token_hash == token_hash,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    now = datetime.now(UTC)

    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The invitation is invalid or has expired",
        )

    # SQLite may return naive datetimes for timezone-aware columns.
    expires_at = invitation.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    if (
        invitation.organization_id != organization.id
        or invitation.accepted_at is not None
        or invitation.revoked_at is not None
        or expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The invitation is invalid or has expired",
        )

    user = identity.user

    if (
        not user.is_active
        or user.email_verified_at is None
        or normalize_email(user.email) != normalize_email(invitation.email)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Sign in using the verified email address "
                "that received the invitation"
            ),
        )

    # Prevent duplicate memberships.
    existing_membership = await session.scalar(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization.id,
            OrganizationMembership.user_id == user.id,
        )
        .with_for_update()
    )

    if existing_membership is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a membership in this organization",
        )

    membership = OrganizationMembership(
        organization_id=organization.id,
        user_id=user.id,
        role=invitation.role,
        status="active",
    )

    session.add(membership)
    invitation.accepted_at = now

    organization_name = organization.name
    organization_id_result = organization.id
    invitation_id_result = invitation.id
    invited_role = invitation.role

    record_audit_event(
        session,
        action="organization.invitation.accepted",
        actor_user_id=user.id,
        organization_id=organization.id,
        resource_type="organization_invitation",
        resource_id=str(invitation_id_result),
        request_id=request.headers.get("X-Request-ID"),
        details={
            "role": invited_role,
        },
    )

    try:
        await session.flush()
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The invitation could not be accepted because "
                "a membership already exists or the invitation "
                "has already been used."
            ),
        ) from exc

    return InvitationActionResponse(
        message=f"You have joined {organization_name}.",
        organization_id=organization_id_result,
    )


@router.patch(
    "/organizations/{organization_id}/members/{membership_id}",
    response_model=MembershipActionResponse,
)
async def update_organization_member(
    organization_id: UUID,
    membership_id: UUID,
    payload: MembershipUpdateRequest,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> MembershipActionResponse:
    """Update a member role or active/suspended status."""

    ensure_allowed_origin(request)

    if payload.role is None and payload.status is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one membership field must be provided",
        )

    # Every membership mutation locks the organization first.
    _, actor_membership = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
        lock_organization=True,
    )

    require_administrator(actor_membership)

    target = await session.scalar(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == organization_id,
        )
        .with_for_update()
    )

    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization membership not found",
        )

    if target.user_id == identity.user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Use another organization owner or administrator "
                "to change your own membership"
            ),
        )

    if not can_manage_member(actor_membership.role, target.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot manage this member",
        )

    new_role = payload.role or target.role
    new_status = payload.status or target.status

    if (
        payload.role is not None
        and not can_invite_role(actor_membership.role, new_role)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot assign the requested membership role",
        )

    await protect_last_owner(
        session,
        organization_id,
        target,
        new_role=new_role,
        new_status=new_status,
    )

    old_role = target.role
    old_status = target.status

    target.role = new_role
    target.status = new_status

    membership_id_result = target.id

    record_audit_event(
        session,
        action="organization.member.updated",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="organization_membership",
        resource_id=str(membership_id_result),
        request_id=request.headers.get("X-Request-ID"),
        details={
            "old_role": old_role,
            "new_role": new_role,
            "old_status": old_status,
            "new_status": new_status,
        },
    )

    await session.commit()

    return MembershipActionResponse(
        message="The organization membership has been updated.",
        membership_id=membership_id_result,
        role=new_role,
        status=new_status,
    )


@router.delete(
    "/organizations/{organization_id}/members/{membership_id}",
    response_model=MembershipActionResponse,
)
async def remove_organization_member(
    organization_id: UUID,
    membership_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> MembershipActionResponse:
    """Remove a member from an organization."""

    ensure_allowed_origin(request)

    _, actor_membership = await get_organization_actor(
        session,
        identity.user.id,
        organization_id,
        lock_organization=True,
    )

    require_administrator(actor_membership)

    target = await session.scalar(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == organization_id,
        )
        .with_for_update()
    )

    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization membership not found",
        )

    if target.user_id == identity.user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot remove your own membership",
        )

    if not can_manage_member(actor_membership.role, target.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role cannot remove this member",
        )

    await protect_last_owner(
        session,
        organization_id,
        target,
        new_role="",
        new_status="",
    )

    removed_id = target.id
    removed_role = target.role

    await session.delete(target)

    record_audit_event(
        session,
        action="organization.member.removed",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="organization_membership",
        resource_id=str(removed_id),
        request_id=request.headers.get("X-Request-ID"),
        details={
            "removed_role": removed_role,
        },
    )

    await session.commit()

    return MembershipActionResponse(
        message="The member has been removed from the organization.",
        membership_id=removed_id,
        role=removed_role,
        status="removed",
    )
