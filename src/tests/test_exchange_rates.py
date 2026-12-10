"""Exchange rates, currency conversion and FX disclosure tests (Issue #36).

The Frankfurter API is simulated with httpx.MockTransport; no network is used.
"""

from __future__ import annotations

import random
from decimal import Decimal

import httpx
import pytest

from app.services import exchange_rates as fx
from app.services.budget_calculator import ActivityCostItem, calculate_trip_budget
from app.services.exchange_rates import (
    SOURCE_LIVE,
    SOURCE_STALE,
    SOURCE_STATIC,
    ExchangeRateService,
    RateSnapshot,
    static_snapshot,
)
from conftest import auth_headers, trip_payload

D = Decimal
LIVE_BODY = {
    "amount": 1.0,
    "base": "USD",
    "date": "2026-12-09",
    "rates": {"EUR": 0.9213, "GBP": 0.7841, "TRY": 35.12, "JPY": 151.37},
}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeApi:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        step = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(step, Exception):
            raise step
        return step


@pytest.fixture()
def live_enabled(monkeypatch):
    monkeypatch.setenv("LIVE_EXCHANGE_RATES", "true")


def make_service(*responses):
    api = FakeApi(*responses)
    clock = Clock()
    return ExchangeRateService(transport=httpx.MockTransport(api), clock=clock), api, clock


# ---------------------------------------------------------------------------
# 1) Fetch and cache daily rates
# ---------------------------------------------------------------------------


def test_live_rates_are_parsed_with_timestamp(live_enabled):
    svc, api, _ = make_service(httpx.Response(200, json=LIVE_BODY))
    snap = svc.get_rates()
    assert snap.source == SOURCE_LIVE
    assert snap.timestamp == "2026-12-09T00:00:00Z"
    assert snap.rate("USD") == D("1")
    assert snap.rate("EUR") == D("0.9213")
    assert snap.rate("JPY") == D("151.37")
    params = api.requests[0].url.params
    assert params["base"] == "USD"
    assert set(params["symbols"].split(",")) == {"EUR", "GBP", "TRY", "JPY"}


def test_rates_are_cached_between_requests(live_enabled):
    svc, api, clock = make_service(httpx.Response(200, json=LIVE_BODY))
    svc.get_rates()
    clock.now += 60 * 60  # 1 hour later
    svc.get_rates()
    assert len(api.requests) == 1
    clock.now += 6 * 60 * 60  # cache expired
    svc.get_rates()
    assert len(api.requests) == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(429),
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("offline"),
        httpx.Response(200, json={"base": "EUR", "rates": LIVE_BODY["rates"]}),
        httpx.Response(200, json={"base": "USD", "rates": {"EUR": 0.9}}),
        httpx.Response(200, json={"base": "USD", "rates": {**LIVE_BODY["rates"], "TRY": -1}}),
        httpx.Response(200, json={"base": "USD", "rates": {**LIVE_BODY["rates"], "JPY": "abc"}}),
        httpx.Response(200, content=b"<html>"),
    ],
)
def test_failures_fall_back_to_static_rates(live_enabled, response):
    svc, _, _ = make_service(response)
    snap = svc.get_rates()
    assert snap.source == SOURCE_STATIC
    assert snap == static_snapshot()


def test_failure_after_success_reuses_last_live_rates(live_enabled):
    svc, _, clock = make_service(httpx.Response(200, json=LIVE_BODY), httpx.Response(503))
    svc.get_rates()
    clock.now += 7 * 60 * 60
    snap = svc.get_rates()
    assert snap.source == SOURCE_STALE
    assert snap.rate("EUR") == D("0.9213")
    assert snap.timestamp == "2026-12-09T00:00:00Z"


def test_no_retry_storm_after_failure(live_enabled):
    svc, api, clock = make_service(httpx.Response(503), httpx.Response(200, json=LIVE_BODY))
    svc.get_rates()
    svc.get_rates()
    assert len(api.requests) == 1  # waits before retrying
    clock.now += 11 * 60
    assert svc.get_rates().source == SOURCE_LIVE


def test_live_rates_can_be_disabled(monkeypatch):
    monkeypatch.setenv("LIVE_EXCHANGE_RATES", "false")
    svc, api, _ = make_service(httpx.Response(200, json=LIVE_BODY))
    assert svc.get_rates().source == SOURCE_STATIC
    assert api.requests == []


def test_static_snapshot_has_all_currencies_and_timestamp():
    snap = static_snapshot()
    assert set(snap.rates) == {"USD", "EUR", "GBP", "TRY", "JPY"}
    assert snap.timestamp
    assert snap.cross_rate("EUR", "EUR") == 1


# ---------------------------------------------------------------------------
# 2) Accurate conversion without rounding discrepancies
# ---------------------------------------------------------------------------

LIVE = RateSnapshot(rates={"USD": D("1"), "EUR": D("0.9213"), "GBP": D("0.7841"),
                           "TRY": D("35.12"), "JPY": D("151.37")},
                    timestamp="2026-12-09T00:00:00Z", source=SOURCE_LIVE)


def calc(currency, rates=LIVE, activities=()):
    return calculate_trip_budget(destination="Rome", duration_days=3, travelers_count=2, currency=currency,
                                 pace="balanced", is_lower_cost_variant=False,
                                 activities=list(activities), exchange_rates=rates)


