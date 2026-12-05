
import logging
from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import (
    CsrfProtectedIdentity,
    CurrentIdentity,
    DatabaseSession,
)
from app.core.config import settings
from app.core.security import (
    generate_token,
    hash_password,
    hash_token,
)
from app.modules.audit_service import record_audit_event
from app.modules.auth_action_token_service import (
    consume_action_token,
    issue_action_token,
)
from app.modules.auth_rate_limit_service import (
    AuthRateLimitExceeded,
    enforce_fixed_window_rate_limit,
)
from app.modules.auth_schemas import (
    AuthResponse,
    CsrfResponse,
    EmailActionRequest,
    EmailActionResponse,
    LoginRequest,
    MeResponse,
    MembershipRead,
    OrganizationSummary,
    PasswordResetRequest,
    RegistrationRequest,
    RegistrationResponse,
    UserRead,
    VerifyEmailRequest,
)
from app.modules.auth_service import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    authenticate_user,
    normalize_email,
    register_user,
)
from app.modules.email_service import (
    EmailDeliveryError,
    send_auth_email,
)
from app.modules.identity_models import AuthSession, User
from app.modules.membership_service import list_active_memberships
from app.modules.session_service import (
    SessionCredentials,
    create_auth_session,
    revoke_auth_session,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["authentication"],
)


def ensure_allowed_origin(request: Request) -> None:
    """Reject browser requests from origins outside the configured allowlist."""

    origin = request.headers.get("Origin")

    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )


def get_client_ip(request: Request) -> str:
    """Return the direct peer address without trusting arbitrary proxy headers."""

    if request.client is None:
        return "unknown"

    return request.client.host


async def apply_rate_limit(
    session: DatabaseSession,
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
) -> None:
    """Convert a rate-limit rejection into a consistent HTTP response."""

    try:
        await enforce_fixed_window_rate_limit(
            session,
            scope=scope,
            identifier=identifier,
            limit=limit,
            window_seconds=window_seconds,
        )
    except AuthRateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


async def apply_email_action_rate_limits(
    session: DatabaseSession,
    request: Request,
    *,
    scope: str,
    email: str,
) -> None:
    """Apply independent IP and email limits to sensitive email actions."""

    await apply_rate_limit(
        session,
        scope=f"{scope}-ip",
        identifier=get_client_ip(request),
        limit=settings.auth_email_action_ip_limit,
        window_seconds=settings.auth_email_action_rate_window_seconds,
    )

    await apply_rate_limit(
        session,
        scope=f"{scope}-email",
        identifier=email,
        limit=settings.auth_email_action_email_limit,
        window_seconds=settings.auth_email_action_rate_window_seconds,
    )


def set_auth_cookies(
    response: Response,
    credentials: SessionCredentials,
) -> None:
    """Set the HttpOnly authentication cookie and readable CSRF cookie."""

    cookie_domain = settings.cookie_domain
    secure = settings.is_production
    max_age = settings.auth_session_ttl_seconds

    response.set_cookie(
        key=settings.auth_cookie_name,
        value=credentials.session_token,
        max_age=max_age,
        path="/",
        domain=cookie_domain,
        secure=secure,
        httponly=True,
        samesite="lax",
    )

    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=credentials.csrf_token,
        max_age=max_age,
        path="/",
        domain=cookie_domain,
        secure=secure,
        httponly=False,
        samesite="lax",
    )


def clear_auth_cookies(response: Response) -> None:
    """Clear authentication and CSRF cookies."""

    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        domain=settings.cookie_domain,
        secure=settings.is_production,
        httponly=True,
        samesite="lax",
    )

    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path="/",
        domain=settings.cookie_domain,
        secure=settings.is_production,
        httponly=False,
        samesite="lax",
    )


async def build_auth_response(
    session: DatabaseSession,
    user: User,
    csrf_token: str,
) -> AuthResponse:
    """Build a safe response without exposing password or session hashes."""

    memberships = await list_active_memberships(
        session,
        user.id,
    )

    membership_views = [
        MembershipRead(
            id=membership.id,
            role=membership.role,
            status=membership.status,
            organization=OrganizationSummary.model_validate(organization),
        )
        for membership, organization in memberships
    ]

    return AuthResponse(
        user=UserRead.model_validate(user),
        memberships=membership_views,
        csrf_token=csrf_token,
    )


