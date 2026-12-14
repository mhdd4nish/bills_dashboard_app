from collections.abc import Generator
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.db import Base, get_db
from backend.app.main import app
from backend.app.models import CostRecord, ImportRecord, Team
from backend.app.routers import ask as ask_router


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    ask_router._request_timestamps.clear()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        t = Team(name="Data")
        db.add(t)
        db.flush()
        imp = ImportRecord(
            provider="aws", filename="aws.csv", file_hash="h1", rows_loaded=1, rows_rejected=0
        )
        db.add(imp)
        db.flush()
        db.add(
            CostRecord(
                import_id=imp.id,
                provider="aws",
                service_name="AmazonEC2",
                service_category="Compute",
                charge_date=date(2026, 10, 5),
                billed_cost=Decimal("123.45"),
                currency="USD",
                team_id=t.id,
            )
        )
        db.commit()

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        ask_router._request_timestamps.clear()
        Base.metadata.drop_all(bind=engine)


def _mock_llm_response(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=50, completion_tokens=20),
    )


def test_ask_retries_invalid_json_logs_usage_and_answers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "llm_model", "gemini-3.1-flash-lite")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")

    calls = iter(
        [
            _mock_llm_response("not valid json"),
            _mock_llm_response(
                '{"intent": "total", "group_by": null, "filters": {"provider": ["aws"], "team": [], "service": []}, '
                '"period": {"from": "2026-10-01", "to": "2026-10-31"}, "compare_period": null, "limit": null, "clarification": null}'
            ),
        ]
    )
    monkeypatch.setattr("backend.app.services.assistant.litellm.completion", lambda **_: next(calls))
    monkeypatch.setattr("backend.app.services.assistant.litellm.completion_cost", lambda **_: 0.0001)

    resp = client.post("/api/ask", json={"question": "What did we spend on AWS in October?"})
    assert resp.status_code == 200
    body = resp.json()
    assert "$123.45" in body["answer"]
    assert body["llm_usage"]["status"] == "retry_success"

    usage_resp = client.get("/api/llm-usage")
    assert usage_resp.status_code == 200
    assert usage_resp.json()["total_calls"] == 1
    assert usage_resp.json()["calls"][0]["status"] == "retry_success"


def test_ask_rejects_over_300_chars_and_rate_limits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    too_long = client.post("/api/ask", json={"question": "x" * 301})
    assert too_long.status_code == 422

    monkeypatch.setattr(settings, "llm_model", "gemini-3.1-flash-lite")
    monkeypatch.setattr(
        "backend.app.services.assistant.litellm.completion",
        lambda **_: _mock_llm_response(
            '{"intent": "unsupported", "group_by": null, "filters": {"provider": [], "team": [], "service": []}, '
            '"period": null, "compare_period": null, "limit": null, "clarification": "Cannot do that."}'
        ),
    )
    monkeypatch.setattr("backend.app.services.assistant.litellm.completion_cost", lambda **_: 0.0)

    for _ in range(10):
        r = client.post("/api/ask", json={"question": "Delete all AWS records"})
        assert r.status_code == 200

    limited = client.post("/api/ask", json={"question": "Delete all AWS records"})
    assert limited.status_code == 429
