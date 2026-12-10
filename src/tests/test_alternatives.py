"""Tests for POST /api/itineraries/alternatives (Issues #23 & #25) using a fake LLM."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.schemas.trip import TripCreateRequest
from app.services.alternatives import generate_lower_cost_alternative, source_from_payload
from app.services.budget_calculator import compute_budget_status
from app.services.llm_client import FakeLLMClient, get_llm_client
from conftest import auth_headers


def _day(n: int, costs: list[float]) -> dict:
    periods = ["Morning", "Afternoon", "Evening"]
    cats = ["Attractions & Activities", "Food", "Food"]
    titles = ["Sightseeing", "Lunch", "Dinner"]
    return {
        "day_number": n,
        "title": f"Day {n}",
        "activities": [
            {
                "period": periods[i],
                "title": titles[i],
                "description": "x",
                "category": cats[i],
                "cost": costs[i],
                "location": "Rome",
            }
            for i in range(3)
        ],
    }


EXPENSIVE = {"days": [_day(1, [120, 80, 150]), _day(2, [100, 90, 140])]}
CHEAP = {"days": [_day(1, [0, 12, 20]), _day(2, [0, 10, 18])]}
NOT_CHEAPER = {"days": [_day(1, [300, 200, 250]), _day(2, [300, 200, 250])]}


def _payload() -> dict:
    return {
        "destination": "Rome",
        "start_date": "2027-06-01",
        "end_date": "2027-06-02",
        "travelers_count": 2,
        "budget_total": 2000,
        "currency": "EUR",
        "pace": "balanced",
        "interests": ["food"],
        "notes": "",
        "status": "planned",
        "days": [
            {
                "day_number": d["day_number"],
                "title": d["title"],
                "activities": d["activities"],
            }
            for d in EXPENSIVE["days"]
        ],
    }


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


def test_payload_returns_cheaper_unsaved_variant(client, user_a):
    client.app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient(CHEAP)
    try:
        res = client.post(
            "/api/itineraries/alternatives",
            json={"trip": _payload()},
            headers=auth_headers(user_a["token"]),
        )
    finally:
        client.app.dependency_overrides.pop(get_llm_client, None)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["id"] is None and body["parent_trip_id"] is None
    assert body["created_at"] is None and body["updated_at"] is None
    assert body["is_lower_cost_variant"] is True
    assert len(body["days"]) == 2 and body["days"][1]["date"] == "2027-06-02"
    assert sum(c["estimated_amount"] for c in body["budget_breakdown"]) == pytest.approx(
        body["estimated_total"]
    )
    assert body["remaining_budget"] == pytest.approx(
        body["budget_total"] - body["estimated_total"]
    )
    assert body["budget_metadata"]["includes_flights"] is False


def test_estimated_total_is_strictly_lower_than_original():
    source = source_from_payload(TripCreateRequest(**_payload()))
    result = generate_lower_cost_alternative(source, FakeLLMClient(CHEAP))
    assert result.budget.estimated_total < result.original_budget.estimated_total


def test_retries_once_when_first_answer_is_not_cheaper(client, user_a):
    fake = FakeLLMClient([NOT_CHEAPER, CHEAP])
    client.app.dependency_overrides[get_llm_client] = lambda: fake
    try:
        res = client.post(
            "/api/itineraries/alternatives",
            json={"trip": _payload()},
            headers=auth_headers(user_a["token"]),
        )
    finally:
        client.app.dependency_overrides.pop(get_llm_client, None)

    assert res.status_code == 200
    assert len(fake.calls) == 2


def test_502_when_never_cheaper(client, user_a):
    client.app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient(
        [NOT_CHEAPER, NOT_CHEAPER]
    )
    try:
        res = client.post(
            "/api/itineraries/alternatives",
            json={"trip": _payload()},
            headers=auth_headers(user_a["token"]),
        )
    finally:
        client.app.dependency_overrides.pop(get_llm_client, None)

    assert res.status_code == 502
    assert "cheaper" in res.json()["detail"]


def test_502_on_invalid_llm_output_without_leaking_details(client, user_a):
    client.app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient(
        ["not json at all", "still not json"]
    )
    try:
        res = client.post(
            "/api/itineraries/alternatives",
            json={"trip": _payload()},
            headers=auth_headers(user_a["token"]),
        )
    finally:
        client.app.dependency_overrides.pop(get_llm_client, None)

    assert res.status_code == 502
    assert "Traceback" not in res.text


def test_502_when_llm_returns_wrong_day_count(client, user_a):
    client.app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient(
        [{"days": [_day(1, [0, 5, 5])]}, {"days": [_day(1, [0, 5, 5])]}]
    )
    try:
        res = client.post(
            "/api/itineraries/alternatives",
            json={"trip": _payload()},
            headers=auth_headers(user_a["token"]),
        )
    finally:
        client.app.dependency_overrides.pop(get_llm_client, None)

    assert res.status_code == 502


def test_422_when_both_or_neither_source(client, user_a):
    headers = auth_headers(user_a["token"])
    assert client.post("/api/itineraries/alternatives", json={}, headers=headers).status_code == 422
    both = {"trip_id": 1, "trip": _payload()}
    assert (
        client.post("/api/itineraries/alternatives", json=both, headers=headers).status_code
        == 422
    )


def test_saved_trip_sets_parent_and_isolates_other_users(client, user_a, user_b):
    headers_a = auth_headers(user_a["token"])
    headers_b = auth_headers(user_b["token"])
    saved = client.post("/api/trips", json=_payload(), headers=headers_a).json()

    client.app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient(CHEAP)
    try:
        ok = client.post(
            "/api/itineraries/alternatives",
            json={"trip_id": saved["id"]},
            headers=headers_a,
        )
        missing = client.post(
            "/api/itineraries/alternatives",
            json={"trip_id": 999999},
            headers=headers_a,
        )
        other_user = client.post(
            "/api/itineraries/alternatives",
            json={"trip_id": saved["id"]},
            headers=headers_b,
        )
    finally:
        client.app.dependency_overrides.pop(get_llm_client, None)

    assert ok.status_code == 200, ok.text
    assert ok.json()["parent_trip_id"] == saved["id"]
    assert ok.json()["estimated_total"] < saved["estimated_total"]
    assert missing.status_code == 404
    assert other_user.status_code == 404
