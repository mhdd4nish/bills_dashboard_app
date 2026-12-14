"""Ownership rule resolution and recalculation service."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import CostRecord, MatchType, OwnershipRule, Team

RulesLookup = dict[str, dict[MatchType, dict[str, int]]]


def build_lookup_tables(db: Session) -> tuple[RulesLookup, dict[str, int]]:
    """Load ownership rules (grouped by provider & match_type) and teams by lowercase name."""
    rules_by_provider: RulesLookup = defaultdict(lambda: defaultdict(dict))
    for rule in db.execute(select(OwnershipRule)).scalars().all():
        rules_by_provider[rule.provider][rule.match_type][rule.match_value] = rule.team_id

    teams_by_name: dict[str, int] = {}
    for team in db.execute(select(Team)).scalars().all():
        teams_by_name[team.name.strip().lower()] = team.id

    return rules_by_provider, teams_by_name


def resolve_team_id(
    *,
    provider: str,
    resource_id: str | None,
    sub_account: str | None,
    tags: dict[str, Any] | None,
    rules_by_provider: RulesLookup,
    teams_by_name: dict[str, int],
) -> int | None:
    """Resolve team_id using PRD precedence: resource -> account -> tag rule -> team tag -> None."""
    provider_rules = rules_by_provider.get(provider, {})

    if resource_id:
        team_id = provider_rules.get(MatchType.RESOURCE, {}).get(resource_id)
        if team_id is not None:
            return team_id

    if sub_account:
        team_id = provider_rules.get(MatchType.ACCOUNT, {}).get(sub_account)
        if team_id is not None:
            return team_id

    clean_tags = tags or {}
    tag_rules = provider_rules.get(MatchType.TAG, {})
    if tag_rules and clean_tags:
        for key, value in clean_tags.items():
            match_key = f"{key}={value}"
            team_id = tag_rules.get(match_key)
            if team_id is not None:
                return team_id

    team_tag = clean_tags.get("team")
    if isinstance(team_tag, str) and team_tag.strip():
        return teams_by_name.get(team_tag.strip().lower())

    return None


def recalculate_ownership(db: Session, provider: str | None = None) -> int:
    """Recalculate team_id for existing cost_records (optionally scoped to one provider)."""
    rules_by_provider, teams_by_name = build_lookup_tables(db)

    stmt = select(CostRecord)
    if provider is not None:
        stmt = stmt.where(CostRecord.provider == provider)

    updates: list[dict[str, Any]] = []
    for record in db.execute(stmt).scalars().all():
        new_team_id = resolve_team_id(
            provider=record.provider,
            resource_id=record.resource_id,
            sub_account=record.sub_account,
            tags=record.tags,
            rules_by_provider=rules_by_provider,
            teams_by_name=teams_by_name,
        )
        if record.team_id != new_team_id:
            updates.append({"id": record.id, "team_id": new_team_id})

    if updates:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            from psycopg2.extras import execute_values

            raw_conn = db.connection().connection
            with raw_conn.cursor() as cur:
                execute_values(
                    cur,
                    "UPDATE cost_records AS c SET team_id = v.team_id "
                    "FROM (VALUES %s) AS v(id, team_id) WHERE c.id = v.id",
                    [(u["id"], u["team_id"]) for u in updates],
                    template="(%s::bigint, %s::integer)",
                    page_size=5000,
                )
        else:
            db.bulk_update_mappings(CostRecord, updates)

    return len(updates)
