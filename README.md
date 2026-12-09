# AI Travel Planner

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

### Core MVP

| Feature | Description |
|---|---|
| Accounts | Register, log in (JWT), log out, view/update profile |
| Preferences | Default currency and default travel interests per user |
| Trip planning form | Destination, start/end dates, travelers, total budget, currency, pace, interests, notes |
| AI itinerary generation | Day-by-day plan with `Morning` / `Afternoon` / `Evening` activities |
| Itinerary validation | Backend checks JSON structure, day count, periods, categories, costs |
| Authoritative budgeting | Backend computes 5-category breakdown, estimated total, remaining budget, over-budget flag |
| Saved trips | Create, list, view, update, delete trips |
| Lower-cost alternative | Backend regenerates a cheaper plan and re-verifies the budget |
| Estimate disclosure | Every plan states it is an estimate and what is / is not included (e.g. flights) |

### Future Improvements

- Interactive map and daily route visualization
- Live flight, accommodation, and weather data
- Real-time multi-currency conversion with exchange-rate timestamps
- PDF export and collaborative trip sharing

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, vanilla JavaScript |
| Backend | Python, FastAPI, Pydantic v2, SQLAlchemy |
| Database | PostgreSQL |
| AI | External LLM API (configured via `LLM_API_KEY`, `LLM_MODEL`) |
| Auth | bcrypt password hashing + JWT Bearer tokens |
| Testing | pytest (LLM calls are mocked) |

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
│   ├── CODEOWNERS
│   ├── ISSUE_TEMPLATE/
│   └── pull_request_template.md
├── docs/
│   └── api-contract.md
├── src/
│   ├── frontend/
│   ├── backend/
│   ├── database/
│   │   ├── schema/
│   │   ├── seed/
│   │   └── manage.py
│   └── tests/
├── .env.example
├── .gitignore
├── package.json
└── README.md
```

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
| `SECRET_KEY` | Secret used to sign JWTs |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins |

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

The frontend uses FastAPI by default. To opt into the browser-only `MockStorage`
for local development, open a page with `?mock=1`; use `?mock=0` to disable it
for the current tab session. Itinerary generation and lower-cost alternatives
allow up to 60 seconds for the LLM response.

### Tests

```bash
pytest src/tests/
```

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
