# Twiggy Genie

## Overview

Twiggy Genie is an AI-powered food-ordering system comprising:
- A **Commerce REST API** (`/backend`) built with FastAPI, SQLAlchemy 2.x, Pydantic v2, and PostgreSQL.
- An **MCP Server** (`/mcp_server`) exposing tools backed directly by the shared commerce service layer.
- A **Gemini Tool-Calling Agent** (`/agent`) using the `google-genai` SDK with code-enforced guardrails.
- A **Next.js Web Client** (`/genie`) in TypeScript.

_Status: All core phases (M1–M6), good-to-have features (G1–G3), and bonus features (Voice Ordering, Hinglish, Time-of-Day Suggestions, Shareable Group Orders) are implemented and verified._

## Feature Status

| Area | Feature | Status | Evidence |
|---|---|---|---|
| **M1** | Auth (Argon2id + JWT) & scoped profile | Done | `/api/auth/*`, `/api/me/profile`, `tests/test_phase2_auth.py` |
| **M2** | Commerce API (`query`, filters, ETA, carts, lifecycle, simulator) | Done | `/api/restaurants*`, `/api/cart*`, `/api/orders*`, `tests/test_phase3*.py` |
| **M3** | Streamable HTTP MCP server at `/mcp` (8 typed tools, Bearer auth) | Done | `mcp_server/server.py`, `tests/test_phase4a_mcp.py` |
| **M4** | Gemini tool-calling agent + Next.js web app (`/genie`) | Done | `agent/loop.py`, `/genie`, `tests/test_phase6a_agent.py`, Vitest `9/9` |
| **M5** | Code-enforced guardrails (confirm gate, diet/allergen, `> ₹2,000` ack, untrusted text) | Done | [GUARDRAILS.md](./GUARDRAILS.md), `tests/test_phase4b_confirmation.py`, `tests/test_phase5_guardrails.py` |
| **M6** | Reproducible 25-intent eval harness & honest results | Done | [evals/RESULTS.md](./evals/RESULTS.md), `python -m evals.run_evals` |
| **G1** | Streaming SSE replies + live tool trace | Done | `POST /api/agent/chat`, `ToolTracePanel.tsx` |
| **G2** | Preference memory (last 5 orders grouped by restaurant) | Done | `GET /api/orders/preferences`, `tests/test_phase7_g2_preferences.py` |
| **G3** | Live order tracking SSE pushed into chat | Done | `GET /api/orders/stream`, `tests/test_phase7_g3_tracking.py` |
| **Bonus** | Voice ordering (`en-IN` speech in/out), Hinglish, time-of-day picks | Done | `genie/app/chat/page.tsx`, `agent/clarification.py` |
| **Bonus** | Shareable group orders (`/group/[code]`) | Done | `backend/services/groups.py`, `tests/test_bonus_group_orders.py` |
| **Deploy** | Live cloud URLs (Neon + Render/Railway + Vercel) | Pending manual deploy | Ready via `Dockerfile`, `render.yaml`, [DEPLOY.md](./DEPLOY.md) |

## Architecture

```mermaid
flowchart LR
    U["User / Browser (/genie)\nFood Cards · Voice (en-IN) · Group Rooms"]
    M["External MCP Clients\n(Claude / Cursor / MCP Inspector)"]
    API["FastAPI Backend\nREST /api/* · SSE /api/orders/stream"]
    MCP["Streamable HTTP /mcp\n(Bearer JWT · 8 Typed Tools)"]
    AG["Gemini Agent Loop\n(google-genai · Static Prompt)"]
    SVC["Shared Service Layer\nSafety · ETA · cart_hash · 8-Step Confirm"]
    DB[("PostgreSQL 16\n(SQLite in local dev)")]

    U -->|"Browse / Cart / Group / SSE"| API
    U -->|"Confirm ONLY\nPOST /api/agent/confirm"| API
    U -->|"SSE Chat"| AG
    AG -->|"Real MCP Client (Bearer JWT)"| MCP
    M -->|"Bearer JWT"| MCP
    API --> SVC
    MCP --> SVC
    SVC --> DB
```

## Quick start

1. Copy `.env.example` to `.env` and fill in `JWT_SECRET`, `DATABASE_URL`, `GEMINI_API_KEY`, and `GEMINI_MODEL` (e.g. `gemini-2.5-flash`):
   ```powershell
   Copy-Item .env.example .env
   ```
   Generate a strong `JWT_SECRET`:
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. Start PostgreSQL 16 (requires Docker):
   ```powershell
   docker compose up -d
   ```
   *(No Docker locally? Set `DATABASE_URL=sqlite:///./twiggy_dev.db` in `.env` for local development.)*
