"""Trips CRUD endpoints (/api/trips & /api/trips/{id}) with strict user ownership."""

from __future__ import annotations

from datetime import date as dt_date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.core.exceptions import FieldValidationError
from app.db.session import get_db
from app.models.itinerary import Activity, ItineraryDay
from app.models.trip import Trip, TripBudgetCategory
from app.models.user import User
from app.schemas.trip import (
    ItineraryDayInput,
    TripCreateRequest,
    TripRead,
    TripSummaryRead,
    TripUpdateRequest,
)
from app.services.budget_calculator import ActivityCostItem, calculate_trip_budget, quantize_money
from app.services.exchange_rates import RateSnapshot, current_rates

router = APIRouter(prefix="/trips", tags=["trips"])


def _get_owned_trip(
    db: Session,
    trip_id: int,
    user_id: int,
    *,
    include_days: bool = True,
) -> Trip:
    """Fetch a trip owned by `user_id` or raise 404 without leaking existence."""
    options = [selectinload(Trip.budget_categories)]
    if include_days:
        options.append(selectinload(Trip.days).selectinload(ItineraryDay.activities))

    stmt = (
        select(Trip)
        .options(*options)
        .where(Trip.id == trip_id, Trip.user_id == user_id)
    )
    trip = db.execute(stmt).scalar_one_or_none()
    if trip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trip not found",
        )
    return trip


def _build_day_models(day_inputs: list[ItineraryDayInput]) -> list[ItineraryDay]:
    """Convert validated day/activity inputs into ordered ORM models."""
    days: list[ItineraryDay] = []
    for day_in in sorted(day_inputs, key=lambda d: d.day_number):
        activities = [
            Activity(
                period=act.period,
                title=act.title,
                description=act.description,
                category=act.category,
                cost=act.cost,
                location=act.location,
                sort_order=idx if act.sort_order is None else act.sort_order,
            )
            for idx, act in enumerate(day_in.activities)
        ]
        days.append(
            ItineraryDay(
                day_number=day_in.day_number,
                title=day_in.title,
                activities=activities,
            )
        )
    return days


def _apply_recalculated_budget(trip: Trip, db: Session, rates: RateSnapshot | None = None) -> None:
    """Recalculate 5-category breakdown, estimated_total, and metadata on `trip`."""
    rates = rates or current_rates()
    cost_items = [
        ActivityCostItem(category=act.category, cost=act.cost)
        for day in trip.days
        for act in day.activities
    ]
    result = calculate_trip_budget(
        destination=trip.destination,
        duration_days=trip.duration_days,
        travelers_count=trip.travelers_count,
        currency=trip.currency,
        pace=trip.pace,
        is_lower_cost_variant=trip.is_lower_cost_variant,
        activities=cost_items,
        exchange_rates=rates,
    )
    trip.estimated_total = result.estimated_total
    trip.budget_metadata = result.metadata

    trip.budget_categories.clear()
    db.flush()
    trip.budget_categories.extend(
        TripBudgetCategory(category=category, estimated_amount=amount)
        for category, amount in result.breakdown
    )


@router.get("", response_model=list[TripSummaryRead])
def list_trips(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TripSummaryRead]:
    """List the authenticated user's trips (upcoming ascending, then past descending)."""
    stmt = (
        select(Trip)
        .options(selectinload(Trip.budget_categories))
        .where(Trip.user_id == current_user.id)
    )
    trips = list(db.execute(stmt).scalars().all())
    today = dt_date.today()

    upcoming = sorted(
        (t for t in trips if t.end_date >= today),
        key=lambda t: (t.start_date, -t.id),
    )
    past = sorted(
        (t for t in trips if t.end_date < today),
        key=lambda t: (t.start_date, t.id),
        reverse=True,
    )
    return [TripSummaryRead.model_validate(t) for t in upcoming + past]


