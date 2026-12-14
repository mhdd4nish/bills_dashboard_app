from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db import Base, get_db
from backend.app.main import app
from backend.app.models import CostRecord


@pytest.fixture()
def client() -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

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


def test_import_upload_dedup_and_history(
    client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    test_client, session_factory = client
    csv_bytes = (
        b"USAGE_DATE,SERVICE_TYPE,WAREHOUSE_NAME,USAGE,USAGE_IN_CURRENCY,Currency\n"
        b"2026-11-01,COMPUTE,ANALYTICS_WH,10,30.00,USD\n"
        b"2026-11-02,STORAGE,ANALYTICS_WH,5,15.00,EUR\n"
    )

    resp = test_client.post(
        "/api/imports",
        data={"provider": "snowflake"},
        files={"file": ("snowflake.csv", csv_bytes, "text/csv")},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["duplicate"] is False
    assert body["rows_loaded"] == 1
    assert body["rows_rejected"] == 1
    assert len(body["bad_rows"]) == 1
    assert body["bad_rows"][0]["row_number"] == 3

    # Re-uploading identical file must not create duplicates
    dup_resp = test_client.post(
        "/api/imports",
        data={"provider": "snowflake"},
        files={"file": ("snowflake.csv", csv_bytes, "text/csv")},
    )
    assert dup_resp.status_code == 201
    dup_body = dup_resp.json()
    assert dup_body["duplicate"] is True
    assert dup_body["rows_loaded"] == 0

    with session_factory() as db:
        count = len(db.execute(select(CostRecord)).scalars().all())
        assert count == 1

    hist_resp = test_client.get("/api/imports")
    assert hist_resp.status_code == 200
    history = hist_resp.json()
    assert len(history) == 1
    assert history[0]["provider"] == "snowflake"
    assert history[0]["rows_loaded"] == 1


def test_import_rejects_unknown_provider_and_missing_columns(
    client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    test_client, _ = client

    bad_provider = test_client.post(
        "/api/imports",
        data={"provider": "gcp"},
        files={"file": ("gcp.csv", b"a,b\n1,2\n", "text/csv")},
    )
    assert bad_provider.status_code == 400

    missing_cols = test_client.post(
        "/api/imports",
        data={"provider": "aws"},
        files={"file": ("aws.csv", b"ChargePeriodStart,ServiceName\n2026-10-01,EC2\n", "text/csv")},
    )
    assert missing_cols.status_code == 400
    assert "BilledCost" in missing_cols.json()["detail"]
