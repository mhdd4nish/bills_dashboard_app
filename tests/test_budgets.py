from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db import Base, get_db
from backend.app.main import app
from backend.app.models import Team


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        for name in ("Platform", "Data", "Backend", "ML"):
            db.add(Team(name=name))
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
        Base.metadata.drop_all(bind=engine)


def test_budgets_statuses_and_upsert(client: TestClient) -> None:
    # Seed spend in Nov 2026: Platform=$50 (green), Data=$80 (amber), Backend=$120 (red), ML=$0 (no_budget)
    csv_bytes = (
        b"ChargePeriodStart,ServiceName,BilledCost,Currency,Tags\n"
        b'2026-11-01,AmazonEC2,50.00,USD,"{""team"": ""Platform""}"\n'
        b'2026-11-02,AmazonEC2,80.00,USD,"{""team"": ""Data""}"\n'
        b'2026-11-03,AmazonEC2,120.00,USD,"{""team"": ""Backend""}"\n'
    )
    assert client.post(
        "/api/imports", data={"provider": "aws"}, files={"file": ("aws.csv", csv_bytes, "text/csv")}
    ).status_code == 201

    # Set budgets of $100 for Platform, Data, Backend (pass mid-month date to test normalization)
    for team_name in ("Platform", "Data", "Backend"):
        res = client.put(
            "/api/budgets",
            json={"team_name": team_name, "month": "2026-11-15", "amount": "100.00"},
        )
        assert res.status_code == 200
        assert res.json()["month"] == "2026-11-01"

    budgets_resp = client.get("/api/budgets", params={"month": "2026-11-01"})
    assert budgets_resp.status_code == 200
    by_team = {item["team_name"]: item for item in budgets_resp.json()}

    assert len(by_team) == 4
    assert by_team["Platform"]["status"] == "green"
    assert float(by_team["Platform"]["remaining"]) == pytest.approx(50.0)

    assert by_team["Data"]["status"] == "amber"
    assert by_team["Data"]["utilization_pct"] == pytest.approx(80.0)

    assert by_team["Backend"]["status"] == "red"
    assert float(by_team["Backend"]["remaining"]) == pytest.approx(-20.0)

    assert by_team["ML"]["status"] == "no_budget"
    assert by_team["ML"]["amount"] is None
    assert float(by_team["ML"]["spent"]) == pytest.approx(0.0)
