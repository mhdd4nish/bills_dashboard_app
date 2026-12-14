"""Ask assistant and LLM usage telemetry endpoints."""

from __future__ import annotations

import time
from collections import deque
from decimal import Decimal
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db import get_db
from backend.app.models import LLMCall
from backend.app.schemas import AskRequest, AskResponse, LLMCallItem, LLMUsageResponse
from backend.app.services.assistant import interpret_question
from backend.app.services.query_builder import execute_structured_query, get_allowed_values

router = APIRouter(tags=["assistant"])

RATE_LIMIT_MAX_REQUESTS = 10
RATE_LIMIT_WINDOW_SECONDS = 60.0
_request_timestamps: deque[float] = deque()
_rate_lock = Lock()


def _check_rate_limit() -> None:
    now = time.monotonic()
    with _rate_lock:
        while _request_timestamps and now - _request_timestamps[0] >= RATE_LIMIT_WINDOW_SECONDS:
            _request_timestamps.popleft()
        if len(_request_timestamps) >= RATE_LIMIT_MAX_REQUESTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded (10 requests per minute). Please wait and try again.",
            )
        _request_timestamps.append(now)


@router.post("/api/ask", response_model=AskResponse)
def ask_bill(payload: AskRequest, db: Session = Depends(get_db)) -> AskResponse:
    """Interpret a natural-language billing question and answer it from the database."""
    _check_rate_limit()
    allowed = get_allowed_values(db)

    try:
        structured, usage = interpret_question(db, payload.question.strip(), allowed)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"LLM provider error: {exc}",
        ) from exc

    result = execute_structured_query(db, structured)
    return AskResponse(
        answer=result.answer,
        interpretation=structured.model_dump(by_alias=True, mode="json"),
        rows=result.rows,
        chart_type=result.chart_type,
        llm_usage=usage,
    )


@router.get("/api/llm-usage", response_model=LLMUsageResponse)
def get_llm_usage(db: Session = Depends(get_db)) -> LLMUsageResponse:
    """Return summary totals and recent LLM call logs."""
    agg = db.execute(
        select(
            func.count(LLMCall.id),
            func.coalesce(func.sum(LLMCall.input_tokens), 0),
            func.coalesce(func.sum(LLMCall.output_tokens), 0),
            func.coalesce(func.sum(LLMCall.cost_usd), 0),
        )
    ).one()

    calls = (
        db.execute(select(LLMCall).order_by(LLMCall.created_at.desc(), LLMCall.id.desc()).limit(50))
        .scalars()
        .all()
    )

    return LLMUsageResponse(
        total_calls=int(agg[0] or 0),
        total_input_tokens=int(agg[1] or 0),
        total_output_tokens=int(agg[2] or 0),
        total_cost_usd=Decimal(str(agg[3] or 0)),
        calls=[LLMCallItem.model_validate(c) for c in calls],
    )
