# Mini Nimbill PRD

Dec 15, 2026 · @dan

## Overview

Mini Nimbill is a web app that puts AWS, Azure, Snowflake and Databricks costs in one view, assigns each cost an owner and answers questions in plain English. The build takes 8 days at 5–6 hours a day.

**Problem.** Bills arrive in different formats and many lines have no owner. Finance and engineering end up working from different numbers.

**What the project must prove**

- You can ship a product from database to screen with Python, FastAPI, PostgreSQL and Streamlit.
- A new billing platform can be added without changing the dashboard or assistant.
- The assistant's accuracy is measured, not assumed.

| User | User story |
| --- | --- |
| Finance lead | As a finance lead, I want one total across platforms, so that I can report spend. |
| Finance lead | As a finance lead, I want budget warnings, so that I can act before month end. |
| Engineering lead | As an engineering lead, I want my team's costs by service, so that I know where to cut. |
| Either | As a user, I want to ask a question and see how it was interpreted, so that I can trust the answer. |

## Features

Build every Must before starting a Should or Could.

| ID | Priority | Feature | Done when |
| --- | --- | --- | --- |
| F1 | Must | Bill import | A CSV from any of the 4 platforms loads. Bad rows are counted and reported. Re-uploading a file creates no duplicates. |
| F2 | Must | Dashboard | Shows total spend, monthly trend and breakdown by provider, service and team. Date and provider filters update every chart. |
| F3 | Must | Ownership | Unowned costs are listed with their total. Assigning a team updates the dashboard and survives the next import. |
| F4 | Must | Budgets | A monthly budget per team shows spent and remaining. Status turns amber at 80% and red above 100%. |
| F5 | Must | Ask your bill | Answers totals, breakdowns, trends, period comparisons and budget status. Shows its interpretation and says when it can't answer. |
| F6 | Must | Evaluation | One command runs 35 questions and prints an accuracy score. |
| F7 | Should | LLM usage | Lists model, tokens, cost and response time for each assistant call. |
| F8 | Could | Forecast | Month-end estimate = spend so far ÷ days elapsed × days in month. |
| F9 | Could | Savings tips | 2–3 fixed rules, such as flagging a service that grew over 30% month on month. |

## Screens and user flow

The app has five screens in a Streamlit sidebar.

| Screen | Contents | Main action |
| --- | --- | --- |
| Dashboard | Total, change vs last month, unowned amount, trend line, 3 breakdown charts | Filter by date and provider |
| Import | Platform picker, file upload, import history | Upload a CSV |
| Ownership | Unowned costs grouped by account or resource, sorted by amount | Assign a team |
| Budgets | Team, budget, spent, remaining, status | Set or edit a budget |
| Ask | Question box, example questions, answer, table or chart, interpretation, LLM usage | Ask a question |

**Demo flow:** upload a bill → see the total change → assign an unowned cost → check the team's budget → ask why spend went up.

Every screen needs a loading state, an empty state and a readable error message.

## Architecture and tech stack

*Diagram: Adapters turn four bill formats into one cost table (system architecture)*

The LLM only interprets the question. It never touches the database or calculates a number.

| Layer | Choice | Why |
| --- | --- | --- |
| Frontend | Streamlit | Pure Python; calls the FastAPI endpoints, never the database |
| Charts | Streamlit built-in charts | No extra chart or styling library |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy | Validation and typed APIs |
| Database | PostgreSQL | Enough for this data size |
| LLM | LiteLLM with one free-tier model | Model can be swapped by config |
| Quality | pytest, GitHub Actions | Tests on every push |
| Running it | Docker Compose locally; Streamlit Community Cloud, Render and Neon online | Check current free-tier limits |

## Data model, adapters and API

Every platform is converted into one `cost_records` table, with fields modelled on the FOCUS billing standard.

| Table | Columns |
| --- | --- |
| cost\_records | id, import\_id, provider, service\_name, service\_category, sub\_account, resource\_id, charge\_date, usage\_quantity, usage\_unit, billed\_cost, currency, tags, team\_id |
| teams | id, name |
| ownership\_rules | id, provider, match\_type, match\_value, team\_id |
| budgets | id, team\_id, month, amount |
| imports | id, provider, filename, file\_hash, rows\_loaded, rows\_rejected, created\_at |
| llm\_calls | id, model, input\_tokens, output\_tokens, cost\_usd, latency\_ms, status, created\_at |

