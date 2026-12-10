"""Budget calculator, category totals, variance and lower-cost tests (Issue #30)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.constants import CATEGORIES
from app.models.trip import Trip
from app.services.budget_calculator import (
    ActivityCostItem,
    calculate_trip_budget,
    compute_budget_status,
    load_destination_costs,
    quantize_money,
)
from conftest import auth_headers, trip_payload

D = Decimal


def calc(
    destination="Rome, Italy",
    duration_days=2,
    travelers_count=1,
    currency="USD",
    pace="balanced",
    is_lower_cost_variant=False,
    activities=(),
):
    return calculate_trip_budget(
        destination=destination,
        duration_days=duration_days,
        travelers_count=travelers_count,
        currency=currency,
        pace=pace,
        is_lower_cost_variant=is_lower_cost_variant,
        activities=list(activities),
    )


def as_dict(result) -> dict[str, Decimal]:
    return dict(result.breakdown)


SAMPLE_ACTIVITIES = [
    ActivityCostItem("Attractions & Activities", D("64.00")),
    ActivityCostItem("Food", D("40.00")),
    ActivityCostItem("Transportation", D("7.50")),
    ActivityCostItem("Miscellaneous", D("3.25")),
]


# ---------------------------------------------------------------------------
# 1) Category summation
# ---------------------------------------------------------------------------


def test_breakdown_has_exactly_five_categories_in_contract_order():
    result = calc(activities=SAMPLE_ACTIVITIES)
    assert [cat for cat, _ in result.breakdown] == list(CATEGORIES)


@pytest.mark.parametrize("currency", ["USD", "EUR", "GBP", "TRY", "JPY"])
@pytest.mark.parametrize("travelers", [1, 2, 5])
def test_category_sum_equals_estimated_total(currency, travelers):
    result = calc(currency=currency, travelers_count=travelers, duration_days=4,
                  activities=SAMPLE_ACTIVITIES)
    assert sum(as_dict(result).values()) == result.estimated_total


def test_known_values_rome_one_traveler_two_days_usd():
    """Hand-calculated from destination_costs.json (Rome, medium tier, USD rate 1.0)."""
    result = calc(activities=SAMPLE_ACTIVITIES)
    b = as_dict(result)
    assert b["Accommodation"] == D("98.00")              # 98 x 1 night
    assert b["Food"] == D("164.00")                      # 62 x 1 x 2 days + 40
    assert b["Transportation"] == D("37.50")             # 15 x 1 x 2 days + 7.50
    assert b["Attractions & Activities"] == D("64.00")  # activities only
    assert b["Miscellaneous"] == D("35.25")              # 16 x 1 x 2 days + 3.25
    assert result.estimated_total == D("398.75")


def test_activity_costs_are_added_to_their_category():
    without = as_dict(calc())
    with_acts = as_dict(calc(activities=SAMPLE_ACTIVITIES))
    assert with_acts["Food"] - without["Food"] == D("40.00")
    assert with_acts["Attractions & Activities"] - without["Attractions & Activities"] == D("64.00")


def test_unknown_activity_category_is_ignored():
    base = calc()
    with_bad = calc(activities=[ActivityCostItem("Flights", D("999"))])
    assert with_bad.estimated_total == base.estimated_total


def test_amounts_are_rounded_to_currency_minor_unit():
    jpy = calc(currency="JPY", activities=[ActivityCostItem("Food", D("1234.56"))])
    for _, amount in jpy.breakdown:
        assert amount == amount.to_integral_value()
    eur = calc(currency="EUR", activities=[ActivityCostItem("Food", D("10.005"))])
    for _, amount in eur.breakdown:
        assert amount == amount.quantize(D("0.01"))
    assert quantize_money(D("10.005"), "EUR") == D("10.01")  # ROUND_HALF_UP
    assert quantize_money(D("10.5"), "JPY") == D("11")


def test_currency_conversion_uses_exchange_rate():
    usd = calc(currency="USD")
    try_ = calc(currency="TRY")
    rate = D(str(load_destination_costs()["exchange_rates_from_usd"]["TRY"]))
    assert try_.metadata["exchange_rate"] == float(rate)
    assert as_dict(try_)["Food"] == quantize_money(as_dict(usd)["Food"] * rate, "TRY")


# ---------------------------------------------------------------------------
# 2) Within-budget vs over-budget variance and boundary cases
# ---------------------------------------------------------------------------


def make_trip(budget: str, estimated: str) -> Trip:
    return Trip(budget_total=D(budget), estimated_total=D(estimated))


def test_within_budget():
    trip = make_trip("1500.00", "1324.50")
    assert trip.over_budget is False
    assert trip.remaining_budget == D("175.50")
    assert trip.consumption_percentage == 88.3


def test_over_budget_gives_negative_remaining():
    trip = make_trip("1000.00", "1250.00")
    assert trip.over_budget is True
    assert trip.remaining_budget == D("-250.00")
    assert trip.consumption_percentage == 125.0


def test_boundary_estimated_equals_budget_is_not_over():
    trip = make_trip("1000.00", "1000.00")
    assert trip.over_budget is False
    assert trip.remaining_budget == D("0")
    assert trip.consumption_percentage == 100.0


def test_boundary_one_cent_over_budget():
    trip = make_trip("1000.00", "1000.01")
    assert trip.over_budget is True
    assert trip.remaining_budget == D("-0.01")


def test_api_recalculates_variance_when_budget_changes(client, user_a):
    headers = auth_headers(user_a["token"])
    trip = client.post("/api/trips", json=trip_payload(), headers=headers).json()
    estimated = trip["estimated_total"]

    exact = client.put(f"/api/trips/{trip['id']}", json={"budget_total": estimated}, headers=headers).json()
    assert exact["over_budget"] is False
    assert exact["remaining_budget"] == 0
    assert exact["consumption_percentage"] == 100.0

    over = client.put(
        f"/api/trips/{trip['id']}", json={"budget_total": round(estimated - 0.01, 2)}, headers=headers
    ).json()
    assert over["over_budget"] is True
    assert over["remaining_budget"] == pytest.approx(-0.01, abs=1e-9)


# ---------------------------------------------------------------------------
# 3) Multi-traveler / multi-day scaling and unknown-destination fallback
# ---------------------------------------------------------------------------


def test_per_person_categories_scale_with_travelers():
    one = as_dict(calc(travelers_count=1))
    four = as_dict(calc(travelers_count=4))
    for cat in ("Food", "Transportation", "Miscellaneous"):
        assert four[cat] == one[cat] * 4


def test_accommodation_uses_room_sharing():
    one = as_dict(calc(travelers_count=1))["Accommodation"]   # 1 room x 1.0
    two = as_dict(calc(travelers_count=2))["Accommodation"]   # 1 room x 1.4
    three = as_dict(calc(travelers_count=3))["Accommodation"]  # 2 rooms x 1.4
    assert two == quantize_money(one * D("1.4"), "USD")
    assert three == quantize_money(one * D("2.8"), "USD")
    assert one < two < three


def test_daily_categories_scale_with_days_and_lodging_with_nights():
    two = as_dict(calc(duration_days=2))
    six = as_dict(calc(duration_days=6))
    for cat in ("Food", "Transportation", "Miscellaneous"):
        assert six[cat] == two[cat] * 3
    assert six["Accommodation"] == two["Accommodation"] * 5  # 5 nights vs 1 night


def test_one_day_trip_still_counts_one_night():
    one_day = as_dict(calc(duration_days=1))
    two_days = as_dict(calc(duration_days=2))
    assert one_day["Accommodation"] == two_days["Accommodation"]


def test_pace_affects_food_and_transport_only():
    relaxed = as_dict(calc(pace="relaxed"))
    fast = as_dict(calc(pace="fast"))
    assert relaxed["Food"] < fast["Food"]
    assert relaxed["Transportation"] < fast["Transportation"]
    assert relaxed["Accommodation"] == fast["Accommodation"]
    assert relaxed["Miscellaneous"] == fast["Miscellaneous"]


@pytest.mark.parametrize("destination", ["Rome", "rome", "ROMA", "Rome, Italy", "  rome , italy "])
def test_known_destination_aliases_match_profile(destination):
    result = calc(destination=destination)
    assert result.metadata["cost_basis"] == "destination_profile"
    assert result.metadata["cost_profile"] == "Rome"


def test_unknown_destination_uses_fallback():
    result = calc(destination="Atlantis, Ocean", activities=SAMPLE_ACTIVITIES)
    assert result.metadata["cost_basis"] == "regional_fallback"
    assert result.metadata["cost_profile"]
    assert result.estimated_total > 0
    assert sum(as_dict(result).values()) == result.estimated_total


def test_metadata_disclosures():
    meta = calc(currency="EUR").metadata
    assert meta["currency"] == "EUR"
    assert meta["is_estimate"] is True
    assert meta["includes_flights"] is False


def test_calculation_is_deterministic():
    assert calc(activities=SAMPLE_ACTIVITIES) == calc(activities=SAMPLE_ACTIVITIES)


# ---------------------------------------------------------------------------
# 4) Lower-cost recalculation is strictly cheaper
# ---------------------------------------------------------------------------


def _destinations():
    names = [d["name"] for d in load_destination_costs()["destinations"]]
    return names + ["Unknown Place"]


@pytest.mark.parametrize("destination", _destinations())
@pytest.mark.parametrize("travelers,days", [(1, 1), (2, 3), (4, 7)])
def test_lower_cost_variant_is_strictly_cheaper(destination, travelers, days):
    normal = calc(destination=destination, travelers_count=travelers, duration_days=days,
                  activities=SAMPLE_ACTIVITIES)
    cheaper = calc(destination=destination, travelers_count=travelers, duration_days=days,
                   activities=SAMPLE_ACTIVITIES, is_lower_cost_variant=True)
    assert cheaper.estimated_total < normal.estimated_total


def test_lower_cost_never_increases_any_category():
    normal = as_dict(calc(travelers_count=3, duration_days=5, activities=SAMPLE_ACTIVITIES))
    cheaper = as_dict(calc(travelers_count=3, duration_days=5, activities=SAMPLE_ACTIVITIES,
                           is_lower_cost_variant=True))
    for cat in CATEGORIES:
        assert cheaper[cat] <= normal[cat]


def test_lower_cost_with_cheaper_activities_can_fit_budget():
    budget = D("700.00")
    normal = calc(travelers_count=2, duration_days=3, activities=SAMPLE_ACTIVITIES)
    free_activities = [ActivityCostItem(item.category, D("0")) for item in SAMPLE_ACTIVITIES]
    cheaper = calc(travelers_count=2, duration_days=3, activities=free_activities,
                   is_lower_cost_variant=True)
    assert normal.estimated_total > budget
    assert cheaper.estimated_total <= budget


def test_saved_lower_cost_variant_is_cheaper_than_parent(client, user_a):
    headers = auth_headers(user_a["token"])
    parent = client.post("/api/trips", json=trip_payload(), headers=headers).json()
    variant = client.post(
        "/api/trips",
        json=trip_payload(is_lower_cost_variant=True, parent_trip_id=parent["id"]),
        headers=headers,
    ).json()
    assert variant["is_lower_cost_variant"] is True
    assert variant["parent_trip_id"] == parent["id"]
    assert variant["estimated_total"] < parent["estimated_total"]


# ---------------------------------------------------------------------------
# 5) compute_budget_status helper (Issue #21)
# ---------------------------------------------------------------------------


def test_compute_budget_status_within_and_boundary():
    within = compute_budget_status(1000, 400, "EUR")
    assert within.remaining_budget == D("600.00")
    assert within.over_budget is False
    assert within.consumption_percentage == 40.0

    exact = compute_budget_status(500, 500, "USD")
    assert exact.over_budget is False
    assert exact.remaining_budget == D("0.00")
    assert exact.consumption_percentage == 100.0


def test_compute_budget_status_over_budget_and_jpy():
    over = compute_budget_status(500, 650, "USD")
    assert over.over_budget is True
    assert over.remaining_budget == D("-150.00")
    assert over.consumption_percentage == 130.0

    jpy = compute_budget_status(100000, 33333.4, "JPY")
    assert jpy.estimated_total == D("33333")
    assert jpy.remaining_budget == D("66667")

    with pytest.raises(ValueError):
        compute_budget_status(0, 100, "USD")
