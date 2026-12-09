"""Shared pytest configuration."""

from __future__ import annotations

import os


os.environ.setdefault(
    "SECRET_KEY",
    "test-only-secret-key-that-is-long-enough-for-jwt-signing",
)
