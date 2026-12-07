"""Tenant-safe integration registry service."""
import ipaddress
import json
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.integration_models import (
    InboundWebhookEndpoint,
    IntegrationConnection,
    OutboundWebhookSubscription,
)
from app.modules.integration_security import (
    IntegrationEncryptionError,
    decrypt_secret_map,
    encrypt_secret_map,
)
from app.modules.models import Organization
from app.modules.usage_service import FeatureNotIncluded, SubscriptionAccessRequired, UsageLimitExceeded, assert_resource_limit


class IntegrationError(RuntimeError):
    """Base integration service error with a safe client-facing message."""


class IntegrationNotFound(IntegrationError):
    pass


class IntegrationConflict(IntegrationError):
    pass


class IntegrationConfigurationError(IntegrationError):
    pass


class IntegrationQuotaExceeded(IntegrationError):
    pass


class IntegrationNotReady(IntegrationError):
    """The connection has not passed a successful connection test."""


SUPPORTED_PROVIDERS = frozenset({"urban_threads", "custom_rest"})
_SECRETISH_KEYS = ("secret", "password", "token", "credential", "private_key", "api_key", "authorization")


def validate_base_url(value: str, *, allow_path: bool = False) -> str:
    """Allow only exact operator-approved hosts; never trust tenant URLs blindly."""
    if not value or len(value) > 500:
        raise IntegrationConfigurationError("A valid base URL is required.")
    try:
        parsed = urlsplit(value.strip())
        port = parsed.port
    except ValueError as exc:
        raise IntegrationConfigurationError("The base URL is invalid.") from exc
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise IntegrationConfigurationError("The URL must contain a hostname and no user info, query or fragment.")
    if allow_path:
        decoded_path = parsed.path
        for _ in range(8):
            decoded_path = unquote(decoded_path)
        if (
            decoded_path.startswith("//")
            or '\\' in decoded_path
            or any(part in {".", ".."} for part in decoded_path.split("/"))
            or any(ord(character) < 32 or ord(character) == 127 for character in decoded_path)
        ):
            raise IntegrationConfigurationError("URL paths cannot contain traversal or control characters.")
    if not allow_path and parsed.path not in {"", "/"}:
        raise IntegrationConfigurationError("Integration base URLs must be origin-only; configure resource paths separately.")
    if host not in settings.integration_allowed_hosts:
        raise IntegrationConfigurationError("The hostname is not approved by the platform operator.")
    local_names = {"localhost", "127.0.0.1", "::1"}
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    local = host in local_names and not settings.is_production
    development_allowlisted_host = (
        not settings.is_production and host in settings.integration_allowed_hosts
    )
    if address is not None and not address.is_global and not local:
        raise IntegrationConfigurationError("Private, loopback and link-local IP destinations are not permitted.")
    if settings.is_production and host in local_names:
        raise IntegrationConfigurationError("Localhost destinations are not permitted in production.")
    if parsed.scheme.lower() != "https" and not (
        parsed.scheme.lower() == "http" and development_allowlisted_host
    ):
        raise IntegrationConfigurationError("HTTPS is required; HTTP is allowed only for local development.")
    if port is not None and not development_allowlisted_host and port != 443:
        raise IntegrationConfigurationError("Only the standard HTTPS port is allowed for remote integrations.")
    return value.strip().rstrip("/")


