# Manual UI QA Checklist (Issue #32)

**Build / commit tested:** `________`  **Tester:** `________`  **Date:** `________`

Mark each row **✅ Pass**, **❌ Fail** (open a follow-up issue and put its number in *Notes*), or **➖ N/A**.
Severity for failures: **Critical** (blocks a core flow / data loss / security), **High** (core feature broken, no workaround), **Medium** (workaround exists), **Low** (cosmetic).

## 0. Setup

1. Backend: `cd src/backend && uvicorn app.main:app --reload` (PostgreSQL running, `python src/database/manage.py init` done, `.env` filled in).
2. Frontend: `cd src/frontend && python -m http.server 5500` → open `http://127.0.0.1:5500`.
3. Confirm the navbar does **not** show the "Demo mode" badge (that badge means the backend was unreachable and data is only in the browser).

## 1. Test matrix

Run sections 2–7 in every column at least once.

| Environment | Desktop (≥1280 px) | Mobile (375 px, DevTools device mode) |
|---|---|---|
| Chrome | ☐ | ☐ |
| Firefox | ☐ | ☐ |
| Edge | ☐ | ☐ |

## 2. Authentication (`register.html`, `login.html`)

| # | Check | Desktop | Mobile | Notes |
|---|---|---|---|---|
| 2.1 | Register with valid data → redirected to dashboard, name shown in navbar | | | |
| 2.2 | Register with an already-used email → clear "already exists" error, form keeps values | | | |
| 2.3 | Invalid email / password < 6 chars → inline field errors, no request sent or 422 shown nicely | | | |
| 2.4 | Login with wrong password → "Invalid email or password" (no hint which one is wrong) | | | |
| 2.5 | Show/Hide password toggle works and is keyboard-accessible | | | |
| 2.6 | Open `dashboard.html` while signed out → redirected to login, then back after login (`?next=`) | | | |
| 2.7 | Delete `atp_token` in DevTools → next action shows "session expired" and goes to login | | | |
| 2.8 | Sign out → token removed, protected pages redirect to login | | | |

## 3. Plan a trip (`create-trip.html`)

| # | Check | Desktop | Mobile | Notes |
|---|---|---|---|---|
| 3.1 | Valid request (e.g. Rome, 3 days, 2 travelers, EUR) → loading state, then itinerary shown | | | |
| 3.2 | End date before start date / past start date / > 30 days → clear validation messages | | | |
| 3.3 | Budget 0 or negative, travelers 0 or > 30 → validation messages | | | |
| 3.4 | Submit button disabled while generating (no double submit) | | | |
| 3.5 | LLM failure / timeout (stop backend or use a wrong `LLM_API_KEY`) → friendly error, no raw stack trace, page still usable | | | |
| 3.6 | Unknown destination (e.g. "Atlantis") → itinerary still generated with fallback costs | | | |

## 4. Itinerary (`itinerary.html`)

| # | Check | Desktop | Mobile | Notes |
|---|---|---|---|---|
| 4.1 | Header shows destination, dates, days, travelers, pace, interests | | | |
| 4.2 | Budget / estimated / remaining correct; over-budget shows red "Over budget by" | | | |
| 4.3 | 5 category cards; their sum equals the estimated total | | | |
| 4.4 | Day tabs switch days; "All days" shows all | | | |
| 4.5 | Activities ordered Morning → Afternoon → Evening; free activities show "Free" | | | |
| 4.6 | "Find a lower-cost alternative" → new trip saved, savings message, new total is lower | | | |
| 4.7 | `itinerary.html?id=999999` and `?id=abc` → "Trip not found" / "No trip selected" | | | |
| 4.8 | Another user's trip id in the URL → "Trip not found" (no data leak) | | | |

## 5. Dashboard & profile (`dashboard.html`, `profile.html`)

| # | Check | Desktop | Mobile | Notes |
|---|---|---|---|---|
| 5.1 | **Empty state**: new account shows a helpful "no trips yet" message with a link to plan a trip | | | |
| 5.2 | Upcoming trips listed before past trips | | | |
| 5.3 | Delete trip asks for confirmation, then removes it from the list | | | |
| 5.4 | Profile: change name / default currency / interests → saved and shown after reload | | | |
| 5.5 | Profile: change email to one already used → clear error | | | |

## 6. Currency formatting

| # | Check | Desktop | Mobile | Notes |
|---|---|---|---|---|
| 6.1 | USD `$1,234.50`, EUR `€1,234.50`, GBP `£1,234.50` (2 decimals) | | | |
| 6.2 | TRY shows `₺` with 2 decimals | | | |
| 6.3 | JPY shows `¥` with **0** decimals | | | |
| 6.4 | Negative remaining budget shown as a positive amount with "Over budget by" label | | | |

## 7. Accessibility & keyboard navigation

| # | Check | Desktop | Mobile | Notes |
|---|---|---|---|---|
| 7.1 | Every page usable with **Tab / Shift+Tab / Enter / Space** only; focus order is logical | | | |
| 7.2 | Focus outline visible on links, buttons, inputs, day tabs | | | |
| 7.3 | Mobile: hamburger menu opens/closes, `aria-expanded` changes | | | |
| 7.4 | Form errors are announced (alerts have `role="alert"`) and linked to the field | | | |
| 7.5 | No horizontal scrolling at 375 px; text readable without zoom | | | |
| 7.6 | Text containing `<script>alert(1)</script>` in trip notes / name is displayed as text, not executed | | | |

## 8. Error & edge states

| # | Check | Desktop | Mobile | Notes |
|---|---|---|---|---|
| 8.1 | Backend stopped → app switches to "Demo mode" badge instead of breaking | | | |
| 8.2 | Slow network (DevTools "Slow 3G") → spinners shown, no duplicate requests | | | |
| 8.3 | Browser console has no errors on any page | | | |

## 9. Bugs found

| # | Issue link | Page | Severity | Summary | Status |
|---|---|---|---|---|---|
| 1 | | | | | |

**Exit criteria:** every Critical/High row is ✅, or its follow-up issue is fixed and re-tested.
