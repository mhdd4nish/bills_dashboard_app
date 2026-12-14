"""LiteLLM-powered natural language to StructuredQuery interpreter."""

from __future__ import annotations

import json
import re
import time
from decimal import Decimal
from typing import Any

import litellm
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import LLMCall
from backend.app.schemas import StructuredQuery


def _resolve_model_name(raw_model: str) -> str:
    model = raw_model.strip()
    if not model:
        raise ValueError("LLM_MODEL is not configured.")
    if "/" not in model and model.startswith("gemini"):
        return f"gemini/{model}"
    return model


def _extract_json(text: str) -> str:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


def _build_system_prompt(allowed: dict[str, Any]) -> str:
    return (
        "You are a cloud billing query parser. Convert the user's question into a single JSON object.\n"
        "NEVER write SQL. NEVER calculate or invent numbers.\n"
        f"Today's date (latest data date) is {allowed['latest_date']}.\n"
        f"Allowed providers: {json.dumps(allowed['providers'])}\n"
        f"Allowed teams: {json.dumps(allowed['teams'])}\n"
        f"Allowed services: {json.dumps(allowed['services'])}\n\n"
        "Return ONLY valid JSON with these exact keys:\n"
        "{\n"
        '  "intent": "total" | "breakdown" | "trend" | "compare" | "budget_status" | "unsupported",\n'
        '  "group_by": "provider" | "service" | "team" | null,\n'
        '  "filters": {"provider": [], "team": [], "service": []},\n'
        '  "period": {"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"} | null,\n'
        '  "compare_period": {"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"} | null,\n'
        '  "limit": integer 1..20 or null,\n'
        '  "clarification": string or null\n'
        "}\n\n"
        "Rules:\n"
        '- For "why" questions, use intent "compare" with period and compare_period.\n'
        '- For destructive, off-topic, or non-billing requests (e.g. delete records), use intent "unsupported" and explain in clarification.\n'
        "- If a requested team, provider, or service is not in the allowed lists, still put it in filters or ask in clarification.\n"
    )


def interpret_question(
    db: Session,
    question: str,
    allowed: dict[str, Any],
) -> tuple[StructuredQuery, dict[str, Any]]:
    """Call LiteLLM to parse a question into StructuredQuery, retrying once on invalid JSON."""
    model = _resolve_model_name(settings.llm_model)
    system_prompt = _build_system_prompt(allowed)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": question},
    ]

    total_in = 0
    total_out = 0
    total_cost = 0.0
    start = time.perf_counter()
    last_error = ""

    for attempt in range(2):
        response = litellm.completion(
            model=model,
            messages=messages,
            api_key=settings.llm_api_key or None,
            temperature=0,
        )
        usage = getattr(response, "usage", None)
        if usage is not None:
            total_in += int(getattr(usage, "prompt_tokens", 0) or 0)
            total_out += int(getattr(usage, "completion_tokens", 0) or 0)
        try:
            total_cost += float(litellm.completion_cost(completion_response=response) or 0.0)
        except Exception:
            pass

        content = response.choices[0].message.content or ""
        try:
            raw_json = json.loads(_extract_json(content))
            parsed = StructuredQuery.model_validate(raw_json)
            latency_ms = int((time.perf_counter() - start) * 1000)
            status_str = "success" if attempt == 0 else "retry_success"
            _log_llm_call(
                db,
                model=model,
                input_tokens=total_in,
                output_tokens=total_out,
                cost_usd=total_cost,
                latency_ms=latency_ms,
                status=status_str,
            )
            return parsed, {
                "model": model,
                "input_tokens": total_in,
                "output_tokens": total_out,
                "cost_usd": round(total_cost, 6),
                "latency_ms": latency_ms,
                "status": status_str,
            }
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            last_error = str(exc)
            messages.append({"role": "assistant", "content": content})
            messages.append(
                {
                    "role": "user",
                    "content": f"Invalid JSON ({last_error}). Return ONLY valid JSON matching the schema.",
                }
            )

    latency_ms = int((time.perf_counter() - start) * 1000)
    _log_llm_call(
        db,
        model=model,
        input_tokens=total_in,
        output_tokens=total_out,
        cost_usd=total_cost,
        latency_ms=latency_ms,
        status="invalid_json",
    )
    raise ValueError(f"Assistant could not produce valid structured JSON: {last_error}")


def _log_llm_call(
    db: Session,
    *,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    latency_ms: int,
    status: str,
) -> None:
    db.add(
        LLMCall(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=Decimal(str(round(cost_usd, 6))),
            latency_ms=latency_ms,
            status=status,
        )
    )
    db.commit()