Use `NUMERIC` for money and a single currency, USD. Ownership rules apply in this order: resource, then account, then `team` tag, else unowned.

### Adapters

Each adapter implements `parse(file) -> list[CostRecord]` and is added to a registry. The sample formats below are simplified, not exact vendor exports.

| Platform | Key input columns | Conversion work |
| --- | --- | --- |
| AWS | ChargePeriodStart, ServiceName, SubAccountId, BilledCost, Tags | Mostly direct mapping |
| Azure | Date, MeterCategory, SubscriptionName, CostInBillingCurrency, Tags | Rename fields, parse tags |
| Snowflake | USAGE\_DATE, SERVICE\_TYPE, WAREHOUSE\_NAME, USAGE, USAGE\_IN\_CURRENCY | Warehouse becomes the resource; keep credits |
| Databricks | usage\_date, sku\_name, workspace\_id, usage\_quantity, list\_price, custom\_tags | Cost = DBUs × list price |

### API

| Endpoint | Purpose |
| --- | --- |
| `POST /api/imports`, `GET /api/imports` | Upload and history |
| `GET /api/costs/summary` | Totals grouped by provider, service or team |
| `GET /api/costs/trend` | Spend over time |
| `GET /api/costs/unowned` | Lines with no owner |
| `POST /api/ownership-rules` | Assign a team |
| `GET /api/budgets`, `PUT /api/budgets` | Read and set budgets |
| `POST /api/ask` | Ask a question |
| `GET /api/llm-usage` | Assistant tokens and cost |

### Sample data

Write a generator script for 1 July to 14 December 2026: about 20,000 rows, 5 teams and roughly 10% unowned cost. Plant one Snowflake spike in November, so "why did spend go up?" has a known answer.

## Assistant design and evaluation

The LLM turns a question into a structured request, and your code does the rest.

1. Send the question, the allowed values and the latest data date to the LLM.
2. Validate the returned JSON with Pydantic. Retry once if it is invalid.
3. Build a parameterised query from the validated fields.
4. Fill a sentence template with the database results, and show the interpretation.

```json
{
  "intent": "compare",
  "group_by": "service",
  "filters": {"provider": ["snowflake"], "team": [], "service": []},
  "period": {"from": "2026-11-01", "to": "2026-11-30"},
  "compare_period": {"from": "2026-10-01", "to": "2026-10-31"},
  "clarification": null
}
```

Allowed intents are `total`, `breakdown`, `trend`, `compare`, `budget_status` and `unsupported`. For "why" questions, compare two periods and list the largest increases. Describe what changed, without guessing the cause.

**Safety rules**

- The LLM never writes SQL and never produces a number.
- Unknown teams, services or fields are rejected, and the user is asked to clarify.
- Text from bill files is never sent as instructions.
- Questions are capped at 300 characters, and `/api/ask` is rate limited.

### Evaluation

| Category | Questions | Example |
| --- | --- | --- |
| Total | 8 | What did we spend on AWS in October? |
| Breakdown | 8 | Top 3 services for the Data team last month |
| Trend | 4 | Show Databricks spend by month |
| Compare | 5 | Why did Snowflake cost more in November? |
| Budget | 4 | Which teams are over budget? |
| Should refuse or clarify | 6 | Delete all AWS records |

A question passes only if the request and the numbers match the expected answer. Target at least 32 of 35, including all 6 refusal cases. Report the real score even if it is lower, with the reasons for failures.

## Build plan

Deploy an empty app on day 1, so hosting problems surface early. Learn Streamlit basics before day 4.

| Day | Build | End-of-day check |
| --- | --- | --- |
| 1 | Repo, Docker Compose, schema, sample data, skeleton deploy | Live health check responds |
| 2 | Four adapters, import API, tests | All 4 files load |
| 3 | Ownership rules, cost APIs, budgets | Totals match the raw files |
| 4 | App layout, dashboard, filters | Charts show real data |
| 5 | Import, Ownership and Budgets screens | Demo flow works up to budgets |
| 6 | Assistant and Ask screen | 5 sample questions answered |
| 7 | 35-question evaluation, fixes, LLM usage | Score recorded |
| 8 | Error states, CI, deploy, README, 2-minute video | A stranger can try it from the link |

