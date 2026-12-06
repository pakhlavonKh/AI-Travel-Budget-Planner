"""Pydantic v2 user and authentication schemas aligned with docs/api-contract.md."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _normalize_email(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip().lower()
    return value


class RegisterRequest(BaseModel):
    """Payload for POST /api/auth/register."""

    name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: Any) -> Any:
        if isinstance(value, str):
            trimmed = value.strip()
            if not trimmed:
                raise ValueError("Name is required")
            return trimmed
        return value

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: Any) -> Any:
        return _normalize_email(value)


class LoginRequest(BaseModel):
    """Payload for POST /api/auth/login."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: Any) -> Any:
        return _normalize_email(value)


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


class AuthResponse(BaseModel):
    """Authentication response containing JWT bearer token and public user payload."""

    token: str
    token_type: str = "bearer"
    user: UserRead
