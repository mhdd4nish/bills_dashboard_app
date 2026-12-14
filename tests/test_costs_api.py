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
        db.add(Team(name="Data"))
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


def test_costs_summary_trend_and_unowned(client: TestClient) -> None:
    aws_csv = (
        b"ChargePeriodStart,ServiceName,SubAccountId,ResourceId,BilledCost,Currency,Tags\n"
        b'2026-10-01,AmazonEC2,acct-1,i-1,100.50,USD,"{""team"": ""Data""}"\n'
        b"2026-11-05,AmazonS3,acct-2,b-2,49.50,USD,\n"
    )
    sf_csv = (
        b"USAGE_DATE,SERVICE_TYPE,WAREHOUSE_NAME,USAGE,USAGE_IN_CURRENCY,Currency\n"
        b"2026-11-10,COMPUTE,ANALYTICS_WH,10,200.00,USD\n"
    )
    assert client.post(
        "/api/imports", data={"provider": "aws"}, files={"file": ("aws.csv", aws_csv, "text/csv")}
    ).status_code == 201
    assert client.post(
        "/api/imports",
        data={"provider": "snowflake"},
        files={"file": ("sf.csv", sf_csv, "text/csv")},
    ).status_code == 201

    summary = client.get("/api/costs/summary")
    assert summary.status_code == 200
    data = summary.json()
    assert float(data["total_spend"]) == pytest.approx(350.0)
    assert float(data["unowned_spend"]) == pytest.approx(249.5)
    assert data["by_provider"][0]["name"] == "snowflake"
    assert float(data["by_provider"][0]["total_cost"]) == pytest.approx(200.0)

    # Filter by provider=aws and date_from=2026-11-01
    filtered = client.get(
        "/api/costs/summary",
        params={"provider": ["aws"], "date_from": "2026-11-01"},
    )
    assert filtered.status_code == 200
    assert float(filtered.json()["total_spend"]) == pytest.approx(49.5)

    trend = client.get("/api/costs/trend", params={"granularity": "month"})
    assert trend.status_code == 200
    points = trend.json()
    assert [(p["period"], float(p["total_cost"])) for p in points] == [
        ("2026-10", 100.5),
        ("2026-11", 249.5),
    ]

    unowned = client.get("/api/costs/unowned")
    assert unowned.status_code == 200
    unowned_data = unowned.json()
    assert float(unowned_data["total_unowned"]) == pytest.approx(249.5)
    assert len(unowned_data["items"]) == 2
    assert unowned_data["items"][0]["resource_id"] == "ANALYTICS_WH"
