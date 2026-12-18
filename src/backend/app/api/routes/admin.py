"""Admin dashboard endpoints: system stats, user management, and trip moderation."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.models.trip import Trip
from app.models.trip_share import TripShare
from app.models.user import User

router = APIRouter(prefix="/admin", tags=["admin"])


class TopDestination(BaseModel):
    """Aggregated trip count for a destination."""

    destination: str
    count: int


class AdminStatsResponse(BaseModel):
    """System-wide metrics for the admin dashboard."""

    total_users: int
    admin_users: int
    total_trips: int
    planned_trips: int
    completed_trips: int
    cancelled_trips: int
    over_budget_trips: int
    lower_cost_trips: int
    shared_trips: int
    top_destinations: list[TopDestination]


class AdminUserItem(BaseModel):
    """User row returned in the admin user management table."""

    id: int
    name: str
    email: str
    default_currency: str
    is_admin: bool
    trip_count: int
    created_at: datetime


class AdminRoleUpdateRequest(BaseModel):
    """Payload for toggling a user's admin role."""

    is_admin: bool


class AdminTripItem(BaseModel):
    """Trip row returned in the admin moderation table."""

    id: int
    user_id: int
    owner_name: str
    owner_email: str
    destination: str
    start_date: date
    end_date: date
    duration_days: int
    travelers_count: int
    budget_total: float
    estimated_total: float
    currency: str
    over_budget: bool
    status: str
    is_lower_cost_variant: bool
    created_at: datetime


def _to_float(val: Decimal | float | int) -> float:
    return float(val) if isinstance(val, Decimal) else float(val)


@router.get("/stats", response_model=AdminStatsResponse)
def get_admin_stats(
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStatsResponse:
    """Return aggregated platform statistics across all users and trips."""
    total_users = db.execute(select(func.count(User.id))).scalar_one()
    admin_users = db.execute(
        select(func.count(User.id)).where(User.is_admin.is_(True))
    ).scalar_one()

    trip_counts = db.execute(
        select(
            func.count(Trip.id),
            func.coalesce(func.sum(case((Trip.status == "planned", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Trip.status == "completed", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Trip.status == "cancelled", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Trip.estimated_total > Trip.budget_total, 1), else_=0)), 0),
            func.coalesce(func.sum(case((Trip.is_lower_cost_variant.is_(True), 1), else_=0)), 0),
        )
    ).one()

    shared_trips = db.execute(select(func.count(TripShare.id))).scalar_one()

    top_rows = db.execute(
        select(Trip.destination, func.count(Trip.id).label("cnt"))
        .group_by(Trip.destination)
        .order_by(func.count(Trip.id).desc(), Trip.destination.asc())
        .limit(5)
    ).all()

    return AdminStatsResponse(
        total_users=int(total_users or 0),
        admin_users=int(admin_users or 0),
        total_trips=int(trip_counts[0] or 0),
        planned_trips=int(trip_counts[1] or 0),
        completed_trips=int(trip_counts[2] or 0),
        cancelled_trips=int(trip_counts[3] or 0),
        over_budget_trips=int(trip_counts[4] or 0),
        lower_cost_trips=int(trip_counts[5] or 0),
        shared_trips=int(shared_trips or 0),
        top_destinations=[
            TopDestination(destination=row[0], count=int(row[1])) for row in top_rows
        ],
    )


@router.get("/users", response_model=list[AdminUserItem])
def list_users(
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[AdminUserItem]:
    """List all registered users with their trip counts."""
    rows = db.execute(
        select(User, func.count(Trip.id).label("trip_count"))
        .outerjoin(Trip, Trip.user_id == User.id)
        .group_by(User.id)
        .order_by(User.created_at.desc(), User.id.asc())
    ).all()

    return [
        AdminUserItem(
            id=user.id,
            name=user.name,
            email=user.email,
            default_currency=user.default_currency,
            is_admin=user.is_admin,
            trip_count=int(trip_count or 0),
            created_at=user.created_at,
        )
        for user, trip_count in rows
    ]


@router.patch("/users/{user_id}/role", response_model=AdminUserItem)
def update_user_role(
    user_id: int,
    payload: AdminRoleUpdateRequest,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserItem:
    """Promote or demote a user's administrator role."""
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == current_admin.id and not payload.is_admin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove your own admin role",
        )

    target.is_admin = payload.is_admin
    db.commit()
    db.refresh(target)
    trip_count = db.execute(
        select(func.count(Trip.id)).where(Trip.user_id == target.id)
    ).scalar_one()

    return AdminUserItem(
        id=target.id,
        name=target.name,
        email=target.email,
        default_currency=target.default_currency,
        is_admin=target.is_admin,
        trip_count=int(trip_count or 0),
        created_at=target.created_at,
    )


@router.get("/trips", response_model=list[AdminTripItem])
def list_all_trips(
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[AdminTripItem]:
    """List all trips across all users for moderation and overview."""
    rows = db.execute(
        select(Trip, User.name, User.email)
        .join(User, Trip.user_id == User.id)
        .order_by(Trip.created_at.desc(), Trip.id.desc())
    ).all()

    return [
        AdminTripItem(
            id=trip.id,
            user_id=trip.user_id,
            owner_name=owner_name,
            owner_email=owner_email,
            destination=trip.destination,
            start_date=trip.start_date,
            end_date=trip.end_date,
            duration_days=trip.duration_days,
            travelers_count=trip.travelers_count,
            budget_total=_to_float(trip.budget_total),
            estimated_total=_to_float(trip.estimated_total),
            currency=trip.currency,
            over_budget=trip.estimated_total > trip.budget_total,
            status=trip.status,
            is_lower_cost_variant=trip.is_lower_cost_variant,
            created_at=trip.created_at,
        )
        for trip, owner_name, owner_email in rows
    ]


@router.delete("/trips/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_trip(
    trip_id: int,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    """Delete any trip by ID as an administrator."""
    trip = db.get(Trip, trip_id)
    if trip is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    db.delete(trip)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
