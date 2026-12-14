"""HTTP client for calling the Mini Nimbill FastAPI backend."""

from __future__ import annotations

import os
from datetime import date
from typing import Any

import requests
import streamlit as st


def get_backend_url() -> str:
    """Resolve backend URL from environment first, then Streamlit secrets."""
    env_url = os.getenv("BACKEND_URL")
    if env_url:
        return env_url.rstrip("/")
    try:
        if "BACKEND_URL" in st.secrets:
            return str(st.secrets["BACKEND_URL"]).rstrip("/")
    except Exception:
        pass
    return "http://backend:8000"


class BackendError(RuntimeError):
    """Raised when the backend returns an error or cannot be reached."""


def _handle_response(resp: requests.Response) -> Any:
    try:
        resp.raise_for_status()
        return resp.json()
    except requests.HTTPError as exc:
        detail = ""
        try:
            detail = exc.response.json().get("detail", "")
        except Exception:
            detail = exc.response.text if exc.response is not None else ""
        raise BackendError(f"API error ({exc.response.status_code}): {detail or exc}") from exc


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    url = f"{get_backend_url()}{path}"
    try:
        resp = requests.get(url, params=params, timeout=15)
        return _handle_response(resp)
    except requests.RequestException as exc:
        raise BackendError(f"Could not reach backend at {get_backend_url()}: {exc}") from exc


def _post_json(path: str, payload: dict[str, Any]) -> Any:
    url = f"{get_backend_url()}{path}"
    try:
        resp = requests.post(url, json=payload, timeout=30)
        return _handle_response(resp)
    except requests.RequestException as exc:
        raise BackendError(f"Could not reach backend at {get_backend_url()}: {exc}") from exc


def _put_json(path: str, payload: dict[str, Any]) -> Any:
    url = f"{get_backend_url()}{path}"
    try:
        resp = requests.put(url, json=payload, timeout=15)
        return _handle_response(resp)
    except requests.RequestException as exc:
        raise BackendError(f"Could not reach backend at {get_backend_url()}: {exc}") from exc


def fetch_health() -> dict[str, Any]:
    return _get("/health")


def fetch_cost_summary(
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    providers: list[str] | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if date_from is not None:
        params["date_from"] = date_from.isoformat()
    if date_to is not None:
        params["date_to"] = date_to.isoformat()
    if providers:
        params["provider"] = providers
    return _get("/api/costs/summary", params=params)


def fetch_cost_trend(
    *,
    granularity: str = "month",
    date_from: date | None = None,
    date_to: date | None = None,
    providers: list[str] | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"granularity": granularity}
    if date_from is not None:
        params["date_from"] = date_from.isoformat()
    if date_to is not None:
        params["date_to"] = date_to.isoformat()
    if providers:
        params["provider"] = providers
    return _get("/api/costs/trend", params=params)


def upload_bill_csv(provider: str, filename: str, content: bytes) -> dict[str, Any]:
    url = f"{get_backend_url()}/api/imports"
    try:
        resp = requests.post(
            url,
            data={"provider": provider},
            files={"file": (filename, content, "text/csv")},
            timeout=60,
        )
        return _handle_response(resp)
    except requests.RequestException as exc:
        raise BackendError(f"Could not reach backend at {get_backend_url()}: {exc}") from exc


def fetch_imports() -> list[dict[str, Any]]:
    return _get("/api/imports")


def fetch_teams() -> list[dict[str, Any]]:
    return _get("/api/teams")


def fetch_unowned_costs() -> dict[str, Any]:
    return _get("/api/costs/unowned")


def fetch_ownership_rules() -> list[dict[str, Any]]:
    return _get("/api/ownership-rules")


def create_ownership_rule(
    *,
    provider: str,
    match_type: str,
    match_value: str,
    team_name: str,
) -> dict[str, Any]:
    return _post_json(
        "/api/ownership-rules",
        {
            "provider": provider,
            "match_type": match_type,
            "match_value": match_value,
            "team_name": team_name,
        },
    )


def fetch_budgets(month: date | None = None) -> list[dict[str, Any]]:
    params = {"month": month.isoformat()} if month is not None else None
    return _get("/api/budgets", params=params)


def upsert_budget(*, team_name: str, month: date, amount: float) -> dict[str, Any]:
    return _put_json(
        "/api/budgets",
        {
            "team_name": team_name,
            "month": month.isoformat(),
            "amount": amount,
        },
    )


def ask_question(question: str) -> dict[str, Any]:
    return _post_json("/api/ask", {"question": question})


def fetch_llm_usage() -> dict[str, Any]:
    return _get("/api/llm-usage")
