"""Shared enumerations and constants aligned with docs/api-contract.md."""

from __future__ import annotations

CURRENCIES: tuple[str, ...] = ("USD", "EUR", "GBP", "TRY", "JPY")
PACES: tuple[str, ...] = ("relaxed", "balanced", "fast")
PERIODS: tuple[str, ...] = ("Morning", "Afternoon", "Evening")
CATEGORIES: tuple[str, ...] = (
    "Accommodation",
    "Food",
    "Transportation",
    "Attractions & Activities",
    "Miscellaneous",
)
INTERESTS: tuple[str, ...] = (
    "history",
    "culture",
    "food",
    "nature",
    "art",
    "nightlife",
    "shopping",
    "adventure",
)
STATUSES: tuple[str, ...] = ("planned", "completed", "cancelled")

CATEGORY_ORDER: dict[str, int] = {name: idx for idx, name in enumerate(CATEGORIES)}
PERIOD_ORDER: dict[str, int] = {name: idx for idx, name in enumerate(PERIODS)}
