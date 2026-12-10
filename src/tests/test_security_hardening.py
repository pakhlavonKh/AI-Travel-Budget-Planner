"""Security regression tests (Issue #27)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import app
from app.schemas.trip import ActivityInput
from app.services.itinerary_validator import ValidatedActivity

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"


def test_settings_reject_missing_or_weak_secret_key() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY="")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY="dev-secret-key-replace-in-env")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY="replace-with-a-long-random-string")


def test_activity_cost_rejects_database_overflow() -> None:
    with pytest.raises(ValidationError):
        ActivityInput(
            period="Morning",
            title="Test",
            category="Food",
            cost=Decimal("10000000000"),
        )
    with pytest.raises(ValidationError):
        ValidatedActivity(
            period="Morning",
            title="Test",
            category="Food",
            cost=10000000000,
        )


def test_api_response_includes_security_headers() -> None:
    response = TestClient(app).get("/api/health")

    assert response.status_code == 200
    assert response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"


def test_itinerary_csp_allows_leaflet_osm_and_nominatim() -> None:
    html = (FRONTEND_DIR / "pages" / "itinerary.html").read_text(encoding="utf-8")
    assert "Content-Security-Policy" in html
    assert "https://unpkg.com" in html
    assert "https://*.tile.openstreetmap.org" in html
    assert "https://nominatim.openstreetmap.org" in html
