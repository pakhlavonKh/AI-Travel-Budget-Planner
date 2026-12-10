"""Read-only trip sharing & access-control tests (Issue #37)."""

from __future__ import annotations

from conftest import auth_headers, trip_payload


def _create_trip(client, token):
    response = client.post("/api/trips", json=trip_payload(), headers=auth_headers(token))
    assert response.status_code == 201, response.text
    return response.json()


def _share(client, token, trip_id):
    response = client.post(f"/api/trips/{trip_id}/share", headers=auth_headers(token))
    assert response.status_code == 201, response.text
    return response.json()["token"]


def test_owner_can_create_share_link_and_anyone_can_view(client, user_a):
    trip = _create_trip(client, user_a["token"])
    share_token = _share(client, user_a["token"], trip["id"])
    assert len(share_token) >= 32

    response = client.get(f"/api/shared/{share_token}")  # no Authorization header
    assert response.status_code == 200
    shared = response.json()
    assert shared["read_only"] is True
    assert shared["destination"] == trip["destination"]
    assert shared["estimated_total"] == trip["estimated_total"]
    assert len(shared["days"]) == len(trip["days"])
    assert shared["id"] is None  # internal id is hidden


def test_share_status(client, user_a):
    trip = _create_trip(client, user_a["token"])
    headers = auth_headers(user_a["token"])
    assert client.get(f"/api/trips/{trip['id']}/share", headers=headers).json()["shared"] is False
    _share(client, user_a["token"], trip["id"])
    status = client.get(f"/api/trips/{trip['id']}/share", headers=headers).json()
    assert status["shared"] is True
    assert status["permission"] == "view"
    assert "token" not in status  # raw token is never returned again


def test_token_is_stored_hashed(client, user_a, db_session_factory):
    from app.models.trip_share import TripShare

    trip = _create_trip(client, user_a["token"])
    share_token = _share(client, user_a["token"], trip["id"])
    with db_session_factory() as db:
        row = db.query(TripShare).one()
    assert row.token_hash != share_token
    assert len(row.token_hash) == 64


def test_revoked_link_stops_working(client, user_a):
    trip = _create_trip(client, user_a["token"])
    share_token = _share(client, user_a["token"], trip["id"])
    response = client.delete(f"/api/trips/{trip['id']}/share", headers=auth_headers(user_a["token"]))
    assert response.status_code == 204
    assert client.get(f"/api/shared/{share_token}").status_code == 404


def test_rotating_link_invalidates_old_one(client, user_a):
    trip = _create_trip(client, user_a["token"])
    old = _share(client, user_a["token"], trip["id"])
    new = _share(client, user_a["token"], trip["id"])
    assert old != new
    assert client.get(f"/api/shared/{old}").status_code == 404
    assert client.get(f"/api/shared/{new}").status_code == 200


def test_deleting_trip_removes_share(client, user_a):
    trip = _create_trip(client, user_a["token"])
    share_token = _share(client, user_a["token"], trip["id"])
    client.delete(f"/api/trips/{trip['id']}", headers=auth_headers(user_a["token"]))
    assert client.get(f"/api/shared/{share_token}").status_code == 404


def test_unknown_or_malformed_token_returns_404(client):
    assert client.get("/api/shared/" + "x" * 43).status_code == 404
    assert client.get("/api/shared/short").status_code == 404
    assert client.get("/api/shared/bad!token$" + "a" * 40).status_code == 404


# --- Permission checks before edits ----------------------------------------


def test_share_management_requires_auth(client, user_a):
    trip = _create_trip(client, user_a["token"])
    assert client.post(f"/api/trips/{trip['id']}/share").status_code == 401
    assert client.delete(f"/api/trips/{trip['id']}/share").status_code == 401


def test_other_user_cannot_share_or_revoke(client, user_a, user_b):
    trip = _create_trip(client, user_a["token"])
    share_token = _share(client, user_a["token"], trip["id"])
    headers_b = auth_headers(user_b["token"])
    assert client.post(f"/api/trips/{trip['id']}/share", headers=headers_b).status_code == 404
    assert client.get(f"/api/trips/{trip['id']}/share", headers=headers_b).status_code == 404
    assert client.delete(f"/api/trips/{trip['id']}/share", headers=headers_b).status_code == 404
    assert client.get(f"/api/shared/{share_token}").status_code == 200  # still valid


def test_link_holder_cannot_edit_or_delete(client, user_a, user_b):
    trip = _create_trip(client, user_a["token"])
    share_token = _share(client, user_a["token"], trip["id"])
    headers_b = auth_headers(user_b["token"])

    # A share token is not a login token.
    assert client.put(
        f"/api/trips/{trip['id']}", json={"destination": "Hacked"}, headers=auth_headers(share_token)
    ).status_code == 401
    # Another signed-in user who has the link still cannot modify the trip.
    assert client.put(
        f"/api/trips/{trip['id']}", json={"destination": "Hacked"}, headers=headers_b
    ).status_code == 404
    assert client.delete(f"/api/trips/{trip['id']}", headers=headers_b).status_code == 404
    # The shared route only supports GET.
    assert client.put(f"/api/shared/{share_token}", json={}).status_code == 405
    assert client.delete(f"/api/shared/{share_token}").status_code == 405

    shared = client.get(f"/api/shared/{share_token}").json()
    assert shared["destination"] == "Rome, Italy"
