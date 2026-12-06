"""Custom domain exceptions formatted per docs/api-contract.md."""

from __future__ import annotations


class FieldValidationError(Exception):
    """Raised for cross-field or business validation errors returning HTTP 422."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        self.message = message
        super().__init__(message)