def build_action_url(
    *,
    frontend_path: str,
    token: str,
) -> str:
    """Build a frontend URL carrying a one-time action token."""

    base_url = settings.auth_frontend_base_url.rstrip("/")
    path = frontend_path.lstrip("/")
    query = urlencode({"token": token})

    return f"{base_url}/{path}?{query}"


async def deliver_action_email(
    *,
    recipient: str,
    subject: str,
    action_name: str,
    frontend_path: str,
    token: str,
    instructions: str,
    ttl_seconds: int,
) -> None:
    """Deliver an action email after its token has been committed."""

    action_url = build_action_url(
        frontend_path=frontend_path,
        token=token,
    )

    expiry_minutes = max(1, ttl_seconds // 60)

    body = (
        f"{instructions}\n\n"
        f"Continue using this link:\n{action_url}\n\n"
        f"This link expires in approximately {expiry_minutes} minutes "
        "and can only be used once.\n\n"
        "If you did not request this action, you can ignore this email."
    )

    try:
        await send_auth_email(
            recipient=recipient,
            subject=subject,
            body=body,
        )
    except EmailDeliveryError:
        # The database transaction has already committed. The user can
        # request another email through the corresponding resend endpoint.
        # Never log the raw token or action URL.
        logger.error(
            "Authentication email delivery failed: action=%s",
            action_name,
        )


@router.post(
    "/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: RegistrationRequest,
    request: Request,
    session: DatabaseSession,
) -> RegistrationResponse:
    """Create an unverified account and send an email-verification link."""

    ensure_allowed_origin(request)

    client_ip = get_client_ip(request)
    normalized_email = normalize_email(str(payload.email))

    await apply_rate_limit(
        session,
        scope="registration-ip",
        identifier=client_ip,
        limit=settings.auth_registration_ip_limit,
        window_seconds=settings.auth_registration_rate_window_seconds,
    )

    await apply_rate_limit(
        session,
        scope="registration-email",
        identifier=normalized_email,
        limit=settings.auth_registration_email_limit,
        window_seconds=settings.auth_registration_rate_window_seconds,
    )

    try:
        user, organization = await register_user(
            session,
            payload,
        )

        verification_token = await issue_action_token(
            session,
            user_id=user.id,
            purpose="email_verification",
            ttl_seconds=settings.auth_email_verification_ttl_seconds,
        )

        record_audit_event(
            session,
            action="auth.register",
            actor_user_id=user.id,
            organization_id=organization.id,
            resource_type="user",
            resource_id=str(user.id),
            request_id=request.headers.get("X-Request-ID"),
        )

        await session.commit()

    except EmailAlreadyRegistered as exc:
        await session.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc

    except IntegrityError as exc:
        await session.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The account or workspace could not be created",
        ) from exc

    await deliver_action_email(
        recipient=user.email,
        subject="Verify your email address",
        action_name="email_verification",
        frontend_path="verify-email",
        token=verification_token,
        instructions=(
            f"Hello {user.display_name},\n\n"
            "Your account has been created. Verify your email address "
            "to activate sign-in."
        ),
        ttl_seconds=settings.auth_email_verification_ttl_seconds,
    )

    return RegistrationResponse(
        message=(
            "Your account has been created. Check your email to verify "
            "your address before signing in. You can request another "
            "verification email if needed."
        )
    )


