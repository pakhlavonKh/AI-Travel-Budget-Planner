"""Trips CRUD lifecycle & cross-user isolation tests (Issue #29, task 3)."""

from __future__ import annotations

from datetime import date, timedelta

from conftest import auth_headers, trip_payload


def _create(client, token, **overrides):
    response = client.post("/api/trips", json=trip_payload(**overrides), headers=auth_headers(token))
    assert response.status_code == 201, response.text
    return response.json()


# --- CRUD lifecycle ---------------------------------------------------------


def test_create_trip_returns_full_payload(client, user_a):
    trip = _create(client, user_a["token"], days=2)
    assert trip["id"] is not None
    assert trip["destination"] == "Rome, Italy"
    assert trip["duration_days"] == 2
    assert [d["day_number"] for d in trip["days"]] == [1, 2]
    assert trip["days"][0]["date"] == trip["start_date"]
    assert len(trip["budget_breakdown"]) == 5
    assert trip["remaining_budget"] == round(trip["budget_total"] - trip["estimated_total"], 2)


def test_list_trips_returns_only_summaries(client, user_a):
    _create(client, user_a["token"])
    _create(client, user_a["token"], destination="Paris, France")
    response = client.get("/api/trips", headers=auth_headers(user_a["token"]))
    assert response.status_code == 200
    trips = response.json()
    assert len(trips) == 2
    assert all("days" not in t for t in trips)


def test_list_orders_upcoming_before_past(client, user_a):
    today = date.today()
    _create(client, user_a["token"], destination="Past", start=today - timedelta(days=90))
    _create(client, user_a["token"], destination="Later", start=today + timedelta(days=60))
    _create(client, user_a["token"], destination="Soon", start=today + timedelta(days=10))
    trips = client.get("/api/trips", headers=auth_headers(user_a["token"])).json()
    assert [t["destination"] for t in trips] == ["Soon", "Later", "Past"]


def test_get_single_trip(client, user_a):
    trip = _create(client, user_a["token"])
    response = client.get(f"/api/trips/{trip['id']}", headers=auth_headers(user_a["token"]))
    assert response.status_code == 200
    assert response.json()["id"] == trip["id"]
    assert len(response.json()["days"]) == 2


def test_get_missing_trip_returns_404(client, user_a):
    response = client.get("/api/trips/9999", headers=auth_headers(user_a["token"]))
    assert response.status_code == 404


def test_update_trip_fields_and_recalculate(client, user_a):
    trip = _create(client, user_a["token"])
    response = client.put(
        f"/api/trips/{trip['id']}",
        json={"destination": "Florence, Italy", "budget_total": 3000, "status": "completed"},
        headers=auth_headers(user_a["token"]),
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["destination"] == "Florence, Italy"
    assert updated["budget_total"] == 3000
    assert updated["status"] == "completed"
    assert updated["remaining_budget"] == round(3000 - updated["estimated_total"], 2)


def test_update_pace_and_interests_recalculates_budget(client, user_a):
    trip = _create(client, user_a["token"], pace="relaxed")
    response = client.put(
        f"/api/trips/{trip['id']}",
        json={"pace": "fast", "interests": ["art", "nature"]},
        headers=auth_headers(user_a["token"]),
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["pace"] == "fast"
    assert updated["interests"] == ["art", "nature"]
    assert updated["estimated_total"] > trip["estimated_total"]


def test_update_dates_without_matching_days_is_rejected(client, user_a):
    trip = _create(client, user_a["token"], days=2)
    new_end = date.fromisoformat(trip["start_date"]) + timedelta(days=4)
    response = client.put(
        f"/api/trips/{trip['id']}",
        json={"end_date": new_end.isoformat()},
        headers=auth_headers(user_a["token"]),
    )
    assert response.status_code == 422


def test_update_replaces_days(client, user_a):
    trip = _create(client, user_a["token"], days=2)
    new_days = trip_payload(days=2)["days"]
    new_days[0]["title"] = "Vatican Day"
    response = client.put(
        f"/api/trips/{trip['id']}", json={"days": new_days}, headers=auth_headers(user_a["token"])
    )
    assert response.status_code == 200
    assert response.json()["days"][0]["title"] == "Vatican Day"


def test_delete_trip(client, user_a):
    trip = _create(client, user_a["token"])
    headers = auth_headers(user_a["token"])
    response = client.delete(f"/api/trips/{trip['id']}", headers=headers)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/api/trips/{trip['id']}", headers=headers).status_code == 404
    assert client.get("/api/trips", headers=headers).json() == []


# --- Cross-user isolation (User A cannot touch User B's trips) --------------


def test_user_cannot_see_other_users_trips_in_list(client, user_a, user_b):
    _create(client, user_b["token"])
    response = client.get("/api/trips", headers=auth_headers(user_a["token"]))
    assert response.json() == []


def test_user_cannot_get_other_users_trip(client, user_a, user_b):
    trip_b = _create(client, user_b["token"])
    response = client.get(f"/api/trips/{trip_b['id']}", headers=auth_headers(user_a["token"]))
    assert response.status_code == 404  # 404, never 403: existence is not revealed


def test_user_cannot_update_other_users_trip(client, user_a, user_b):
    trip_b = _create(client, user_b["token"])
    response = client.put(
        f"/api/trips/{trip_b['id']}",
        json={"destination": "Hacked"},
        headers=auth_headers(user_a["token"]),
    )
    assert response.status_code == 404
    unchanged = client.get(f"/api/trips/{trip_b['id']}", headers=auth_headers(user_b["token"]))
    assert unchanged.json()["destination"] == "Rome, Italy"


def test_user_cannot_delete_other_users_trip(client, user_a, user_b):
    trip_b = _create(client, user_b["token"])
    response = client.delete(f"/api/trips/{trip_b['id']}", headers=auth_headers(user_a["token"]))
    assert response.status_code == 404
    still_there = client.get(f"/api/trips/{trip_b['id']}", headers=auth_headers(user_b["token"]))
    assert still_there.status_code == 200


def test_user_cannot_link_variant_to_other_users_trip(client, user_a, user_b):
    trip_b = _create(client, user_b["token"])
    response = client.post(
        "/api/trips",
        json=trip_payload(is_lower_cost_variant=True, parent_trip_id=trip_b["id"]),
        headers=auth_headers(user_a["token"]),
    )
    assert response.status_code == 404
