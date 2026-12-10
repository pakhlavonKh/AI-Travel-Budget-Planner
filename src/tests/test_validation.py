"""Input validation & date handling tests (Issue #29, task 1)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from conftest import auth_headers, trip_payload


def _create(client, token, payload):
    return client.post("/api/trips", json=payload, headers=auth_headers(token))


def _error_fields(response) -> list[str]:
    body = response.json()
    assert body["detail"] == "Validation failed"
    return [err["field"] for err in body["errors"]]


def test_valid_trip_is_accepted(client, user_a):
    response = _create(client, user_a["token"], trip_payload())
    assert response.status_code == 201, response.text


def test_end_date_before_start_date_is_rejected(client, user_a):
    start = date.today() + timedelta(days=30)
    payload = trip_payload(days=1, start=start)
    payload["end_date"] = (start - timedelta(days=1)).isoformat()
    response = _create(client, user_a["token"], payload)
    assert response.status_code == 422
    assert "end_date must be on or after start_date" in response.text


def test_trip_longer_than_30_days_is_rejected(client, user_a):
    start = date.today() + timedelta(days=30)
    payload = trip_payload(days=1, start=start)
    payload["end_date"] = (start + timedelta(days=30)).isoformat()  # 31 days
    response = _create(client, user_a["token"], payload)
    assert response.status_code == 422


def test_days_count_must_match_duration(client, user_a):
    payload = trip_payload(days=2)
    payload["days"] = payload["days"][:1]
    response = _create(client, user_a["token"], payload)
    assert response.status_code == 422
    assert "must match trip duration" in response.text


def test_past_dated_trip_can_be_saved(client, user_a):
    """Saved trips may lie in the past (they appear under 'past trips' in the list).

    The "start_date not in the past" rule applies to TripRequest for
    /api/itineraries/generate (api-contract §2.9), not to saving a trip.
    """
    payload = trip_payload(days=2, start=date.today() - timedelta(days=60))
    response = _create(client, user_a["token"], payload)
    assert response.status_code == 201


@pytest.mark.parametrize("budget", [0, -1, -500.5])
def test_zero_or_negative_budget_is_rejected(client, user_a, budget):
    response = _create(client, user_a["token"], trip_payload(budget_total=budget))
    assert response.status_code == 422
    assert "budget_total" in _error_fields(response)


def test_budget_above_maximum_is_rejected(client, user_a):
    response = _create(client, user_a["token"], trip_payload(budget_total=10_000_001))
    assert response.status_code == 422
    assert "budget_total" in _error_fields(response)


@pytest.mark.parametrize("travelers", [0, -2, 31])
def test_invalid_travelers_count_is_rejected(client, user_a, travelers):
    response = _create(client, user_a["token"], trip_payload(travelers_count=travelers))
    assert response.status_code == 422
    assert "travelers_count" in _error_fields(response)


@pytest.mark.parametrize("currency", ["CAD", "usd", "", "XYZ"])
def test_unsupported_currency_is_rejected(client, user_a, currency):
    response = _create(client, user_a["token"], trip_payload(currency=currency))
    assert response.status_code == 422
    assert "currency" in _error_fields(response)


def test_invalid_pace_and_interest_are_rejected(client, user_a):
    response = _create(
        client, user_a["token"], trip_payload(pace="turbo", interests=["history", "gambling"])
    )
    assert response.status_code == 422
    fields = _error_fields(response)
    assert "pace" in fields
    assert "interests" in fields


def test_invalid_activity_period_and_category_are_rejected(client, user_a):
    payload = trip_payload(days=1)
    payload["days"][0]["activities"][0]["period"] = "Night"
    payload["days"][0]["activities"][1]["category"] = "Flights"
    payload["days"][0]["activities"][2]["cost"] = -5
    response = _create(client, user_a["token"], payload)
    assert response.status_code == 422


def test_client_supplied_totals_are_ignored(client, user_a):
    payload = trip_payload(estimated_total=1, remaining_budget=999999, over_budget=True)
    response = _create(client, user_a["token"], payload)
    assert response.status_code == 201
    body = response.json()
    assert body["estimated_total"] != 1
    assert body["estimated_total"] == pytest.approx(
        sum(item["estimated_amount"] for item in body["budget_breakdown"]), abs=0.01
    )
    assert len(body["budget_breakdown"]) == 5
