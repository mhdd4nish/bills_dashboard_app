from collections.abc import Generator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db import Base
from backend.app.models import Budget, CostRecord, ImportRecord, Team
from backend.app.schemas import QueryFilters, QueryPeriod, StructuredQuery
from backend.app.services.query_builder import execute_structured_query


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        data_team = Team(name="Data")
        ml_team = Team(name="ML")
        db.add_all([data_team, ml_team])
        db.flush()

        imp = ImportRecord(
            provider="aws", filename="test.csv", file_hash="h1", rows_loaded=4, rows_rejected=0
        )
        db.add(imp)
        db.flush()

        db.add_all(
            [
                CostRecord(
                    import_id=imp.id,
                    provider="aws",
                    service_name="AmazonEC2",
                    service_category="Compute",
                    charge_date=date(2026, 10, 5),
                    billed_cost=Decimal("100.00"),
                    currency="USD",
                    team_id=data_team.id,
                ),
                CostRecord(
                    import_id=imp.id,
                    provider="aws",
                    service_name="AmazonS3",
                    service_category="Storage",
                    charge_date=date(2026, 10, 10),
                    billed_cost=Decimal("50.00"),
                    currency="USD",
                    team_id=data_team.id,
                ),
                CostRecord(
                    import_id=imp.id,
                    provider="snowflake",
                    service_name="COMPUTE",
                    service_category="Other",
                    charge_date=date(2026, 10, 15),
                    billed_cost=Decimal("200.00"),
                    currency="USD",
                    team_id=ml_team.id,
                ),
                CostRecord(
                    import_id=imp.id,
                    provider="snowflake",
                    service_name="COMPUTE",
                    service_category="Other",
                    charge_date=date(2026, 11, 15),
                    billed_cost=Decimal("600.00"),
                    currency="USD",
                    team_id=ml_team.id,
                ),
            ]
        )
        db.add(Budget(team_id=ml_team.id, month=date(2026, 11, 1), amount=Decimal("500.00")))
        db.commit()
        yield db

    Base.metadata.drop_all(bind=engine)


def test_query_builder_total_breakdown_trend_compare_budget(db_session: Session) -> None:
    # 1. Total
    q_total = StructuredQuery(
        intent="total",
        filters=QueryFilters(provider=["aws"]),
        period=QueryPeriod(**{"from": date(2026, 10, 1), "to": date(2026, 10, 31)}),
    )
    res_total = execute_structured_query(db_session, q_total)
    assert "$150.00" in res_total.answer

    # 2. Breakdown with limit
    q_break = StructuredQuery(
        intent="breakdown",
        group_by="service",
        filters=QueryFilters(team=["Data"]),
        limit=1,
    )
    res_break = execute_structured_query(db_session, q_break)
    assert len(res_break.rows) == 1
    assert res_break.rows[0]["name"] == "AmazonEC2"
    assert res_break.chart_type == "bar"

    # 3. Trend
    q_trend = StructuredQuery(intent="trend", filters=QueryFilters(provider=["snowflake"]))
    res_trend = execute_structured_query(db_session, q_trend)
    assert [r["period"] for r in res_trend.rows] == ["2026-10", "2026-11"]
    assert res_trend.chart_type == "line"

    # 4. Compare (Snowflake Nov vs Oct)
    q_cmp = StructuredQuery(
        intent="compare",
        group_by="service",
        filters=QueryFilters(provider=["snowflake"]),
        period=QueryPeriod(**{"from": date(2026, 11, 1), "to": date(2026, 11, 30)}),
        compare_period=QueryPeriod(**{"from": date(2026, 10, 1), "to": date(2026, 10, 31)}),
    )
    res_cmp = execute_structured_query(db_session, q_cmp)
    assert "+$400.00" in res_cmp.answer
    assert "COMPUTE" in res_cmp.answer

    # 5. Budget status
    q_budget = StructuredQuery(
        intent="budget_status",
        period=QueryPeriod(**{"from": date(2026, 11, 1), "to": date(2026, 11, 30)}),
    )
    res_budget = execute_structured_query(db_session, q_budget)
    assert "ML" in res_budget.answer

    # 6. Unknown team rejected with clarification
    q_unknown = StructuredQuery(intent="total", filters=QueryFilters(team=["NonExistent"]))
    res_unknown = execute_structured_query(db_session, q_unknown)
    assert "Unknown team" in res_unknown.answer

    # 7. Unsupported intent
    q_unsup = StructuredQuery(intent="unsupported", clarification="Cannot delete records.")
    res_unsup = execute_structured_query(db_session, q_unsup)
    assert "Cannot delete records." in res_unsup.answer
