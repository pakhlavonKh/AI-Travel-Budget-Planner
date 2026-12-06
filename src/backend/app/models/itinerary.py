"""ItineraryDay and Activity ORM models mapped to `itinerary_days` and `activities`."""

from __future__ import annotations

from datetime import date as dt_date
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import CATEGORIES, PERIODS
from app.db.session import Base
from app.models.common import sql_in_list

if TYPE_CHECKING:
    from app.models.trip import Trip


class ItineraryDay(Base):
    """Ordered daily block inside a trip itinerary."""

    __tablename__ = "itinerary_days"
    __table_args__ = (
        UniqueConstraint("trip_id", "day_number", name="uq_itinerary_days_trip_day"),
        CheckConstraint("day_number >= 1", name="chk_itinerary_days_day_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False
    )
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)

    trip: Mapped[Trip] = relationship("Trip", back_populates="days")
    activities: Mapped[list[Activity]] = relationship(
        "Activity",
        back_populates="day",
        cascade="all, delete-orphan",
        order_by="Activity.sort_order",
    )

    @property
    def date(self) -> dt_date | None:
        """Derive calendar date from the parent trip start_date and day_number."""
        if self.trip is None:
            return None
        return self.trip.start_date + timedelta(days=self.day_number - 1)


class Activity(Base):
    """Individual scheduled activity belonging to an itinerary day."""

    __tablename__ = "activities"
    __table_args__ = (
        CheckConstraint(
            f"period IN ({sql_in_list(PERIODS)})", name="chk_activities_period"
        ),
        CheckConstraint(
            f"category IN ({sql_in_list(CATEGORIES)})", name="chk_activities_category"
        ),
        CheckConstraint("cost >= 0", name="chk_activities_cost"),
        CheckConstraint("sort_order >= 0", name="chk_activities_sort_order"),
        Index("idx_activities_day_id_sort_order", "day_id", "sort_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("itinerary_days.id", ondelete="CASCADE"), nullable=False
    )
    period: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(
        Text, nullable=True, default="", server_default=""
    )
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )
    location: Mapped[str | None] = mapped_column(
        String(200), nullable=True, default="", server_default=""
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    day: Mapped[ItineraryDay] = relationship("ItineraryDay", back_populates="activities")
