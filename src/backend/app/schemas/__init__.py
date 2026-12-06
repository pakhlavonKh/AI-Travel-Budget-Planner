"""Pydantic schema package exports."""

from app.schemas.trip import (
    ActivityInput,
    ActivityRead,
    BudgetCategoryRead,
    BudgetMetadata,
    ItineraryDayInput,
    ItineraryDayRead,
    TripCreateRequest,
    TripRead,
    TripSummaryRead,
    TripUpdateRequest,
)
from app.schemas.user import AuthResponse, LoginRequest, RegisterRequest, UserRead, UserUpdateRequest

__all__ = [
    "AuthResponse",
    "LoginRequest",
    "RegisterRequest",
    "UserRead",
    "UserUpdateRequest",
    "ActivityInput",
    "ActivityRead",
    "ItineraryDayInput",
    "ItineraryDayRead",
    "BudgetCategoryRead",
    "BudgetMetadata",
    "TripCreateRequest",
    "TripUpdateRequest",
    "TripSummaryRead",
    "TripRead",
]
