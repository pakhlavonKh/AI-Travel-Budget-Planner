"""Pydantic v2 trip, itinerary, and budget schemas aligned with docs/api-contract.md."""

from __future__ import annotations

from datetime import date as dt_date
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import CATEGORIES, CURRENCIES, INTERESTS, PACES, PERIODS, STATUSES


def _none_to_empty_str(value: Any) -> str:
    return "" if value is None else str(value)


def _strip_required_str(value: Any, label: str) -> Any:
    if value is None:
        raise ValueError(f"{label} is required")
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            raise ValueError(f"{label} must not be empty")
        return trimmed
    return value


def _validate_enum(value: Any, allowed: tuple[str, ...], field_name: str) -> str:
    if value is None or value not in allowed:
        raise ValueError(f"{field_name} must be one of: {', '.join(allowed)}")
    return str(value)


def _validate_interests_list(value: Any) -> list[str]:
    if value is None:
        raise ValueError("interests must be a list")
    if not isinstance(value, list):
        raise ValueError("interests must be a list")
    invalid = [item for item in value if item not in INTERESTS]
    if invalid:
        raise ValueError(f"Unsupported interest(s): {', '.join(str(x) for x in invalid)}")
    deduped = list(dict.fromkeys(str(item) for item in value))
    if len(deduped) > 8:
        raise ValueError("At most 8 interests are allowed")
    return deduped


def _validate_days_sequence(days: list[ItineraryDayInput]) -> None:
    day_numbers = sorted(d.day_number for d in days)
    expected = list(range(1, len(days) + 1))
    if day_numbers != expected:
        raise ValueError("day_number values must be sequential from 1 to duration_days")


class ActivityInput(BaseModel):
    """Input schema for an activity inside a day block."""

    period: str
    title: str = Field(..., min_length=1, max_length=150)
    description: str = Field(default="", max_length=1000)
    category: str
    cost: Decimal = Field(..., ge=0, le=Decimal("9999999999.99"))
    location: str = Field(default="", max_length=200)
    sort_order: int | None = Field(default=None, ge=0)

    @field_validator("period")
    @classmethod
    def check_period(cls, value: str) -> str:
        return _validate_enum(value, PERIODS, "period")

    @field_validator("category")
    @classmethod
    def check_category(cls, value: str) -> str:
        return _validate_enum(value, CATEGORIES, "category")

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: Any) -> Any:
        return _strip_required_str(value, "title")

    @field_validator("description", "location", mode="before")
    @classmethod
    def clean_optional_text(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()


class ItineraryDayInput(BaseModel):
    """Input schema for a single day inside a trip itinerary."""

    day_number: int = Field(..., ge=1, le=30)
    title: str = Field(..., min_length=1, max_length=150)
    activities: list[ActivityInput] = Field(..., min_length=1)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: Any) -> Any:
        return _strip_required_str(value, "title")


