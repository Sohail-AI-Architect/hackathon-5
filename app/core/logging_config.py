"""
Logging Configuration

Structured logging via structlog. Every module gets a bound structlog logger so
keyword-style events work consistently (e.g. logger.info("event", key=value)).
Development renders human-readable lines; production renders JSON.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

import structlog


class _StdoutProxy:
    """File-like proxy that resolves ``sys.stdout`` on every write.

    Capturing the stream at configuration time would keep a stale reference
    after test runners or reloaders replace ``sys.stdout``. Resolving it lazily
    keeps log output attached to the current stream.
    """

    def write(self, message: str) -> int:
        return sys.stdout.write(message)

    def flush(self) -> None:
        sys.stdout.flush()


def _configured() -> bool:
    return bool(structlog.is_configured())


def setup_logging() -> None:
    """Configure structlog and standard logging for the application."""
    log_level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    log_level = getattr(logging, log_level_name, logging.INFO)

    # Standard library logging (used by uvicorn, sqlalchemy, third-party libs)
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    handler = logging.StreamHandler(_StdoutProxy())
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root_logger.addHandler(handler)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if os.getenv("APP_ENV", "development").lower() == "production":
        renderer: Any = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=False)

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.PrintLoggerFactory(file=_StdoutProxy()),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> Any:
    """Return a structlog logger supporting keyword-style structured events."""
    if not _configured():
        # Default structlog behaviour already accepts keyword arguments; keep
        # output stable even when a module is imported outside the app entrypoint.
        setup_logging()
    return structlog.get_logger(name)
