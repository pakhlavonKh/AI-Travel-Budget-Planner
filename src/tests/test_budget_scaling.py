"""Tests for destination baselines, traveler/duration/pace scaling and disclosures (issue #22)."""

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.budget_calculator import ActivityCostItem, calculate_trip_budget  # noqa: E402


def _calc(**overrides):
    params = dict(
        destination="Rome",
        duration_days=4,
        travelers_count=2,
        currency="EUR",
        pace="balanced",
        is_lower_cost_variant=False,
        activities=[],
    )
    params.update(overrides)
    return calculate_trip_budget(**params)


def _amount(result, category):
    return dict(result.breakdown)[category]


def test_food_and_transport_scale_proportionally_with_travelers():
    one, two = _calc(travelers_count=1), _calc(travelers_count=2)
    for cat in ("Food", "Transportation", "Miscellaneous"):
        assert abs(_amount(two, cat) - 2 * _amount(one, cat)) <= Decimal("0.01")


def test_food_and_transport_scale_proportionally_with_days():
    short, long_ = _calc(duration_days=2), _calc(duration_days=4)
    for cat in ("Food", "Transportation", "Miscellaneous"):
        assert abs(_amount(long_, cat) - 2 * _amount(short, cat)) <= Decimal("0.01")


def test_accommodation_grows_with_nights_and_with_extra_rooms():
    assert _amount(_calc(duration_days=6), "Accommodation") > _amount(_calc(duration_days=3), "Accommodation")
    assert _amount(_calc(travelers_count=4), "Accommodation") > _amount(_calc(travelers_count=2), "Accommodation")


def test_pace_changes_food_cost_in_expected_order():
    relaxed, balanced, fast = (_amount(_calc(pace=p), "Food") for p in ("relaxed", "balanced", "fast"))
    assert relaxed < balanced < fast


def test_activity_costs_are_group_totals_not_rescaled():
    base = _calc(travelers_count=1)
    with_act = _calc(
        travelers_count=3,
        activities=[ActivityCostItem("Attractions & Activities", Decimal("90"))],
    )
    assert _amount(base, "Attractions & Activities") == Decimal("0.00")
    assert _amount(with_act, "Attractions & Activities") == Decimal("90.00")


def test_known_destination_matches_by_alias_and_city_part():
    for name in ("Rome", "rome", "Rome, Italy", "Roma"):
        meta = _calc(destination=name).metadata
        assert meta["cost_basis"] == "destination_profile"
        assert meta["cost_profile"] == "Rome"


def test_metadata_discloses_assumptions():
    meta = _calc().metadata
    assert meta["currency"] == "EUR"
    assert meta["is_estimate"] is True
    assert meta["includes_flights"] is False
    assert meta["exchange_rate_timestamp"]
    assert "flights" in meta["notes"].lower()


def test_currency_conversion_uses_exchange_rate():
    usd, jpy = _calc(currency="USD"), _calc(currency="JPY")
    assert jpy.metadata["exchange_rate"] > usd.metadata["exchange_rate"] == 1.0
    assert jpy.estimated_total > usd.estimated_total