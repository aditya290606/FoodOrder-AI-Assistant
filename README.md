# Twiggy Genie

## Overview

Twiggy Genie is an AI-powered food-ordering system comprising:
- A **Commerce REST API** (`/backend`) built with FastAPI, SQLAlchemy 2.x, Pydantic v2, and PostgreSQL.
- An **MCP Server** (`/mcp_server`) exposing tools backed directly by the shared commerce service layer.
- A **Gemini Tool-Calling Agent** (`/agent`) using the `google-genai` SDK with code-enforced guardrails.
- A **Next.js Web Client** (`/genie`) in TypeScript.

_Status: All core phases implemented and verified (commerce REST API, auth/profile, search/menus/ETA, carts, order lifecycle/simulator, eval token, Streamable HTTP MCP server at `/mcp`, strict confirmation-gated ordering, guardrails/injection tests, Gemini SSE agent backend, Next.js web app in `/genie`, live order tracking SSE [G3], 25-intent eval harness & real results [M6], and GitHub Actions CI)._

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
# Search open restaurants (filters: cuisine, veg_only, jain_only, max_price, min_rating, max_eta_minutes, city, user_lat, user_lng, limit, offset)
curl "http://127.0.0.1:8000/api/restaurants?city=Bengaluru&jain_only=true&max_price=350&min_rating=4.0&limit=20&offset=0" `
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
# List your orders / inspect a single order (includes order_events history)
curl http://127.0.0.1:8000/api/orders -H "Authorization: Bearer <access_token>"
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

- **Run 1** (`gemini-2.5-flash`, before `thought_signature` fix): `4 / 25` (`16.0%`), `0` constraint violations — 9 failed due to missing `thought_signature` on Gemini tool-call replay (`400 INVALID_ARGUMENT`) and 12 failed due to free-tier rate limiting (`429 RESOURCE_EXHAUSTED`).
- **Run 2** (`gemini-2.5-flash`, seed `42`, temperature `0.2`, after fixing `raw_content` replay + parallel function responses in `agent/loop.py` and adding 429 retry/pacing in `evals/run_evals.py`): **`20 / 25` passed (`80.0%`)**, **`0` DB-verified constraint violations**, mean latency `7093.3 ms`, p95 `19387.1 ms`, total estimated cost `$0.025279`. All 5 failures (#2, #5, #8, #15, #22) had the same root cause: the agent did not know the user's `city` from their profile and asked `"Which city are you in?"`.

## Architecture & Deployment

See [ARCHITECTURE.md](./ARCHITECTURE.md) for components, data model, ETA formula, order lifecycle, confirmation flow, guardrail layers, and assumptions, [GUARDRAILS.md](./GUARDRAILS.md) for the full guardrail-to-test matrix, and [DEPLOY.md](./DEPLOY.md) for Render/Railway, Neon, and Vercel deployment instructions.

## Known limitations

- Docker is not installed on the current development machine, so `docker compose up` and live PostgreSQL execution of `alembic upgrade head` / `data/seed.py` could not be verified locally yet. Offline PostgreSQL DDL generation and SQLite runtime tests are verified.
- `OrderEventBus` (G3 live order tracking SSE) is in-process; multi-worker deployments need a shared broker (e.g. Redis or PostgreSQL `LISTEN`/`NOTIFY`).
- `search_restaurants` does not yet default `city` to `user.city` when omitted — the top cause of all 5 failures in the `20/25` real Gemini eval run.
- `genie/` pins `next@15.2.4`, which carries an npm security advisory (CVE-2025-66478); upgrade before production deployment.
- Phase 7 G2 (Preference memory: last 5 orders grouped by restaurant) is not yet implemented.
