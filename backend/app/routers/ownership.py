"""Ownership rules and teams API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters import ADAPTER_REGISTRY
from backend.app.db import get_db
from backend.app.models import OwnershipRule, Team
from backend.app.schemas import OwnershipRuleCreate, OwnershipRuleResponse, TeamSchema
from backend.app.services.ownership import recalculate_ownership

router = APIRouter(tags=["ownership"])


def _resolve_team(db: Session, team_id: int | None, team_name: str | None) -> Team:
    if team_id is not None:
        team = db.get(Team, team_id)
        if team is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Team with id {team_id} not found.",
            )
        return team

    assert team_name is not None
    clean_name = team_name.strip()
    team = db.execute(select(Team).where(Team.name == clean_name)).scalar_one_or_none()
    if team is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Team '{clean_name}' not found.",
        )
    return team


@router.get("/api/teams", response_model=list[TeamSchema])
def list_teams(db: Session = Depends(get_db)) -> list[TeamSchema]:
    """List all teams ordered by name."""
    teams = db.execute(select(Team).order_by(Team.name)).scalars().all()
    return [TeamSchema.model_validate(t) for t in teams]


@router.get("/api/ownership-rules", response_model=list[OwnershipRuleResponse])
def list_ownership_rules(db: Session = Depends(get_db)) -> list[OwnershipRuleResponse]:
    """List all configured ownership rules."""
    rows = db.execute(
        select(OwnershipRule, Team.name)
        .join(Team, OwnershipRule.team_id == Team.id)
        .order_by(OwnershipRule.provider, OwnershipRule.match_type, OwnershipRule.match_value)
    ).all()
    return [
        OwnershipRuleResponse(
            id=rule.id,
            provider=rule.provider,
            match_type=rule.match_type,
            match_value=rule.match_value,
            team_id=rule.team_id,
            team_name=team_name,
        )
        for rule, team_name in rows
    ]


@router.post(
    "/api/ownership-rules",
    response_model=OwnershipRuleResponse,
    status_code=status.HTTP_201_CREATED,
)
def upsert_ownership_rule(
    payload: OwnershipRuleCreate,
    db: Session = Depends(get_db),
) -> OwnershipRuleResponse:
    """Create or update an ownership rule and recalculate matching cost_records."""
    provider = payload.provider.strip().lower()
    if provider not in ADAPTER_REGISTRY:
        supported = ", ".join(sorted(ADAPTER_REGISTRY.keys()))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported provider '{payload.provider}'. Supported: {supported}",
        )

    team = _resolve_team(db, payload.team_id, payload.team_name)
    match_value = payload.match_value.strip()

    rule = db.execute(
        select(OwnershipRule).where(
            OwnershipRule.provider == provider,
            OwnershipRule.match_type == payload.match_type,
            OwnershipRule.match_value == match_value,
        )
    ).scalar_one_or_none()

    if rule is None:
        rule = OwnershipRule(
            provider=provider,
            match_type=payload.match_type,
            match_value=match_value,
            team_id=team.id,
        )
        db.add(rule)
        db.flush()
    else:
        rule.team_id = team.id
        db.flush()

    updated_count = recalculate_ownership(db, provider=provider)
    db.commit()
    db.refresh(rule)

    return OwnershipRuleResponse(
        id=rule.id,
        provider=rule.provider,
        match_type=rule.match_type,
        match_value=rule.match_value,
        team_id=rule.team_id,
        team_name=team.name,
        records_updated=updated_count,
    )