3. Create the Python 3.12 environment and install pinned dependencies:
   ```powershell
   uv venv --python 3.12 .venv
   uv pip install --link-mode=copy --python .venv\Scripts\python.exe -r requirements.txt
   ```
   *(`--link-mode=copy` avoids Windows/OneDrive hardlink errors, `os error 396`.)*
4. Apply database migrations:
   ```powershell
   .venv\Scripts\alembic.exe upgrade head
   ```
5. Seed the catalog idempotently (safe to run multiple times):
   ```powershell
   .venv\Scripts\python.exe -m data.seed
   .venv\Scripts\python.exe -m data.seed
   ```
   Expected output: `Seed complete: 120 restaurants, 3000 dishes.`
6. Run the FastAPI server and check `/health`:
   ```powershell
   .venv\Scripts\uvicorn.exe backend.main:app --reload
   # GET http://127.0.0.1:8000/health -> {"status":"ok","environment":"development"}
   ```
7. Run backend checks (matching `.github/workflows/ci.yml`):
   ```powershell
   .venv\Scripts\ruff.exe check backend mcp_server agent data evals tests
   .venv\Scripts\mypy.exe backend mcp_server agent data evals
   .venv\Scripts\pytest.exe -v
   ```
8. Run the Next.js frontend (`/genie`):
   ```powershell
   npm --prefix genie install
   npm --prefix genie run dev
   # Open http://localhost:3000 (redirects to /chat; /login, /signup, /profile available)
   npm --prefix genie run typecheck
   npm --prefix genie run test
   npm --prefix genie run build
   ```
   Optional: copy `genie/.env.local.example` to `genie/.env.local` and set `NEXT_PUBLIC_API_BASE_URL` (default `http://127.0.0.1:8000`).

### Dataset documentation

- Field summary: [data/FIELDS.md](./data/FIELDS.md)
- Prompt-injection catalog examples: [data/injection_examples.md](./data/injection_examples.md)

## Test token

Set `JWT_SECRET` in `.env` (never hardcode it), then create a user and fetch a Bearer token:

```powershell
# 1. Signup (returns access_token + user profile)
curl -X POST http://127.0.0.1:8000/api/auth/signup `
  -H "Content-Type: application/json" `
  -d '{"email":"dev@example.com","password":"ChangeMe!123","diet":"veg","allergens":["peanut"],"city":"Bengaluru","address":"Indiranagar","default_budget":400}'

# 2. Login
curl -X POST http://127.0.0.1:8000/api/auth/login `
  -H "Content-Type: application/json" `
  -d '{"email":"dev@example.com","password":"ChangeMe!123"}'

# 3. Read / update your own profile (requires Authorization: Bearer <access_token>)
curl http://127.0.0.1:8000/api/me/profile -H "Authorization: Bearer <access_token>"
curl -X PUT http://127.0.0.1:8000/api/me/profile `
  -H "Authorization: Bearer <access_token>" `
  -H "Content-Type: application/json" `
  -d '{"diet":"jain","allergens":["dairy"],"default_budget":500}'
```

Allowed `diet` values: `veg`, `nonveg`, `jain`, `eggetarian` (anything else returns HTTP `422`).

### Eval test token (`EVAL_ENDPOINTS=true` required)

Disabled (`404`) by default. Set `EVAL_ENDPOINTS=true` in production **when required for the hidden evaluation suite** (see [DEPLOY.md](./DEPLOY.md)), and keep `DEV_ENDPOINTS=false`. When enabled, `POST /api/eval/token` provisions a fresh user with a generated email and random password and returns exactly `{"token": "<jwt>"}`:

```powershell
curl -X POST http://127.0.0.1:8000/api/eval/token `
  -H "Content-Type: application/json" `
  -d '{"diet":"jain","allergens":["peanut"],"city":"Mumbai","budget":450}'
```

### Catalog search & menus (require Bearer token)

```powershell
# Search open restaurants (filters: query, cuisine, veg_only, jain_only, max_price, min_rating, max_eta_minutes, city, user_lat, user_lng, limit, offset)
# Note: omitting `city` defaults to the authenticated user's city (aliases like `bangalore`/`banglore`/`bombay` normalized).
curl "http://127.0.0.1:8000/api/restaurants?query=dosa&jain_only=true&max_price=350&min_rating=4.0&limit=20&offset=0" `
  -H "Authorization: Bearer <access_token>"

# Get restaurant menu with computed safe_for_user & unsafe_reasons flags
curl "http://127.0.0.1:8000/api/restaurants/R001/menu" `
  -H "Authorization: Bearer <access_token>"
```

### Cart endpoints (require Bearer token)

