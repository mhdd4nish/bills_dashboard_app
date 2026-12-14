from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db import Base, get_db
from backend.app.main import app
from backend.app.models import CostRecord, Team


@pytest.fixture()
def client() -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        for name in ("Platform", "Data", "Backend", "ML", "Security"):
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
        yield TestClient(app), TestingSession
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)


def test_ownership_precedence_and_recalculation(
    client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    test_client, session_factory = client

    # Upload AWS CSV with tags, account, resource, and unowned row
    csv_bytes = (
        b"ChargePeriodStart,ServiceName,SubAccountId,ResourceId,BilledCost,Currency,Tags\n"
        b'2026-10-01,AmazonEC2,acct-1,res-1,100.00,USD,"{""env"": ""prod"", ""team"": ""Backend""}"\n'
        b"2026-10-02,AmazonS3,acct-unowned,res-unowned,50.00,USD,\n"
    )
    upload = test_client.post(
        "/api/imports",
        data={"provider": "aws"},
        files={"file": ("aws.csv", csv_bytes, "text/csv")},
    )
    assert upload.status_code == 201

    # Initially, row 1 matches 'team' tag -> Backend; row 2 is unowned
    with session_factory() as db:
        rows = db.execute(select(CostRecord).order_by(CostRecord.id)).scalars().all()
        backend = db.execute(select(Team).where(Team.name == "Backend")).scalar_one()
        assert rows[0].team_id == backend.id
        assert rows[1].team_id is None

    # 1) Add tag rule (env=prod -> ML): beats 'team' tag
    r1 = test_client.post(
        "/api/ownership-rules",
        json={
            "provider": "aws",
            "match_type": "tag",
            "match_value": "env=prod",
            "team_name": "ML",
        },
    )
    assert r1.status_code == 201
    assert r1.json()["records_updated"] == 1

    # 2) Add account rule (acct-1 -> Data): beats tag rule
    r2 = test_client.post(
        "/api/ownership-rules",
        json={
            "provider": "aws",
            "match_type": "account",
            "match_value": "acct-1",
            "team_name": "Data",
        },
    )
    assert r2.status_code == 201
    assert r2.json()["records_updated"] == 1

    # 3) Add resource rule (res-1 -> Platform): beats account rule
    r3 = test_client.post(
        "/api/ownership-rules",
        json={
            "provider": "aws",
            "match_type": "resource",
            "match_value": "res-1",
            "team_name": "Platform",
        },
    )
    assert r3.status_code == 201
    assert r3.json()["records_updated"] == 1

    with session_factory() as db:
        platform = db.execute(select(Team).where(Team.name == "Platform")).scalar_one()
        row0 = db.execute(select(CostRecord).order_by(CostRecord.id)).scalars().first()
        assert row0 is not None
        assert row0.team_id == platform.id

    # Verify rule survives a subsequent import for a different file
    csv_bytes_2 = (
        b"ChargePeriodStart,ServiceName,SubAccountId,ResourceId,BilledCost,Currency,Tags\n"
        b"2026-10-05,AmazonEC2,acct-1,res-1,25.00,USD,\n"
    )
    upload2 = test_client.post(
        "/api/imports",
        data={"provider": "aws"},
        files={"file": ("aws2.csv", csv_bytes_2, "text/csv")},
    )
    assert upload2.status_code == 201

    with session_factory() as db:
        platform = db.execute(select(Team).where(Team.name == "Platform")).scalar_one()
        rows = db.execute(select(CostRecord).order_by(CostRecord.id)).scalars().all()
        assert len(rows) == 3
        assert rows[2].team_id == platform.id


def test_ownership_rules_are_scoped_per_provider(
    client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    test_client, session_factory = client

    test_client.post(
        "/api/ownership-rules",
        json={
            "provider": "aws",
            "match_type": "resource",
            "match_value": "shared-res",
            "team_name": "Platform",
        },
    )

    az_csv = (
        b"Date,MeterCategory,SubscriptionName,ResourceId,CostInBillingCurrency,Currency\n"
        b"2026-10-01,Virtual Machines,sub-1,shared-res,40.00,USD\n"
    )
    resp = test_client.post(
        "/api/imports",
        data={"provider": "azure"},
        files={"file": ("az.csv", az_csv, "text/csv")},
    )
    assert resp.status_code == 201

    with session_factory() as db:
        row = db.execute(select(CostRecord)).scalar_one()
        assert row.team_id is None
