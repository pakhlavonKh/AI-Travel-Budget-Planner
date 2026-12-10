"""Smoke tests for the shared transaction-isolated pytest harness (Issue #28)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.user import User


def test_isolated_database_and_authenticated_client(
    authenticated_client: tuple[TestClient, dict[str, str]],
    db_session: Session,
    user: User,
) -> None:
    client, headers = authenticated_client
    response = client.get("/api/users/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == user.email
    assert db_session.get(User, user.id) == user


def test_fake_llm_is_injected_without_external_calls(
    harness_client: TestClient,
    fake_llm,
) -> None:
    response = harness_client.get("/api/health")

    assert response.status_code == 200
    assert fake_llm.calls == []
