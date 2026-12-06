"""Password hashing (bcrypt) and JWT Bearer token utilities."""

from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import settings

_LONG_PASSWORD_PREFIX = "sha256$"
_MAX_BCRYPT_BYTES = 72


class TokenError(ValueError):
    """Raised when a JWT cannot be decoded or fails validation."""


def _sha256_b64(raw: bytes) -> bytes:
    return base64.b64encode(hashlib.sha256(raw).digest())


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt (pre-hashing passwords > 72 bytes)."""
    raw = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    if len(raw) <= _MAX_BCRYPT_BYTES:
        return bcrypt.hashpw(raw, salt).decode("utf-8")
    digest_hash = bcrypt.hashpw(_sha256_b64(raw), salt).decode("utf-8")
    return f"{_LONG_PASSWORD_PREFIX}{digest_hash}"


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not plain_password or not password_hash:
        return False
    raw = plain_password.encode("utf-8")
    try:
        if password_hash.startswith(_LONG_PASSWORD_PREFIX):
            stored = password_hash[len(_LONG_PASSWORD_PREFIX):].encode("utf-8")
            return bcrypt.checkpw(_sha256_b64(raw), stored)
        if len(raw) > _MAX_BCRYPT_BYTES:
            return False
        return bcrypt.checkpw(raw, password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(
    subject: int | str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token for the given subject (user id)."""
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.JWT_EXPIRE_MINUTES))
    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token, raising TokenError on failure."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenError("Invalid or expired token") from exc

    if not payload.get("sub"):
        raise TokenError("Token missing subject claim")
    return payload