class TripCreateRequest(BaseModel):
    """Payload for POST /api/trips (ignores client-supplied ids, timestamps, and totals)."""

    destination: str = Field(..., min_length=2, max_length=100)
    start_date: dt_date
    end_date: dt_date
    travelers_count: int = Field(..., ge=1, le=30)
    budget_total: Decimal = Field(..., gt=0, le=Decimal("10000000"))
    currency: str
    pace: str = "balanced"
    interests: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=1000)
    status: str = "planned"
    is_lower_cost_variant: bool = False
    parent_trip_id: int | None = Field(default=None, ge=1)
    days: list[ItineraryDayInput] = Field(..., min_length=1)

    @field_validator("destination", mode="before")
    @classmethod
    def clean_destination(cls, value: Any) -> Any:
        return _strip_required_str(value, "destination")

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str) -> str:
        return _validate_enum(value, CURRENCIES, "currency")

    @field_validator("pace")
    @classmethod
    def check_pace(cls, value: str) -> str:
        return _validate_enum(value, PACES, "pace")

    @field_validator("status")
    @classmethod
    def check_status(cls, value: str) -> str:
        return _validate_enum(value, STATUSES, "status")

    @field_validator("interests", mode="before")
    @classmethod
    def check_interests(cls, value: Any) -> list[str]:
        if value is None:
            return []
        return _validate_interests_list(value)

    @field_validator("notes", mode="before")
    @classmethod
    def clean_notes(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()

    @model_validator(mode="after")
    def validate_dates_and_days(self) -> TripCreateRequest:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        duration = (self.end_date - self.start_date).days + 1
        if duration > 30:
            raise ValueError("Trips can be at most 30 days long")
        if len(self.days) != duration:
            raise ValueError("Number of itinerary days must match trip duration")
        _validate_days_sequence(self.days)
        return self


class TripUpdateRequest(BaseModel):
    """Payload for PUT /api/trips/{id} (all fields optional)."""

    destination: str | None = Field(default=None, min_length=2, max_length=100)
    start_date: dt_date | None = None
    end_date: dt_date | None = None
    travelers_count: int | None = Field(default=None, ge=1, le=30)
    budget_total: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"))
    currency: str | None = None
    pace: str | None = None
    interests: list[str] | None = None
    notes: str | None = Field(default=None, max_length=1000)
    status: str | None = None
    days: list[ItineraryDayInput] | None = Field(default=None, min_length=1)

    @field_validator("destination", mode="before")
    @classmethod
    def clean_destination(cls, value: Any) -> Any:
        return _strip_required_str(value, "destination")

    @field_validator("start_date", "end_date", "travelers_count", "budget_total", mode="before")
    @classmethod
    def reject_explicit_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Field cannot be null")
        return value

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str | None) -> str:
        return _validate_enum(value, CURRENCIES, "currency")

    @field_validator("pace")
    @classmethod
    def check_pace(cls, value: str | None) -> str:
        return _validate_enum(value, PACES, "pace")

    @field_validator("status")
    @classmethod
    def check_status(cls, value: str | None) -> str:
        return _validate_enum(value, STATUSES, "status")

    @field_validator("interests", mode="before")
    @classmethod
    def check_interests(cls, value: Any) -> list[str]:
        return _validate_interests_list(value)

    @field_validator("notes", mode="before")
    @classmethod
    def clean_notes(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()

    @field_validator("days", mode="before")
    @classmethod
    def reject_null_days(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("days cannot be null")
        return value

    @model_validator(mode="after")
    def validate_days_if_present(self) -> TripUpdateRequest:
        if self.days is not None:
            _validate_days_sequence(self.days)
        return self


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
    exchange_rate_source: str | None = None
    exchange_rate_base: str = "USD"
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


class TripGenerateRequest(BaseModel):
    """Payload for POST /api/itineraries/generate (TripRequest in docs/api-contract.md)."""

    destination: str = Field(..., min_length=2, max_length=100)
    start_date: dt_date
    end_date: dt_date
    travelers_count: int = Field(..., ge=1, le=30)
    budget_total: Decimal = Field(..., gt=0, le=Decimal("10000000"))
    currency: str
    pace: str = "balanced"
    interests: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=1000)
    prompt: str = Field(default="", max_length=1000)

    @field_validator("destination", mode="before")
    @classmethod
    def clean_destination(cls, value: Any) -> Any:
        return _strip_required_str(value, "destination")

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str) -> str:
        return _validate_enum(value, CURRENCIES, "currency")

    @field_validator("pace")
    @classmethod
    def check_pace(cls, value: str) -> str:
        return _validate_enum(value, PACES, "pace")

    @field_validator("interests", mode="before")
    @classmethod
    def check_interests(cls, value: Any) -> list[str]:
        if value is None:
            return []
        return _validate_interests_list(value)

    @field_validator("notes", "prompt", mode="before")
    @classmethod
    def clean_optional_text(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()

    @model_validator(mode="after")
    def validate_dates(self) -> TripGenerateRequest:
        if self.start_date < dt_date.today():
            raise ValueError("start_date cannot be in the past")
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        duration = (self.end_date - self.start_date).days + 1
        if duration > 30:
            raise ValueError("Trips can be at most 30 days long")
        return self


class GeneratedTripRead(BaseModel):
    """Unsaved Trip payload returned by /api/itineraries/generate and /alternatives (id = null)."""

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
    is_lower_cost_variant: bool = False
    parent_trip_id: int | None = None
    budget_breakdown: list[BudgetCategoryRead] = Field(default_factory=list)
    budget_metadata: BudgetMetadata = Field(default_factory=BudgetMetadata)
    days: list[ItineraryDayRead] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None
