"""Schemas for lower-cost itinerary generation."""

from __future__ import annotations

from pydantic import BaseModel, model_validator

from app.schemas.trip import TripCreateRequest, TripRead


class AlternativesRequest(BaseModel):
    """Request containing either a saved trip id or an unsaved trip payload."""

    trip_id: int | None = None
    trip: TripCreateRequest | None = None

    @model_validator(mode="after")
    def require_exactly_one_source(self) -> AlternativesRequest:
        if (self.trip_id is None) == (self.trip is None):
            raise ValueError("Provide exactly one of trip_id or trip")
        return self


class AlternativeTripRead(TripRead):
    """Unsaved lower-cost variant returned by the itinerary service."""

    id: int | None = None
