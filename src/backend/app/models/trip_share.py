"""TripShare ORM model mapped to `trip_shares` (read-only share links, Issue #37)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.common import utcnow

if TYPE_CHECKING:
    from app.models.trip import Trip


class TripShare(Base):
    """One active read-only share link per trip.

    Only a SHA-256 hash of the share token is stored, so a database leak does not
    expose working links. The raw token is returned once, when the link is created.
    """

    __tablename__ = "trip_shares"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    permission: Mapped[str] = mapped_column(
        String(10), nullable=False, default="view", server_default="view"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    trip: Mapped[Trip] = relationship("Trip")
