"""Authentication & password security tests (Issue #29, task 2)."""

from __future__ import annotations

from datetime import timedelta

import jwt

from app.core.config import settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from conftest import auth_headers, register_user


# --- Registration -----------------------------------------------------------


def test_register_returns_token_and_user_without_password(client):
    body = register_user(client)
    assert body["token"]
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "alice@example.com"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]


def test_duplicate_email_registration_is_rejected(client):
    register_user(client, email="alice@example.com")
    response = client.post(
        "/api/auth/register",
        json={"name": "Other", "email": "alice@example.com", "password": "password123"},
    )
    assert response.status_code == 409


def test_duplicate_email_check_is_case_insensitive(client):
    register_user(client, email="alice@example.com")
    response = client.post(
        "/api/auth/register",
        json={"name": "Other", "email": "  ALICE@Example.COM ", "password": "password123"},
    )
    assert response.status_code == 409


def test_register_rejects_short_password_and_bad_email(client):
    response = client.post(
        "/api/auth/register", json={"name": "A", "email": "not-an-email", "password": "123"}
    )
    assert response.status_code == 422


# --- Password hashing -------------------------------------------------------


def test_password_is_stored_hashed(client, db_session_factory):
    register_user(client, email="alice@example.com", password="password123")
    with db_session_factory() as db:
        user = db.query(User).filter_by(email="alice@example.com").one()
    assert user.password_hash != "password123"
    assert user.password_hash.startswith("$2")  # bcrypt
    assert verify_password("password123", user.password_hash)


def test_hash_password_uses_salt_and_verifies():
    first, second = hash_password("secret123"), hash_password("secret123")
    assert first != second
    assert verify_password("secret123", first)
    assert not verify_password("wrong-password", first)
    assert not verify_password("", first)


def test_long_password_over_72_bytes_is_supported():
    long_password = "p" * 100
    hashed = hash_password(long_password)
    assert verify_password(long_password, hashed)
    assert not verify_password("p" * 99, hashed)


# --- Login ------------------------------------------------------------------


def test_login_success(client):
    register_user(client, email="alice@example.com", password="password123")
    response = client.post(
        "/api/auth/login", json={"email": "Alice@Example.com", "password": "password123"}
    )
    assert response.status_code == 200
    assert response.json()["token"]


def test_login_wrong_password(client):
    register_user(client, email="alice@example.com", password="password123")
    response = client.post(
        "/api/auth/login", json={"email": "alice@example.com", "password": "wrong-pass"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_login_unknown_email_gives_same_error(client):
    response = client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": "password123"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


# --- JWT -> 401 --------------------------------------------------------------


def test_me_with_valid_token(client, user_a):
    response = client.get("/api/auth/me", headers=auth_headers(user_a["token"]))
    assert response.status_code == 200
    assert response.json()["email"] == "alice@example.com"


def test_missing_token_returns_401(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/trips").status_code == 401


def test_malformed_token_returns_401(client):
    response = client.get("/api/auth/me", headers=auth_headers("not.a.jwt"))
    assert response.status_code == 401


def test_expired_token_returns_401(client, user_a):
    expired = create_access_token(user_a["user"]["id"], expires_delta=timedelta(seconds=-10))
    response = client.get("/api/auth/me", headers=auth_headers(expired))
    assert response.status_code == 401


def test_token_signed_with_wrong_secret_returns_401(client, user_a):
    forged = jwt.encode(
        {"sub": str(user_a["user"]["id"]), "exp": 9999999999},
        "attacker-secret-key-that-is-long-enough-123",
        algorithm=settings.JWT_ALGORITHM,
    )
    response = client.get("/api/auth/me", headers=auth_headers(forged))
    assert response.status_code == 401


def test_token_for_deleted_or_unknown_user_returns_401(client):
    token = create_access_token(99999)
    response = client.get("/api/auth/me", headers=auth_headers(token))
    assert response.status_code == 401
