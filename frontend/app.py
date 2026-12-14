"""Mini Nimbill Streamlit application."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

from api_client import (
    BackendError,
    ask_question,
    create_ownership_rule,
    fetch_budgets,
    fetch_cost_summary,
    fetch_cost_trend,
    fetch_health,
    fetch_imports,
    fetch_llm_usage,
    fetch_ownership_rules,
    fetch_teams,
    fetch_unowned_costs,
    upload_bill_csv,
    upsert_budget,
)

PROVIDERS = ["aws", "azure", "snowflake", "databricks"]

st.set_page_config(page_title="Mini Nimbill", layout="wide")


def _render_dashboard() -> None:
    st.header("Cloud Spend Dashboard")

    col_f1, col_f2, col_f3 = st.columns([1, 1, 2])
    with col_f1:
        date_from = st.date_input("From", value=date(2026, 7, 1))
    with col_f2:
        date_to = st.date_input("To", value=date(2026, 12, 14))
    with col_f3:
        selected_providers = st.multiselect(
            "Providers",
            options=PROVIDERS,
            default=PROVIDERS,
        )

    if date_from > date_to:
        st.error("'From' date must be on or before 'To' date.")
        return

    with st.spinner("Loading cost data..."):
        try:
            summary = fetch_cost_summary(
                date_from=date_from,
                date_to=date_to,
                providers=selected_providers or None,
            )
            trend = fetch_cost_trend(
                granularity="month",
                date_from=date_from,
                date_to=date_to,
                providers=selected_providers or None,
            )
        except BackendError as exc:
            st.error(str(exc))
            return

    total_spend = float(summary.get("total_spend", 0))
    unowned_spend = float(summary.get("unowned_spend", 0))

    if total_spend == 0 and not trend:
        st.info("No cost records match the selected filters. Upload a bill on the Import screen.")
        return

    mom_delta_str: str | None = None
    if len(trend) >= 2:
        prev_val = float(trend[-2]["total_cost"])
        curr_val = float(trend[-1]["total_cost"])
        if prev_val != 0:
            pct_change = ((curr_val - prev_val) / abs(prev_val)) * 100
            mom_delta_str = f"{pct_change:+.1f}% vs {trend[-2]['period']}"

    unowned_pct = (unowned_spend / total_spend * 100) if total_spend > 0 else 0.0

    k1, k2, k3 = st.columns(3)
    k1.metric("Total Spend", f"${total_spend:,.2f}")
    k2.metric(
        f"Latest Month ({trend[-1]['period']})" if trend else "Latest Month",
        f"${float(trend[-1]['total_cost']):,.2f}" if trend else "$0.00",
        delta=mom_delta_str,
    )
    k3.metric(
        "Unowned Spend",
        f"${unowned_spend:,.2f}",
        delta=f"{unowned_pct:.1f}% of total",
        delta_color="off",
    )

    st.subheader("Monthly Spend Trend")
    if trend:
        trend_df = pd.DataFrame(
            [{"Period": p["period"], "Spend (USD)": float(p["total_cost"])} for p in trend]
        ).set_index("Period")
        st.line_chart(trend_df)
    else:
        st.info("No trend data available for the selected filters.")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.subheader("By Provider")
        _render_bar_breakdown(summary.get("by_provider", []), "Provider")
    with c2:
        st.subheader("By Service (Top 10)")
        _render_bar_breakdown(summary.get("by_service", [])[:10], "Service")
    with c3:
        st.subheader("By Team")
        _render_bar_breakdown(summary.get("by_team", []), "Team")


def _render_bar_breakdown(items: list[dict[str, Any]], label: str) -> None:
    if not items:
        st.info(f"No {label.lower()} data.")
        return
    df = pd.DataFrame(
        [{label: item["name"], "Spend (USD)": float(item["total_cost"])} for item in items]
    ).set_index(label)
    st.bar_chart(df)


def _render_import() -> None:
    st.header("Import Billing CSV")

    col1, col2 = st.columns([1, 2])
    with col1:
        provider = st.selectbox("Platform", options=PROVIDERS)
    with col2:
        uploaded = st.file_uploader("Choose a CSV file", type=["csv"])

    if st.button("Upload Bill", type="primary", disabled=uploaded is None):
        assert uploaded is not None
        with st.spinner(f"Uploading and parsing {uploaded.name}..."):
            try:
                result = upload_bill_csv(provider, uploaded.name, uploaded.getvalue())
            except BackendError as exc:
                st.error(str(exc))
            else:
                if result.get("duplicate"):
                    st.warning(
                        f"Duplicate file detected ({uploaded.name}). No new rows were loaded."
                    )
                else:
                    st.success(
                        f"Loaded {result['rows_loaded']} rows "
                        f"({result['rows_rejected']} rejected)."
                    )
                    bad_rows = result.get("bad_rows", [])
                    if bad_rows:
                        with st.expander(f"View {len(bad_rows)} rejected row(s)"):
                            st.dataframe(pd.DataFrame(bad_rows), use_container_width=True)

    st.subheader("Import History")
    with st.spinner("Loading import history..."):
        try:
            history = fetch_imports()
        except BackendError as exc:
            st.error(str(exc))
            return

    if not history:
        st.info("No imports yet. Upload a CSV above to get started.")
        return

    hist_df = pd.DataFrame(
        [
            {
                "ID": item["id"],
                "Provider": item["provider"],
                "Filename": item["filename"],
                "Rows Loaded": item["rows_loaded"],
                "Rows Rejected": item["rows_rejected"],
                "Imported At": item["created_at"][:19].replace("T", " "),
            }
            for item in history
        ]
    )
    st.dataframe(hist_df, use_container_width=True, hide_index=True)


def _render_ownership() -> None:
    st.header("Cost Ownership")

    with st.spinner("Loading unowned costs and teams..."):
        try:
            unowned_data = fetch_unowned_costs()
            teams = fetch_teams()
            rules = fetch_ownership_rules()
        except BackendError as exc:
            st.error(str(exc))
            return

    total_unowned = float(unowned_data.get("total_unowned", 0))
    items = unowned_data.get("items", [])

    st.metric("Total Unowned Spend", f"${total_unowned:,.2f}")

    if not items:
        st.success("All cost records are assigned to a team.")
    else:
        st.subheader("Unowned Costs (Grouped by Account / Resource)")
        unowned_df = pd.DataFrame(
            [
                {
                    "Provider": item["provider"],
                    "Account": item["sub_account"] or "—",
                    "Resource": item["resource_id"] or "—",
                    "Records": item["record_count"],
                    "Total Cost (USD)": f"${float(item['total_cost']):,.2f}",
                }
                for item in items
            ]
        )
        st.dataframe(unowned_df, use_container_width=True, hide_index=True)

    st.subheader("Assign a Team")
    if not teams:
        st.info("No teams found. Seed teams or create them in the database first.")
    else:
        team_names = [t["name"] for t in teams]
        with st.form("assign_team_form"):
            c1, c2, c3, c4 = st.columns(4)
            with c1:
                rule_provider = st.selectbox("Provider", options=PROVIDERS)
            with c2:
                match_type = st.selectbox("Match Type", options=["resource", "account", "tag"])
            with c3:
                default_val = ""
                if items:
                    default_val = items[0]["resource_id"] or items[0]["sub_account"] or ""
                match_value = st.text_input(
                    "Match Value",
                    value=default_val,
                    help="Resource ID, Account ID, or key=value for tag rules.",
                )
            with c4:
                target_team = st.selectbox("Team", options=team_names)

            submitted = st.form_submit_button("Save Rule & Recalculate", type="primary")
            if submitted:
                if not match_value.strip():
                    st.error("Match Value is required.")
                else:
                    with st.spinner("Saving rule and recalculating ownership..."):
                        try:
                            res = create_ownership_rule(
                                provider=rule_provider,
                                match_type=match_type,
                                match_value=match_value.strip(),
                                team_name=target_team,
                            )
                        except BackendError as exc:
                            st.error(str(exc))
                        else:
                            st.success(
                                f"Rule saved for {res['team_name']}. "
                                f"Updated {res['records_updated']} cost record(s)."
                            )
                            st.rerun()

    st.subheader("Active Ownership Rules")
    if not rules:
        st.info("No ownership rules configured yet.")
    else:
        rules_df = pd.DataFrame(
            [
                {
                    "Provider": r["provider"],
                    "Match Type": r["match_type"],
                    "Match Value": r["match_value"],
                    "Team": r["team_name"],
                }
                for r in rules
            ]
        )
        st.dataframe(rules_df, use_container_width=True, hide_index=True)


def _render_budgets() -> None:
    st.header("Team Budgets")

    selected_month = st.date_input("Month", value=date(2026, 11, 1))
    normalized_month = selected_month.replace(day=1)

    with st.spinner("Loading budgets..."):
        try:
            budgets = fetch_budgets(month=normalized_month)
        except BackendError as exc:
            st.error(str(exc))
            return

    if not budgets:
        st.info("No teams found.")
        return

    status_labels = {
        "green": "🟢 Green (<80%)",
        "amber": "🟡 Amber (80%–100%)",
        "red": "🔴 Red (>100%)",
        "no_budget": "⚪ No Budget",
    }

    budget_df = pd.DataFrame(
        [
            {
                "Team": b["team_name"],
                "Budget (USD)": f"${float(b['amount']):,.2f}" if b["amount"] is not None else "—",
                "Spent (USD)": f"${float(b['spent']):,.2f}",
                "Remaining (USD)": (
                    f"${float(b['remaining']):,.2f}" if b["remaining"] is not None else "—"
                ),
                "Utilization": (
                    f"{b['utilization_pct']:.1f}%" if b["utilization_pct"] is not None else "—"
                ),
                "Status": status_labels.get(b["status"], b["status"]),
            }
            for b in budgets
        ]
    )
    st.dataframe(budget_df, use_container_width=True, hide_index=True)

    st.subheader("Set or Edit Monthly Budget")
    team_names = [b["team_name"] for b in budgets]
    with st.form("budget_form"):
        c1, c2 = st.columns(2)
        with c1:
            team_name = st.selectbox("Team", options=team_names)
        with c2:
            amount = st.number_input("Monthly Budget (USD)", min_value=0.0, value=25000.0, step=500.0)

        if st.form_submit_button("Save Budget", type="primary"):
            with st.spinner("Saving budget..."):
                try:
                    updated = upsert_budget(
                        team_name=team_name,
                        month=normalized_month,
                        amount=amount,
                    )
                except BackendError as exc:
                    st.error(str(exc))
                else:
                    st.success(
                        f"Budget for {updated['team_name']} ({updated['month']}) "
                        f"set to ${float(updated['amount']):,.2f}."
                    )
                    st.rerun()


def _render_ask() -> None:
    st.header("Ask Your Bill")
    st.caption("Ask a plain-English question. The LLM only parses your question; all numbers come from PostgreSQL.")

    examples = [
        "What did we spend on AWS in October?",
        "Top 3 services for the Data team last month",
        "Show Databricks spend by month",
        "Why did Snowflake cost more in November?",
        "Which teams are over budget?",
    ]
    st.write("**Example questions:**")
    ex_cols = st.columns(len(examples))
    for idx, ex in enumerate(examples):
        if ex_cols[idx].button(ex, key=f"ex_{idx}"):
            st.session_state["ask_input"] = ex

    question = st.text_input(
        "Your question (max 300 characters)",
        key="ask_input",
        max_chars=300,
        placeholder="e.g. Why did Snowflake cost more in November?",
    )

    if st.button("Ask", type="primary", disabled=not question.strip()):
        with st.spinner("Interpreting question and querying database..."):
            try:
                res = ask_question(question.strip())
            except BackendError as exc:
                st.error(str(exc))
            else:
                st.success(res["answer"])
                rows = res.get("rows", [])
                chart_type = res.get("chart_type", "none")

                if rows:
                    df = pd.DataFrame(rows)
                    if chart_type == "bar" and "name" in df.columns:
                        val_col = "delta" if "delta" in df.columns else "total_cost"
                        st.bar_chart(df.set_index("name")[val_col])
                    elif chart_type == "line" and "period" in df.columns:
                        st.line_chart(df.set_index("period")["total_cost"])
                    st.dataframe(df, use_container_width=True, hide_index=True)

                with st.expander("Interpretation (Structured Query)"):
                    st.json(res.get("interpretation", {}))

                if res.get("llm_usage"):
                    u = res["llm_usage"]
                    st.caption(
                        f"Model: {u.get('model')} | Tokens: {u.get('input_tokens')} in / "
                        f"{u.get('output_tokens')} out | Cost: ${u.get('cost_usd'):.6f} | "
                        f"Latency: {u.get('latency_ms')} ms"
                    )

    st.divider()
    st.subheader("LLM Usage")
    try:
        usage_data = fetch_llm_usage()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total Calls", usage_data.get("total_calls", 0))
        c2.metric("Input Tokens", f"{usage_data.get('total_input_tokens', 0):,}")
        c3.metric("Output Tokens", f"{usage_data.get('total_output_tokens', 0):,}")
        c4.metric("Total Cost (USD)", f"${float(usage_data.get('total_cost_usd', 0)):.6f}")
        calls = usage_data.get("calls", [])
        if calls:
            st.dataframe(pd.DataFrame(calls), use_container_width=True, hide_index=True)
        else:
            st.info("No assistant calls logged yet.")
    except BackendError as exc:
        st.error(str(exc))


def main() -> None:
    with st.sidebar:
        st.title("Mini Nimbill")
        screen = st.radio(
            "Navigation",
            options=["Dashboard", "Import", "Ownership", "Budgets", "Ask"],
        )
        st.divider()
        try:
            health = fetch_health()
            st.caption(f"API: {health.get('status')} | DB: {health.get('database')}")
        except BackendError as exc:
            st.error(f"Backend offline: {exc}")

    if screen == "Dashboard":
        _render_dashboard()
    elif screen == "Import":
        _render_import()
    elif screen == "Ownership":
        _render_ownership()
    elif screen == "Budgets":
        _render_budgets()
    elif screen == "Ask":
        _render_ask()


if __name__ == "__main__":
    main()
