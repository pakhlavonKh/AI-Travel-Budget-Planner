"""User ORM model mapped to the `users` table."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import CURRENCIES
from app.db.session import Base
from app.models.common import JSONB_VARIANT, sql_in_list, utcnow

if TYPE_CHECKING:
    from app.models.trip import Trip


class User(Base):
    """Registered traveler account and default trip preferences."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            f"default_currency IN ({sql_in_list(CURRENCIES)})",
            name="chk_users_default_currency",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    default_currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="USD", server_default="USD"
    )
    default_interests: Mapped[list[str]] = mapped_column(
        JSONB_VARIANT, nullable=False, default=list, server_default="[]"
    )
    is_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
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

    trips: Mapped[list[Trip]] = relationship(
        "Trip",
        back_populates="user",
        cascade="all, delete-orphan",
    )


Index("idx_users_email_lower", func.lower(User.email), unique=True)
