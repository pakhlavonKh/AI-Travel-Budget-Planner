"""Authoritative 5-category budget calculator grounded in destination_costs.json."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any, Iterable

from app.core.config import REPO_ROOT
from app.core.constants import CATEGORIES

DESTINATION_COSTS_PATH = REPO_ROOT / "src" / "database" / "seed" / "destination_costs.json"
DEFAULT_EXCHANGE_RATES: dict[str, str] = {
    "USD": "1.0",
    "EUR": "0.92",
    "GBP": "0.79",
    "TRY": "34.0",
    "JPY": "150.0",
}


@dataclass(frozen=True)
class ActivityCostItem:
    """Minimal representation of an activity cost entry for budget summation."""

    category: str
    cost: Decimal


@dataclass(frozen=True)
class BudgetCalculationResult:
    """Deterministic budget output computed in the trip currency."""

    breakdown: list[tuple[str, Decimal]]
    estimated_total: Decimal
    metadata: dict[str, Any]


@dataclass(frozen=True)
class BudgetStatus:
    """Budget vs. estimate comparison computed in the trip currency."""

    budget_total: Decimal
    estimated_total: Decimal
    remaining_budget: Decimal
    over_budget: bool
    consumption_percentage: Decimal


@lru_cache(maxsize=1)
def load_destination_costs() -> dict[str, Any]:
    """Load destination baseline cost profiles from Stage 2 seed data."""
    if not DESTINATION_COSTS_PATH.is_file():
        return {}
    return json.loads(DESTINATION_COSTS_PATH.read_text(encoding="utf-8"))


def quantize_money(amount: Decimal, currency: str) -> Decimal:
    """Round an amount to the currency's minor unit (0 decimals for JPY, else 2)."""
    step = Decimal("1") if currency == "JPY" else Decimal("0.01")
    return amount.quantize(step, rounding=ROUND_HALF_UP)


def compute_budget_status(
    budget_total: Decimal | float | int | str,
    estimated_total: Decimal | float | int | str,
    currency: str,
) -> BudgetStatus:
    """Compare the estimate with the user's budget.

    `remaining_budget` is `budget_total - estimated_total` (negative when over budget).
    `over_budget` is True only when the estimate strictly exceeds the budget, so
    `estimated_total == budget_total` is within budget. `consumption_percentage`
    is rounded to one decimal place (0 when the budget is not positive).
    """
    budget_q = quantize_money(Decimal(str(budget_total)), currency)
    estimated_q = quantize_money(Decimal(str(estimated_total)), currency)
    percentage = (
        (estimated_q / budget_q * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if budget_q > 0
        else Decimal("0.0")
    )
    return BudgetStatus(
        budget_total=budget_q,
        estimated_total=estimated_q,
        remaining_budget=quantize_money(budget_q - estimated_q, currency),
        over_budget=estimated_q > budget_q,
        consumption_percentage=percentage,
    )


def _match_destination_profile(
    destination: str, data: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """Find matching destination profile or return global fallback."""
    cleaned = destination.strip().lower()
    city_part = cleaned.split(",")[0].strip()

    for entry in data.get("destinations", []):
        name = str(entry.get("name", "")).strip().lower()
        aliases = [str(a).strip().lower() for a in entry.get("aliases", [])]
        if cleaned == name or city_part == name or cleaned in aliases or city_part in aliases:
            return entry, "destination_profile"

    fallback = data.get("global_fallback") or {
        "name": "Global Default",
        "tiers": {
            "low": {
                "Accommodation": 45.0,
                "Food": 25.0,
                "Transportation": 8.0,
                "Attractions & Activities": 15.0,
                "Miscellaneous": 8.0,
            },
            "medium": {
                "Accommodation": 85.0,
                "Food": 45.0,
                "Transportation": 15.0,
                "Attractions & Activities": 30.0,
                "Miscellaneous": 14.0,
            },
        },
    }
    return fallback, "regional_fallback"


def calculate_trip_budget(
    *,
    destination: str,
    duration_days: int,
    travelers_count: int,
    currency: str,
    pace: str,
    is_lower_cost_variant: bool,
    activities: Iterable[ActivityCostItem],
) -> BudgetCalculationResult:
    """Compute authoritative 5-category totals, estimated_total, and metadata."""
    data = load_destination_costs()
    profile, cost_basis = _match_destination_profile(destination, data)

    tier = "low" if is_lower_cost_variant else "medium"
    tiers = profile.get("tiers", {})
    tier_rates = tiers.get(tier) or tiers.get("medium") or {}

    rates_map = data.get("exchange_rates_from_usd", DEFAULT_EXCHANGE_RATES)
    exchange_rate = Decimal(str(rates_map.get(currency, DEFAULT_EXCHANGE_RATES.get(currency, "1.0"))))

    pace_map = data.get("pace_multipliers", {"relaxed": 0.85, "balanced": 1.0, "fast": 1.2})
    pace_factor = Decimal(str(pace_map.get(pace, 1.0)))

    activity_sums: dict[str, Decimal] = {cat: Decimal("0") for cat in CATEGORIES}
    for item in activities:
        if item.category in activity_sums:
            activity_sums[item.category] += Decimal(str(item.cost))

    days_dec = Decimal(duration_days)
    nights_dec = Decimal(max(duration_days - 1, 1))
    travelers_dec = Decimal(travelers_count)
    # Room-sharing assumption: 2 travelers share a room (~0.75 per person scaling beyond 1st guest)
    rooms_dec = Decimal((travelers_count + 1) // 2)
    lodging_factor = rooms_dec * Decimal("1.4") if travelers_count > 1 else Decimal("1")

    def rate_usd(cat: str, default_val: str) -> Decimal:
        return Decimal(str(tier_rates.get(cat, default_val)))

    acc_base = rate_usd("Accommodation", "85") * exchange_rate * lodging_factor * nights_dec
    food_base = rate_usd("Food", "45") * exchange_rate * travelers_dec * days_dec * pace_factor
    transit_base = rate_usd("Transportation", "15") * exchange_rate * travelers_dec * days_dec * pace_factor
    misc_base = rate_usd("Miscellaneous", "14") * exchange_rate * travelers_dec * days_dec

    raw_totals = {
        "Accommodation": acc_base + activity_sums["Accommodation"],
        "Food": food_base + activity_sums["Food"],
        "Transportation": transit_base + activity_sums["Transportation"],
        "Attractions & Activities": activity_sums["Attractions & Activities"],
        "Miscellaneous": misc_base + activity_sums["Miscellaneous"],
    }

    breakdown: list[tuple[str, Decimal]] = [
        (cat, quantize_money(raw_totals[cat], currency)) for cat in CATEGORIES
    ]
    estimated_total = quantize_money(
        sum((amount for _, amount in breakdown), Decimal("0")),
        currency,
    )

    disclosures = data.get("estimate_disclosures", {})
    metadata: dict[str, Any] = {
        "currency": currency,
        "is_estimate": bool(disclosures.get("is_estimate", True)),
        "includes_flights": bool(disclosures.get("includes_flights", False)),
        "includes_accommodation": bool(disclosures.get("includes_accommodation", True)),
        "cost_basis": cost_basis,
        "cost_profile": profile.get("name"),
        "exchange_rate": float(exchange_rate),
        "exchange_rate_timestamp": data.get("exchange_rate_timestamp"),
        "notes": str(
            disclosures.get(
                "notes",
                "Estimates exclude international flights and travel insurance.",
            )
        ),
    }

    return BudgetCalculationResult(
        breakdown=breakdown,
        estimated_total=estimated_total,
        metadata=metadata,
    )