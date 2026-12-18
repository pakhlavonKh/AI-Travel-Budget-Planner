"""Pydantic v2 user and authentication schemas aligned with docs/api-contract.md."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.constants import CURRENCIES, INTERESTS


def _normalize_email(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip().lower()
    return value


def _strip_required_name(value: Any) -> Any:
    if value is None:
        raise ValueError("Name is required")
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Name is required")
        return trimmed
    return value


class RegisterRequest(BaseModel):
    """Payload for POST /api/auth/register."""

    name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: Any) -> Any:
        return _strip_required_name(value)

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


class UserUpdateRequest(BaseModel):
    """Payload for PUT /api/users/me (all fields optional)."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    email: EmailStr | None = None
    default_currency: str | None = None
    default_interests: list[str] | None = None

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value: Any) -> Any:
        return _strip_required_name(value)

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Enter a valid email address")
        return _normalize_email(value)

    @field_validator("default_currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str:
        if value is None or value not in CURRENCIES:
            raise ValueError(f"Currency must be one of: {', '.join(CURRENCIES)}")
        return value

    @field_validator("default_interests")
    @classmethod
    def validate_interests(cls, value: list[str] | None) -> list[str]:
        if value is None:
            raise ValueError("default_interests must be a list")
        invalid = [item for item in value if item not in INTERESTS]
        if invalid:
            raise ValueError(f"Unsupported interest(s): {', '.join(invalid)}")
        return list(dict.fromkeys(value))


class UserRead(BaseModel):
    """Public user representation returned by API endpoints (never exposes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    default_currency: str
    default_interests: list[str]
    is_admin: bool = False
    created_at: datetime
    updated_at: datetime


class AuthResponse(BaseModel):
    """Authentication response containing JWT bearer token and public user payload."""

    token: str
    token_type: str = "bearer"
    user: UserRead
