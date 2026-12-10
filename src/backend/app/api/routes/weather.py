"""Trip weather endpoint (Issue #35): GET /api/trips/{id}/weather (owner only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.routes.trips import _get_owned_trip
from app.db.session import get_db
from app.models.user import User
from app.services.weather import WeatherService, get_weather_service

router = APIRouter(prefix="/trips", tags=["weather"])


@router.get("/{trip_id}/weather")
def get_trip_weather(
    trip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    weather: WeatherService = Depends(get_weather_service),
) -> dict[str, Any]:
    """Weather forecast / seasonal summary for the trip's destination and dates.

    Always 200 for an owned trip: if the weather provider fails the body is
    `{"available": false, "reason": "..."}` and the itinerary still works.
    """
    trip = _get_owned_trip(db, trip_id, current_user.id, include_days=False)
    return weather.trip_weather(trip.destination, trip.start_date, trip.end_date)
