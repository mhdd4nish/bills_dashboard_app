"""Budgets API endpoints for reading and updating monthly team budgets."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db import get_db
from backend.app.models import Budget, CostRecord, Team
from backend.app.schemas import BudgetItemResponse, BudgetStatusType, BudgetUpsertRequest

router = APIRouter(prefix="/api/budgets", tags=["budgets"])


def _first_of_month(d: date) -> date:
    return d.replace(day=1)


def _next_month(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def _default_month(db: Session) -> date:
    latest = db.execute(select(func.max(CostRecord.charge_date))).scalar_one_or_none()
    ref = latest if latest is not None else date.today()
    return _first_of_month(ref)


def _compute_status(spent: Decimal, amount: Decimal | None) -> tuple[Decimal | None, float | None, BudgetStatusType]:
    if amount is None:
        return None, None, "no_budget"
    remaining = amount - spent
    if amount == 0:
        pct = 100.0 if spent > 0 else 0.0
    else:
        pct = round(float(spent / amount * Decimal("100")), 2)

    if pct > 100.0:
        budget_status: BudgetStatusType = "red"
    elif pct >= 80.0:
        budget_status = "amber"
    else:
        budget_status = "green"
    return remaining, pct, budget_status


@router.get("", response_model=list[BudgetItemResponse])
def list_budgets(
    month: date | None = None,
    db: Session = Depends(get_db),
) -> list[BudgetItemResponse]:
    """Return budget status for every team for the given month (defaults to latest data month)."""
    target_month = _first_of_month(month) if month is not None else _default_month(db)
    month_end = _next_month(target_month)

    teams = db.execute(select(Team).order_by(Team.name)).scalars().all()
    budgets = (
        db.execute(select(Budget).where(Budget.month == target_month)).scalars().all()
    )
    budget_by_team = {b.team_id: b.amount for b in budgets}

    spend_rows = db.execute(
        select(
            CostRecord.team_id,
            func.coalesce(func.sum(CostRecord.billed_cost), 0),
        )
        .where(
            CostRecord.team_id.is_not(None),
            CostRecord.charge_date >= target_month,
            CostRecord.charge_date < month_end,
        )
        .group_by(CostRecord.team_id)
    ).all()
    spend_by_team = {team_id: Decimal(str(total)) for team_id, total in spend_rows}

    results: list[BudgetItemResponse] = []
    for team in teams:
        amount = budget_by_team.get(team.id)
        spent = spend_by_team.get(team.id, Decimal("0"))
        remaining, pct, budget_status = _compute_status(spent, amount)
        results.append(
            BudgetItemResponse(
                team_id=team.id,
                team_name=team.name,
                month=target_month,
                amount=amount,
                spent=spent,
                remaining=remaining,
                utilization_pct=pct,
                status=budget_status,
            )
        )
    return results


@router.put("", response_model=BudgetItemResponse)
def upsert_budget(
    payload: BudgetUpsertRequest,
    db: Session = Depends(get_db),
) -> BudgetItemResponse:
    """Set or update a team's monthly budget."""
    if payload.team_id is not None:
        team = db.get(Team, payload.team_id)
        if team is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Team with id {payload.team_id} not found.",
            )
    else:
        assert payload.team_name is not None
        clean_name = payload.team_name.strip()
        team = db.execute(select(Team).where(Team.name == clean_name)).scalar_one_or_none()
        if team is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Team '{clean_name}' not found.",
            )

    target_month = _first_of_month(payload.month)
    month_end = _next_month(target_month)

    budget = db.execute(
        select(Budget).where(Budget.team_id == team.id, Budget.month == target_month)
    ).scalar_one_or_none()
    if budget is None:
        budget = Budget(team_id=team.id, month=target_month, amount=payload.amount)
        db.add(budget)
    else:
        budget.amount = payload.amount

    db.commit()
    db.refresh(budget)

    spent_val = db.execute(
        select(func.coalesce(func.sum(CostRecord.billed_cost), 0)).where(
            CostRecord.team_id == team.id,
            CostRecord.charge_date >= target_month,
            CostRecord.charge_date < month_end,
        )
    ).scalar_one()
    spent = Decimal(str(spent_val or 0))
    remaining, pct, budget_status = _compute_status(spent, budget.amount)

    return BudgetItemResponse(
        team_id=team.id,
        team_name=team.name,
        month=target_month,
        amount=budget.amount,
        spent=spent,
        remaining=remaining,
        utilization_pct=pct,
        status=budget_status,
    )
