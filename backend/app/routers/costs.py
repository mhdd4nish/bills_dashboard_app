"""Cost aggregation endpoints for summary, trend, and unowned spend."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from backend.app.db import get_db
from backend.app.models import CostRecord, Team
from backend.app.schemas import (
    CostBreakdownItem,
    CostSummaryResponse,
    CostTrendPoint,
    UnownedCostGroup,
    UnownedCostsResponse,
)

router = APIRouter(prefix="/api/costs", tags=["costs"])


def _apply_filters(
    stmt: Any,
    *,
    date_from: date | None,
    date_to: date | None,
    providers: list[str] | None,
) -> Any:
    if date_from is not None:
        stmt = stmt.where(CostRecord.charge_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(CostRecord.charge_date <= date_to)
    if providers:
        normalized = [p.strip().lower() for p in providers if p.strip()]
        if normalized:
            stmt = stmt.where(CostRecord.provider.in_(normalized))
    return stmt


@router.get("/summary", response_model=CostSummaryResponse)
def get_cost_summary(
    date_from: date | None = None,
    date_to: date | None = None,
    provider: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
) -> CostSummaryResponse:
    """Return total spend, unowned spend, and breakdowns by provider, service, and team."""
    total_expr = func.coalesce(func.sum(CostRecord.billed_cost), 0)

    total_stmt = _apply_filters(
        select(total_expr),
        date_from=date_from,
        date_to=date_to,
        providers=provider,
    )
    total_spend = Decimal(str(db.execute(total_stmt).scalar_one() or 0))

    unowned_stmt = _apply_filters(
        select(total_expr).where(CostRecord.team_id.is_(None)),
        date_from=date_from,
        date_to=date_to,
        providers=provider,
    )
    unowned_spend = Decimal(str(db.execute(unowned_stmt).scalar_one() or 0))

    prov_stmt = _apply_filters(
        select(CostRecord.provider, total_expr.label("total"))
        .group_by(CostRecord.provider)
        .order_by(total_expr.desc()),
        date_from=date_from,
        date_to=date_to,
        providers=provider,
    )
    by_provider = [
        CostBreakdownItem(name=name, total_cost=Decimal(str(total)))
        for name, total in db.execute(prov_stmt).all()
    ]

    svc_stmt = _apply_filters(
        select(CostRecord.service_name, total_expr.label("total"))
        .group_by(CostRecord.service_name)
        .order_by(total_expr.desc()),
        date_from=date_from,
        date_to=date_to,
        providers=provider,
    )
    by_service = [
        CostBreakdownItem(name=name, total_cost=Decimal(str(total)))
        for name, total in db.execute(svc_stmt).all()
    ]

    team_name_expr = func.coalesce(Team.name, "Unowned")
    team_stmt = _apply_filters(
        select(team_name_expr.label("team_name"), total_expr.label("total"))
        .outerjoin(Team, CostRecord.team_id == Team.id)
        .group_by(team_name_expr)
        .order_by(total_expr.desc()),
        date_from=date_from,
        date_to=date_to,
        providers=provider,
    )
    by_team = [
        CostBreakdownItem(name=name, total_cost=Decimal(str(total)))
        for name, total in db.execute(team_stmt).all()
    ]

    return CostSummaryResponse(
        total_spend=total_spend,
        unowned_spend=unowned_spend,
        by_provider=by_provider,
        by_service=by_service,
        by_team=by_team,
    )


@router.get("/trend", response_model=list[CostTrendPoint])
def get_cost_trend(
    granularity: Literal["day", "month"] = "month",
    date_from: date | None = None,
    date_to: date | None = None,
    provider: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[CostTrendPoint]:
    """Return spend over time grouped by month (YYYY-MM) or day (YYYY-MM-DD)."""
    total_expr = func.coalesce(func.sum(CostRecord.billed_cost), 0)

    if granularity == "day":
        stmt = _apply_filters(
            select(CostRecord.charge_date, total_expr)
            .group_by(CostRecord.charge_date)
            .order_by(CostRecord.charge_date.asc()),
            date_from=date_from,
            date_to=date_to,
            providers=provider,
        )
        return [
            CostTrendPoint(period=d.isoformat(), total_cost=Decimal(str(total)))
            for d, total in db.execute(stmt).all()
        ]

    year_col = extract("year", CostRecord.charge_date)
    month_col = extract("month", CostRecord.charge_date)
    stmt = _apply_filters(
        select(year_col, month_col, total_expr)
        .group_by(year_col, month_col)
        .order_by(year_col.asc(), month_col.asc()),
        date_from=date_from,
        date_to=date_to,
        providers=provider,
    )
    return [
        CostTrendPoint(
            period=f"{int(yr):04d}-{int(mo):02d}",
            total_cost=Decimal(str(total)),
        )
        for yr, mo, total in db.execute(stmt).all()
    ]


@router.get("/unowned", response_model=UnownedCostsResponse)
def get_unowned_costs(
    provider: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
) -> UnownedCostsResponse:
    """Return unowned cost lines grouped by provider, account, and resource, sorted highest first."""
    total_expr = func.coalesce(func.sum(CostRecord.billed_cost), 0)
    count_expr = func.count(CostRecord.id)

    stmt = _apply_filters(
        select(
            CostRecord.provider,
            CostRecord.sub_account,
            CostRecord.resource_id,
            count_expr,
            total_expr,
        )
        .where(CostRecord.team_id.is_(None))
        .group_by(CostRecord.provider, CostRecord.sub_account, CostRecord.resource_id)
        .order_by(total_expr.desc()),
        date_from=None,
        date_to=None,
        providers=provider,
    )
    rows = db.execute(stmt).all()
    items = [
        UnownedCostGroup(
            provider=prov,
            sub_account=sub_acct,
            resource_id=res_id,
            record_count=int(cnt),
            total_cost=Decimal(str(total)),
        )
        for prov, sub_acct, res_id, cnt, total in rows
    ]
    total_unowned = sum((item.total_cost for item in items), Decimal("0"))
    return UnownedCostsResponse(total_unowned=total_unowned, items=items)