@router.post(
    "/verify-email",
    response_model=EmailActionResponse,
)
async def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    session: DatabaseSession,
) -> EmailActionResponse:
    """Consume a valid email-verification token."""

    ensure_allowed_origin(request)
    await apply_rate_limit(
        session,
        scope="email-verification-token-ip",
        identifier=get_client_ip(request),
        limit=settings.auth_email_action_ip_limit,
        window_seconds=settings.auth_email_action_rate_window_seconds,
    )

    action_token = await consume_action_token(
        session,
        raw_token=payload.token,
        purpose="email_verification",
    )

    if action_token is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The verification link is invalid or has expired.",
        )

    user = await session.get(User, action_token.user_id)

    if user is None or not user.is_active:
        # Persist token consumption even if the associated account
        # is no longer eligible for verification.
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The verification link is invalid or has expired.",
        )


    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)

        memberships = await list_active_memberships(
            session,
            user.id,
        )

        if memberships:
            for _, organization in memberships:
                record_audit_event(
                    session,
                    action="auth.email_verified",
                    actor_user_id=user.id,
                    organization_id=organization.id,
                    resource_type="user",
                    resource_id=str(user.id),
                    request_id=request.headers.get("X-Request-ID"),
                )
        else:
            # Preserve the global audit event if the account
            # currently has no active organization memberships.
            record_audit_event(
                session,
                action="auth.email_verified",
                actor_user_id=user.id,
                resource_type="user",
                resource_id=str(user.id),
                request_id=request.headers.get("X-Request-ID"),
            )


    await session.commit()

    return EmailActionResponse(
        message="Your email address has been verified. You can now sign in."
    )


@router.post(
    "/resend-verification",
    response_model=EmailActionResponse,
)
async def resend_verification(
    payload: EmailActionRequest,
    request: Request,
    session: DatabaseSession,
) -> EmailActionResponse:
    """Resend verification without disclosing whether an account exists."""

    ensure_allowed_origin(request)

    normalized_email = normalize_email(str(payload.email))

    await apply_email_action_rate_limits(
        session,
        request,
        scope="verification-resend",
        email=normalized_email,
    )

    user = await session.scalar(
        select(User).where(User.email == normalized_email)
    )

    if (
        user is not None
        and user.is_active
        and user.email_verified_at is None
    ):
        verification_token = await issue_action_token(
            session,
            user_id=user.id,
            purpose="email_verification",
            ttl_seconds=settings.auth_email_verification_ttl_seconds,
        )

        record_audit_event(
            session,
            action="auth.email_verification_requested",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            request_id=request.headers.get("X-Request-ID"),
        )

        await session.commit()

        await deliver_action_email(
            recipient=user.email,
            subject="Verify your email address",
            action_name="email_verification",
            frontend_path="verify-email",
            token=verification_token,
            instructions=(
                "You requested a new email-verification link. "
                "Use the link below to verify your email address."
            ),
            ttl_seconds=settings.auth_email_verification_ttl_seconds,
        )

    return EmailActionResponse(
        message=(
            "If an eligible account exists for that address, "
            "a verification email will be sent."
        )
    )


@router.post(
    "/forgot-password",
    response_model=EmailActionResponse,
)
async def forgot_password(
    payload: EmailActionRequest,
    request: Request,
    session: DatabaseSession,
) -> EmailActionResponse:
    """Request a password-reset link without disclosing account existence."""

    ensure_allowed_origin(request)

    normalized_email = normalize_email(str(payload.email))

    await apply_email_action_rate_limits(
        session,
        request,
        scope="password-reset-request",
        email=normalized_email,
    )

    user = await session.scalar(
        select(User).where(User.email == normalized_email)
    )

    if (
        user is not None
        and user.is_active
        and user.email_verified_at is not None
    ):
        reset_token = await issue_action_token(
            session,
            user_id=user.id,
            purpose="password_reset",
            ttl_seconds=settings.auth_password_reset_ttl_seconds,
        )

        record_audit_event(
            session,
            action="auth.password_reset_requested",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            request_id=request.headers.get("X-Request-ID"),
        )

        await session.commit()

        await deliver_action_email(
            recipient=user.email,
            subject="Reset your password",
            action_name="password_reset",
            frontend_path="reset-password",
            token=reset_token,
            instructions=(
                "A password reset was requested for your account. "
                "Use the link below to choose a new password."
            ),
            ttl_seconds=settings.auth_password_reset_ttl_seconds,
        )

    return EmailActionResponse(
        message=(
            "If an eligible account exists for that address, "
            "a password-reset email will be sent."
        )
    )


