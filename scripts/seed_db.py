"""Seed teams and ownership rules into the database and recalculate existing records."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from backend.app.db import SessionLocal
from backend.app.models import MatchType, OwnershipRule, Team
from backend.app.services.ownership import recalculate_ownership

TEAMS = ["Platform", "Data", "Backend", "ML", "Security"]
RULES_PATH = Path(__file__).resolve().parent.parent / "data" / "sample" / "seed_ownership_rules.json"


def seed() -> None:
    if not RULES_PATH.exists():
        raise FileNotFoundError(
            f"Seed rules file not found at {RULES_PATH}. Run scripts/generate_sample_data.py first."
        )

    rules_data = json.loads(RULES_PATH.read_text(encoding="utf-8"))

    with SessionLocal() as db:
        teams_by_name: dict[str, Team] = {}
        for name in TEAMS:
            team = db.execute(select(Team).where(Team.name == name)).scalar_one_or_none()
            if team is None:
                team = Team(name=name)
                db.add(team)
                db.flush()
            teams_by_name[name] = team

        rules_upserted = 0
        for item in rules_data:
            provider = item["provider"].strip().lower()
            match_type = MatchType(item["match_type"])
            match_value = item["match_value"].strip()
            team = teams_by_name[item["team"]]

            existing = db.execute(
                select(OwnershipRule).where(
                    OwnershipRule.provider == provider,
                    OwnershipRule.match_type == match_type,
                    OwnershipRule.match_value == match_value,
                )
            ).scalar_one_or_none()

            if existing is None:
                db.add(
                    OwnershipRule(
                        provider=provider,
                        match_type=match_type,
                        match_value=match_value,
                        team_id=team.id,
                    )
                )
            else:
                existing.team_id = team.id
            rules_upserted += 1

        db.flush()
        updated = recalculate_ownership(db)
        db.commit()

    print(f"Seeded {len(teams_by_name)} teams and {rules_upserted} ownership rules.")
    print(f"Recalculated ownership: {updated} cost_records updated.")


if __name__ == "__main__":
    seed()
