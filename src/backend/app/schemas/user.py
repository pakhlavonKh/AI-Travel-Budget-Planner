"""Pydantic v2 user schemas aligned with docs/api-contract.md."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserRead(BaseModel):
    """Public user representation returned by API endpoints (never exposes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    default_currency: str
    default_interests: list[str]
    created_at: datetime
    updated_at: datetime