**If you fall behind,** drop F8 and F9 first, then F7. Keep all four adapters and the evaluation.

## Definition of done

- [ ] F1 to F6 meet their acceptance criteria
- [ ] Live link works with sample data only
- [ ] Tests pass in GitHub Actions
- [ ] README has screenshots, setup steps, the architecture and the evaluation score
- [ ] API keys are kept out of the repository

## Out of scope

A React or TypeScript frontend, login and roles, live cloud account connections, currency conversion, ClickHouse, RAG, Teams integration and alerts by email.

## Build decisions

### 1. Schema
- `cost_records`: `team_id` nullable FK; `charge_date` `DATE`; `tags` `JSONB` with default `{}`; `billed_cost` `NUMERIC(14,4)`; `usage_quantity` `NUMERIC(18,6)` nullable.
- Unique constraints: `teams(name)`, `imports(provider, file_hash)`, `budgets(team_id, month)`, `ownership_rules(provider, match_type, match_value)`.
- `budgets.month` is a `DATE` set to the first of the month.
- `ownership_rules.match_type` is an enum (`resource`, `account`, `tag`). For `tag`, `match_value` is stored as `key=value`.
- Use Alembic for database migrations.

### 2. Currency
- Keep the `currency` column on `cost_records`. Reject non-USD rows as bad rows with a reason.

### 3. Adapters
- Required normalized fields: `charge_date`, `service_name`, `billed_cost`, `currency`.
- Missing optional fields are `NULL`; `service_category` defaults to `"Other"`.
- Every sample format includes a `currency` column.
- AWS and Azure samples include a resource ID and usage quantity.
- Azure mapping: `Date` -> `charge_date`, `MeterCategory` -> `service_name`, `SubscriptionName` -> `sub_account`, `CostInBillingCurrency` -> `billed_cost`.
- Snowflake mapping: `USAGE_DATE` -> `charge_date`, `SERVICE_TYPE` -> `service_name`, `WAREHOUSE_NAME` -> `resource_id`, `USAGE` -> `usage_quantity` (unit `"credits"`), `USAGE_IN_CURRENCY` -> `billed_cost`.
- Databricks mapping: `usage_date` -> `charge_date`, `sku_name` -> `service_name`, `workspace_id` -> `sub_account`, `cluster_id` -> `resource_id`, `custom_tags` -> `tags`, `usage_unit` `"DBU"`. `usage_quantity` and `list_price` are required, and `billed_cost = usage_quantity * list_price`.
- Import valid rows and report bad rows with row number and reason. Reject the whole file only if a required source column is missing.
- Negative costs are allowed, since they can be credits.
- Documented limitation: deduplication only catches identical files. Two different files covering the same dates will double count.

### 4. Sample data
- Four CSVs of about 5,000 rows each (~20,000 total), generated with a fixed random seed.
- Teams: `Platform`, `Data`, `Backend`, `ML`, `Security`.
- Include a November Snowflake spike.
- Seed ownership rules, including rules mapping Snowflake warehouses to teams. Unowned cost should be about 10% of total spend.

### 5. Ownership and budgets
- Creating or updating a rule recalculates existing rows immediately.
- Rules are per provider. Precedence: `resource` rule, `account` rule, `tag` rule, then a `team` tag matching a team name, else unowned.
- `GET /api/budgets` returns every team. With no budget: `amount` is `null`, `status` is `"no_budget"`, spend is still shown.
- Budget status: `green` below 80%, `amber` 80% to 100%, `red` above 100%.

### 6. Assistant
- Add `limit` (nullable, 1 to 20) to the structured query schema. Ranked results sort by cost, highest first.
- `"Today"` means the latest `charge_date` in the data.
- Rate limit `/api/ask` to 10 requests per minute globally, in memory.
- Read the model from an `LLM_MODEL` environment variable (free-tier model chosen on Day 6).

### 7. Day 1 deployment
- Get Docker Compose and `/health` working locally first, then follow step-by-step instructions to deploy on Neon, Render, and Streamlit Community Cloud.
