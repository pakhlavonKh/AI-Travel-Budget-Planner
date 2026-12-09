"""Tests for POST /api/itineraries/alternatives (issue #23) using a fake LLM (no quota, no DB)."""

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api import deps  # noqa: E402
from app.api.routes import alternatives as alt_route  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.budget_calculator import compute_budget_status  # noqa: E402
from app.services.llm_client import FakeLLMClient, get_llm_client  # noqa: E402


def test_budget_status_rounds_money_and_flags_over_budget():
    within_budget = compute_budget_status(Decimal("1000"), Decimal("875.55"), "USD")
    assert within_budget.budget_total == Decimal("1000.00")
    assert within_budget.remaining_budget == Decimal("124.45")
    assert within_budget.over_budget is False
    assert within_budget.consumption_percentage == 87.6

    over_budget = compute_budget_status(Decimal("1000"), Decimal("1000.01"), "USD")
    assert over_budget.remaining_budget == Decimal("-0.01")
    assert over_budget.over_budget is True
    assert over_budget.consumption_percentage == 100.0


def _day(n, costs):
    periods = ["Morning", "Afternoon", "Evening"]
    cats = ["Attractions & Activities", "Food", "Food"]
    titles = ["Sightseeing", "Lunch", "Dinner"]
    return {
        "day_number": n,
        "title": f"Day {n}",
        "activities": [
            {"period": periods[i], "title": titles[i], "description": "x",
             "category": cats[i], "cost": costs[i], "location": "Rome"}
            for i in range(3)
        ],
    }


EXPENSIVE = {"days": [_day(1, [120, 80, 150]), _day(2, [100, 90, 140])]}
CHEAP = {"days": [_day(1, [0, 12, 20]), _day(2, [0, 10, 18])]}
NOT_CHEAPER = {"days": [_day(1, [300, 200, 250]), _day(2, [300, 200, 250])]}


def _payload():
    return {
        "destination": "Rome", "start_date": "2027-06-01", "end_date": "2027-06-02",
        "travelers_count": 2, "budget_total": 2000, "currency": "EUR", "pace": "balanced",
        "interests": ["food"], "notes": "", "status": "planned",
        "days": [
            {"day_number": d["day_number"], "title": d["title"], "activities": d["activities"]}
            for d in EXPENSIVE["days"]
        ],
    }


@pytest.fixture
def client():
    app.dependency_overrides[deps.get_current_user] = lambda: SimpleNamespace(id=1)
    app.dependency_overrides[get_db] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()


def _use_llm(*responses):
    fake = FakeLLMClient(list(responses))
    app.dependency_overrides[get_llm_client] = lambda: fake
    return fake


def test_payload_returns_cheaper_unsaved_variant(client):
    _use_llm(CHEAP)
    res = client.post("/api/itineraries/alternatives", json={"trip": _payload()})
    assert res.status_code == 200
    body = res.json()
    assert body["id"] is None and body["parent_trip_id"] is None
    assert body["is_lower_cost_variant"] is True
    assert len(body["days"]) == 2 and body["days"][1]["date"] == "2027-06-02"
    assert sum(c["estimated_amount"] for c in body["budget_breakdown"]) == pytest.approx(
        body["estimated_total"]
    )
    assert body["remaining_budget"] == pytest.approx(body["budget_total"] - body["estimated_total"])
    assert body["budget_metadata"]["includes_flights"] is False


def test_estimated_total_is_strictly_lower_than_original(client):
    from app.services.alternatives import generate_lower_cost_alternative, source_from_payload
    from app.schemas.trip import TripCreateRequest

    source = source_from_payload(TripCreateRequest(**_payload()))
    result = generate_lower_cost_alternative(source, FakeLLMClient(CHEAP))
    assert result.budget.estimated_total < result.original_budget.estimated_total


def test_retries_once_when_first_answer_is_not_cheaper(client):
    fake = _use_llm(NOT_CHEAPER, CHEAP)
    res = client.post("/api/itineraries/alternatives", json={"trip": _payload()})
    assert res.status_code == 200
    assert len(fake.calls) == 2


def test_502_when_never_cheaper(client):
    _use_llm(NOT_CHEAPER, NOT_CHEAPER)
    res = client.post("/api/itineraries/alternatives", json={"trip": _payload()})
    assert res.status_code == 502
    assert "cheaper" in res.json()["detail"]


def test_502_on_invalid_llm_output_without_leaking_details(client):
    _use_llm("not json at all", "still not json")
    res = client.post("/api/itineraries/alternatives", json={"trip": _payload()})
    assert res.status_code == 502
    assert "Traceback" not in res.text


def test_502_when_llm_returns_wrong_day_count(client):
    _use_llm({"days": [_day(1, [0, 5, 5])]}, {"days": [_day(1, [0, 5, 5])]})
    assert client.post("/api/itineraries/alternatives", json={"trip": _payload()}).status_code == 502


def test_422_when_both_or_neither_source(client):
    _use_llm(CHEAP)
    assert client.post("/api/itineraries/alternatives", json={}).status_code == 422
    both = {"trip_id": 1, "trip": _payload()}
    assert client.post("/api/itineraries/alternatives", json=both).status_code == 422


def test_saved_trip_sets_parent_and_404_for_missing(client, monkeypatch):
    activities = [
        SimpleNamespace(period=a["period"], title=a["title"], description="", category=a["category"],
                        cost=Decimal(str(a["cost"])), location="", sort_order=i)
        for i, a in enumerate(EXPENSIVE["days"][0]["activities"])
    ]
    activities2 = [
        SimpleNamespace(period=a["period"], title=a["title"], description="", category=a["category"],
                        cost=Decimal(str(a["cost"])), location="", sort_order=i)
        for i, a in enumerate(EXPENSIVE["days"][1]["activities"])
    ]
    trip = SimpleNamespace(
        destination="Rome", start_date=date(2027, 6, 1), end_date=date(2027, 6, 2), duration_days=2,
        travelers_count=2, currency="EUR", budget_total=Decimal("2000"), pace="balanced",
        interests=["food"], notes=None, status="planned", is_lower_cost_variant=False,
        days=[SimpleNamespace(day_number=1, title="Day 1", activities=activities),
              SimpleNamespace(day_number=2, title="Day 2", activities=activities2)],
    )

    def fake_get(_db, trip_id, _user_id, **_kw):
        if trip_id != 12:
            raise HTTPException(status_code=404, detail="Trip not found")
        return trip

    monkeypatch.setattr(alt_route, "_get_owned_trip", fake_get)
    _use_llm(CHEAP)
    ok = client.post("/api/itineraries/alternatives", json={"trip_id": 12})
    assert ok.status_code == 200 and ok.json()["parent_trip_id"] == 12
    assert client.post("/api/itineraries/alternatives", json={"trip_id": 99}).status_code == 404