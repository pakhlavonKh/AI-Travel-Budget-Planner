"""Shared ORM column types and helpers."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

JSONB_VARIANT = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def sql_in_list(values: tuple[str, ...]) -> str:
    """Format a tuple of string literals for SQL CHECK (... IN (...)) clauses."""
    return ", ".join("'" + item.replace("'", "''") + "'" for item in values)
