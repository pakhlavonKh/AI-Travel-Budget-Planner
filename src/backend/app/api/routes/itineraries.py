"""AI itinerary generation & lower-cost alternatives endpoints (Issues #20, #23, #25, #36)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.routes.trips import _get_owned_trip
from app.db.session import get_db
from app.models.user import User
from app.schemas.alternatives import AlternativesRequest, AlternativeTripRead
from app.schemas.trip import (
    ActivityRead,
    BudgetCategoryRead,
    BudgetMetadata,
    GeneratedTripRead,
    ItineraryDayRead,
    TripGenerateRequest,
)
from app.services.alternatives import (
    build_days_response,
    generate_lower_cost_alternative,
    source_from_payload,
    source_from_trip,
)
from app.services.budget_calculator import (
    ActivityCostItem,
    calculate_trip_budget,
    compute_budget_status,
)
from app.services.exchange_rates import current_rates
from app.services.itinerary_validator import (
    ValidatedItinerary,
    parse_and_validate_itinerary,
)
from app.services.llm_client import LLMClient, LLMServiceError, get_llm_client
from app.services.prompts import build_itinerary_messages

router = APIRouter(prefix="/itineraries", tags=["itineraries"])


def _generate_with_single_repair(
    client: LLMClient,
    messages: list[dict[str, str]],
    *,
    expected_days: int,
    pace: str,
) -> ValidatedItinerary:
    """Call LLM once, validate output, and perform at most one repair re-prompt if invalid."""
    raw_text = client.complete(messages, json_mode=True)
    try:
        return parse_and_validate_itinerary(
            raw_text,
            expected_days=expected_days,
            pace=pace,
        )
    except LLMServiceError as first_err:
        repair_messages = [
            *messages,
            {"role": "assistant", "content": raw_text},
            {
                "role": "user",
                "content": (
                    "Your previous JSON response failed validation with this error:\n"
                    f"{first_err.detail}\n\n"
                    "Return ONLY a corrected, strictly valid JSON itinerary object that "
                    "satisfies all schema, period order, pace, and daily Food rules."
                ),
            },
        ]
        repaired_text = client.complete(repair_messages, json_mode=True)
        return parse_and_validate_itinerary(
            repaired_text,
            expected_days=expected_days,
            pace=pace,
        )


@router.post("/generate", response_model=GeneratedTripRead)
def generate_itinerary(
    payload: TripGenerateRequest,
    _current_user: User = Depends(get_current_user),
    llm_client: LLMClient = Depends(get_llm_client),
) -> GeneratedTripRead:
    """Generate and validate an unsaved trip itinerary with deterministic budget totals."""
    duration_days = (payload.end_date - payload.start_date).days + 1
    messages = build_itinerary_messages(payload)

    validated = _generate_with_single_repair(
        llm_client,
        messages,
        expected_days=duration_days,
        pace=payload.pace,
    )

    cost_items = [
        ActivityCostItem(category=act.category, cost=Decimal(str(act.cost)))
        for day in validated.days
        for act in day.activities
    ]
    budget = calculate_trip_budget(
        destination=payload.destination,
        duration_days=duration_days,
        travelers_count=payload.travelers_count,
        currency=payload.currency,
        pace=payload.pace,
        is_lower_cost_variant=False,
        activities=cost_items,
        exchange_rates=current_rates(),
    )
    summary = compute_budget_status(
        payload.budget_total,
        budget.estimated_total,
        payload.currency,
    )

    day_reads = [
        ItineraryDayRead(
            day_number=day.day_number,
            date=payload.start_date + timedelta(days=day.day_number - 1),
            title=day.title,
            activities=[
                ActivityRead(
                    period=act.period,
                    title=act.title,
                    description=act.description,
                    category=act.category,
                    cost=float(act.cost),
                    location=act.location,
                    sort_order=idx,
                )
                for idx, act in enumerate(day.activities)
            ],
        )
        for day in validated.days
    ]

    return GeneratedTripRead(
        id=None,
        destination=payload.destination,
        start_date=payload.start_date,
        end_date=payload.end_date,
        duration_days=duration_days,
        travelers_count=payload.travelers_count,
        currency=payload.currency,
        budget_total=float(summary.budget_total),
        estimated_total=float(summary.estimated_total),
        remaining_budget=float(summary.remaining_budget),
        over_budget=summary.over_budget,
        consumption_percentage=summary.consumption_percentage,
        pace=payload.pace,
        interests=payload.interests,
        notes=payload.notes,
        status="planned",
        is_lower_cost_variant=False,
        parent_trip_id=None,
        budget_breakdown=[
            BudgetCategoryRead(category=cat, estimated_amount=float(amount))
            for cat, amount in budget.breakdown
        ],
        budget_metadata=BudgetMetadata(**budget.metadata),
        days=day_reads,
        created_at=None,
        updated_at=None,
    )


@router.post("/alternatives", response_model=AlternativeTripRead)
def create_lower_cost_alternative(
    payload: AlternativesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm: LLMClient = Depends(get_llm_client),
) -> AlternativeTripRead:
    """Return an unsaved lower-cost variant of a saved trip or of a posted trip payload."""
    if payload.trip_id is not None:
        trip = _get_owned_trip(db, payload.trip_id, current_user.id)
        source = source_from_trip(trip)
        parent_trip_id = payload.trip_id
        trip_status = trip.status
    else:
        assert payload.trip is not None
        source = source_from_payload(payload.trip)
        parent_trip_id = None
        trip_status = payload.trip.status

    result = generate_lower_cost_alternative(source, llm, exchange_rates=current_rates())
    summary = compute_budget_status(
        source["budget_total"],
        result.budget.estimated_total,
        source["currency"],
    )

    return AlternativeTripRead(
        id=None,
        destination=source["destination"],
        start_date=source["start_date"],
        end_date=source["end_date"],
        duration_days=source["duration_days"],
        travelers_count=source["travelers_count"],
        currency=source["currency"],
        budget_total=float(summary.budget_total),
        estimated_total=float(summary.estimated_total),
        remaining_budget=float(summary.remaining_budget),
        over_budget=summary.over_budget,
        consumption_percentage=summary.consumption_percentage,
        pace=source["pace"],
        interests=source["interests"],
        notes=source["notes"],
        status=trip_status,
        is_lower_cost_variant=True,
        parent_trip_id=parent_trip_id,
        budget_breakdown=[
            BudgetCategoryRead(category=cat, estimated_amount=float(amount))
            for cat, amount in result.budget.breakdown
        ],
        budget_metadata=BudgetMetadata(**result.budget.metadata),
        days=build_days_response(source, result.itinerary),
        created_at=None,
        updated_at=None,
    )
