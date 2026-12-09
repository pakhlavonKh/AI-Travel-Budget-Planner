"""Tests for lower-cost itinerary generation."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas.alternatives import AlternativesRequest
from app.schemas.trip import TripCreateRequest
from app.services.alternatives import generate_lower_cost_alternative, source_from_payload
from app.services.itinerary_validator import ItineraryValidationError
from app.services.llm_client import FakeLLMClient


def _trip_payload() -> TripCreateRequest:
    return TripCreateRequest(
        destination="Rome",
        start_date=date(2027, 6, 1),
        end_date=date(2027, 6, 1),
        travelers_count=2,
        budget_total=500,
        currency="EUR",
        pace="balanced",
        days=[
            {
                "day_number": 1,
                "title": "Rome",
                "activities": [
                    {
                        "period": "Morning",
                        "title": "Museum",
                        "description": "Visit",
                        "category": "Attractions & Activities",
                        "cost": 100,
                        "location": "Rome",
                        "sort_order": 0,
                    },
                    {
                        "period": "Afternoon",
                        "title": "Lunch",
                        "description": "Eat",
                        "category": "Food",
                        "cost": 40,
                        "location": "Rome",
                        "sort_order": 1,
                    },
                    {
                        "period": "Evening",
                        "title": "Walk",
                        "description": "Walk",
                        "category": "Miscellaneous",
                        "cost": 0,
                        "location": "Rome",
                        "sort_order": 2,
                    },
                ],
            }
        ],
    )


def _lower_cost_response() -> dict:
    return {
        "days": [
            {
                "day_number": 1,
                "title": "Rome",
                "activities": [
                    {
                        "period": "Morning",
                        "title": "Park",
                        "description": "Walk",
                        "category": "Attractions & Activities",
                        "cost": 0,
                        "location": "Rome",
                        "sort_order": 0,
                    },
                    {
                        "period": "Afternoon",
                        "title": "Market",
                        "description": "Eat",
                        "category": "Food",
                        "cost": 20,
                        "location": "Rome",
                        "sort_order": 1,
                    },
                    {
                        "period": "Evening",
                        "title": "Square",
                        "description": "Walk",
                        "category": "Miscellaneous",
                        "cost": 0,
                        "location": "Rome",
                        "sort_order": 2,
                    },
                ],
            }
        ]
    }


def test_alternative_requires_one_source() -> None:
    with pytest.raises(ValidationError):
        AlternativesRequest()
    with pytest.raises(ValidationError):
        AlternativesRequest(trip_id=1, trip=_trip_payload())


def test_generate_lower_cost_alternative_reduces_activity_cost() -> None:
    source = source_from_payload(_trip_payload())
    result = generate_lower_cost_alternative(source, FakeLLMClient(_lower_cost_response()))

    assert sum(activity.cost for day in result.itinerary.days for activity in day.activities) == 20
    assert result.budget.estimated_total < 200


def test_generate_lower_cost_alternative_rejects_equal_cost() -> None:
    response = _lower_cost_response()
    response["days"][0]["activities"][0]["cost"] = 100
    response["days"][0]["activities"][1]["cost"] = 40
    source = source_from_payload(_trip_payload())

    with pytest.raises(ItineraryValidationError):
        generate_lower_cost_alternative(source, FakeLLMClient(response))
