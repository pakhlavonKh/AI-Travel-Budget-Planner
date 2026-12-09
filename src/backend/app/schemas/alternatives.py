"""Schemas for POST /api/itineraries/alternatives (Issue #23)."""

from __future__ import annotations

from datetime import date as dt_date
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.schemas.trip import (
    BudgetCategoryRead,
    BudgetMetadata,
    ItineraryDayRead,
    TripCreateRequest,
)


class AlternativesRequest(BaseModel):
    """Either a saved trip (`trip_id`) or an unsaved payload (`trip`), never both."""

    trip_id: int | None = Field(default=None, ge=1)
    trip: TripCreateRequest | None = None

    @model_validator(mode="after")
    def require_exactly_one_source(self) -> AlternativesRequest:
        if (self.trip_id is None) == (self.trip is None):
            raise ValueError("Provide exactly one of 'trip_id' or 'trip'")
        return self


class AlternativeTripRead(BaseModel):
    """Unsaved lower-cost trip (`id` is null until the client saves it)."""

    id: int | None = None
    destination: str
    start_date: dt_date
    end_date: dt_date
    duration_days: int
    travelers_count: int
    currency: str
    budget_total: float
    estimated_total: float
    remaining_budget: float
    over_budget: bool
    consumption_percentage: float
    pace: str
    interests: list[str]
    notes: str = ""
    status: str = "planned"
    is_lower_cost_variant: bool = True
    parent_trip_id: int | None = None
    budget_breakdown: list[BudgetCategoryRead]
    budget_metadata: BudgetMetadata
    days: list[ItineraryDayRead]
    created_at: datetime | None = None
    updated_at: datetime | None = None