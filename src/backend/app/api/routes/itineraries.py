"""AI itinerary generation endpoints (/api/itineraries/generate)."""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.models.user import User
from app.schemas.trip import (
    ActivityRead,
    BudgetCategoryRead,
    BudgetMetadata,
    GeneratedTripRead,
    ItineraryDayRead,
    TripGenerateRequest,
)
from app.services.budget_calculator import (
    ActivityCostItem,
    calculate_trip_budget,
    quantize_money,
)
from app.services.itinerary_validator import (
    ItineraryValidationError,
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
    duration_days: int,
    pace: str,
) -> ValidatedItinerary:
    """Call LLM once, validate output, and perform at most one repair re-prompt if invalid."""
    raw_text = client.complete(messages, json_mode=True)
    try:
        return parse_and_validate_itinerary(
            raw_text,
            duration_days=duration_days,
            pace=pace,
        )
    except ItineraryValidationError as first_err:
        repair_messages = [
            *messages,
            {"role": "assistant", "content": raw_text},
            {
                "role": "user",
                "content": (
                    "Your previous JSON response failed validation with this error:\n"
                    f"{first_err}\n\n"
                    "Return ONLY a corrected, strictly valid JSON itinerary object that "
                    "satisfies all schema, period order, pace, and daily Food rules."
                ),
            },
        ]
        repaired_text = client.complete(repair_messages, json_mode=True)
        try:
            return parse_and_validate_itinerary(
                repaired_text,
                duration_days=duration_days,
                pace=pace,
            )
        except ItineraryValidationError as second_err:
            raise LLMServiceError(
                f"The AI service returned an invalid itinerary: {second_err}"
            ) from second_err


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
        duration_days=duration_days,
        pace=payload.pace,
    )

    cost_items = [
        ActivityCostItem(category=act.category, cost=act.cost)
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
    )

    budget_total_q = quantize_money(payload.budget_total, payload.currency)
    remaining_q = quantize_money(budget_total_q - budget.estimated_total, payload.currency)
    over_budget = budget.estimated_total > budget_total_q
    consumption_pct = float(
        ((budget.estimated_total / budget_total_q) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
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
        budget_total=float(budget_total_q),
        estimated_total=float(budget.estimated_total),
        remaining_budget=float(remaining_q),
        over_budget=over_budget,
        consumption_percentage=consumption_pct,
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