@router.post(
    "/reset-password",
    response_model=EmailActionResponse,
)
async def reset_password(
    payload: PasswordResetRequest,
    request: Request,
    response: Response,
    session: DatabaseSession,
) -> EmailActionResponse:
    """Reset a password and revoke all existing sessions."""

    ensure_allowed_origin(request)

    await apply_rate_limit(
        session,
        scope="password-reset-completion-ip",
        identifier=get_client_ip(request),
        limit=settings.auth_email_action_ip_limit,
        window_seconds=settings.auth_email_action_rate_window_seconds,
    )

    action_token = await consume_action_token(
        session,
        raw_token=payload.token,
        purpose="password_reset",
    )

    if action_token is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The password-reset link is invalid or has expired.",
        )

    user = await session.get(User, action_token.user_id)

    if (
        user is None
        or not user.is_active
        or user.email_verified_at is None
    ):
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The password-reset link is invalid or has expired.",
        )

    new_password_hash = await run_in_threadpool(
        hash_password,
        payload.new_password,
    )

    now = datetime.now(UTC)
    user.password_hash = new_password_hash

    await session.execute(
        update(AuthSession)
        .where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

    record_audit_event(
        session,
        action="auth.password_reset_completed",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        request_id=request.headers.get("X-Request-ID"),
    )

    await session.commit()

    # Clear cookies in the browser performing the reset as well.
    clear_auth_cookies(response)

    return EmailActionResponse(
        message="Your password has been reset. Please sign in again."
    )


@router.post(
    "/login",
    response_model=AuthResponse,
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: DatabaseSession,
) -> AuthResponse:
    """Authenticate a verified user and create a new session."""

    ensure_allowed_origin(request)

    client_ip = get_client_ip(request)
    normalized_email = normalize_email(str(payload.email))

    await apply_rate_limit(
        session,
        scope="login-ip",
        identifier=client_ip,
        limit=settings.auth_login_ip_limit,
        window_seconds=settings.auth_login_rate_window_seconds,
    )

    await apply_rate_limit(
        session,
        scope="login-email",
        identifier=normalized_email,
        limit=settings.auth_login_email_limit,
        window_seconds=settings.auth_login_rate_window_seconds,
    )

    try:
        user = await authenticate_user(
            session,
            str(payload.email),
            payload.password,
        )

    except InvalidCredentials as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        ) from exc

    credentials = await create_auth_session(
        session,
        user.id,
        request.headers.get("User-Agent"),
    )

    record_audit_event(
        session,
        action="auth.login",
        actor_user_id=user.id,
        request_id=request.headers.get("X-Request-ID"),
    )

    await session.commit()

    set_auth_cookies(response, credentials)

    return await build_auth_response(
        session,
        user,
        credentials.csrf_token,
    )


@router.get(
    "/me",
    response_model=MeResponse,
)
async def get_me(
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> MeResponse:
    """Return the authenticated user and their active workspaces."""

    memberships = await list_active_memberships(
        session,
        identity.user.id,
    )

    membership_views = [
        MembershipRead(
            id=membership.id,
            role=membership.role,
            status=membership.status,
            organization=OrganizationSummary.model_validate(organization),
        )
        for membership, organization in memberships
    ]

    return MeResponse(
        user=UserRead.model_validate(identity.user),
        memberships=membership_views,
    )


@router.get(
    "/csrf",
    response_model=CsrfResponse,
)
async def refresh_csrf(
    request: Request,
    identity: CurrentIdentity,
    session: DatabaseSession,
    response: Response,
) -> CsrfResponse:
    """Rotate the CSRF token for an authenticated session."""

    ensure_allowed_origin(request)

    csrf_token = generate_token()

    identity.auth_session.csrf_token_hash = hash_token(csrf_token)

    await session.commit()

    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=settings.auth_session_ttl_seconds,
        path="/",
        domain=settings.cookie_domain,
        secure=settings.is_production,
        httponly=False,
        samesite="lax",
    )

    return CsrfResponse(csrf_token=csrf_token)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def logout(
    identity: CsrfProtectedIdentity,
    request: Request,
    response: Response,
    session: DatabaseSession,
) -> Response:
    """Revoke the active session and clear authentication cookies."""

    revoke_auth_session(identity.auth_session)

    record_audit_event(
        session,
        action="auth.logout",
        actor_user_id=identity.user.id,
        request_id=request.headers.get("X-Request-ID"),
    )

    await session.commit()

    clear_auth_cookies(response)

    response.status_code = status.HTTP_204_NO_CONTENT
    return response