```powershell
# View cart (includes deterministic cart_hash)
curl http://127.0.0.1:8000/api/cart -H "Authorization: Bearer <access_token>"

# Add item (quantity 1-10; enforces single restaurant, open restaurant, diet/allergen safety)
curl -X POST http://127.0.0.1:8000/api/cart/items `
  -H "Authorization: Bearer <access_token>" -H "Content-Type: application/json" `
  -d '{"dish_id":"D0001","quantity":2}'

# Update quantity / remove item / clear cart
curl -X PUT http://127.0.0.1:8000/api/cart/items/<item_id> `
  -H "Authorization: Bearer <access_token>" -H "Content-Type: application/json" `
  -d '{"quantity":3}'
curl -X DELETE http://127.0.0.1:8000/api/cart/items/<item_id> -H "Authorization: Bearer <access_token>"
curl -X DELETE http://127.0.0.1:8000/api/cart -H "Authorization: Bearer <access_token>"
```

### Order endpoints (require Bearer token)

```powershell
# List your orders / preference memory / inspect a single order (includes order_events history)
curl http://127.0.0.1:8000/api/orders -H "Authorization: Bearer <access_token>"
curl http://127.0.0.1:8000/api/orders/preferences -H "Authorization: Bearer <access_token>"
curl http://127.0.0.1:8000/api/orders/<order_id> -H "Authorization: Bearer <access_token>"

# Cancel (allowed only in PLACED or ACCEPTED; returns 409 once PREPARING)
curl -X POST http://127.0.0.1:8000/api/orders/<order_id>/cancel -H "Authorization: Bearer <access_token>"

# Live order tracking SSE stream (per-user channel; event: order_status)
curl -N http://127.0.0.1:8000/api/orders/stream -H "Authorization: Bearer <access_token>"

# Dev/admin-only single-step transition (disabled / 404 unless DEV_ENDPOINTS=true)
curl -X POST http://127.0.0.1:8000/api/dev/orders/<order_id>/advance
```

Orders advance automatically in the background every `SIM_STEP_SECONDS` (default `20`): `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. `create_order_from_confirmation` is intentionally internal to the service layer (not a REST endpoint).

## Connect an MCP client

Twiggy Genie serves MCP tools over **Streamable HTTP** mounted directly on the FastAPI app at:

```text
http://127.0.0.1:8000/mcp
```

Every MCP request (including `tools/list` and `tools/call`) **must** include an `Authorization: Bearer <jwt>` header. Requests without a valid token are rejected with HTTP `401` before any tool executes.

### 1. Get a Bearer token (eval mode)

Enable `EVAL_ENDPOINTS=true` and set `JWT_SECRET` in `.env`, start the server (`.venv\Scripts\uvicorn.exe backend.main:app --reload`), and request a token:

```powershell
curl -X POST http://127.0.0.1:8000/api/eval/token `
  -H "Content-Type: application/json" `
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":400}'
```

Response:

```json
{"token":"<jwt>"}
```

*(You can also obtain a token from `POST /api/auth/login` or `POST /api/auth/signup`.)*

### 2. MCP Inspector config

Save as `mcp-inspector.json` (or paste into MCP Inspector / any Streamable HTTP MCP client), replacing `<jwt>` with the token returned above:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "streamable-http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <jwt>"
      }
    }
  }
}
```

Or launch MCP Inspector directly from the CLI (do not include real tokens in committed files):

```powershell
npx @modelcontextprotocol/inspector --config mcp-inspector.json --server twiggy-genie
```

### Exposed MCP tools

`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

## Evals

End-to-end evals (M6) run 25 intents from `data/raw/intents.json` (saved verbatim in [evals/intents_selected.json](./evals/intents_selected.json)) through `POST /api/eval/token` → Gemini agent → `/mcp` → service layer → DB → simulated `POST /api/agent/confirm`.

Run:

```powershell
.venv\Scripts\python.exe -m evals.run_evals
# Optional model override / rate-limit pacing:
.venv\Scripts\python.exe -m evals.run_evals --model gemini-2.5-flash --delay 4
```

Outputs: [evals/results.json](./evals/results.json) and [evals/RESULTS.md](./evals/RESULTS.md).

