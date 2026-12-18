"""Admin dashboard API tests (stats, user role management, trip moderation)."""

from __future__ import annotations

from app.models.user import User
from conftest import auth_headers, trip_payload


def _promote(db_session_factory, email: str) -> None:
    with db_session_factory() as db:
        user = db.query(User).filter(User.email == email).one()
        user.is_admin = True
        db.commit()


def test_admin_endpoints_require_auth_and_admin_role(client, user_a):
    assert client.get("/api/admin/stats").status_code == 401
    assert client.get("/api/admin/users").status_code == 401
    assert client.get("/api/admin/trips").status_code == 401

    headers = auth_headers(user_a["token"])
    assert client.get("/api/admin/stats", headers=headers).status_code == 403
    assert client.get("/api/admin/users", headers=headers).status_code == 403
    assert client.get("/api/admin/trips", headers=headers).status_code == 403
    assert client.patch(f"/api/admin/users/{user_a['user']['id']}/role", json={"is_admin": True}, headers=headers).status_code == 403
    assert client.delete("/api/admin/trips/1", headers=headers).status_code == 403


def test_admin_stats_users_roles_and_trip_moderation(client, db_session_factory, user_a, user_b):
    _promote(db_session_factory, user_a["user"]["email"])
    admin_headers = auth_headers(user_a["token"])
    user_b_headers = auth_headers(user_b["token"])

    created = client.post("/api/trips", json=trip_payload(destination="Tokyo, Japan"), headers=user_b_headers)
    assert created.status_code == 201
    trip_id = created.json()["id"]

    stats = client.get("/api/admin/stats", headers=admin_headers)
    assert stats.status_code == 200
    body = stats.json()
    assert body["total_users"] == 2
    assert body["admin_users"] == 1
    assert body["total_trips"] == 1
    assert body["top_destinations"] == [{"destination": "Tokyo, Japan", "count": 1}]

    users_res = client.get("/api/admin/users", headers=admin_headers)
    assert users_res.status_code == 200
    users = {u["email"]: u for u in users_res.json()}
    assert users[user_a["user"]["email"]]["is_admin"] is True
    assert users[user_b["user"]["email"]]["is_admin"] is False
    assert users[user_b["user"]["email"]]["trip_count"] == 1

    # Self-demotion is blocked
    self_demote = client.patch(
        f"/api/admin/users/{user_a['user']['id']}/role",
        json={"is_admin": False},
        headers=admin_headers,
    )
    assert self_demote.status_code == 400

    # Promote user_b
    promote_b = client.patch(
        f"/api/admin/users/{user_b['user']['id']}/role",
        json={"is_admin": True},
        headers=admin_headers,
    )
    assert promote_b.status_code == 200
    assert promote_b.json()["is_admin"] is True

    # List and delete trip as admin
    trips_res = client.get("/api/admin/trips", headers=admin_headers)
    assert trips_res.status_code == 200
    assert len(trips_res.json()) == 1
    assert trips_res.json()[0]["owner_email"] == user_b["user"]["email"]

    del_res = client.delete(f"/api/admin/trips/{trip_id}", headers=admin_headers)
    assert del_res.status_code == 204
    assert client.delete(f"/api/admin/trips/{trip_id}", headers=admin_headers).status_code == 404
