"""Schemas for POST /api/itineraries/alternatives (Issue #23)."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from app.schemas.trip import GeneratedTripRead, TripCreateRequest


class AlternativesRequest(BaseModel):
    """Either a saved trip (`trip_id`) or an unsaved payload (`trip`), never both."""

    trip_id: int | None = Field(default=None, ge=1)
    trip: TripCreateRequest | None = None

    @model_validator(mode="after")
    def require_exactly_one_source(self) -> AlternativesRequest:
        if (self.trip_id is None) == (self.trip is None):
            raise ValueError("Provide exactly one of 'trip_id' or 'trip'")
        return self


class AlternativeTripRead(GeneratedTripRead):
    """Unsaved lower-cost trip (`id` is null until the client saves it)."""

    is_lower_cost_variant: bool = True
