"""
Custom SQLAlchemy Types

User-defined types for PostgreSQL-specific features.
"""

from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy.types import UserDefinedType


def _vector_to_str(value: Any) -> str | None:
    """Serialize a Python sequence to pgvector's text representation."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, Iterable):
        return "[" + ",".join(str(float(item)) for item in value) + "]"
    return str(value)


def _str_to_vector(value: Any) -> list[float] | None:
    """Parse pgvector's text representation into a list of floats."""
    if value is None:
        return None
    if isinstance(value, str):
        inner = value.strip().strip("[]")
        if not inner:
            return []
        return [float(item) for item in inner.split(",")]
    if isinstance(value, (list, tuple)):
        return [float(item) for item in value]
    return list(value)


class Vector(UserDefinedType):
    """
    PostgreSQL pgvector VECTOR type.

    Requires the pgvector extension to be installed in the database.
    """

    cache_ok = True

    def __init__(self, dimensions: int = 1536):
        self.dimensions = dimensions

    def get_col_spec(self, **kwargs):
        return f"VECTOR({self.dimensions})"

    def bind_processor(self, dialect):
        def process(value):
            return _vector_to_str(value)

        return process

    def result_processor(self, dialect, coltype):
        def process(value):
            return _str_to_vector(value)

        return process

    def literal_processor(self, dialect):
        def process(value):
            return _vector_to_str(value)

        return process

    def __repr__(self):
        return f"Vector({self.dimensions})"