@router.post("", response_model=TripRead, status_code=status.HTTP_201_CREATED)
def create_trip(
    payload: TripCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TripRead:
    """Persist a new trip with itinerary days, activities, and recalculated budget."""
    if payload.parent_trip_id is not None:
        _get_owned_trip(db, payload.parent_trip_id, current_user.id, include_days=False)

    duration_days = (payload.end_date - payload.start_date).days + 1
    trip = Trip(
        user_id=current_user.id,
        destination=payload.destination,
        start_date=payload.start_date,
        end_date=payload.end_date,
        duration_days=duration_days,
        travelers_count=payload.travelers_count,
        currency=payload.currency,
        budget_total=payload.budget_total,
        pace=payload.pace,
        interests=payload.interests,
        notes=payload.notes,
        status=payload.status,
        is_lower_cost_variant=payload.is_lower_cost_variant,
        parent_trip_id=payload.parent_trip_id,
        days=_build_day_models(payload.days),
    )
    db.add(trip)
    db.flush()
    _apply_recalculated_budget(trip, db)
    db.commit()

    saved = _get_owned_trip(db, trip.id, current_user.id, include_days=True)
    return TripRead.model_validate(saved)


@router.get("/{trip_id}", response_model=TripRead)
def get_trip(
    trip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TripRead:
    """Return full trip details if owned by the authenticated user."""
    trip = _get_owned_trip(db, trip_id, current_user.id, include_days=True)
    return TripRead.model_validate(trip)


@router.put("/{trip_id}", response_model=TripRead)
def update_trip(
    trip_id: int,
    payload: TripUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TripRead:
    """Update trip metadata, dates, budget, status, or days and recalculate totals."""
    trip = _get_owned_trip(db, trip_id, current_user.id, include_days=True)
    fields = payload.model_fields_set

    new_start = payload.start_date if "start_date" in fields and payload.start_date is not None else trip.start_date
    new_end = payload.end_date if "end_date" in fields and payload.end_date is not None else trip.end_date
    if new_end < new_start:
        raise FieldValidationError("end_date", "end_date must be on or after start_date")

    new_duration = (new_end - new_start).days + 1
    if new_duration > 30:
        raise FieldValidationError("end_date", "Trips can be at most 30 days long")

    if "days" in fields and payload.days is not None:
        if len(payload.days) != new_duration:
            raise FieldValidationError(
                "days", "Number of itinerary days must match trip duration"
            )
    elif new_duration != trip.duration_days:
        raise FieldValidationError(
            "days", "Trip length changed; please supply matching itinerary days"
        )

    if "destination" in fields and payload.destination is not None:
        trip.destination = payload.destination
    trip.start_date = new_start
    trip.end_date = new_end
    trip.duration_days = new_duration

    if "travelers_count" in fields and payload.travelers_count is not None:
        trip.travelers_count = payload.travelers_count
    if "budget_total" in fields and payload.budget_total is not None:
        trip.budget_total = payload.budget_total
    if "pace" in fields and payload.pace is not None:
        trip.pace = payload.pace
    if "interests" in fields and payload.interests is not None:
        trip.interests = payload.interests
    if "notes" in fields:
        trip.notes = payload.notes or ""
    if "status" in fields and payload.status is not None:
        trip.status = payload.status

    rates = current_rates()
    old_currency = trip.currency
    new_currency = payload.currency if "currency" in fields and payload.currency else old_currency
    if new_currency != old_currency:
        # Switching currency: convert existing amounts so totals stay consistent (Issue #36).
        factor = rates.cross_rate(old_currency, new_currency)
        if "days" not in fields or payload.days is None:
            for day in trip.days:
                for act in day.activities:
                    act.cost = quantize_money(Decimal(act.cost) * factor, new_currency)
        if "budget_total" not in fields or payload.budget_total is None:
            minimum = Decimal("1") if new_currency == "JPY" else Decimal("0.01")
            trip.budget_total = max(
                quantize_money(Decimal(trip.budget_total) * factor, new_currency), minimum
            )
        trip.currency = new_currency

    if "days" in fields and payload.days is not None:
        trip.days.clear()
        db.flush()
        trip.days.extend(_build_day_models(payload.days))

    _apply_recalculated_budget(trip, db, rates)
    db.commit()

    updated = _get_owned_trip(db, trip.id, current_user.id, include_days=True)
    return TripRead.model_validate(updated)


@router.delete("/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trip(
    trip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a trip owned by the user and cascade-delete nested days and activities."""
    trip = _get_owned_trip(db, trip_id, current_user.id, include_days=False)
    db.delete(trip)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
