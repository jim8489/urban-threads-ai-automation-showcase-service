
from functools import lru_cache
from pathlib import Path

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


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings."""

    return Settings()  # type: ignore[call-arg]


settings = get_settings()
