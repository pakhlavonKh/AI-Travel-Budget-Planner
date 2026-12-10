"""Read-only trip share links (Issue #37).

Owner-only endpoints (Bearer token required, ownership enforced):
    POST   /api/trips/{id}/share   create (or rotate) the read-only link -> 201 {token, ...}
    GET    /api/trips/{id}/share   is the trip currently shared?          -> 200 {shared, ...}
    DELETE /api/trips/{id}/share   revoke the link                        -> 204

Public endpoint (no auth, view only):
    GET    /api/shared/{token}     read-only trip payload                 -> 200 SharedTrip

Access control:
- A share link grants VIEW permission only. Every write endpoint (PUT/DELETE /api/trips/{id},
  share management) still requires the owner's Bearer token, so a link holder can never edit.
- Tokens are 256-bit random values; only their SHA-256 hash is stored.
- Unknown, revoked, or malformed tokens all return the same 404.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.api.routes.trips import _get_owned_trip
from app.db.session import get_db
from app.models.itinerary import ItineraryDay
from app.models.trip import Trip
from app.models.trip_share import TripShare
from app.models.user import User
from app.schemas.trip import TripRead

trip_share_router = APIRouter(prefix="/trips", tags=["sharing"])
shared_router = APIRouter(prefix="/shared", tags=["sharing"])

_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


class ShareLinkCreated(BaseModel):
    """Returned once when a link is created; the raw token cannot be retrieved later."""

    token: str
    permission: str = "view"
    created_at: datetime


class ShareStatus(BaseModel):
    shared: bool
    permission: str | None = None
    created_at: datetime | None = None


class SharedTripRead(TripRead):
    """Read-only trip view for link holders: internal ids are hidden."""

    id: int | None = None
    parent_trip_id: int | None = None
    read_only: bool = True


def hash_share_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared trip not found")


# ---------------------------------------------------------------------------
# Owner-only management
# ---------------------------------------------------------------------------


@trip_share_router.post(
    "/{trip_id}/share", response_model=ShareLinkCreated, status_code=status.HTTP_201_CREATED
)
def create_share_link(
    trip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShareLinkCreated:
    """Create a read-only link; calling again rotates it (the old link stops working)."""
    _get_owned_trip(db, trip_id, current_user.id, include_days=False)

    existing = db.execute(
        select(TripShare).where(TripShare.trip_id == trip_id)
    ).scalar_one_or_none()
    if existing is not None:
        db.delete(existing)
        db.flush()

    token = secrets.token_urlsafe(32)
    share = TripShare(trip_id=trip_id, token_hash=hash_share_token(token), permission="view")
    db.add(share)
    db.commit()
    db.refresh(share)
    return ShareLinkCreated(token=token, permission=share.permission, created_at=share.created_at)


@trip_share_router.get("/{trip_id}/share", response_model=ShareStatus)
def get_share_status(
    trip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShareStatus:
    _get_owned_trip(db, trip_id, current_user.id, include_days=False)
    share = db.execute(
        select(TripShare).where(TripShare.trip_id == trip_id)
    ).scalar_one_or_none()
    if share is None:
        return ShareStatus(shared=False)
    return ShareStatus(shared=True, permission=share.permission, created_at=share.created_at)


@trip_share_router.delete("/{trip_id}/share", status_code=status.HTTP_204_NO_CONTENT)
def revoke_share_link(
    trip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _get_owned_trip(db, trip_id, current_user.id, include_days=False)
    share = db.execute(
        select(TripShare).where(TripShare.trip_id == trip_id)
    ).scalar_one_or_none()
    if share is not None:
        db.delete(share)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Public, read-only access
# ---------------------------------------------------------------------------


@shared_router.get("/{token}", response_model=SharedTripRead)
def get_shared_trip(token: str, db: Session = Depends(get_db)) -> SharedTripRead:
    """Return a read-only trip for a valid share token (no authentication)."""
    if not _TOKEN_PATTERN.fullmatch(token):
        raise _not_found()

    share = db.execute(
        select(TripShare).where(TripShare.token_hash == hash_share_token(token))
    ).scalar_one_or_none()
    if share is None or share.permission != "view":
        raise _not_found()

    trip = db.execute(
        select(Trip)
        .options(
            selectinload(Trip.budget_categories),
            selectinload(Trip.days).selectinload(ItineraryDay.activities),
        )
        .where(Trip.id == share.trip_id)
    ).scalar_one_or_none()
    if trip is None:
        raise _not_found()

    data = TripRead.model_validate(trip).model_dump()
    data.update(id=None, parent_trip_id=None, read_only=True)
    return SharedTripRead.model_validate(data)