def validate_public_config(config: dict[str, object]) -> dict[str, object]:
    try:
        encoded = json.dumps(config, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise IntegrationConfigurationError("Integration config must be JSON serializable.") from exc
    if len(encoded.encode()) > 16_384:
        raise IntegrationConfigurationError("Integration config exceeds 16 KB.")
    def inspect(value: object) -> None:
        if isinstance(value, dict):
            for key, nested in value.items():
                normalized = str(key).lower().replace("-", "_")
                if normalized != "token_url" and any(token in normalized for token in _SECRETISH_KEYS):
                    raise IntegrationConfigurationError("Secrets belong in encrypted credentials, not public config.")
                inspect(nested)
        elif isinstance(value, list):
            for item in value:
                inspect(item)
    inspect(config)
    return config


async def _organization_lock(session: AsyncSession, organization_id: UUID) -> None:
    organization = await session.scalar(select(Organization).where(Organization.id == organization_id).with_for_update())
    if organization is None:
        raise IntegrationNotFound("Organization not found.")


async def prepare_integration_capacity(
    session: AsyncSession, organization_id: UUID, *, additional: int = 1,
    lock_organization: bool = True,
) -> None:
    """Enforce active subscription and shared integration resource capacity.

    A connection, inbound endpoint or outbound webhook subscription consumes
    one integration slot. The organization lock serializes concurrent creates
    so two requests cannot both pass the same final available slot.
    """
    if additional < 0:
        raise ValueError("Additional integration capacity cannot be negative.")
    if lock_organization:
        await _organization_lock(session, organization_id)
    connection_count = await session.scalar(select(func.count(IntegrationConnection.id)).where(
        IntegrationConnection.organization_id == organization_id,
        IntegrationConnection.status != "disabled",
    ))
    inbound_count = await session.scalar(select(func.count(InboundWebhookEndpoint.id)).where(
        InboundWebhookEndpoint.organization_id == organization_id,
        InboundWebhookEndpoint.status == "active",
    ))
    outbound_count = await session.scalar(select(func.count(OutboundWebhookSubscription.id)).where(
        OutboundWebhookSubscription.organization_id == organization_id,
        OutboundWebhookSubscription.status == "active",
    ))
    current_count = int(connection_count or 0) + int(inbound_count or 0) + int(outbound_count or 0)
    try:
        await assert_resource_limit(
            session, organization_id=organization_id, entitlement_key="integrations",
            current_count=current_count, additional=additional,
        )
    except (SubscriptionAccessRequired, FeatureNotIncluded, UsageLimitExceeded) as exc:
        raise IntegrationQuotaExceeded(str(exc)) from exc


async def _enforce_integration_quota(session: AsyncSession, organization_id: UUID) -> None:
    await prepare_integration_capacity(
        session, organization_id, additional=1, lock_organization=False
    )


async def create_integration(
    session: AsyncSession, *, organization_id: UUID, actor_user_id: UUID,
    provider: str, name: str, base_url: str, config: dict[str, object],
    credentials: dict[str, str],
) -> IntegrationConnection:
    provider = provider.strip().lower()
    if provider not in SUPPORTED_PROVIDERS:
        raise IntegrationConfigurationError("Unsupported integration provider.")
    if provider == "urban_threads" and not credentials.get("service_token"):
        raise IntegrationConfigurationError("Urban Threads requires a service_token credential.")
    normalized_name = " ".join(name.split())
    if not 2 <= len(normalized_name) <= 120:
        raise IntegrationConfigurationError("Integration name must contain 2 to 120 characters.")
    await _organization_lock(session, organization_id)
    await _enforce_integration_quota(session, organization_id)
    safe_config = validate_public_config(config)
    validate_provider_config(provider, safe_config)
    _validate_credentials_for_provider(provider, safe_config, credentials)
    normalized_url = validate_base_url(base_url)
    item = IntegrationConnection(
        id=uuid4(), organization_id=organization_id, provider=provider,
        name=normalized_name, base_url=normalized_url, config_json=safe_config,
        status="pending", version=1, created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
    )
    if credentials:
        key_id, nonce, ciphertext = encrypt_secret_map(
            credentials, organization_id=str(organization_id),
            resource_id=str(item.id), purpose="integration-credentials",
        )
        item.credentials_key_id = key_id
        item.credentials_nonce = nonce
        item.credentials_ciphertext = ciphertext
    session.add(item)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise IntegrationConflict("An integration with this name already exists.") from exc
    return item


async def get_integration(
    session: AsyncSession, *, organization_id: UUID, integration_id: UUID,
    lock: bool = False,
) -> IntegrationConnection:
    statement = select(IntegrationConnection).where(
        IntegrationConnection.id == integration_id,
        IntegrationConnection.organization_id == organization_id,
    )
    if lock:
        statement = statement.with_for_update()
    item = await session.scalar(statement)
    if item is None:
        raise IntegrationNotFound("Integration not found.")
    return item


async def list_integrations(session: AsyncSession, *, organization_id: UUID) -> list[IntegrationConnection]:
    result = await session.scalars(select(IntegrationConnection).where(
        IntegrationConnection.organization_id == organization_id
    ).order_by(IntegrationConnection.created_at.desc(), IntegrationConnection.id.desc()))
    return list(result.all())


async def get_integration_credentials(
    connection: IntegrationConnection, *, organization_id: UUID,
) -> dict[str, str]:
    if not connection.credentials_ciphertext or not connection.credentials_nonce or not connection.credentials_key_id:
        return {}
    return decrypt_secret_map(
        key_id=connection.credentials_key_id, nonce_b64=connection.credentials_nonce,
        ciphertext_b64=connection.credentials_ciphertext,
        organization_id=str(organization_id), resource_id=str(connection.id),
        purpose="integration-credentials",
    )


async def rotate_integration_credentials(
    session: AsyncSession, *, organization_id: UUID, integration_id: UUID,
    actor_user_id: UUID, credentials: dict[str, str],
) -> IntegrationConnection:
    connection = await get_integration(session, organization_id=organization_id, integration_id=integration_id, lock=True)
    validate_provider_config(connection.provider, connection.config_json)
    _validate_credentials_for_provider(
        connection.provider, connection.config_json, credentials
    )
    key_id, nonce, ciphertext = encrypt_secret_map(
        credentials, organization_id=str(organization_id), resource_id=str(connection.id),
        purpose="integration-credentials",
    )
    connection.credentials_key_id = key_id
    connection.credentials_nonce = nonce
    connection.credentials_ciphertext = ciphertext
    if connection.status != "disabled":
        connection.status = "pending"
    connection.last_error_code = None
    connection.updated_by_user_id = actor_user_id
    connection.version += 1
    await session.flush()
    return connection


async def update_integration(
    session: AsyncSession, *, organization_id: UUID, integration_id: UUID,
    actor_user_id: UUID, name: str | None = None, base_url: str | None = None,
    config: dict[str, object] | None = None,
) -> IntegrationConnection:
    connection = await get_integration(session, organization_id=organization_id, integration_id=integration_id, lock=True)
    if name is not None:
        normalized_name = " ".join(name.split())
        if not 2 <= len(normalized_name) <= 120:
            raise IntegrationConfigurationError("Integration name must contain 2 to 120 characters.")
        connection.name = normalized_name
    if base_url is not None:
        connection.base_url = validate_base_url(base_url)
    if config is not None:
        safe_config = validate_public_config(config)
        current_credentials = await get_integration_credentials(
            connection, organization_id=organization_id
        )
        validate_provider_config(connection.provider, safe_config)
        _validate_credentials_for_provider(
            connection.provider, safe_config, current_credentials
        )
        connection.config_json = safe_config
    if connection.status != "disabled":
        connection.status = "pending"
    connection.last_error_code = None
    connection.updated_by_user_id = actor_user_id
    connection.version += 1
    await session.flush()
    return connection


async def disable_integration(
    session: AsyncSession, *, organization_id: UUID, integration_id: UUID,
    actor_user_id: UUID,
) -> IntegrationConnection:
    connection = await get_integration(session, organization_id=organization_id, integration_id=integration_id, lock=True)
    connection.status = "disabled"
    connection.updated_by_user_id = actor_user_id
    connection.version += 1
    await session.flush()
    return connection


async def enable_integration(
    session: AsyncSession, *, organization_id: UUID, integration_id: UUID,
    actor_user_id: UUID,
) -> IntegrationConnection:
    await _organization_lock(session, organization_id)
    connection = await get_integration(session, organization_id=organization_id,
        integration_id=integration_id, lock=True)
    if connection.status == "disabled":
        await _enforce_integration_quota(session, organization_id)
        connection.status = "pending"
        connection.last_error_code = None
        connection.updated_by_user_id = actor_user_id
        connection.version += 1
    await session.flush()
    return connection





def validate_provider_config(provider: str, config: dict[str, object]) -> None:
    """Validate provider configuration against a strict allow-list."""
    if provider == "urban_threads":
        if config:
            raise IntegrationConfigurationError(
                "Urban Threads does not accept custom provider configuration."
            )
        return

    if provider != "custom_rest":
        raise IntegrationConfigurationError("Unsupported integration provider.")

    allowed = {
        "auth_mode", "auth_header_name", "paths", "client_id", "token_url", "scope"
    }
    unknown = set(config) - allowed
    if unknown:
        raise IntegrationConfigurationError(
            "Custom REST configuration contains unsupported fields."
        )

    mode = config.get("auth_mode", "bearer")
    if not isinstance(mode, str) or mode not in {
        "none", "bearer", "api_key_header", "oauth2_client_credentials"
    }:
        raise IntegrationConfigurationError("Unsupported custom REST authentication mode.")

    header_name = config.get("auth_header_name", "X-API-Key")
    if not isinstance(header_name, str) or not header_name.replace("-", "").isalnum():
        raise IntegrationConfigurationError("The API-key header name is invalid.")
    if (
        header_name.lower().startswith(("proxy-", "x-forwarded-"))
        or header_name.lower() in {
        "host", "content-length", "connection", "authorization", "cookie",
        "set-cookie", "proxy-authorization", "transfer-encoding",
        "forwarded", "expect", "upgrade", "te", "trailer", "keep-alive",
        }
    ):
        raise IntegrationConfigurationError("The API-key header name is reserved.")

    paths = config.get("paths", {})
    allowed_paths = {"health", "products", "customers", "orders", "tickets",
                     "order_verification_request", "order_verification_confirm"}
    if not isinstance(paths, dict) or set(paths) - allowed_paths:
        raise IntegrationConfigurationError("Custom REST endpoint paths are invalid.")
    for path in paths.values():
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            raise IntegrationConfigurationError("Custom REST paths must be relative absolute-path references.")
        parsed_path = urlsplit(path)
        if parsed_path.scheme or parsed_path.netloc or parsed_path.query or parsed_path.fragment:
            raise IntegrationConfigurationError("Custom REST paths cannot contain a host, query or fragment.")
        decoded_path = parsed_path.path
        for _ in range(8):
            decoded_path = unquote(decoded_path)
        if (
            any(part in {".", ".."} for part in decoded_path.split("/"))
            or "\\" in decoded_path
            or any(ord(character) < 32 or ord(character) == 127 for character in decoded_path)
        ):
            raise IntegrationConfigurationError("Custom REST paths cannot contain traversal or control characters.")

    if mode == "oauth2_client_credentials":
        client_id = config.get("client_id")
        token_url = config.get("token_url")
        scope = config.get("scope", "")
        if not isinstance(client_id, str) or not 1 <= len(client_id) <= 255:
            raise IntegrationConfigurationError("OAuth client_id must contain 1 to 255 characters.")
        if not isinstance(token_url, str):
            raise IntegrationConfigurationError("OAuth token_url is required.")
        if not isinstance(scope, str) or len(scope) > 1000:
            raise IntegrationConfigurationError("OAuth scope is invalid.")
        validate_base_url(token_url, allow_path=True)


def _validate_credentials_for_provider(
    provider: str, config: dict[str, object], credentials: dict[str, str],
) -> None:
    expected: set[str] | None
    if provider == "urban_threads":
        expected = {"service_token"}
    else:
        mode = config.get("auth_mode", "bearer")
        expected_by_mode = {
            "none": set(),
            "bearer": {"token"},
            "api_key_header": {"api_key"},
            "oauth2_client_credentials": {"client_secret"},
        }
        expected = expected_by_mode.get(str(mode))
        if expected is None:
            raise IntegrationConfigurationError("Unsupported custom REST authentication mode.")
    if set(credentials) != expected:
        raise IntegrationConfigurationError(
            "Credential fields do not match the selected provider authentication mode."
        )
    if any(
        not value
        or len(value) > 8192
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
        for value in credentials.values()
    ):
        raise IntegrationConfigurationError(
            "Credential values must be 1 to 8192 characters without control characters."
        )
    try:
        encoded_credentials = json.dumps(
            credentials, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise IntegrationConfigurationError("Integration credentials are invalid.") from exc
    if len(encoded_credentials) > 65_536:
        raise IntegrationConfigurationError("Combined integration credentials exceed 64 KiB.")


async def delete_integration(
    session: AsyncSession, *, organization_id: UUID, integration_id: UUID,
) -> UUID:
    """Permanently remove a tenant integration and its encrypted credentials."""
    connection = await get_integration(
        session, organization_id=organization_id,
        integration_id=integration_id, lock=True,
    )
    resource_id = connection.id
    await session.delete(connection)
    await session.flush()
    return resource_id
