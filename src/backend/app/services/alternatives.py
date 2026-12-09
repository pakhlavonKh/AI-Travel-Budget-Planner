"""Generate and validate lower-cost itinerary variants."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from app.models.trip import Trip
from app.schemas.trip import ActivityRead, ItineraryDayRead, TripCreateRequest
from app.services.budget_calculator import (
    ActivityCostItem,
    BudgetCalculationResult,
    calculate_trip_budget,
)
from app.services.itinerary_validator import (
    ItineraryValidationError,
    ValidatedItinerary,
    parse_and_validate_itinerary,
)
from app.services.llm_client import LLMClient
from app.services.prompts import build_lower_cost_messages


@dataclass(frozen=True)
class AlternativeResult:
    itinerary: ValidatedItinerary
    budget: BudgetCalculationResult


def source_from_trip(trip: Trip) -> dict[str, Any]:
    """Convert a saved trip into the common lower-cost source shape."""
    return {
        "destination": trip.destination,
        "start_date": trip.start_date,
        "end_date": trip.end_date,
        "duration_days": trip.duration_days,
        "travelers_count": trip.travelers_count,
        "currency": trip.currency,
        "budget_total": Decimal(trip.budget_total),
        "estimated_total": Decimal(trip.estimated_total),
        "pace": trip.pace,
        "interests": list(trip.interests),
        "notes": trip.notes or "",
        "status": trip.status,
        "days": [
            {
                "day_number": day.day_number,
                "title": day.title,
                "activities": [
                    {
                        "period": activity.period,
                        "title": activity.title,
                        "description": activity.description or "",
                        "category": activity.category,
                        "cost": Decimal(activity.cost),
                        "location": activity.location or "",
                        "sort_order": activity.sort_order,
                    }
                    for activity in day.activities
                ],
            }
            for day in trip.days
        ],
    }


def source_from_payload(payload: TripCreateRequest) -> dict[str, Any]:
    """Convert an unsaved trip payload into the common lower-cost source shape."""
    duration_days = (payload.end_date - payload.start_date).days + 1
    return {
        "destination": payload.destination,
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "duration_days": duration_days,
        "travelers_count": payload.travelers_count,
        "currency": payload.currency,
        "budget_total": payload.budget_total,
        "estimated_total": None,
        "pace": payload.pace,
        "interests": list(payload.interests),
        "notes": payload.notes,
        "status": payload.status,
        "days": [day.model_dump() for day in payload.days],
    }


def generate_lower_cost_alternative(
    source: dict[str, Any], llm: LLMClient
) -> AlternativeResult:
    """Ask the LLM for a cheaper itinerary and enforce the budget guarantee."""
    raw = llm.complete_json(build_lower_cost_messages(source))
    itinerary = parse_and_validate_itinerary(
        raw,
        expected_days=source["duration_days"],
        pace=source["pace"],
        require_food=True,
    )

    original_activity_total = sum(
        (Decimal(str(activity["cost"])) for day in source["days"] for activity in day["activities"]),
        Decimal("0"),
    )
    alternative_activity_total = sum(
        (Decimal(str(activity.cost)) for day in itinerary.days for activity in day.activities),
        Decimal("0"),
    )
    if alternative_activity_total >= original_activity_total:
        raise ItineraryValidationError(
            "Lower-cost alternative did not reduce activity costs."
        )

    budget = calculate_trip_budget(
        destination=source["destination"],
        duration_days=source["duration_days"],
        travelers_count=source["travelers_count"],
        currency=source["currency"],
        pace=source["pace"],
        is_lower_cost_variant=True,
        activities=[
            ActivityCostItem(category=activity.category, cost=Decimal(str(activity.cost)))
            for day in itinerary.days
            for activity in day.activities
        ],
    )
    if source["estimated_total"] is not None and budget.estimated_total >= source["estimated_total"]:
        raise ItineraryValidationError(
            "Lower-cost alternative did not reduce the estimated total."
        )

    return AlternativeResult(itinerary=itinerary, budget=budget)


def build_days_response(
    source: dict[str, Any], itinerary: ValidatedItinerary
) -> list[ItineraryDayRead]:
    """Attach dates and validated activities to the generated day sequence."""
    return [
        ItineraryDayRead(
            day_number=day.day_number,
            date=source["start_date"] + timedelta(days=day.day_number - 1),
            title=day.title,
            activities=[
                ActivityRead(
                    period=activity.period,
                    title=activity.title,
                    description=activity.description,
                    category=activity.category,
                    cost=activity.cost,
                    location=activity.location,
                    sort_order=activity.sort_order,
                )
                for activity in day.activities
            ],
        )
        for day in itinerary.days
    ]
