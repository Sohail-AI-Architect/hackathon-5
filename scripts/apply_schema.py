#!/usr/bin/env python3
"""Apply schema.sql to a PostgreSQL database (used by CI and local setup)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import asyncpg

ROOT = Path(__file__).resolve().parents[1]


def to_asyncpg_dsn(database_url: str) -> str:
    """Convert SQLAlchemy asyncpg URL to a plain postgres DSN for asyncpg."""
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def apply_schema(database_url: str, schema_path: Path, retries: int, delay: float) -> None:
    dsn = to_asyncpg_dsn(database_url)
    sql = schema_path.read_text(encoding="utf-8")

    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        conn: asyncpg.Connection | None = None
        try:
            conn = await asyncpg.connect(dsn=dsn, timeout=10)
            await conn.execute(sql)
            print(f"Applied {schema_path.name} successfully.")
            return
        except Exception as exc:  # noqa: BLE001 - retried below
            last_error = exc
            if attempt >= retries:
                break
            print(f"Database not ready (attempt {attempt}/{retries}); retrying...")
            await asyncio.sleep(delay)
        finally:
            if conn is not None:
                await conn.close()

    raise RuntimeError(f"Failed to apply schema after {retries} attempt(s): {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        help="PostgreSQL URL (defaults to DATABASE_URL env var)",
    )
    parser.add_argument(
        "--schema",
        default=str(ROOT / "schema.sql"),
        help="Path to schema SQL file",
    )
    parser.add_argument("--retries", type=int, default=15)
    parser.add_argument("--delay", type=float, default=2.0)
    args = parser.parse_args()

    if not args.database_url:
        print("DATABASE_URL is required (pass --database-url or set the env var).", file=sys.stderr)
        return 2

    try:
        asyncio.run(apply_schema(args.database_url, Path(args.schema), args.retries, args.delay))
    except Exception as exc:  # noqa: BLE001
        print(f"Schema application failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
