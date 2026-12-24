"""Configuration, logging, and .env.example safety tests."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import structlog

from app.core.config import Settings, get_settings, parse_csv_setting
from app.core.logging_config import get_logger, setup_logging

ROOT = Path(__file__).resolve().parents[1]


def test_parse_csv_setting_variants():
    assert parse_csv_setting(None) == []
    assert parse_csv_setting("") == []
    assert parse_csv_setting("a, b ,,c") == ["a", "b", "c"]
    assert parse_csv_setting(["a", "b"]) == ["a", "b"]
    assert parse_csv_setting('["a", "b"]') == ["a", "b"]
    assert parse_csv_setting("[not-json") == ["[not-json"]


def test_settings_load_from_test_environment():
    settings = get_settings()
    assert settings.APP_NAME == "Customer Success Digital FTE"
    assert settings.OPENROUTER_BASE_URL.startswith("https://")
    assert "asyncpg" in str(settings.DATABASE_URL)
    assert settings.LOG_LEVEL == settings.LOG_LEVEL.upper()
    assert settings.cors_origins_list == ["http://localhost:3000", "http://localhost:8000"]
    assert "testserver" in settings.allowed_hosts_list


def test_log_level_normalized_to_uppercase(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "debug")
    settings = Settings()
    assert settings.LOG_LEVEL == "DEBUG"


def test_env_example_contains_only_safe_placeholders():
    content = (ROOT / ".env.example").read_text(encoding="utf-8")
    values = {}
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key] = value

    assert values["OPENROUTER_API_KEY"] == "your-openrouter-api-key"
    assert "replace" in values["DATABASE_URL"] or "username:password" in values["DATABASE_URL"]
    assert values["TWILIO_AUTH_TOKEN"] == "your-twilio-auth-token"
    assert values["TWILIO_ACCOUNT_SID"] == "your-twilio-account-sid"
    # Real OpenRouter keys are long tokens starting with "sk-or-".
    assert not values["OPENROUTER_API_KEY"].startswith("sk-")


def test_structlog_configured_and_keyword_logging(monkeypatch, capsys):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    setup_logging()
    try:
        assert structlog.is_configured()
        logger = get_logger("test.logger")
        logger.info("structured event", answer=42, marker="kw-log-ok")
        captured = capsys.readouterr().out
        assert "structured event" in captured
        assert "kw-log-ok" in captured
    finally:
        # Restore test logging configuration for subsequent tests.
        setup_logging()


def test_logging_level_filtering(capsys):
    logging.getLogger("test").debug("hidden")
    logger = get_logger("test.level")
    logger.debug("debug-message-should-be-filtered")
    captured = capsys.readouterr().out
    assert "debug-message-should-be-filtered" not in captured


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("INFO", "INFO"),
        ("warning", "WARNING"),
        ("Error", "ERROR"),
    ],
)
def test_log_level_values(raw, expected, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", raw)
    assert Settings().LOG_LEVEL == expected
