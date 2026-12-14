from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.models import MatchType


class HealthResponse(BaseModel):
    """Response payload for the health check endpoint."""

    status: str
    database: str


class BadRowSchema(BaseModel):
    """Details for a single rejected CSV row."""

    row_number: int
    reason: str


class ImportUploadResponse(BaseModel):
    """Response payload returned after uploading a billing CSV."""

    id: int
    provider: str
    filename: str
    file_hash: str
    rows_loaded: int
    rows_rejected: int
    duplicate: bool
    bad_rows: list[BadRowSchema]
    created_at: datetime


class ImportHistoryItem(BaseModel):
    """Summary of a historical CSV import."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    filename: str
    file_hash: str
    rows_loaded: int
    rows_rejected: int
    created_at: datetime


class TeamSchema(BaseModel):
    """Team representation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class OwnershipRuleCreate(BaseModel):
    """Request payload to create or update an ownership rule."""

    provider: str
    match_type: MatchType
    match_value: str = Field(min_length=1, max_length=255)
    team_id: int | None = None
    team_name: str | None = None

    @model_validator(mode="after")
    def _validate_team_target(self) -> "OwnershipRuleCreate":
        if self.team_id is None and not (self.team_name and self.team_name.strip()):
            raise ValueError("Either 'team_id' or 'team_name' must be provided.")
        if self.match_type == MatchType.TAG and "=" not in self.match_value:
            raise ValueError("For match_type 'tag', match_value must be in 'key=value' format.")
        return self


class OwnershipRuleResponse(BaseModel):
    """Response payload for an ownership rule."""

    id: int
    provider: str
    match_type: MatchType
    match_value: str
    team_id: int
    team_name: str
    records_updated: int = 0


class CostBreakdownItem(BaseModel):
    """Single aggregated cost bucket."""

    name: str
    total_cost: Decimal


class CostSummaryResponse(BaseModel):
    """Aggregated cost summary across provider, service, and team."""

    total_spend: Decimal
    unowned_spend: Decimal
    by_provider: list[CostBreakdownItem]
    by_service: list[CostBreakdownItem]
    by_team: list[CostBreakdownItem]


class CostTrendPoint(BaseModel):
    """Single time-series point for spend over time."""

    period: str
    total_cost: Decimal


class UnownedCostGroup(BaseModel):
    """Unowned cost aggregated by provider, account, and resource."""

    provider: str
    sub_account: str | None
    resource_id: str | None
    record_count: int
    total_cost: Decimal


class UnownedCostsResponse(BaseModel):
    """Response payload for unowned cost items."""

    total_unowned: Decimal
    items: list[UnownedCostGroup]


BudgetStatusType = Literal["green", "amber", "red", "no_budget"]


class BudgetItemResponse(BaseModel):
    """Budget and spend status for a single team and month."""

    team_id: int
    team_name: str
    month: date
    amount: Decimal | None
    spent: Decimal
    remaining: Decimal | None
    utilization_pct: float | None
    status: BudgetStatusType


class BudgetUpsertRequest(BaseModel):
    """Request payload to set or update a team's monthly budget."""

    team_id: int | None = None
    team_name: str | None = None
    month: date
    amount: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def _validate_team(self) -> "BudgetUpsertRequest":
        if self.team_id is None and not (self.team_name and self.team_name.strip()):
            raise ValueError("Either 'team_id' or 'team_name' must be provided.")
        return self


QueryIntent = Literal[
    "total",
    "breakdown",
    "trend",
    "compare",
    "budget_status",
    "unsupported",
]
GroupByField = Literal["provider", "service", "team"]


class QueryPeriod(BaseModel):
    """Date range for a structured assistant query."""

    model_config = ConfigDict(populate_by_name=True)

    from_date: date | None = Field(default=None, alias="from")
    to_date: date | None = Field(default=None, alias="to")


class QueryFilters(BaseModel):
    """Allowed entity filters for a structured assistant query."""

    provider: list[str] = Field(default_factory=list)
    team: list[str] = Field(default_factory=list)
    service: list[str] = Field(default_factory=list)


class StructuredQuery(BaseModel):
    """Validated JSON structure produced by the LLM."""

    intent: QueryIntent
    group_by: GroupByField | None = None
    filters: QueryFilters = Field(default_factory=QueryFilters)
    period: QueryPeriod | None = None
    compare_period: QueryPeriod | None = None
    limit: int | None = Field(default=None, ge=1, le=20)
    clarification: str | None = None


class AskRequest(BaseModel):
    """User question payload for POST /api/ask."""

    question: str = Field(min_length=1, max_length=300)


class AskResponse(BaseModel):
    """Assistant response with deterministic answer, data rows, and interpretation."""

    answer: str
    interpretation: dict[str, Any]
    rows: list[dict[str, Any]] = Field(default_factory=list)
    chart_type: Literal["none", "bar", "line"] = "none"
    llm_usage: dict[str, Any] | None = None


class LLMCallItem(BaseModel):
    """Single logged LLM invocation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    latency_ms: int
    status: str
    created_at: datetime


class LLMUsageResponse(BaseModel):
    """Summary and recent history of LLM calls."""

    total_calls: int
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: Decimal
    calls: list[LLMCallItem]
