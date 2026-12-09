"""Unit tests for the authoritative budget calculator (issue #21)."""

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.constants import CATEGORIES  # noqa: E402
from app.services.budget_calculator import (  # noqa: E402
    ActivityCostItem,
    calculate_trip_budget,
    compute_budget_status,
)


def _calc(**overrides):
    params = dict(
        destination="Rome",
        duration_days=3,
        travelers_count=2,
        currency="EUR",
        pace="balanced",
        is_lower_cost_variant=False,
        activities=[ActivityCostItem(category="Food", cost=Decimal("30.10"))],
    )
    params.update(overrides)
    return calculate_trip_budget(**params)


def test_breakdown_has_five_categories_and_sums_to_total():
    result = _calc()
    assert [c for c, _ in result.breakdown] == list(CATEGORIES)
    assert sum(a for _, a in result.breakdown) == result.estimated_total


def test_no_float_drift_for_jpy_and_eur():
    for currency in ("JPY", "EUR"):
        result = _calc(currency=currency)
        assert sum(a for _, a in result.breakdown) == result.estimated_total


def test_more_travelers_and_days_increase_total():
    base = _calc(activities=[]).estimated_total
    assert _calc(activities=[], travelers_count=4).estimated_total > base
    assert _calc(activities=[], duration_days=6).estimated_total > base


def test_lower_cost_variant_is_cheaper():
    assert _calc(is_lower_cost_variant=True).estimated_total < _calc().estimated_total


def test_unknown_destination_uses_fallback_and_discloses_estimate():
    result = _calc(destination="Nowhereville")
    assert result.metadata["cost_basis"] == "regional_fallback"
    assert result.metadata["is_estimate"] is True
    assert result.metadata["includes_flights"] is False


def test_status_within_budget():
    s = compute_budget_status(1000, 400, "EUR")
    assert s.remaining_budget == Decimal("600.00")
    assert s.over_budget is False
    assert s.consumption_percentage == Decimal("40.0")


def test_status_boundary_equal_is_not_over_budget():
    s = compute_budget_status(500, 500, "USD")
    assert s.over_budget is False
    assert s.remaining_budget == Decimal("0.00")
    assert s.consumption_percentage == Decimal("100.0")


def test_status_over_budget():
    s = compute_budget_status(500, 650, "USD")
    assert s.over_budget is True
    assert s.remaining_budget == Decimal("-150.00")
    assert s.consumption_percentage == Decimal("130.0")


def test_status_jpy_has_no_decimals():
    assert compute_budget_status(100000, 33333.4, "JPY").estimated_total == Decimal("33333")