"""Shared pytest configuration."""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest

os.environ.setdefault(
    "SECRET_KEY",
    "test-only-secret-key-that-is-long-enough-for-jwt-signing",
)

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token, hash_password
from app.db.session import Base, get_db
from app.main import app
from app.models.user import User
from app.services.llm_client import FakeLLMClient, LLMClient, get_llm_client


@pytest.fixture(scope="session")
def test_engine():
    """Create one isolated in-memory database for the test session."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    """Provide a transaction-isolated database session."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = sessionmaker(bind=connection, expire_on_commit=False)()

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def fake_llm() -> FakeLLMClient:
    """Provide a deterministic LLM response with no external calls."""
    return FakeLLMClient({"days": []})


@pytest.fixture
def client(
    db_session: Session,
    fake_llm: LLMClient,
) -> Generator[TestClient, None, None]:
    """Create a FastAPI client backed by the isolated test database."""

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_llm_client] = lambda: fake_llm

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture
def user(db_session: Session) -> User:
    """Create a persisted test user."""
    account = User(
        name="Test Traveler",
        email="test@example.com",
        password_hash=hash_password("test-password"),
        default_currency="USD",
        default_interests=["history", "food"],
    )
    db_session.add(account)
    db_session.commit()
    db_session.refresh(account)
    return account


@pytest.fixture
def auth_headers(user: User) -> dict[str, str]:
    """Return a valid bearer token for the test user."""
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture
def authenticated_client(
    client: TestClient,
    auth_headers: dict[str, str],
) -> tuple[TestClient, dict[str, str]]:
    """Return the test client and authenticated headers together."""
    return client, auth_headers
