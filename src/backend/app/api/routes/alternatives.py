"""POST /api/itineraries/alternatives - lower-cost itinerary variant (Issue #23)."""

from __future__ import annotations


from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.routes.trips import _get_owned_trip
from app.db.session import get_db
from app.models.user import User
from app.schemas.alternatives import AlternativesRequest, AlternativeTripRead
from app.schemas.trip import BudgetCategoryRead, BudgetMetadata
from app.services.alternatives import (
    build_days_response,
    generate_lower_cost_alternative,
    source_from_payload,
    source_from_trip,
)
from app.services.budget_calculator import compute_budget_status
from app.services.llm_client import LLMClient, get_llm_client

router = APIRouter(prefix="/itineraries", tags=["itineraries"])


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
        status = trip.status
    else:
        source = source_from_payload(payload.trip)
        parent_trip_id = None
        status = payload.trip.status

    result = generate_lower_cost_alternative(source, llm)
    summary = compute_budget_status(
        source["budget_total"], result.budget.estimated_total, source["currency"]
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
        estimated_total=float(result.budget.estimated_total),
        remaining_budget=float(summary.remaining_budget),
        over_budget=summary.over_budget,
        consumption_percentage=float(summary.consumption_percentage),
        pace=source["pace"],
        interests=source["interests"],
        notes=source["notes"],
        status=status,
        is_lower_cost_variant=True,
        parent_trip_id=parent_trip_id,
        budget_breakdown=[
            BudgetCategoryRead(category=cat, estimated_amount=float(amount))
            for cat, amount in result.budget.breakdown
        ],
        budget_metadata=BudgetMetadata(**result.budget.metadata),
        days=build_days_response(source, result.itinerary),
    )