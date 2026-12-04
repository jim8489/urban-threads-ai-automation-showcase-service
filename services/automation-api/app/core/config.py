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


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings."""

    # BaseSettings loads required fields from the environment and .env file.
    return Settings()  # type: ignore[call-arg]


settings = get_settings()