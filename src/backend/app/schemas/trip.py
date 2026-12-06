"""Pydantic v2 trip, itinerary, and budget schemas aligned with docs/api-contract.md."""

from __future__ import annotations

from datetime import date as dt_date
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _none_to_empty_str(value: Any) -> str:
    return "" if value is None else str(value)


class BudgetCategoryRead(BaseModel):
    """Single category entry inside `budget_breakdown`."""

    model_config = ConfigDict(from_attributes=True)

    category: str
    estimated_amount: float


class BudgetMetadata(BaseModel):
    """Structured cost-estimate disclosures attached to every trip payload."""

    currency: str = ""
    is_estimate: bool = True
    includes_flights: bool = False
    includes_accommodation: bool = True
    cost_basis: str = "regional_fallback"
    cost_profile: str | None = None
    exchange_rate: float | None = None
    exchange_rate_timestamp: datetime | str | None = None
    notes: str = "Estimates exclude international flights and travel insurance."


class ActivityRead(BaseModel):
    """Activity item inside an itinerary day."""

    model_config = ConfigDict(from_attributes=True)

    period: str
    title: str
    description: str = ""
    category: str
    cost: float
    location: str = ""
    sort_order: int = 0

    @field_validator("description", "location", mode="before")
    @classmethod
    def coerce_optional_text(cls, value: Any) -> str:
        return _none_to_empty_str(value)


class ItineraryDayRead(BaseModel):
    """Single day block inside a trip itinerary."""

    model_config = ConfigDict(from_attributes=True)

    day_number: int
    date: dt_date
    title: str
    activities: list[ActivityRead] = Field(default_factory=list)


class TripSummaryRead(BaseModel):
    """Trip payload without daily itinerary blocks (returned by GET /api/trips)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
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
    status: str
    is_lower_cost_variant: bool
    parent_trip_id: int | None = None
    budget_breakdown: list[BudgetCategoryRead] = Field(default_factory=list)
    budget_metadata: BudgetMetadata = Field(default_factory=BudgetMetadata)
    created_at: datetime
    updated_at: datetime

    @field_validator("notes", mode="before")
    @classmethod
    def coerce_notes(cls, value: Any) -> str:
        return _none_to_empty_str(value)

    @field_validator("budget_metadata", mode="before")
    @classmethod
    def normalize_metadata(cls, value: Any) -> dict[str, Any]:
        if value is None or not isinstance(value, dict):
            return {}
        return value

    @model_validator(mode="after")
    def sync_metadata_currency(self) -> TripSummaryRead:
        if not self.budget_metadata.currency:
            self.budget_metadata.currency = self.currency
        return self


class TripRead(TripSummaryRead):
    """Full trip payload including ordered daily itinerary blocks."""

    days: list[ItineraryDayRead] = Field(default_factory=list)
