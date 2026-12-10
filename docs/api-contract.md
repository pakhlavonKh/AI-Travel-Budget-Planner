# REST API & JSON Data Contract

**Status:** v1.0 — draft for team review (Issue #4)
**Base URL (local):** `http://127.0.0.1:8000/api`

This document is the single source of truth shared by the frontend (`src/frontend/js/api.js`),
backend (FastAPI), AI module (prompts + validator), and budget engine. Any change to a
schema below must be made in this file in the same pull request as the code change.

---

## 1. Global Conventions

| Topic | Rule |
|---|---|
| Format | JSON, UTF-8, `Content-Type: application/json` |
| Field naming | `snake_case` everywhere (requests and responses) |
| Dates | ISO `YYYY-MM-DD` (e.g. `2026-06-01`) |
| Timestamps | ISO 8601 UTC with `Z` (e.g. `2026-05-10T14:03:22Z`) |
| IDs | Integers (database primary keys) |
| Money | JSON numbers in the trip's currency, rounded to the currency's minor unit (2 decimals; `JPY` = 0 decimals). Backend computes with `Decimal`. |
| Currency codes | `USD`, `EUR`, `GBP`, `TRY`, `JPY` |
| Auth | `Authorization: Bearer <token>` on every endpoint except register, login, health |

### 1.1 Enumerations

| Enum | Allowed values |
|---|---|
| `currency` | `USD`, `EUR`, `GBP`, `TRY`, `JPY` |
| `pace` | `relaxed`, `balanced`, `fast` |
| `period` | `Morning`, `Afternoon`, `Evening` |
| `category` | `Accommodation`, `Food`, `Transportation`, `Attractions & Activities`, `Miscellaneous` |
| `interest` | `history`, `culture`, `food`, `nature`, `art`, `nightlife`, `shopping`, `adventure` |
| `status` | `planned`, `completed`, `cancelled` |

**Category naming (reconciliation):** the **same five values** are used both for budget
summary entries and for individual activity `category` fields. Previously the mock data in
`api.js` used `"Attractions & Activities"` in the budget summary but `"Attractions"` on
activity items; both now use `"Attractions & Activities"`. Display labels (e.g. "Attractions and activities",
"Miscellaneous expenses") are a frontend concern only.

### 1.2 Error format

Every non-2xx response has this body:

```json
{ "detail": "Human-readable message" }
```

Validation errors (`422`) additionally include per-field errors:

```json
{
  "detail": "Validation failed",
  "errors": [
    { "field": "end_date", "message": "end_date must be on or after start_date" }
  ]
}
```

| Status | Meaning |
|---|---|
| `400` | Malformed request |
| `401` | Missing, invalid, or expired token / wrong credentials |
| `404` | Resource not found **or owned by another user** (never reveal existence) |
| `409` | Conflict (e.g. email already registered) |
| `422` | Input validation failed |
| `502` | LLM provider error / invalid LLM output after repair attempt |
| `504` | LLM provider timeout |

---

## 2. Shared Schemas

### 2.1 `User`

```json
{
  "id": 1,
  "name": "Demo Traveler",
  "email": "traveler@example.com",
  "default_currency": "USD",
  "default_interests": ["history", "food"],
  "created_at": "2026-05-10T14:03:22Z",
  "updated_at": "2026-05-10T14:03:22Z"
}
```

`password` / `password_hash` are **never** returned.

### 2.2 `AuthResponse`

```json
{ "token": "<jwt>", "token_type": "bearer", "user": { /* User */ } }
```

### 2.3 `Activity`

| Field | Type | Constraints |
|---|---|---|
| `period` | string | `period` enum |
| `title` | string | 1–150 chars |
| `description` | string | 1–1000 chars |
| `category` | string | `category` enum |
| `cost` | number | `>= 0`, `<= 9999999999.99`; **total for the whole group** in trip currency |
| `location` | string | 0–200 chars (place / neighbourhood) |
| `sort_order` | integer | `>= 0`, order within the day |

### 2.4 `ItineraryDay`

| Field | Type | Constraints |
|---|---|---|
| `day_number` | integer | `1..duration_days`, sequential, unique |
| `date` | string (date) | `start_date + day_number - 1` |
| `title` | string | 1–150 chars (e.g. "Ancient Rome") |
| `activities` | `Activity[]` | ≥ 1 item; each `period` used per `pace` (see §2.7) |

### 2.5 `BudgetCategory`

```json
{ "category": "Accommodation", "estimated_amount": 720.00 }
```

`budget_breakdown` always contains **exactly five entries**, in the enum order of §1.1.

### 2.6 `BudgetMetadata`

```json
{
  "currency": "EUR",
  "is_estimate": true,
  "includes_flights": false,
  "includes_accommodation": true,
  "cost_basis": "destination_profile",
  "cost_profile": "Rome",
  "exchange_rate": 0.9213,
  "exchange_rate_timestamp": "2026-12-09T00:00:00Z",
  "exchange_rate_source": "ecb_frankfurter",
  "exchange_rate_base": "USD",
  "notes": "Estimates exclude international flights and travel insurance."
}
```

`cost_basis` is `destination_profile` or `regional_fallback`.

Exchange-rate disclosure (Issue #36): all destination baselines are stored in USD and converted with
`exchange_rate` (units of `currency` per 1 `exchange_rate_base`, always `USD`).

| Field | Meaning |
|---|---|
| `exchange_rate_source` | `ecb_frankfurter` (live ECB reference rate), `ecb_frankfurter_cached` (last live rate, API temporarily down) or `static_fallback` (built-in rate from `destination_costs.json`) |
| `exchange_rate_timestamp` | Date the rate is valid for (ISO 8601) |

Rates are fetched at most every 6 hours from `https://api.frankfurter.dev/v1/latest?base=USD`.
If live rates are unavailable the budget is still calculated (cached or static rates) and the
source says so. `PUT /api/trips/{id}` with a new `currency` converts existing activity costs and
`budget_total` (unless supplied in the same request) with the same snapshot, so totals stay
consistent; amounts are rounded per item to the currency's minor unit.

### 2.7 Pace rules

| `pace` | Activities per day |
|---|---|
| `relaxed` | 2 (e.g. Morning + Evening, or Afternoon + Evening) |
| `balanced` | 3 (Morning, Afternoon, Evening) |
| `fast` | 4–5 (each period present, up to 2 in Morning/Afternoon) |

### 2.8 `Trip` (full payload)

```json
{
  "id": 12,
  "destination": "Rome, Italy",
  "start_date": "2026-06-01",
  "end_date": "2026-06-03",
  "duration_days": 3,
  "travelers_count": 2,
  "currency": "EUR",
  "budget_total": 1500.00,
  "estimated_total": 1324.50,
  "remaining_budget": 175.50,
  "over_budget": false,
  "consumption_percentage": 88.3,
  "pace": "balanced",
  "interests": ["history", "food"],
  "notes": "Prefer walking tours.",
  "status": "planned",
  "is_lower_cost_variant": false,
  "parent_trip_id": null,
  "budget_breakdown": [
    { "category": "Accommodation", "estimated_amount": 540.00 },
    { "category": "Food", "estimated_amount": 360.00 },
    { "category": "Transportation", "estimated_amount": 84.50 },
    { "category": "Attractions & Activities", "estimated_amount": 250.00 },
    { "category": "Miscellaneous", "estimated_amount": 90.00 }
  ],
  "budget_metadata": { /* BudgetMetadata */ },
  "days": [
    {
      "day_number": 1,
      "date": "2026-06-01",
      "title": "Ancient Rome",
      "activities": [
        {
          "period": "Morning",
          "title": "Colosseum & Roman Forum",
          "description": "Guided entry to the Colosseum followed by the Forum.",
          "category": "Attractions & Activities",
          "cost": 64.00,
          "location": "Piazza del Colosseo",
          "sort_order": 0
        }
      ]
    }
  ],
  "created_at": "2026-05-10T14:03:22Z",
  "updated_at": "2026-05-10T14:03:22Z"
}
```

Derived fields (always computed by the backend, never trusted from the client or LLM):

- `duration_days = end_date - start_date + 1`
- `estimated_total = sum(budget_breakdown[*].estimated_amount)`
- `remaining_budget = budget_total - estimated_total` (negative when over budget)
- `over_budget = estimated_total > budget_total`
- `consumption_percentage = round(estimated_total / budget_total * 100, 1)`

A generated but **unsaved** trip has `id`, `created_at`, `updated_at` = `null`.

### 2.9 `TripRequest` (input for generation)

| Field | Type | Required | Constraints |
|---|---|---|---|
| `destination` | string | yes | 2–100 chars, trimmed |
| `start_date` | date | yes | not in the past |
| `end_date` | date | yes | `>= start_date`; duration 1–30 days |
| `travelers_count` | integer | yes | 1–30 |
| `budget_total` | number | yes | `> 0`, ≤ 10,000,000 |
| `currency` | string | yes | `currency` enum |
| `pace` | string | no | `pace` enum, default `balanced` |
| `interests` | string[] | no | each in `interest` enum, max 8, unique |
| `notes` | string | no | 0–1000 chars |
| `prompt` | string | no | 0–1000 chars, optional natural-language request |

---

## 3. Endpoints

### 3.0 Health

| Method & path | Auth | Response |
|---|---|---|
| `GET /api/health` | no | `200 { "status": "ok" }` |

### 3.1 Auth

#### `POST /api/auth/register`

Request:

```json
{ "name": "Demo Traveler", "email": "traveler@example.com", "password": "password123" }
```

- `name` 1–100 chars, `email` valid & unique (case-insensitive), `password` 6–128 chars.
- `201` → `AuthResponse` · `409` email exists · `422` validation.

#### `POST /api/auth/login`

Request: `{ "email": "...", "password": "..." }`
`200` → `AuthResponse` · `401 { "detail": "Invalid email or password" }`

#### `GET /api/auth/me`

`200` → `User` · `401`

### 3.2 Users

#### `GET /api/users/me`

`200` → `User`

#### `PUT /api/users/me`

Request (all fields optional):

```json
{ "name": "New Name", "email": "new@example.com", "default_currency": "EUR", "default_interests": ["food"] }
```

`200` → `User` · `409` email taken · `422` validation.

### 3.3 Trips

| Method & path | Request | Success | Errors |
|---|---|---|---|
| `GET /api/trips` | — | `200 TripSummary[]` | `401` |
| `POST /api/trips` | `TripCreate` | `201 Trip` | `401`, `422` |
| `GET /api/trips/{id}` | — | `200 Trip` | `401`, `404` |
| `PUT /api/trips/{id}` | `TripUpdate` | `200 Trip` | `401`, `404`, `422` |
| `DELETE /api/trips/{id}` | — | `204` (no body) | `401`, `404` |

- **`TripSummary`** (list items) = `Trip` without `days`. Ordered by `start_date` ascending
  for upcoming trips, then past trips by `start_date` descending.
- **`TripCreate`** = a `Trip` payload as returned by `/itineraries/generate` (or
  `/alternatives`), without `id`/timestamps. The backend re-validates the itinerary and
  **recalculates** all budget fields; client-sent totals are ignored.
- **`TripUpdate`** = any subset of: `destination`, `start_date`, `end_date`,
  `travelers_count`, `budget_total`, `currency`, `pace`, `interests`, `notes`, `status`,
  `days`. Budget fields are recalculated after every update. If the new dates change
  `duration_days` and `days` is not supplied with a matching length → `422`.

### 3.4 Itineraries (AI)

#### `POST /api/itineraries/generate`

Request: `TripRequest` · Response: `200 Trip` (unsaved; `id = null`).
Errors: `422` invalid input, `502` LLM/validation failure, `504` LLM timeout.
Frontend timeout for this call: **60 s**.

#### `POST /api/itineraries/alternatives`

Request — either a saved trip or an unsaved payload:

```json
{ "trip_id": 12 }
```

```json
{ "trip": { /* TripCreate */ } }
```

Response: `200 Trip` (unsaved) with `is_lower_cost_variant: true`,
`parent_trip_id` = source trip id (if saved), and `estimated_total` strictly lower than the
source plan. To persist it the frontend calls `PUT /api/trips/{id}` (replace) or
`POST /api/trips` (save as new).
Errors: `404` trip not found, `422`, `502`, `504`. Frontend timeout: **60 s**.

### 3.5 Weather (Issue #35)

#### `GET /api/trips/{id}/weather`

Owner only (`401` / `404` like other trip routes). Always `200` for an owned trip.
Data from Open-Meteo (no API key). Informational only: **never changes the budget**.

| `kind` | When | `is_estimate` |
|---|---|---|
| `forecast` | all trip days within the next 16 days | `true` |
| `observed` | trip finished (recorded weather) | `false` |
| `seasonal` | otherwise: average of the same dates in the previous 2 years | `true` |

```json
{
  "available": true,
  "source": "open-meteo",
  "kind": "seasonal",
  "is_estimate": true,
  "location": { "name": "Rome", "country": "Italy", "latitude": 41.89, "longitude": 12.48 },
  "days": [
    { "date": "2027-06-01", "temp_max": 28.4, "temp_min": 17.9, "precipitation_mm": 0.0,
      "precipitation_probability": 0, "weather_code": 1, "description": "Mainly clear" }
  ],
  "summary": { "avg_temp_max": 28.4, "avg_temp_min": 17.9, "rainy_days": 0,
               "text": "Typical weather for these dates (...): 18–28 °C, little or no rain expected",
               "tips": [] },
  "fetched_at": "2026-12-10T09:00:00Z"
}
```

Provider failure (timeout, 4xx/5xx, unknown place, malformed data):

```json
{ "available": false, "reason": "Weather service unreachable", "is_estimate": true }
```
### 3.6 Sharing (read-only links, Issue #37)

| Method & path | Auth | Request | Success | Errors |
|---|---|---|---|---|
| `POST /api/trips/{id}/share` | owner | — | `201 { "token", "permission": "view", "created_at" }` | `401`, `404` |
| `GET /api/trips/{id}/share` | owner | — | `200 { "shared": bool, "permission", "created_at" }` | `401`, `404` |
| `DELETE /api/trips/{id}/share` | owner | — | `204` | `401`, `404` |
| `GET /api/shared/{token}` | none | — | `200 SharedTrip` | `404` |

- One active link per trip; `POST` again rotates the token (old link stops working).
- The raw token is returned **only once**; the database stores its SHA-256 hash.
- `SharedTrip` = `Trip` with `id = null`, `parent_trip_id = null`, `read_only = true`.
- Links grant **view only**: all write endpoints still require the owner's Bearer token.
- Unknown, revoked, or malformed tokens return the same `404 { "detail": "Shared trip not found" }`.
- Frontend URL: `pages/itinerary.html?share=<token>`.
- PDF export is client-side: browser print (`window.print()`) with the `@media print` stylesheet.

---

## 4. Frontend Mock Alignment Checklist

When `src/frontend/js/api.js` is merged into `main`, its `MockStorage` must be updated to:

- [x] Return `{ token, token_type, user }` from register/login
- [x] Use `snake_case` field names from §2
- [x] Use the single `category` enum (§1.1) for both activities and `budget_breakdown`
- [x] Use `budget_breakdown` (array of 5) instead of category-name-keyed objects
- [x] Use `period` values `Morning` / `Afternoon` / `Evening`
- [x] Use the `interest` enum values for checkboxes in `create-trip.html` and `profile.html`
