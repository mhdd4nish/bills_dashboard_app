import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db import Base


class MatchType(str, enum.Enum):
    """Supported ownership rule match types."""

    RESOURCE = "resource"
    ACCOUNT = "account"
    TAG = "tag"


class Team(Base):
    """Team that owns cloud costs and holds monthly budgets."""

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)

    cost_records: Mapped[list["CostRecord"]] = relationship(back_populates="team")
    ownership_rules: Mapped[list["OwnershipRule"]] = relationship(back_populates="team")
    budgets: Mapped[list["Budget"]] = relationship(back_populates="team")


class ImportRecord(Base):
    """Metadata for each uploaded billing CSV file."""

    __tablename__ = "imports"
    __table_args__ = (
        UniqueConstraint("provider", "file_hash", name="uq_imports_provider_file_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rows_loaded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    cost_records: Mapped[list["CostRecord"]] = relationship(back_populates="import_record")


class OwnershipRule(Base):
    """Per-provider rule mapping a resource, account, or tag to a team."""

    __tablename__ = "ownership_rules"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "match_type",
            "match_value",
            name="uq_ownership_rules_provider_type_value",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    match_type: Mapped[MatchType] = mapped_column(
        Enum(
            MatchType,
            name="match_type_enum",
            values_callable=lambda obj: [e.value for e in obj],
        ),
        nullable=False,
    )
    match_value: Mapped[str] = mapped_column(String(255), nullable=False)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)

    team: Mapped["Team"] = relationship(back_populates="ownership_rules")


class CostRecord(Base):
    """Normalized billing line item modelled on the FOCUS specification."""

    __tablename__ = "cost_records"
    __table_args__ = (
        Index("ix_cost_records_charge_date", "charge_date"),
        Index("ix_cost_records_provider", "provider"),
        Index("ix_cost_records_team_id", "team_id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    import_id: Mapped[int] = mapped_column(ForeignKey("imports.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    service_name: Mapped[str] = mapped_column(String(255), nullable=False)
    service_category: Mapped[str] = mapped_column(
        String(100), nullable=False, default="Other", server_default="Other"
    )
    sub_account: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    charge_date: Mapped[date] = mapped_column(Date, nullable=False)
    usage_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    usage_unit: Mapped[str | None] = mapped_column(String(50), nullable=True)
    billed_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False)
    tags: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)

    import_record: Mapped["ImportRecord"] = relationship(back_populates="cost_records")
    team: Mapped["Team | None"] = relationship(back_populates="cost_records")


class Budget(Base):
    """Monthly USD budget target for a team."""

    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("team_id", "month", name="uq_budgets_team_month"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    month: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)

    team: Mapped["Team"] = relationship(back_populates="budgets")


class LLMCall(Base):
    """Telemetry log for each assistant LLM invocation."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
