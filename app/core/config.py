"""
Application Configuration

Loads environment variables and provides typed settings for the application.
Comma-separated env values are accepted for list-style settings so they work
with every pydantic-settings 2.x release.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic import Field, PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_csv_setting(value: Any) -> list[str]:
    """Parse a comma-separated (or JSON list) configuration value."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    return [item.strip() for item in text.split(",") if item.strip()]


class Settings(BaseSettings):
    """Application settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    APP_NAME: str = "Customer Success Digital FTE"
    APP_VERSION: str = "1.1.0"
    APP_ENV: str = Field(default="development")
    DEBUG: bool = Field(default=False)

    # Database
    DATABASE_URL: PostgresDsn = Field(...)

    # OpenRouter (LLM inference + embeddings)
    OPENROUTER_API_KEY: str = Field(...)
    OPENROUTER_BASE_URL: str = Field(default="https://openrouter.ai/api/v1")
    OPENROUTER_HTTP_REFERER: str | None = Field(default=None)
    OPENROUTER_X_TITLE: str | None = Field(default=None)
    LLM_MODEL: str = Field(default="openrouter/auto")
    EMBEDDING_MODEL: str = Field(default="text-embedding-3-small")

    # Kafka
    KAFKA_BOOTSTRAP_SERVERS: str = Field(default="localhost:9092")
    KAFKA_GROUP_ID: str = Field(default="customer-success-worker")

    # Logging
    LOG_LEVEL: str = Field(default="INFO")

    # HTTP security (comma-separated values accepted in env/.env)
    CORS_ORIGINS: str = Field(default="http://localhost:3000,http://localhost:8000")
    ALLOWED_HOSTS: str = Field(default="localhost,127.0.0.1,testserver")

    # Twilio WhatsApp
    TWILIO_ACCOUNT_SID: str | None = Field(default=None)
    TWILIO_AUTH_TOKEN: str | None = Field(default=None)
    TWILIO_WHATSAPP_NUMBER: str | None = Field(default=None)

    # Gmail (OAuth installed-app flow; token/credential files are gitignored)
    DEFAULT_SENDER_EMAIL: str | None = Field(default=None)
    GMAIL_CREDENTIALS_FILE: str = Field(default="gmail_credentials.json")
    GMAIL_TOKEN_FILE: str = Field(default="gmail_token.json")

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> Any:
        return str(value).upper() if value is not None else "INFO"

    @property
    def cors_origins_list(self) -> list[str]:
        """CORS origins as a validated list."""
        return parse_csv_setting(self.CORS_ORIGINS)

    @property
    def allowed_hosts_list(self) -> list[str]:
        """TrustedHost allowlist as a validated list."""
        return parse_csv_setting(self.ALLOWED_HOSTS)


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


settings = get_settings()
