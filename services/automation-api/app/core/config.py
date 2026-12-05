from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ENV_FILE = next(
    (
        parent / ".env"
        for parent in Path(__file__).resolve().parents
        if (parent / ".env").is_file()
    ),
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
                raise RuntimeError(
                    "AUTH_RATE_LIMIT_HASH_SECRET must be configured "
                    "in production."
                )

            secret = self.service_token

        value = secret.get_secret_value()

        if len(value) < 32:
            raise RuntimeError(
                "The authentication rate-limit HMAC secret "
                "must contain at least 32 characters."
            )

        return value.encode("utf-8")
    
    def validate_production_security(self) -> None:
        """Validate identity-related production security configuration."""

        errors: list[str] = []

        rate_secret = self.auth_rate_limit_hash_secret

        if (
            rate_secret is None
            or len(rate_secret.get_secret_value()) < 32
        ):
            errors.append(
                "AUTH_RATE_LIMIT_HASH_SECRET must be at least 32 characters"
            )

        if self.email_delivery_mode != "smtp":
            errors.append(
                "AUTH_EMAIL_DELIVERY_MODE must be smtp"
            )

        if not self.smtp_host:
            errors.append("SMTP_HOST must be configured")

        if (
            self.smtp_port != 465
            and not self.smtp_use_starttls
        ):
            errors.append(
                "Production SMTP must use implicit TLS or STARTTLS"
            )

        if not self.auth_frontend_base_url.startswith("https://"):
            errors.append(
                "AUTH_FRONTEND_BASE_URL must use HTTPS"
            )

        if not self.cors_origins:
            errors.append("At least one CORS origin must be configured")

        if any(
            not origin.startswith("https://")
            for origin in self.cors_origins
        ):
            errors.append(
                "Production CORS origins must use HTTPS"
            )

        if len(self.service_token.get_secret_value()) < 32:
            errors.append(
                "AUTOMATION_SERVICE_TOKEN must be at least 32 characters"
            )

        smtp_password_value = (
            self.smtp_password.get_secret_value()
            if self.smtp_password is not None
            else ""
        )

        if bool(self.smtp_username) != bool(smtp_password_value):
            errors.append(
                "SMTP_USERNAME and SMTP_PASSWORD must be configured together"
            )

        if errors:
            raise RuntimeError(
                "Production security configuration is invalid: "
                + "; ".join(errors)
            )
@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings."""

    return Settings()  # type: ignore[call-arg]
settings = get_settings()
