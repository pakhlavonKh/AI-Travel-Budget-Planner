"""Lower-cost itinerary alternatives with authoritative budget verification (Issue #23)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date as dt_date
from decimal import Decimal
from typing import Any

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
from app.services.llm_client import LLMClient, LLMServiceError
from app.services.prompts import build_lower_cost_messages

MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class AlternativeResult:
    """Validated cheaper itinerary plus the authoritative budgets of both plans."""

    itinerary: ValidatedItinerary
    original_budget: BudgetCalculationResult
    budget: BudgetCalculationResult


def _cost_items(days: Any) -> list[ActivityCostItem]:
    return [
        ActivityCostItem(category=a["category"], cost=Decimal(str(a["cost"])))
        for d in days
        for a in d["activities"]
    ]


def _budget(source: dict[str, Any], days: Any, *, lower_cost: bool) -> BudgetCalculationResult:
    return calculate_trip_budget(
        destination=source["destination"],
        duration_days=source["duration_days"],
        travelers_count=source["travelers_count"],
        currency=source["currency"],
        pace=source["pace"],
        is_lower_cost_variant=lower_cost,
        activities=_cost_items(days),
    )


def source_from_payload(trip: Any) -> dict[str, Any]:
    """Normalize a TripCreateRequest into the plain dict used by this service."""
    return {
        "destination": trip.destination,
        "start_date": trip.start_date,
        "end_date": trip.end_date,
        "duration_days": (trip.end_date - trip.start_date).days + 1,
        "travelers_count": trip.travelers_count,
        "currency": trip.currency,
        "budget_total": trip.budget_total,
        "pace": trip.pace,
        "interests": list(trip.interests),
        "notes": trip.notes or "",
        "is_lower_cost_variant": bool(trip.is_lower_cost_variant),
        "days": [
            {
                "day_number": d.day_number,
                "title": d.title,
                "activities": [
                    {
                        "period": a.period,
                        "title": a.title,
                        "description": a.description,
                        "category": a.category,
                        "cost": float(a.cost),
                        "location": a.location,
                    }
                    for a in d.activities
                ],
            }
            for d in sorted(trip.days, key=lambda x: x.day_number)
        ],
    }


def source_from_trip(trip: Any) -> dict[str, Any]:
    """Normalize a saved Trip ORM object into the plain dict used by this service."""
    return {
        "destination": trip.destination,
        "start_date": trip.start_date,
        "end_date": trip.end_date,
        "duration_days": trip.duration_days,
        "travelers_count": trip.travelers_count,
        "currency": trip.currency,
        "budget_total": trip.budget_total,
        "pace": trip.pace,
        "interests": list(trip.interests or []),
        "notes": trip.notes or "",
        "is_lower_cost_variant": bool(trip.is_lower_cost_variant),
        "days": [
            {
                "day_number": d.day_number,
                "title": d.title,
                "activities": [
                    {
                        "period": a.period,
                        "title": a.title,
                        "description": a.description or "",
                        "category": a.category,
                        "cost": float(a.cost),
                        "location": a.location or "",
                    }
                    for a in sorted(d.activities, key=lambda x: x.sort_order)
                ],
            }
            for d in sorted(trip.days, key=lambda x: x.day_number)
        ],
    }


def generate_lower_cost_alternative(source: dict[str, Any], llm: LLMClient) -> AlternativeResult:
    """Ask the LLM for a cheaper itinerary and verify it with the budget calculator.

    The new plan is accepted only if it passes schedule validation AND its
    authoritative `estimated_total` is strictly lower than the original plan's.
    One retry is made; after that a clean 502 is raised.
    """
    original = _budget(source, source["days"], lower_cost=source["is_lower_cost_variant"])
    messages = build_lower_cost_messages(source)
    last_error: Exception | None = None

    for _ in range(MAX_ATTEMPTS):
        try:
            raw = llm.complete_json(messages)
            itinerary = parse_and_validate_itinerary(
                raw, expected_days=source["duration_days"], pace=source["pace"]
            )
            new_days = [d.model_dump() for d in itinerary.days]
            budget = _budget(source, new_days, lower_cost=True)
        except ItineraryValidationError as exc:
            last_error = exc
            continue

        if budget.estimated_total < original.estimated_total:
            return AlternativeResult(itinerary, original, budget)

        last_error = LLMServiceError(
            "The AI service could not produce a cheaper itinerary. Please try again."
        )
        messages = messages + [
            {
                "role": "user",
                "content": (
                    "Your previous answer was not cheaper. Replace more paid activities and "
                    "meals with free or budget options so the total activity cost is lower "
                    "than the original. Return ONLY the JSON object."
                ),
            }
        ]

    assert last_error is not None
    raise last_error


def build_days_response(source: dict[str, Any], itinerary: ValidatedItinerary) -> list[dict[str, Any]]:
    """Turn the validated itinerary into ItineraryDayRead-compatible dicts with dates."""
    start: dt_date = source["start_date"]
    days = []
    for d in sorted(itinerary.days, key=lambda x: x.day_number):
        days.append(
            {
                "day_number": d.day_number,
                "date": start.fromordinal(start.toordinal() + d.day_number - 1),
                "title": d.title,
                "activities": [
                    {**a.model_dump(), "sort_order": index}
                    for index, a in enumerate(d.activities)
                ],
            }
        )
    return days