def test_budget_uses_given_rates_and_discloses_them():
    result = calc("EUR")
    assert result.metadata["exchange_rate"] == 0.9213
    assert result.metadata["exchange_rate_timestamp"] == "2026-12-09T00:00:00Z"
    assert result.metadata["exchange_rate_source"] == SOURCE_LIVE
    assert result.metadata["exchange_rate_base"] == "USD"


def test_baseline_scales_exactly_with_rate():
    usd = dict(calc("USD").breakdown)
    jpy = dict(calc("JPY").breakdown)
    for cat in ("Accommodation", "Food", "Transportation", "Miscellaneous"):
        assert abs(jpy[cat] - usd[cat] * D("151.37")) <= 1  # JPY rounds to whole yen


@pytest.mark.parametrize("currency", ["USD", "EUR", "GBP", "TRY", "JPY"])
def test_category_totals_always_sum_to_estimated_total(currency):
    rng = random.Random(36)
    for _ in range(50):
        acts = [ActivityCostItem(rng.choice(["Food", "Attractions & Activities", "Transportation"]),
                                 D(str(round(rng.uniform(0, 500), 3)))) for _ in range(rng.randint(0, 12))]
        result = calc(currency, activities=acts)
        assert sum(a for _, a in result.breakdown) == result.estimated_total
        step = D("1") if currency == "JPY" else D("0.01")
        for _, amount in result.breakdown:
            assert amount == amount.quantize(step)


# ---------------------------------------------------------------------------
# 3) Switching trip currency converts totals consistently (API)
# ---------------------------------------------------------------------------


@pytest.fixture()
def live_rates_in_api(monkeypatch):
    monkeypatch.setattr("app.api.routes.trips.current_rates", lambda: LIVE)


def _create(client, token, **overrides):
    response = client.post("/api/trips", json=trip_payload(**overrides), headers=auth_headers(token))
    assert response.status_code == 201, response.text
    return response.json()


def _switch(client, token, trip_id, currency, **extra):
    response = client.put(f"/api/trips/{trip_id}", json={"currency": currency, **extra},
                          headers=auth_headers(token))
    assert response.status_code == 200, response.text
    return response.json()


def _activity_costs(trip):
    return [a["cost"] for d in trip["days"] for a in d["activities"]]


def test_saved_trip_discloses_rate_source(client, user_a, live_rates_in_api):
    trip = _create(client, user_a["token"], currency="EUR")
    meta = trip["budget_metadata"]
    assert meta["exchange_rate"] == 0.9213
    assert meta["exchange_rate_timestamp"].startswith("2026-12-09")
    assert meta["exchange_rate_source"] == SOURCE_LIVE


def test_switching_currency_converts_activities_budget_and_totals(client, user_a, live_rates_in_api):
    eur = _create(client, user_a["token"], currency="EUR", budget_total=1500)
    jpy = _switch(client, user_a["token"], eur["id"], "JPY")
    cross = D("151.37") / D("0.9213")

    assert jpy["currency"] == "JPY"
    assert jpy["budget_metadata"]["currency"] == "JPY"
    assert jpy["budget_total"] == float((D("1500") * cross).quantize(D("1")))
    for old, new in zip(_activity_costs(eur), _activity_costs(jpy)):
        assert new == float((D(str(old)) * cross).quantize(D("1")))
        assert new == int(new)

    n_items = len(_activity_costs(eur)) + 5
    expected = D(str(eur["estimated_total"])) * cross
    assert abs(D(str(jpy["estimated_total"])) - expected) <= n_items  # ≤ 1 yen per rounded item
    assert jpy["consumption_percentage"] == pytest.approx(eur["consumption_percentage"], abs=0.2)
    assert jpy["over_budget"] == eur["over_budget"]


def test_switching_back_returns_to_original_within_rounding(client, user_a, live_rates_in_api):
    eur = _create(client, user_a["token"], currency="EUR")
    _switch(client, user_a["token"], eur["id"], "GBP")
    back = _switch(client, user_a["token"], eur["id"], "EUR")
    assert back["budget_total"] == pytest.approx(eur["budget_total"], abs=0.02)
    assert back["estimated_total"] == pytest.approx(eur["estimated_total"], abs=0.2)


def test_explicit_budget_and_days_are_not_converted_again(client, user_a, live_rates_in_api):
    eur = _create(client, user_a["token"], currency="EUR")
    days = trip_payload()["days"]
    usd = _switch(client, user_a["token"], eur["id"], "USD", budget_total=2000, days=days)
    assert usd["budget_total"] == 2000
    assert _activity_costs(usd) == [a["cost"] for d in days for a in d["activities"]]


def test_same_currency_update_changes_nothing(client, user_a, live_rates_in_api):
    eur = _create(client, user_a["token"], currency="EUR")
    same = _switch(client, user_a["token"], eur["id"], "EUR")
    assert same["estimated_total"] == eur["estimated_total"]
    assert _activity_costs(same) == _activity_costs(eur)


def test_api_works_when_live_rates_fail(client, user_a, monkeypatch):
    monkeypatch.setenv("LIVE_EXCHANGE_RATES", "true")
    broken = ExchangeRateService(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    monkeypatch.setattr(fx, "_default_service", broken)
    trip = _create(client, user_a["token"], currency="TRY")
    assert trip["budget_metadata"]["exchange_rate_source"] == SOURCE_STATIC
    assert trip["estimated_total"] > 0
