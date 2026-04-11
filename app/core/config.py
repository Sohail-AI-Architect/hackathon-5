"""
Application Configuration

Loads environment variables and provides configuration settings.
"""

import os
from functools import lru_cache
from typing import Optional
from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings with environment variable support."""

    # Application
    APP_NAME: str = "Customer Success Digital FTE"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = Field(default=False, env="DEBUG")

    # Database
    DATABASE_URL: PostgresDsn = Field(..., env="DATABASE_URL")

    # OpenRouter (All LLM calls - inference + embeddings)
    OPENROUTER_API_KEY: str = Field(..., env="OPENROUTER_API_KEY")
    OPENROUTER_BASE_URL: str = Field(
        default="https://openrouter.ai/api/v1",
        env="OPENROUTER_BASE_URL"
    )
    OPENROUTER_HTTP_REFERER: Optional[str] = Field(
        default=None,
        env="OPENROUTER_HTTP_REFERER"
    )
    OPENROUTER_X_TITLE: Optional[str] = Field(
        default=None,
        env="OPENROUTER_X_TITLE"
    )
    LLM_MODEL: str = Field(
        default="openrouter/auto",
        env="LLM_MODEL"
    )
    EMBEDDING_MODEL: str = Field(
        default="text-embedding-3-small",
        env="EMBEDDING_MODEL"
    )

    # Kafka
    KAFKA_BOOTSTRAP_SERVERS: str = Field(default="localhost:9092", env="KAFKA_BOOTSTRAP_SERVERS")
    KAFKA_GROUP_ID: str = Field(default="customer-success-worker", env="KAFKA_GROUP_ID")

    # Logging
    LOG_LEVEL: str = Field(default="INFO", env="LOG_LEVEL")

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


settings = get_settings()
