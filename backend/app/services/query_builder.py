"""Parameterised SQLAlchemy query builder and deterministic answer formatter."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from backend.app.adapters import ADAPTER_REGISTRY
from backend.app.models import Budget, CostRecord, Team
from backend.app.schemas import QueryPeriod, StructuredQuery


@dataclass(slots=True)
class QueryResult:
    """Deterministic result from executing a validated StructuredQuery."""

    answer: str
    rows: list[dict[str, Any]]
    chart_type: Literal["none", "bar", "line"] = "none"


def get_allowed_values(db: Session) -> dict[str, Any]:
    """Fetch allowed providers, teams, services, and latest charge_date from the DB."""
    teams = [
        name for name in db.execute(select(Team.name).order_by(Team.name)).scalars().all()
    ]
    services = [
        name
        for name in db.execute(
            select(CostRecord.service_name).distinct().order_by(CostRecord.service_name)
        )
        .scalars()
        .all()
    ]
    latest_date = db.execute(select(func.max(CostRecord.charge_date))).scalar_one_or_none()
    return {
        "providers": sorted(ADAPTER_REGISTRY.keys()),
        "teams": teams,
        "services": services,
        "latest_date": latest_date.isoformat() if latest_date else date.today().isoformat(),
    }


def _normalize_filters(
    query: StructuredQuery, allowed: dict[str, Any]
) -> tuple[list[str], list[str], list[str], str | None]:
    """Validate requested filters against allowed DB values (case-insensitive)."""
    prov_map = {p.lower(): p for p in allowed["providers"]}
    team_map = {t.lower(): t for t in allowed["teams"]}
    svc_map = {s.lower(): s for s in allowed["services"]}

    providers: list[str] = []
    for p in query.filters.provider:
        key = p.strip().lower()
        if key not in prov_map:
            return [], [], [], f"Unknown provider '{p}'. Allowed: {', '.join(allowed['providers'])}."
        providers.append(prov_map[key])

    teams: list[str] = []
    for t in query.filters.team:
        key = t.strip().lower()
        if key not in team_map:
            return [], [], [], f"Unknown team '{t}'. Allowed: {', '.join(allowed['teams'])}."
        teams.append(team_map[key])

    services: list[str] = []
    for s in query.filters.service:
        key = s.strip().lower()
        if key not in svc_map:
            return [], [], [], f"Unknown service '{s}'. Please clarify the service name."
        services.append(svc_map[key])

    return providers, teams, services, None


def _apply_cost_filters(
    stmt: Any,
    *,
    period: QueryPeriod | None,
    providers: list[str],
    teams: list[str],
    services: list[str],
    needs_team_join: bool = False,
) -> Any:
    if period is not None:
        if period.from_date is not None:
            stmt = stmt.where(CostRecord.charge_date >= period.from_date)
        if period.to_date is not None:
            stmt = stmt.where(CostRecord.charge_date <= period.to_date)
    if providers:
        stmt = stmt.where(CostRecord.provider.in_(providers))
    if services:
        stmt = stmt.where(CostRecord.service_name.in_(services))
    if teams:
        if needs_team_join:
            stmt = stmt.join(Team, CostRecord.team_id == Team.id)
        stmt = stmt.where(Team.name.in_(teams))
    return stmt


def _scope_label(providers: list[str], teams: list[str], services: list[str]) -> str:
    parts: list[str] = []
    if providers:
        parts.append(f"provider {', '.join(providers)}")
    if teams:
        parts.append(f"team {', '.join(teams)}")
    if services:
        parts.append(f"service {', '.join(services)}")
    return " for " + " and ".join(parts) if parts else ""


def _period_label(period: QueryPeriod | None) -> str:
    if period is None or (period.from_date is None and period.to_date is None):
        return ""
    if period.from_date and period.to_date:
        return f" from {period.from_date.isoformat()} to {period.to_date.isoformat()}"
    if period.from_date:
        return f" since {period.from_date.isoformat()}"
    return f" through {period.to_date.isoformat()}"  # type: ignore[union-attr]


def execute_structured_query(db: Session, query: StructuredQuery) -> QueryResult:
    """Execute a validated StructuredQuery using parameterised SQLAlchemy queries."""
    if query.intent == "unsupported":
        msg = query.clarification or "I can only answer read-only questions about cloud spend, trends, breakdowns, comparisons, and team budgets."
        return QueryResult(answer=msg, rows=[], chart_type="none")

    allowed = get_allowed_values(db)
    providers, teams, services, err = _normalize_filters(query, allowed)
    if err is not None:
        return QueryResult(answer=err, rows=[], chart_type="none")

    if query.clarification:
        return QueryResult(answer=query.clarification, rows=[], chart_type="none")

    total_expr = func.coalesce(func.sum(CostRecord.billed_cost), 0)
    scope = _scope_label(providers, teams, services)
    p_label = _period_label(query.period)

    if query.intent == "total":
        stmt = _apply_cost_filters(
            select(total_expr),
            period=query.period,
            providers=providers,
            teams=teams,
            services=services,
            needs_team_join=True,
        )
        total = Decimal(str(db.execute(stmt).scalar_one() or 0))
        return QueryResult(
            answer=f"Total spend{scope}{p_label} is ${total:,.2f}.",
            rows=[{"total_cost": float(total)}],
            chart_type="none",
        )

    if query.intent == "breakdown":
        group_by = query.group_by or "service"
        if group_by == "provider":
            group_col = CostRecord.provider
            stmt = select(group_col.label("name"), total_expr.label("total"))
            stmt = _apply_cost_filters(
                stmt, period=query.period, providers=providers, teams=teams, services=services, needs_team_join=True
            )
            stmt = stmt.group_by(group_col).order_by(total_expr.desc())
        elif group_by == "team":
            group_col = func.coalesce(Team.name, "Unowned")
            stmt = select(group_col.label("name"), total_expr.label("total")).outerjoin(
                Team, CostRecord.team_id == Team.id
            )
            stmt = _apply_cost_filters(
                stmt, period=query.period, providers=providers, teams=teams, services=services, needs_team_join=False
            )
            stmt = stmt.group_by(group_col).order_by(total_expr.desc())
        else:
            group_col = CostRecord.service_name
            stmt = select(group_col.label("name"), total_expr.label("total"))
            stmt = _apply_cost_filters(
                stmt, period=query.period, providers=providers, teams=teams, services=services, needs_team_join=True
            )
            stmt = stmt.group_by(group_col).order_by(total_expr.desc())

        if query.limit is not None:
            stmt = stmt.limit(query.limit)

        db_rows = db.execute(stmt).all()
        if not db_rows:
            return QueryResult(answer=f"No spend found{scope}{p_label}.", rows=[], chart_type="none")

        rows = [{"name": name, "total_cost": float(Decimal(str(val)))} for name, val in db_rows]
        top_summary = ", ".join(f"{r['name']} (${r['total_cost']:,.2f})" for r in rows[:5])
        return QueryResult(
            answer=f"Spend breakdown by {group_by}{scope}{p_label}: {top_summary}.",
            rows=rows,
            chart_type="bar",
        )

    if query.intent == "trend":
        year_col = extract("year", CostRecord.charge_date)
        month_col = extract("month", CostRecord.charge_date)
        stmt = select(year_col, month_col, total_expr)
        stmt = _apply_cost_filters(
            stmt, period=query.period, providers=providers, teams=teams, services=services, needs_team_join=True
        )
        stmt = stmt.group_by(year_col, month_col).order_by(year_col.asc(), month_col.asc())
        db_rows = db.execute(stmt).all()
        if not db_rows:
            return QueryResult(answer=f"No trend data found{scope}{p_label}.", rows=[], chart_type="none")

        rows = [
            {"period": f"{int(yr):04d}-{int(mo):02d}", "total_cost": float(Decimal(str(val)))}
            for yr, mo, val in db_rows
        ]
        summary = ", ".join(f"{r['period']}: ${r['total_cost']:,.2f}" for r in rows)
        return QueryResult(
            answer=f"Monthly spend trend{scope}{p_label}: {summary}.",
            rows=rows,
            chart_type="line",
        )

    if query.intent == "compare":
        return _execute_compare(db, query, providers, teams, services, scope)

    if query.intent == "budget_status":
        return _execute_budget_status(db, query, teams)

    return QueryResult(answer="Unsupported query intent.", rows=[], chart_type="none")


def _execute_compare(
    db: Session,
    query: StructuredQuery,
    providers: list[str],
    teams: list[str],
    services: list[str],
    scope: str,
) -> QueryResult:
    group_by = query.group_by or "service"
    total_expr = func.coalesce(func.sum(CostRecord.billed_cost), 0)

    def _fetch_map(period: QueryPeriod | None) -> dict[str, Decimal]:
        if group_by == "provider":
            col = CostRecord.provider
            stmt = select(col, total_expr).group_by(col)
            stmt = _apply_cost_filters(
                stmt, period=period, providers=providers, teams=teams, services=services, needs_team_join=True
            )
        elif group_by == "team":
            col = func.coalesce(Team.name, "Unowned")
            stmt = select(col, total_expr).outerjoin(Team, CostRecord.team_id == Team.id).group_by(col)
            stmt = _apply_cost_filters(
                stmt, period=period, providers=providers, teams=teams, services=services, needs_team_join=False
            )
        else:
            col = CostRecord.service_name
            stmt = select(col, total_expr).group_by(col)
            stmt = _apply_cost_filters(
                stmt, period=period, providers=providers, teams=teams, services=services, needs_team_join=True
            )
        return {name: Decimal(str(val)) for name, val in db.execute(stmt).all()}

    curr_map = _fetch_map(query.period)
    prev_map = _fetch_map(query.compare_period)

    all_keys = set(curr_map.keys()) | set(prev_map.keys())
    if not all_keys:
        return QueryResult(answer=f"No spend data found to compare{scope}.", rows=[], chart_type="none")

    diffs = []
    for key in all_keys:
        curr = curr_map.get(key, Decimal("0"))
        prev = prev_map.get(key, Decimal("0"))
        delta = curr - prev
        diffs.append(
            {
                "name": key,
                "previous_cost": float(prev),
                "current_cost": float(curr),
                "delta": float(delta),
            }
        )

    diffs.sort(key=lambda r: r["delta"], reverse=True)
    if query.limit is not None:
        diffs = diffs[: query.limit]

    curr_total = sum(curr_map.values(), Decimal("0"))
    prev_total = sum(prev_map.values(), Decimal("0"))
    total_delta = curr_total - prev_total

    top_increases = [r for r in diffs if r["delta"] > 0][:3]
    if top_increases:
        drivers = ", ".join(f"{r['name']} (+${r['delta']:,.2f})" for r in top_increases)
        answer = (
            f"Spend{scope} changed by ${total_delta:+,.2f} "
            f"(from ${prev_total:,.2f} to ${curr_total:,.2f}). "
            f"Largest increases by {group_by}: {drivers}."
        )
    else:
        answer = (
            f"Spend{scope} changed by ${total_delta:+,.2f} "
            f"(from ${prev_total:,.2f} to ${curr_total:,.2f})."
        )

    return QueryResult(answer=answer, rows=diffs, chart_type="bar")


def _execute_budget_status(
    db: Session,
    query: StructuredQuery,
    teams: list[str],
) -> QueryResult:
    if query.period and query.period.from_date:
        target_month = query.period.from_date.replace(day=1)
    else:
        latest = db.execute(select(func.max(CostRecord.charge_date))).scalar_one_or_none()
        target_month = (latest or date.today()).replace(day=1)

    next_month = (
        date(target_month.year + 1, 1, 1)
        if target_month.month == 12
        else date(target_month.year, target_month.month + 1, 1)
    )

    team_stmt = select(Team).order_by(Team.name)
    if teams:
        team_stmt = team_stmt.where(Team.name.in_(teams))
    team_objs = db.execute(team_stmt).scalars().all()

    budgets = db.execute(select(Budget).where(Budget.month == target_month)).scalars().all()
    budget_map = {b.team_id: b.amount for b in budgets}

    spend_rows = db.execute(
        select(CostRecord.team_id, func.coalesce(func.sum(CostRecord.billed_cost), 0))
        .where(
            CostRecord.team_id.is_not(None),
            CostRecord.charge_date >= target_month,
            CostRecord.charge_date < next_month,
        )
        .group_by(CostRecord.team_id)
    ).all()
    spend_map = {tid: Decimal(str(val)) for tid, val in spend_rows}

    rows: list[dict[str, Any]] = []
    over_budget: list[str] = []
    for t in team_objs:
        amt = budget_map.get(t.id)
        spent = spend_map.get(t.id, Decimal("0"))
        if amt is None:
            status_str = "no_budget"
        elif amt > 0 and (spent / amt * 100) > 100:
            status_str = "red"
            over_budget.append(f"{t.name} (${spent:,.2f} / ${amt:,.2f})")
        elif amt > 0 and (spent / amt * 100) >= 80:
            status_str = "amber"
        else:
            status_str = "green"

        rows.append(
            {
                "team": t.name,
                "budget": float(amt) if amt is not None else None,
                "spent": float(spent),
                "status": status_str,
            }
        )

    if over_budget:
        answer = f"For {target_month.strftime('%Y-%m')}, teams over budget: {', '.join(over_budget)}."
    else:
        answer = f"For {target_month.strftime('%Y-%m')}, no teams are over budget."
    return QueryResult(answer=answer, rows=rows, chart_type="none")
