# AI Travel Planner

[![CI](https://github.com/pakhlavonKh/AI-Travel-Budget-Planner/actions/workflows/ci.yml/badge.svg)](https://github.com/pakhlavonKh/AI-Travel-Budget-Planner/actions/workflows/ci.yml)

An intelligent travel planning web application that generates personalized, day-by-day
itineraries with an LLM and attaches an **authoritative, backend-calculated budget**
broken down into five cost categories.

## Project Objectives

- Let travelers describe a trip (destination, dates, travelers, budget, currency, pace,
  interests, free-text notes) and receive a realistic, structured itinerary.
- Use the LLM **only for creative planning** (which places to visit, in what order).
- Keep **all financial arithmetic in the backend** — the LLM never produces the
  authoritative totals. Costs are grounded in destination cost baselines.
- Validate every LLM response (structure and schedule) before it is shown or stored.
- Let users save, view, update, and delete trips, and request a lower-cost alternative.

## Features

### Core & Extended Features

| Feature | Description |
|---|---|
| Accounts | Register, log in (JWT), log out, view/update profile |
| Preferences | Default currency and default travel interests per user |
| Trip planning form | Destination, start/end dates, travelers, total budget, currency, pace, interests, notes |
| AI itinerary generation | Day-by-day plan with `Morning` / `Afternoon` / `Evening` activities (`POST /api/itineraries/generate`) |
| Itinerary validation | Backend checks JSON structure, day count, periods, categories, costs (with single repair retry) |
| Authoritative budgeting | Backend computes 5-category breakdown, estimated total, remaining budget, over-budget flag |
| Saved trips | Create, list, view, edit (with budget recalculation), delete trips |
| Lower-cost alternative | Backend regenerates a cheaper plan and verifies reduced total (`POST /api/itineraries/alternatives`) |
| Estimate disclosure | Every plan states it is an estimate, cost profile/basis, and what is / is not included |
| Interactive map & routes | Leaflet + OpenStreetMap map with day-coloured pins, routes, and travel-time estimates |
| Destination weather | Open-Meteo forecast, observed, or seasonal weather summary on the itinerary page |
| Live exchange rates | Daily ECB reference rates via Frankfurter with cached/static fallback and cross-currency trip conversion |
| PDF export & sharing | Print-ready PDF export and read-only shareable trip links (`GET /api/shared/{token}`) |

### Future Improvements

- Live flight and accommodation pricing data
- Real-time collaborative editing on shared trips

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, vanilla JavaScript |
| Backend | Python, FastAPI, Pydantic v2, SQLAlchemy |
| Database | PostgreSQL |
| AI | External LLM API (configured via `LLM_API_KEY`, `LLM_MODEL`) |
| Auth | bcrypt password hashing + JWT Bearer tokens |
| Testing | pytest (LLM calls are mocked), GitHub Actions CI |

## Application Workflow

```
User fills Create Trip form (frontend)
        │  POST /api/itineraries/generate
        ▼
FastAPI validates input
        ▼
Prompt builder → LLM client → JSON itinerary
        ▼
Itinerary validator (structure + schedule checks)
        ▼
Budget calculator (destination baselines + activity costs → 5 categories)
        ▼
Trip returned to the user → POST /api/trips saves it to PostgreSQL
```

The full request/response contract is in [`docs/api-contract.md`](docs/api-contract.md).

## Budget Categories

1. Accommodation
2. Food
3. Transportation
4. Attractions & Activities
5. Miscellaneous

The sum of the five categories always equals the trip's `estimated_total`.

## Project Structure

```
.
├── .github/
│   ├── workflows/ci.yml          # CI: lint + pytest + PostgreSQL integration
│   ├── CODEOWNERS
│   ├── ISSUE_TEMPLATE/
│   └── pull_request_template.md
├── docs/
│   ├── api-contract.md           # single source of truth for the REST API & JSON schemas
│   ├── qa-checklist.md           # manual cross-browser / mobile QA checklist
│   └── demo-script.md            # live demo & presentation script
├── src/
│   ├── frontend/                 # HTML, CSS, vanilla JS (pages/, js/, css/)
│   ├── backend/app/
│   │   ├── api/routes/           # auth, users, trips, itineraries, weather, shares
│   │   ├── core/                 # config, constants, exceptions, security (bcrypt + JWT)
│   │   ├── db/                   # SQLAlchemy engine & session
│   │   ├── models/               # ORM models (User, Trip, TripShare, ItineraryDay, Activity)
│   │   ├── schemas/              # Pydantic v2 request/response schemas (trip, alternatives, user)
│   │   └── services/             # prompts, llm_client, itinerary_validator, alternatives,
│   │                             # budget_calculator, exchange_rates, weather
│   ├── database/
│   │   ├── schema/               # base schema SQL
│   │   ├── migrations/           # incremental migrations (002_trip_shares.sql)
│   │   ├── seed/                 # demo data + destination_costs.json
│   │   └── manage.py             # init / migrate / seed / reset / status
│   └── tests/                    # pytest suite (isolated SQLite & mocked LLM/FX/weather)
├── .env.example
├── .gitignore
├── package.json
├── pytest.ini
└── README.md
```

## API Overview

Base URL: `http://127.0.0.1:8000/api` · interactive docs at `/docs` · full contract in
[`docs/api-contract.md`](docs/api-contract.md).

| Method & path | Auth | Purpose |
|---|---|---|
| `GET /health` | – | Health check |
| `POST /auth/register` · `POST /auth/login` | – | Create account / sign in → JWT |
| `GET /auth/me` | Bearer | Current user |
| `GET /users/me` · `PUT /users/me` | Bearer | View / update profile & defaults |
| `GET /trips` · `POST /trips` | Bearer | List / save trips (budget recalculated by backend) |
| `GET /trips/{id}` · `PUT /trips/{id}` · `DELETE /trips/{id}` | Bearer | Owner-only trip access (others get `404`) |
| `POST /itineraries/generate` | Bearer | AI itinerary generation (see contract §3.4) |
| `POST /itineraries/alternatives` | Bearer | Lower-cost alternative (see contract §3.4) |
| `GET /trips/{id}/weather` | Bearer | Destination weather forecast / seasonal summary (see contract §3.5) |
| `POST /trips/{id}/share` · `GET /trips/{id}/share` · `DELETE /trips/{id}/share` | Bearer | Create / check / revoke read-only share link (see contract §3.6) |
| `GET /shared/{token}` | – | Read-only shared trip view (see contract §3.6) |

Errors always use `{ "detail": "..." }`; LLM failures map to `502` / timeouts to `504`.

## Setup

### Prerequisites

- Python 3.11+
- PostgreSQL 14+

### Environment variables

```bash
cp .env.example .env
```

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `LLM_API_KEY` | LLM provider API key (backend only) |
| `LLM_MODEL` | Model used for itinerary generation |
| `LLM_BASE_URL` | *(optional)* OpenAI-compatible endpoint, default `https://api.openai.com/v1` (e.g. Groq, OpenRouter, Gemini OpenAI-compat, local Ollama) |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | *(optional)* default `45` s / `2` retries with exponential backoff |
| `SECRET_KEY` | Secret used to sign JWTs (must be >= 32 characters and not a placeholder) |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins |
| `LIVE_EXCHANGE_RATES` | *(optional)* `true` (default) to use ECB rates via Frankfurter, `false` for static fallback rates |

### Database

Ensure PostgreSQL 14+ is running locally and `.env` has your `DATABASE_URL` (see `.env.example`).

**Bootstrap or update local database (idempotent):**

```bash
python src/database/manage.py init
```

**Reset local database from scratch:**

```bash
python src/database/manage.py reset --yes
```

Available `src/database/manage.py` commands:

| Command | Action |
|---|---|
| `init` | Create `ai_travel_planner` if missing, apply `src/database/schema/*.sql` and `src/database/migrations/*.sql` (tracked in `schema_migrations`), then run `src/database/seed/*.sql` |
| `migrate` | Create database if missing and apply pending schema/migration files only |
| `seed` | Run idempotent seed scripts in `src/database/seed/` |
| `status` | Show applied/pending migrations and detected seed files |
| `reset --yes` | Drop and recreate `ai_travel_planner`, then re-run `init` (add `--schema-only` to recreate `public` schema without `DROP DATABASE`) |

Optional flags (before the subcommand): `--database-url <url>` (overrides `DATABASE_URL` in `.env`) and `--docker-container <name>` (runs `psql` via `docker exec` when Postgres runs in Docker).

### Backend

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r src/backend/requirements.txt
uvicorn app.main:app --reload --app-dir src/backend
```

API docs: <http://127.0.0.1:8000/docs>

### Frontend

Serve `src/frontend/` as the web root on port 5500:

```bash
python -m http.server 5500 --directory src/frontend
```

Then open <http://127.0.0.1:5500/>.

**Demo account** (created by the seed script): `traveler@example.com` / `password123`
(includes a sample 3-day Rome trip).

If the backend is not reachable, the frontend switches to **Demo mode** (badge in the navbar)
and stores data only in the browser, so the UI can still be shown without a server.
You can also pass `?mock=1` to force Demo mode for a tab session, or `?mock=0` to return to live mode.

### Quick start (all together)

```bash
cp .env.example .env                       # fill in DATABASE_URL, SECRET_KEY, LLM_*
pip install -r src/backend/requirements.txt
python src/database/manage.py init         # schema + demo data
uvicorn app.main:app --reload --app-dir src/backend
# second terminal:
python -m http.server 5500 --directory src/frontend
```

### Tests

```bash
pytest src/tests/
```

No PostgreSQL server or LLM key is needed: tests use an in-memory SQLite database and a
mocked LLM (`FakeLLMClient` / `httpx.MockTransport`).

| File | Covers |
|---|---|
| `test_validation.py` | Input validation & date rules |
| `test_auth.py` | Registration, bcrypt hashing, login, JWT `401` cases |
| `test_trips_crud.py` | Trips CRUD lifecycle and cross-user isolation |
| `test_budget_calculator.py` | Category totals, variance, scaling, fallback, `compute_budget_status`, lower-cost logic |
| `test_budget_scaling.py` | Traveler/duration/pace scaling, alias resolution, disclosures |
| `test_llm_integration.py` | LLM JSON parsing, itinerary validation, timeouts / `429` / `5xx`, no key leaks |
| `test_itineraries_api.py` | `POST /api/itineraries/generate` auth, validation, single repair, 502/504, save flow |
| `test_alternatives.py` | `POST /api/itineraries/alternatives` retry, strict reduction, 404/422/502, isolation |
| `test_exchange_rates.py` | Frankfurter FX adapter, caching, static fallback, cross-currency trip updates |
| `test_weather.py` | Open-Meteo geocoding, forecast/observed/seasonal weather, error resilience |
| `test_trip_sharing.py` | Read-only share token hashing, rotation, revocation, permission checks |
| `test_security_hardening.py` | Secret key validation, cost overflow bounds, security headers, CSP |
| `test_test_harness.py` | Transaction-isolated DB & fake LLM harness smoke tests |
| `test_integration_flow.py` | End-to-end flow: register → generate → save → edit → lower-cost → delete |
| `test_frontend.mjs` | Frontend `Auth` helpers & `MockStorage` client flows (`npm test`) |

Run the end-to-end flow against PostgreSQL (use a disposable database, tables are dropped):

```bash
INTEGRATION_DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/ai_travel_planner_test \
  pytest src/tests/test_integration_flow.py
```

### Continuous Integration

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every pull request to `main`
and every push to `main`:

1. **Lint** – `ruff` (syntax errors, undefined names, unused imports) and `node --check` on all JS files
2. **Tests** – full `pytest` suite on Python 3.11 and 3.12
3. **PostgreSQL** – applies schema + seed with `manage.py init` on PostgreSQL 16, runs the
   end-to-end flow on PostgreSQL, and smoke-tests the running API with the demo account

A pull request should only be merged when all CI checks are green.

### Manual QA & demo

- Cross-browser / mobile checklist: [`docs/qa-checklist.md`](docs/qa-checklist.md)
- Live demo & presentation script: [`docs/demo-script.md`](docs/demo-script.md)

## Team

| Role | Area |
|---|---|
| Student 1 | Backend & Database |
| Student 2 | AI & LLM Integration |
| Student 3 | Frontend |
| Student 4 | Travel Data, Budget & Testing |

## Security Notes

- API keys and secrets are stored only in the backend `.env` file and never sent to the frontend.
- Passwords are hashed with bcrypt and never returned by the API.
- All input is validated on the backend.
- LLM output is treated as untrusted and validated; dynamic text is escaped in the UI.
- Users can only access their own trips.

## License

No license has been selected yet.
