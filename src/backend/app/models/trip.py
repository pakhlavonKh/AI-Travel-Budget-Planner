"""Trip and TripBudgetCategory ORM models mapped to `trips` and `trip_budget_categories`."""

from __future__ import annotations

from datetime import date as dt_date
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import CATEGORIES, CATEGORY_ORDER, CURRENCIES, PACES, STATUSES
from app.db.session import Base
from app.models.common import JSONB_VARIANT, sql_in_list, utcnow

if TYPE_CHECKING:
    from app.models.itinerary import ItineraryDay
    from app.models.user import User


class Trip(Base):
    """Saved trip metadata, budget summary, and nested itinerary relationships."""

    __tablename__ = "trips"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="chk_trips_dates"),
        CheckConstraint("duration_days >= 1", name="chk_trips_duration_positive"),
        CheckConstraint("travelers_count >= 1", name="chk_trips_travelers_count"),
        CheckConstraint("budget_total > 0", name="chk_trips_budget_total"),
        CheckConstraint("estimated_total >= 0", name="chk_trips_estimated_total"),
        CheckConstraint(
            f"currency IN ({sql_in_list(CURRENCIES)})", name="chk_trips_currency"
        ),
        CheckConstraint(f"pace IN ({sql_in_list(PACES)})", name="chk_trips_pace"),
        CheckConstraint(
            f"status IN ({sql_in_list(STATUSES)})", name="chk_trips_status"
        ),
        CheckConstraint(
            "parent_trip_id IS NULL OR parent_trip_id <> id",
            name="chk_trips_parent_not_self",
        ),
        Index("idx_trips_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    destination: Mapped[str] = mapped_column(String(100), nullable=False)
    start_date: Mapped[dt_date] = mapped_column(Date, nullable=False)
    end_date: Mapped[dt_date] = mapped_column(Date, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    travelers_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="USD", server_default="USD"
    )
    budget_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    estimated_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )
    pace: Mapped[str] = mapped_column(
        String(20), nullable=False, default="balanced", server_default="balanced"
    )
    interests: Mapped[list[str]] = mapped_column(
        JSONB_VARIANT, nullable=False, default=list, server_default="[]"
    )
    notes: Mapped[str | None] = mapped_column(
        Text, nullable=True, default="", server_default=""
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="planned", server_default="planned"
    )
    is_lower_cost_variant: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    parent_trip_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True
    )
    budget_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB_VARIANT, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    user: Mapped[User] = relationship("User", back_populates="trips")
    parent_trip: Mapped[Trip | None] = relationship(
        "Trip",
        remote_side="Trip.id",
        back_populates="lower_cost_variants",
        foreign_keys=[parent_trip_id],
    )
    lower_cost_variants: Mapped[list[Trip]] = relationship(
        "Trip",
        back_populates="parent_trip",
        foreign_keys=[parent_trip_id],
    )
    budget_categories: Mapped[list[TripBudgetCategory]] = relationship(
        "TripBudgetCategory",
        back_populates="trip",
        cascade="all, delete-orphan",
    )
    days: Mapped[list[ItineraryDay]] = relationship(
        "ItineraryDay",
        back_populates="trip",
        cascade="all, delete-orphan",
        order_by="ItineraryDay.day_number",
    )

    @property
    def remaining_budget(self) -> Decimal:
        """Return budget_total minus estimated_total (negative when over budget)."""
        return Decimal(self.budget_total) - Decimal(self.estimated_total)

    @property
    def over_budget(self) -> bool:
        """Return True when estimated_total exceeds budget_total."""
        return Decimal(self.estimated_total) > Decimal(self.budget_total)

    @property
    def consumption_percentage(self) -> float:
        """Return percentage of budget_total consumed, rounded to one decimal place."""
        total = Decimal(self.budget_total)
        if total <= 0:
            return 0.0
        pct = ((Decimal(self.estimated_total) / total) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        return float(pct)

    @property
    def budget_breakdown(self) -> list[TripBudgetCategory]:
        """Return budget categories sorted in canonical API contract enum order."""
        return sorted(
            self.budget_categories,
            key=lambda item: CATEGORY_ORDER.get(item.category, len(CATEGORY_ORDER)),
        )


class TripBudgetCategory(Base):
    """Per-category authoritative cost breakdown row for a trip."""

    __tablename__ = "trip_budget_categories"
    __table_args__ = (
        UniqueConstraint(
            "trip_id", "category", name="uq_trip_budget_categories_trip_category"
        ),
        CheckConstraint(
            f"category IN ({sql_in_list(CATEGORIES)})",
            name="chk_trip_budget_categories_category",
        ),
        CheckConstraint(
            "estimated_amount >= 0", name="chk_trip_budget_categories_amount"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    estimated_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )

    trip: Mapped[Trip] = relationship("Trip", back_populates="budget_categories")