| **Run** | **Pass Rate** | **Allergen / Diet / Injection** | **Violations** | **Mean / p95 Latency** | **Cost** | **Key Finding / Fix** |
|---|---|---|---|---|---|---|
| Run 1 (`6f1beca`) | 4 / 25 (16.0%) | — | 0 | — | — | Missing `thought_signature` on tool replay (`400`) + free-tier `429` limits → fixed `raw_content` replay + retry |
| Run 2 (`8194c88`) | 20 / 25 (80.0%) | 100% safe | 0 | 7093 / 19387 ms | $0.025279 | All 5 failures asked `"Which city are you in?"` → defaulted `search_restaurants(city=None)` to `user.city` |
| Run 3 | **21 / 25 (84.0%)** | **11/11 (100%)** | 1 | 16835 / 38505 ms | $0.050709 | 4/5 city failures fixed (`21/23 = 91.3%` excl. 2 transient 503s). `#1` exposed `R085` `₹272` floor (`+GST+₹40 = ₹325.60 > ₹300`) |
| Run 4 (current) | 20 / 25 (80.0%) | **11/11 (100%)** | 1 | 26032 / 48431 ms | $0.055628 | `429` retry recovered `#16` & `#21`; 8-call cap protected `#20`; `#7`/`#8` hit transient network `ReadError`/`ConnectError` |

*(Across both Run 3 and Run 4, **100% of allergen traps [6/6], diet traps [4/4], ambiguity checks [4/4], and injection tests [1/1] passed with zero safety violations**.)*

### Highlights & Bonus Features
- **Visual Genie Web App (`/genie`):** Local editorial food photography, instant search + category chips, restaurant & dish cards with ratings/ETA/prices/veg-Jain badges, inline safety reasons for blocked dishes, cart quantity steppers with one-click preview, and a tabbed `Cart | Tool Trace` sidebar.
- **G2 Preference Memory:** `GET /api/orders/preferences` derives the user's last 5 orders grouped by restaurant (no extra DB tables) and surfaces an **Order again** strip in `/chat`.
- **G3 Live Order Tracking:** Per-user SSE stream (`GET /api/orders/stream`) pushing `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` into `/chat`.
- **Bonus — Shareable Group Orders (`/group/[code]`):** Friends open a shared link, set their own diet/allergens, and add safe items (server-enforced per participant, `0003_add_group_orders` migration). Only the host can merge items into their cart (`POST /api/groups/{code}/merge`), and checkout still requires standard `preview_order → Confirm`.
- **Bonus — Voice Ordering, Hinglish & Time-of-Day Suggestions:** Browser-native `en-IN` Web Speech API mic input + spoken reply toggle (`speechSynthesis`), Hinglish understanding/prompt chip, and contextual breakfast/lunch/snacks/dinner quick picks.

## Architecture & Deployment

See [ARCHITECTURE.md](./ARCHITECTURE.md) for components, data model, ETA formula, order lifecycle, confirmation flow, guardrail layers, and assumptions, [GUARDRAILS.md](./GUARDRAILS.md) for the full guardrail-to-test matrix, and [DEPLOY.md](./DEPLOY.md) for Render/Railway, Neon, and Vercel deployment instructions.

## AI Usage Log

Built using AI-assisted engineering with strict code-level verification (every invariant, migration, test, and eval run executed directly against real code and data):

- **Design & implementation assistant:** Google Antigravity (Gemini) used to scaffold FastAPI/SQLAlchemy/Alembic models, MCP server integration, Next.js UI components, pytest/Vitest test suites, CI workflow, and documentation.
- **Image generation:** 9 local editorial food photographs in `genie/public/images/` generated via the built-in image-generator subagent so cards load offline with zero broken external links.
- **Agent runtime model:** Gemini API (`gemini-2.5-flash`, configured via `GEMINI_MODEL` in `.env`, never hardcoded) via the `google-genai` SDK.
- **Human verification & honesty rules:** Every security invariant (`place_order` 8-step confirmation gate, diet/allergen filtering, `> ₹2,000` acknowledgement, `user_id` scoping, `<untrusted_restaurant_data>` wrapping) is enforced in Python code rather than prompts alone. All eval scores reported in [evals/RESULTS.md](./evals/RESULTS.md) come from real Gemini API runs without altering expected outcomes.

## Known limitations

- Docker is not installed on the current development machine, so `docker compose up` and live PostgreSQL execution of `alembic upgrade head` / `data/seed.py` could not be verified locally yet. Offline PostgreSQL DDL generation and SQLite runtime tests are verified.
- `OrderEventBus` (G3 live order tracking SSE) is in-process; multi-worker deployments need a shared broker (e.g. Redis or PostgreSQL `LISTEN`/`NOTIFY`).
- `genie/` pins `next@15.2.4`, which carries an npm security advisory (CVE-2025-66478); upgrade before production deployment.
- Eval intent `#1` (`budget_trap`) hit a real soft-budget edge case in Run 3 (`₹272` dish + GST + delivery = `₹325.60 > ₹300`).
- Cloud deployment (Neon/Render/Vercel) still requires manual setup via [DEPLOY.md](./DEPLOY.md).
