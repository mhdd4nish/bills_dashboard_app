from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from backend.app.db import get_db
from backend.app.main import app


class _HealthySession:
    def execute(self, _stmt: object) -> None:
        return None


class _BrokenSession:
    def execute(self, _stmt: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))


def _override_healthy_db() -> Generator[_HealthySession, None, None]:
    yield _HealthySession()


def _override_broken_db() -> Generator[_BrokenSession, None, None]:
    yield _BrokenSession()


def test_health_ok() -> None:
    app.dependency_overrides[get_db] = _override_healthy_db
    try:
        client = TestClient(app)
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok"}
    finally:
        app.dependency_overrides.clear()


def test_health_db_failure_returns_503() -> None:
    app.dependency_overrides[get_db] = _override_broken_db
    try:
        client = TestClient(app)
        response = client.get("/health")
        assert response.status_code == 503
        assert response.json()["detail"] == "Database connection failed"
    finally:
        app.dependency_overrides.clear()
