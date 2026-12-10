"""Shared pytest fixtures: isolated in-memory SQLite DB and a FastAPI TestClient.

Run from the repository root:  pytest src/tests/
No PostgreSQL server or LLM API key is needed.
"""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-pytest-only-0123456789")
os.environ.setdefault("LLM_API_KEY", "")
os.environ.setdefault("LIVE_EXCHANGE_RATES", "false")  # deterministic static FX rates, no network

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401  (registers all ORM models on Base.metadata)
from app.db.session import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def db_session_factory():
    """Fresh in-memory SQLite database per test."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def client(db_session_factory):
    """TestClient whose get_db dependency uses the in-memory database."""
    application = create_app()

    def override_get_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    application.dependency_overrides[get_db] = override_get_db
    with TestClient(application) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def register_user(client, email="alice@example.com", password="password123", name="Alice"):
    response = client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": password},
    )
    assert response.status_code == 201, response.text
    return response.json()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def trip_payload(days: int = 2, start: date | None = None, **overrides):
    """Valid TripCreate payload (docs/api-contract.md §3.3)."""
    start = start or date.today() + timedelta(days=30)
    end = start + timedelta(days=days - 1)
    payload = {
        "destination": "Rome, Italy",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "travelers_count": 2,
        "budget_total": 1500,
        "currency": "EUR",
        "pace": "balanced",
        "interests": ["history", "food"],
        "notes": "Prefer walking tours.",
        "days": [
            {
                "day_number": n,
                "title": f"Day {n}",
                "activities": [
                    {"period": "Morning", "title": "Colosseum", "description": "Guided tour",
                     "category": "Attractions & Activities", "cost": 64, "location": "Colosseo"},
                    {"period": "Afternoon", "title": "Lunch", "description": "Trattoria",
                     "category": "Food", "cost": 40, "location": "Monti"},
                    {"period": "Evening", "title": "Walk", "description": "Trastevere stroll",
                     "category": "Attractions & Activities", "cost": 0, "location": "Trastevere"},
                ],
            }
            for n in range(1, days + 1)
        ],
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def user_a(client):
    return register_user(client, email="alice@example.com", name="Alice")


@pytest.fixture()
def user_b(client):
    return register_user(client, email="bob@example.com", name="Bob")
