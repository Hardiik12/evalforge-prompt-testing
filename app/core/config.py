"""Application configuration using Pydantic Settings."""

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """EvalForge Project 04 runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "evalforge-prompt-testing"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    HOST: str = "0.0.0.0"
    PORT: int = 8003

    # Database
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./evalforge_prompt_test.db",
        description="Async database connection string (SQLite aiosqlite or PostgreSQL asyncpg)",
    )

    # Inter-Service Authentication (Orchestrator to P04)
    SERVICE_TOKEN: str = Field(
        default="dev_secret_token_123",
        validation_alias=AliasChoices(
            "SERVICE_TOKEN",
            "EVALFORGE_SERVICE_TOKEN",
            "P04_SERVICE_TOKEN",
            "SERVICE_SECRET_TOKEN",
        ),
    )

    @model_validator(mode="after")
    def validate_production_credentials(self) -> "Settings":
        if (self.ENVIRONMENT or "").strip().lower() == "production":
            insecure_defaults = {"dev_secret_token_123", "default_secret", "secret", "password"}
            if (self.SERVICE_TOKEN or "").strip() in insecure_defaults:
                raise ValueError(
                    "Insecure production configuration: SERVICE_TOKEN must be configured with a cryptographically secure value in production mode"
                )
        return self

    # Logging
    LOG_LEVEL: str = "INFO"


settings = Settings()
