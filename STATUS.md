# Mini Nimbill — Project Status

**Current State:** Days 1–6 complete and verified. Stopped cleanly before Day 7.

---

## Completed (Days 1–6)

### Day 1 — Repo, Docker Compose, Schema, Sample Data, Skeleton Deploy
- Added `## Build decisions` to [PRD.md](PRD.md).
- Configured [.gitignore](.gitignore), [.env.example](.env.example), [.python-version](.python-version) (`3.12.8`), [docker-compose.yml](docker-compose.yml), [backend/Dockerfile](backend/Dockerfile), [frontend/Dockerfile](frontend/Dockerfile), and [pytest.ini](pytest.ini).
- Implemented SQLAlchemy models ([backend/app/models.py](backend/app/models.py)) and Alembic initial migration ([backend/alembic/versions/0001_initial_schema.py](backend/alembic/versions/0001_initial_schema.py)) for all 6 tables (`teams`, `imports`, `ownership_rules`, `cost_records`, `budgets`, `llm_calls`).
- Built `GET /health` ([backend/app/main.py](backend/app/main.py)) and verified local Docker Compose + cloud skeleton (Neon + Render + Streamlit Community Cloud).
- Built deterministic sample data generator ([scripts/generate_sample_data.py](scripts/generate_sample_data.py)) producing 20,000 rows across 4 CSVs (`aws.csv`, `azure.csv`, `snowflake.csv`, `databricks.csv`) with a November Snowflake spike and ~9.5% unowned spend.

### Day 2 — Four Adapters & Import API
- Implemented adapter base/registry ([backend/app/adapters/base.py](backend/app/adapters/base.py), [backend/app/adapters/__init__.py](backend/app/adapters/__init__.py)) and all 4 platform adapters (`aws.py`, `azure.py`, `snowflake.py`, `databricks.py`).
- Implemented `POST /api/imports` (with SHA-256 deduplication and bad-row reporting) and `GET /api/imports` ([backend/app/routers/imports.py](backend/app/routers/imports.py)).
- Added [tests/test_adapters.py](tests/test_adapters.py) and [tests/test_imports_api.py](tests/test_imports_api.py).

### Day 3 — Ownership Rules, Cost APIs & Budgets
- Implemented ownership resolution (`resource` → `account` → `tag` → `team` tag → unowned) and PostgreSQL batch recalculation ([backend/app/services/ownership.py](backend/app/services/ownership.py)).
- Wired ownership resolution into `POST /api/imports` and added `POST /api/ownership-rules`, `GET /api/ownership-rules`, and `GET /api/teams` ([backend/app/routers/ownership.py](backend/app/routers/ownership.py)).
- Implemented `GET /api/costs/summary`, `GET /api/costs/trend`, `GET /api/costs/unowned` ([backend/app/routers/costs.py](backend/app/routers/costs.py)), and `GET /api/budgets`, `PUT /api/budgets` ([backend/app/routers/budgets.py](backend/app/routers/budgets.py)).
- Added [scripts/seed_db.py](scripts/seed_db.py) and tests ([tests/test_ownership.py](tests/test_ownership.py), [tests/test_costs_api.py](tests/test_costs_api.py), [tests/test_budgets.py](tests/test_budgets.py)).

### Day 4 — App Layout, Dashboard & Filters
- Built Streamlit sidebar navigation (`Dashboard`, `Import`, `Ownership`, `Budgets`, `Ask`) and Dashboard screen with date/provider filters, KPIs, monthly trend line, and 3 breakdown bar charts ([frontend/app.py](frontend/app.py), [frontend/api_client.py](frontend/api_client.py)).

### Day 5 — Import, Ownership & Budgets Screens
- Built **Import**, **Ownership**, and **Budgets** screens in [frontend/app.py](frontend/app.py) with loading, empty, and error states.

### Day 6 — Assistant & Ask Screen
- Implemented parameterised query builder ([backend/app/services/query_builder.py](backend/app/services/query_builder.py)), LiteLLM interpreter with retry-once and `llm_calls` logging ([backend/app/services/assistant.py](backend/app/services/assistant.py)), and `POST /api/ask` (300-char cap + 10 req/min rate limit) + `GET /api/llm-usage` ([backend/app/routers/ask.py](backend/app/routers/ask.py)).
- Built **Ask** screen in [frontend/app.py](frontend/app.py) and added [tests/test_query_builder.py](tests/test_query_builder.py) + [tests/test_ask_api.py](tests/test_ask_api.py).
- **Test suite:** `pytest -v` passes **19/19** tests.

---

## Remaining (Days 7–8)

### Day 7 — Evaluation & Fixes
- Create the 35-question evaluation suite (8 Total, 8 Breakdown, 4 Trend, 5 Compare, 4 Budget, 6 Refusal/Clarify) and a single-command runner that prints the accuracy score (target ≥ 32/35, including all 6 refusal cases).
- Fix any prompt or query-builder edge cases uncovered by the evaluation.
- Verify `LLM_MODEL` and `LLM_API_KEY` end-to-end on Render + Streamlit Cloud.

### Day 8 — Polish, CI, Deploy & Docs
- Add GitHub Actions CI workflow running `pytest` on every push.
- Final pass on error/loading/empty states across all 5 screens.
- Update `README.md` with setup steps, architecture, screenshots, and evaluation score.
- Record 2-minute demo video and verify live link with sample data.
