from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy.exc import IntegrityError
from app.modules.identity_models import User

from app.api.dependencies import (
    CsrfProtectedIdentity,
    CurrentIdentity,
    DatabaseSession,
)
from app.core.config import settings
from app.core.security import generate_token, hash_token
from app.modules.audit_service import record_audit_event
from app.modules.auth_schemas import (
    AuthResponse,
    CsrfResponse,
    LoginRequest,
    MeResponse,
    MembershipRead,
    OrganizationSummary,
    RegistrationRequest,
    UserRead,
)
from app.modules.auth_service import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    authenticate_user,
    normalize_email,
    register_user,
)
from app.modules.membership_service import list_active_memberships
from app.modules.session_service import (
    SessionCredentials,
    create_auth_session,
    revoke_auth_session,
)
from app.modules.auth_rate_limit_service import (
    AuthRateLimitExceeded,
    enforce_fixed_window_rate_limit,
)

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["authentication"],
)


def ensure_allowed_origin(request: Request) -> None:
    """Reject browser requests from origins outside the configured allowlist.

    Requests without an Origin header, such as local command-line clients,
    are permitted. Cookie-authenticated mutation routes still require CSRF.
    """

    origin = request.headers.get("Origin")

    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )

def get_client_ip(request: Request) -> str:
    """Return the direct peer address.

    Do not trust arbitrary X-Forwarded-For headers. Trusted proxy
    configuration can be introduced when the production ingress is set up.
    """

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


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: RegistrationRequest,
    request: Request,
    response: Response,
    session: DatabaseSession,
) -> AuthResponse:
    """Register a user and create their first Owner workspace."""

    ensure_allowed_origin(request)
    await apply_rate_limit(
        session,
        scope="registration-ip",
        identifier=get_client_ip(request),
        limit=settings.auth_registration_ip_limit,
        window_seconds=settings.auth_registration_rate_window_seconds,
    )

    try:
        user, organization = await register_user(
            session,
            payload,
        )

        credentials = await create_auth_session(
            session,
            user.id,
            request.headers.get("User-Agent"),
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

    set_auth_cookies(response, credentials)

    return await build_auth_response(
        session,
        user,
        credentials.csrf_token,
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
    """Authenticate an existing user and create a new session."""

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
