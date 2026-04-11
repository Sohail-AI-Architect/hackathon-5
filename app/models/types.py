"""
Custom SQLAlchemy Types

User-defined types for PostgreSQL-specific features.
"""

from sqlalchemy.types import TypeDecorator, UserDefinedType
from sqlalchemy.dialects.postgresql import JSONB, ARRAY
from typing import Optional


class Vector(UserDefinedType):
    """
    PostgreSQL pgvector VECTOR type.

    Requires the pgvector extension to be installed in the database.
    """

    def __init__(self, dimensions: int = 1536):
        self.dimensions = dimensions

    def get_col_spec(self, **kwargs):
        return f"VECTOR({self.dimensions})"

    def bind_expression(self, bindvalue):
        return bindvalue

    def column_expression(self, col):
        return col

    def adapt(self, impl, **kwargs):
        return impl

    def literal_processor(self, dialect):
        def process(value):
            if value is None:
                return None
            # Convert to PostgreSQL vector string format
            return f"[{','.join(map(str, value))}]"
        return process

    def __repr__(self):
        return f"Vector({self.dimensions})"
