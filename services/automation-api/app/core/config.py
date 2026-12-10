import base64
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ENV_FILE = next(
    (parent / ".env" for parent in Path(__file__).resolve().parents if (parent / ".env").is_file()),
    None,
)


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )
    # Authentication email delivery

    email_delivery_mode: Literal["console", "smtp"] = Field(
        default="console",
        validation_alias="AUTH_EMAIL_DELIVERY_MODE",
    )

    auth_frontend_base_url: str = Field(
        default="http://localhost:3000",
        validation_alias="AUTH_FRONTEND_BASE_URL",
    )

    email_from_address: str = Field(
        default="no-reply@urban-threads.local",
        validation_alias="AUTH_EMAIL_FROM_ADDRESS",
    )

    smtp_host: str | None = Field(
        default=None,
        validation_alias="SMTP_HOST",
    )

    smtp_port: int = Field(
        default=587,
        ge=1,
        le=65535,
        validation_alias="SMTP_PORT",
    )

    smtp_username: str | None = Field(
        default=None,
        validation_alias="SMTP_USERNAME",
    )

    smtp_password: SecretStr | None = Field(
        default=None,
        validation_alias="SMTP_PASSWORD",
    )

    smtp_use_starttls: bool = Field(
        default=True,
        validation_alias="SMTP_USE_STARTTLS",
    )
    # Independent authentication security secrets

    auth_rate_limit_hash_secret: SecretStr | None = Field(
        default=None,
        validation_alias="AUTH_RATE_LIMIT_HASH_SECRET",
    )

    # Organization invitation policy
    auth_invitation_ttl_seconds: int = Field(
        default=604800,
        ge=3600,
        le=1209600,
        validation_alias="AUTH_INVITATION_TTL_SECONDS",
    )
    auth_registration_email_limit: int = Field(
        default=3,
        ge=1,
        le=1000,
        validation_alias="AUTH_REGISTRATION_EMAIL_LIMIT",
    )

    auth_email_action_ip_limit: int = Field(
        default=20,
        ge=1,
        le=1000,
        validation_alias="AUTH_EMAIL_ACTION_IP_LIMIT",
    )

    auth_email_action_email_limit: int = Field(
        default=5,
        ge=1,
        le=1000,
        validation_alias="AUTH_EMAIL_ACTION_EMAIL_LIMIT",
    )

    auth_email_action_rate_window_seconds: int = Field(
        default=3600,
        ge=60,
        le=86400,
        validation_alias="AUTH_EMAIL_ACTION_RATE_WINDOW_SECONDS",
    )

    # Token expiration policies

    auth_email_verification_ttl_seconds: int = Field(
        default=86400,
        ge=300,
        le=604800,
        validation_alias="AUTH_EMAIL_VERIFICATION_TTL_SECONDS",
    )

    auth_password_reset_ttl_seconds: int = Field(
        default=1800,
        ge=300,
        le=86400,
        validation_alias="AUTH_PASSWORD_RESET_TTL_SECONDS",
    )

    app_name: str = "Urban Threads Automation API"

    app_env: str = Field(
        default="development",
        validation_alias="APP_ENV",
    )

    database_url: str = Field(
        validation_alias="AUTOMATION_DATABASE_URL",
    )

    cors_origins_raw: str = Field(
        default="http://localhost:3000,http://localhost:5173",
        validation_alias="AUTOMATION_CORS_ORIGINS",
    )

    service_token: SecretStr = Field(
        validation_alias="AUTOMATION_SERVICE_TOKEN",
    )

    urban_threads_api_base_url: str = Field(
        default="http://127.0.0.1:8001",
        validation_alias="URBAN_THREADS_API_BASE_URL",
    )

    # Tenant integration credential encryption. The key ring is JSON:
    # {"key-id": "base64-encoded-32-byte-AES-key"}.
    integration_encryption_keys_raw: str = Field(
        default="",
        validation_alias="INTEGRATION_ENCRYPTION_KEYS",
    )
    integration_active_encryption_key_id: str = Field(
        default="v1",
        validation_alias="INTEGRATION_ACTIVE_ENCRYPTION_KEY_ID",
    )
    integration_allowed_hosts_raw: str = Field(
        default="localhost,127.0.0.1",
        validation_alias="INTEGRATION_ALLOWED_HOSTS",
    )

    # Durable webhook ingress, processing and delivery controls.
    webhook_signature_tolerance_seconds: int = Field(
        default=300,
        ge=30,
        le=900,
        validation_alias="WEBHOOK_SIGNATURE_TOLERANCE_SECONDS",
    )
    webhook_max_payload_bytes: int = Field(
        default=1_048_576,
        ge=1024,
        le=10_485_760,
        validation_alias="WEBHOOK_MAX_PAYLOAD_BYTES",
    )
    webhook_outbound_timeout_seconds: float = Field(
        default=10.0,
        ge=1.0,
        le=60.0,
        validation_alias="WEBHOOK_OUTBOUND_TIMEOUT_SECONDS",
    )
    webhook_worker_lease_seconds: int = Field(
        default=120,
        ge=30,
        le=900,
        validation_alias="WEBHOOK_WORKER_LEASE_SECONDS",
    )
    webhook_max_attempts: int = Field(
        default=10,
        ge=1,
        le=50,
        validation_alias="WEBHOOK_MAX_ATTEMPTS",
    )
    webhook_retry_base_seconds: int = Field(
        default=30,
        ge=1,
        le=3600,
        validation_alias="WEBHOOK_RETRY_BASE_SECONDS",
    )
    webhook_ingress_rate_limit_per_minute: int = Field(
        default=120,
        ge=1,
        le=10000,
        validation_alias="WEBHOOK_INGRESS_RATE_LIMIT_PER_MINUTE",
    )
    webhook_payload_retention_days: int = Field(
        default=90,
        ge=7,
        le=3650,
        validation_alias="WEBHOOK_PAYLOAD_RETENTION_DAYS",
    )

    # Tenant knowledge embeddings. Disabled by default; lexical search remains available.
    rag_embedding_enabled: bool = Field(default=False, validation_alias="RAG_EMBEDDING_ENABLED")
    rag_embedding_base_url: str = Field(
        default="http://host.docker.internal:11434/api/embed",
        validation_alias="RAG_EMBEDDING_BASE_URL",
    )
    rag_embedding_model: str = Field(default="bge-m3", validation_alias="RAG_EMBEDDING_MODEL")
    rag_embedding_dimensions: int = Field(
        default=1024, ge=1024, le=1024, validation_alias="RAG_EMBEDDING_DIMENSIONS"
    )

    # M8/M9 global emergency stop. Defaults off in the local showcase.
    ai_global_kill_switch: bool = Field(default=False, validation_alias="AI_GLOBAL_KILL_SWITCH")

    # Patch 5-7 connector monitoring and operations alert thresholds.
    integration_health_check_interval_seconds: int = Field(
        default=300, ge=30, le=86400,
        validation_alias="INTEGRATION_HEALTH_CHECK_INTERVAL_SECONDS",
    )
    integration_health_check_timeout_seconds: float = Field(
        default=10.0, ge=1.0, le=60.0,
        validation_alias="INTEGRATION_HEALTH_CHECK_TIMEOUT_SECONDS",
    )
    integration_health_check_batch_size: int = Field(
        default=50, ge=1, le=500,
        validation_alias="INTEGRATION_HEALTH_CHECK_BATCH_SIZE",
    )
    operations_alert_failure_threshold: int = Field(
        default=3, ge=2, le=10,
        validation_alias="OPERATIONS_ALERT_FAILURE_THRESHOLD",
    )
    operations_usage_warning_percent: int = Field(
        default=80, ge=50, le=99,
        validation_alias="OPERATIONS_USAGE_WARNING_PERCENT",
    )

    # M5 AI provider: operator-managed, never tenant-configurable.
    ai_llm_base_url: str = Field(
        default="https://api.groq.com/openai/v1",
        validation_alias="AI_LLM_BASE_URL",
    )
    ai_llm_model: str = Field(
        default="openai/gpt-oss-120b",
        min_length=1,
        max_length=160,
        validation_alias="AI_LLM_MODEL",
    )
    ai_llm_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="AI_LLM_API_KEY",
    )
    ai_llm_timeout_seconds: float = Field(
        default=25.0,
        ge=3.0,
        le=90.0,
        validation_alias="AI_LLM_TIMEOUT_SECONDS",
    )
    ai_llm_max_tokens: int = Field(
        default=768,
        ge=128,
        le=4096,
        validation_alias="AI_LLM_MAX_TOKENS",
    )
    ai_widget_session_limit_per_minute: int = Field(
        default=12,
        ge=1,
        le=100,
        validation_alias="AI_WIDGET_SESSION_LIMIT_PER_MINUTE",
    )
    ai_widget_message_limit_per_minute: int = Field(
        default=30,
        ge=1,
        le=300,
        validation_alias="AI_WIDGET_MESSAGE_LIMIT_PER_MINUTE",
    )
    ai_widget_session_ttl_seconds: int = Field(
        default=86400,
        ge=300,
        le=604800,
        validation_alias="AI_WIDGET_SESSION_TTL_SECONDS",
    )

    auth_session_ttl_seconds: int = Field(
        default=43200,
        ge=900,
        le=604800,
        validation_alias="AUTH_SESSION_TTL_SECONDS",
    )

    auth_cookie_name: str = Field(
        default="urban_threads_session",
        validation_alias="AUTH_COOKIE_NAME",
    )

    csrf_cookie_name: str = Field(
        default="urban_threads_csrf",
        validation_alias="CSRF_COOKIE_NAME",
    )

    auth_cookie_domain: str | None = Field(
        default=None,
        validation_alias="AUTH_COOKIE_DOMAIN",
    )
    auth_login_ip_limit: int = Field(
        default=60,
        ge=1,
        le=10000,
        validation_alias="AUTH_LOGIN_IP_LIMIT",
    )

    auth_login_email_limit: int = Field(
        default=10,
        ge=1,
        le=1000,
        validation_alias="AUTH_LOGIN_EMAIL_LIMIT",
    )

    auth_login_rate_window_seconds: int = Field(
        default=900,
        ge=60,
        le=86400,
        validation_alias="AUTH_LOGIN_RATE_WINDOW_SECONDS",
    )

    auth_registration_ip_limit: int = Field(
        default=5,
        ge=1,
        le=1000,
        validation_alias="AUTH_REGISTRATION_IP_LIMIT",
    )

    auth_registration_rate_window_seconds: int = Field(
        default=3600,
        ge=60,
        le=604800,
        validation_alias="AUTH_REGISTRATION_RATE_WINDOW_SECONDS",
    )

    @property
    def cors_origins(self) -> list[str]:
        """Return normalized CORS origins."""

        return [
            origin.strip().rstrip("/")
            for origin in self.cors_origins_raw.split(",")
            if origin.strip()
        ]

    @property
    def integration_allowed_hosts(self) -> frozenset[str]:
        """Return exact, normalized hostnames approved for outbound integrations."""

        return frozenset(
            host.strip().lower().rstrip(".")
            for host in self.integration_allowed_hosts_raw.split(",")
            if host.strip()
        )

    @property
    def is_production(self) -> bool:
        """Return whether the application runs in production mode."""

        return self.app_env.lower() == "production"

    @property
    def cookie_domain(self) -> str | None:
        """Return a normalized cookie domain, if configured."""

        domain = self.auth_cookie_domain
        return domain.strip() or None if domain else None

    @property
    def rate_limit_hash_key(self) -> bytes:
        """Return the dedicated rate-limit HMAC key.

        Development may fall back to the service token to avoid
        forcing a local environment migration. Production must use
        a separate, explicitly configured secret.
        """

        secret = self.auth_rate_limit_hash_secret

        if secret is None:
            if self.is_production:
                raise RuntimeError("AUTH_RATE_LIMIT_HASH_SECRET must be configured in production.")

            secret = self.service_token

        value = secret.get_secret_value()

        if len(value) < 32:
            raise RuntimeError(
                "The authentication rate-limit HMAC secret must contain at least 32 characters."
            )

        return value.encode("utf-8")

    def validate_production_security(self) -> None:
        """Validate identity-related production security configuration."""

        errors: list[str] = []

        rate_secret = self.auth_rate_limit_hash_secret

        if rate_secret is None or len(rate_secret.get_secret_value()) < 32:
            errors.append("AUTH_RATE_LIMIT_HASH_SECRET must be at least 32 characters")

        if self.email_delivery_mode != "smtp":
            errors.append("AUTH_EMAIL_DELIVERY_MODE must be smtp")

        if not self.smtp_host:
            errors.append("SMTP_HOST must be configured")

        if self.smtp_port != 465 and not self.smtp_use_starttls:
            errors.append("Production SMTP must use implicit TLS or STARTTLS")

        if not self.auth_frontend_base_url.startswith("https://"):
            errors.append("AUTH_FRONTEND_BASE_URL must use HTTPS")

        if not self.cors_origins:
            errors.append("At least one CORS origin must be configured")

        if any(not origin.startswith("https://") for origin in self.cors_origins):
            errors.append("Production CORS origins must use HTTPS")

        if len(self.service_token.get_secret_value()) < 32:
            errors.append("AUTOMATION_SERVICE_TOKEN must be at least 32 characters")

        # The encryption key ring is mandatory in production. Old keys must
        # remain configured until the integration key-rotation command has
        # re-encrypted every record and backups have been verified.
        try:
            key_values = json.loads(self.integration_encryption_keys_raw)
            if not isinstance(key_values, dict) or not key_values:
                raise ValueError("empty key ring")
            if self.integration_active_encryption_key_id not in key_values:
                raise ValueError("active key is missing")
            for encoded_key in key_values.values():
                if not isinstance(encoded_key, str):
                    raise ValueError("key must be base64 text")
                decoded_key = base64.b64decode(encoded_key, validate=True)
                if len(decoded_key) != 32:
                    raise ValueError("AES key must be 32 bytes")
        except (ValueError, TypeError, json.JSONDecodeError):
            errors.append(
                "INTEGRATION_ENCRYPTION_KEYS must be a valid key ring containing "
                "the active 32-byte AES-256 key"
            )

        allowed_hosts = self.integration_allowed_hosts
        if not allowed_hosts:
            errors.append("INTEGRATION_ALLOWED_HOSTS must contain approved hostnames")
        if any("*" in host or "/" in host or "://" in host for host in allowed_hosts):
            errors.append(
                "INTEGRATION_ALLOWED_HOSTS must contain exact hostnames, not wildcards or URLs"
            )
        if any(host in {"localhost", "127.0.0.1", "::1"} for host in allowed_hosts):
            errors.append(
                "Production INTEGRATION_ALLOWED_HOSTS cannot include localhost or loopback"
            )

        smtp_password_value = (
            self.smtp_password.get_secret_value() if self.smtp_password is not None else ""
        )

        if bool(self.smtp_username) != bool(smtp_password_value):
            errors.append("SMTP_USERNAME and SMTP_PASSWORD must be configured together")

        if errors:
            raise RuntimeError("Production security configuration is invalid: " + "; ".join(errors))


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings."""

    return Settings()  # type: ignore[call-arg]


settings = get_settings()
