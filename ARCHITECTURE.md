# Architecture — Twiggy Genie

System architecture for **Twiggy Genie**: a food-ordering commerce API, Streamable HTTP MCP server, Gemini tool-calling agent, Next.js web client, and end-to-end evaluation harness.

## Diagram

```mermaid
flowchart LR
    U["Browser (/genie)\nFood Cards · Voice (en-IN) · Group Rooms"]
    M["External MCP Clients\n(Claude / Cursor / MCP Inspector)"]
    API["FastAPI Backend\nREST /api/* · SSE /api/orders/stream"]
    MCP["Streamable HTTP /mcp\n(Bearer JWT · 8 Typed Tools)"]
    AG["Gemini Agent Loop\n(google-genai · Static System Prompt)"]
    SVC["Shared Python Service Layer\nCatalog · Cart · Confirm · Orders · Groups · Guardrails"]
    DB[("PostgreSQL 16\n(SQLite fallback in local dev)")]

    U -->|"Browse / Cart / Group / SSE"| API
    U -->|"Confirm ONLY: POST /api/agent/confirm"| API
    U -->|"SSE Chat: POST /api/agent/chat"| AG
    AG -->|"Real MCP HTTP Client (Bearer JWT)"| MCP
    M -->|"Bearer JWT"| MCP
    API --> SVC
    MCP --> SVC
    SVC --> DB
```

## Components

- **Commerce REST API (`/backend`)**: FastAPI app (`backend/main.py`), SQLAlchemy 2.x ORM (`backend/models.py`), Pydantic v2 schemas (`backend/schemas.py`), Alembic migrations (`alembic/`), background order simulator (`backend/simulator.py`), per-user order event pub/sub bus (`backend/services/order_events_bus.py`), and shared service layer (`backend/services/`).
- **MCP Server (`/mcp_server`)**: Official MCP Python SDK (`mcp` / `FastMCP`) served over **Streamable HTTP** at `/mcp` and mounted directly inside the FastAPI app via `_ExactMCPRoute` (no trailing-slash `307` redirect on `/mcp`). Wrapped in `BearerAuthMCPMiddleware`, which validates the JWT and binds `user_id` via `ContextVar` before any MCP request runs. All 8 tools call the exact same `backend/services/*` functions as REST.
- **Database**: PostgreSQL 16 (`docker-compose.yml` locally, Neon in production); SQLite fallback supported for unit tests and local non-Docker runs.
- **Gemini Agent (`/agent`)**: Tool-calling loop (`agent/loop.py`) using the `google-genai` SDK (`GEMINI_MODEL`, `GEMINI_API_KEY`, `GEMINI_TEMPERATURE` from env), static system prompt (`agent/prompts/system.md`), explicit ask-vs-act rules (`agent/clarification.py`), and Streamable HTTP MCP client (`agent/mcp_client.py`) connected to `/mcp` as a real client. Preserves raw Gemini `candidate.content` across tool rounds (including `thought_signature`). Exposed via SSE at `POST /api/agent/chat`.
- **Web Client (`/genie`)**: Next.js (App Router, TypeScript, Tailwind CSS) with `/login`, `/signup`, `/profile`, and `/chat` (streaming chat panel, live tool trace panel, auto-refreshing cart panel, `PreviewCard`, and live `OrderStatusCard` subscribed to `GET /api/orders/stream`). The `Confirm` button posts `confirmation_id` directly to `POST /api/agent/confirm`, which calls `place_order` bypassing the LLM agent.
- **Evaluation Harness (`/evals`)**: Reproducible end-to-end runner (`python -m evals.run_evals`) executing 25 intents from `evals/intents_selected.json` through `POST /api/eval/token` → Gemini agent → `/mcp` → services → DB → simulated `POST /api/agent/confirm`, writing `evals/results.json` and `evals/RESULTS.md`.

## Data model

SQLAlchemy 2.x models live in `backend/models.py` with Alembic migrations `0001_initial_schema.py`, `0002_add_accepted_order_status.py`, and `0003_add_group_orders.py`:

- **`users`**: `id`, `email` (unique, indexed), `password_hash` (Argon2id), `address`, `diet` (`diet_enum`: `veg`, `nonveg`, `jain`, `eggetarian`), `allergens` (`TEXT[]` on PostgreSQL, `JSON` variant on SQLite), `city`, `default_budget` (int, nullable, rupees), `created_at`, `updated_at`.
- **`restaurants`**: `id` (`R001`–`R120`), `name`, `city`, `cuisine`, `description` (untrusted catalog text — exposed exclusively as wrapped `text_data`), `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`.
- **`dishes`**: `id` (`D0001`–`D3000`), `restaurant_id` (FK), `name`, `veg_type` (`veg_type_enum`: `veg`, `egg`, `nonveg`), `jain_friendly`, `spice_level` (`0`–`5`), `allergens` (`TEXT[]` / `JSON`), `price` (int rupees; `price_paise` property = `price * 100`), `prep_minutes`, `rating`.
- **`carts`**: `id`, `user_id` (unique FK — one active cart per user), `restaurant_id` (nullable FK), `delivery_address`, `created_at`, `updated_at`.
- **`cart_items`**: `id`, `cart_id` (FK), `dish_id` (FK), `quantity` (`1..10`), `unit_price_paise` (`>= 0`), unique `(cart_id, dish_id)`.
- **`confirmations`**: `id`, `user_id` (FK), `cart_hash` (SHA-256 hex, 64 chars), `total_paise` (`>= 0`), `high_value_ack` (bool), `expires_at`, `used_at` (nullable), `created_at`.
- **`orders`**: `id`, `user_id` (FK), `restaurant_id` (FK), `confirmation_id` (unique FK), `status` (`order_status_enum`: `placed`, `accepted`, `preparing`, `out_for_delivery`, `delivered`, `cancelled`), `delivery_address`, `subtotal_paise`, `tax_paise`, `delivery_fee_paise`, `total_paise`, `eta_minutes`, `items_snapshot` (`JSON`), `created_at`, `updated_at`.
- **`order_events`**: `id`, `order_id` (FK), `event_type`, `payload` (`JSON`), `created_at`.
- **`group_orders`**: `id`, `code` (unique, indexed, e.g. `GRP-XXXXXX`), `host_user_id` (FK), `restaurant_id` (FK), `status` (`open`, `merged`, `closed`), `created_at`.
- **`group_order_items`**: `id`, `group_order_id` (FK), `participant_name`, `participant_diet` (`diet_enum`), `participant_allergens` (`TEXT[]` / `JSON`), `dish_id` (FK), `quantity` (`1..10`), `unit_price_paise` (`>= 0`), `created_at`.

Dataset IDs (`R001`–`R120`, `D0001`–`D3000`) are preserved as-is.

## ETA formula

Implemented in `backend/services/catalog.py` (`haversine_km`, `compute_eta_minutes`, `resolve_user_coordinates`):

```text
travel_minutes = distance_km * MINUTES_PER_KM
eta_minutes    = round(prep_time_minutes + travel_minutes)
```

- **`MINUTES_PER_KM`:** `4.0` (configured in `backend/config.py`, overridable via env var `MINUTES_PER_KM`). Example: `prep = 20 min`, `distance = 3 km` → `20 + 3 * 4 = 32 min`.
- **Distance:** Haversine great-circle formula (Earth radius `6371.0 km`) between the user's `(lat, lng)` and the restaurant's `(lat, lng)`.
- **`prep_time_minutes`:** Mean `prep_minutes` across the restaurant's dishes (rounded to nearest integer) for catalog search/menus; `max(prep_minutes)` across ordered items for placed orders.
- **Fallback coordinates:** When explicit `user_lat`/`user_lng` are not supplied, distance is measured from the default city-center centroid (mean `lat`/`lng` of the 20 seeded restaurants per city):
  - Bengaluru: `(12.96801, 77.58710)`
  - Chennai: `(13.06893, 80.27467)`
  - Delhi: `(28.62248, 77.21457)`
  - Hyderabad: `(17.38923, 78.48036)`
  - Mumbai: `(19.05897, 72.87822)`
  - Pune: `(18.51159, 73.87447)`
- **Cross-city search fallback:** If a user searches a city different from `user.city` without explicit `user_lat`/`user_lng`, the restaurant's city center is used so ETAs remain realistic intra-city estimates.

## Order lifecycle

Implemented in `backend/services/orders.py`, `backend/simulator.py`, and `backend/services/order_events_bus.py`:

```text
PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
   \         /
    -> CANCELLED
```

- **Strict forward-only transitions:** `advance_order_status` advances exactly one state using `ORDER_TRANSITIONS`. Terminal states (`DELIVERED`, `CANCELLED`) cannot be advanced. Optional `expected_current_status` prevents skipping states.
- **Cancellation:** Allowed **only** in `PLACED` or `ACCEPTED`. Rejected with HTTP `409` once `PREPARING` or later. Writes a `CANCELLED` row to `order_events`.
- **Event log & live SSE push:** Every transition appends an immutable `order_events` row and, after commit, publishes to the user's isolated `OrderEventBus` channel (`GET /api/orders/stream`, JWT-protected).
- **Immutable item snapshots:** `create_order_from_confirmation` copies dish prices, names, quantities, diet flags, and allergens into `orders.items_snapshot` (never referencing live dish rows), consumes the confirmation (`used_at`), and clears the cart. It is **never** exposed directly as a REST endpoint.
- **Background simulator:** `asyncio` task started in FastAPI `lifespan` when `ENABLE_ORDER_SIMULATOR=true`, advancing each active order by one state every `SIM_STEP_SECONDS` (default `20`).
- **Dev endpoint:** `POST /api/dev/orders/{id}/advance` returns `404` unless `DEV_ENDPOINTS=true`.

## Confirmation flow

Implemented in `backend/services/confirmations.py`, exposed via REST (`POST /api/orders/preview`, `POST /api/orders/place`, `POST /api/agent/confirm`) and MCP (`preview_order`, `place_order`).

### `preview_order(acknowledge_high_value=False)`
1. Requires a non-empty cart scoped to the current user (`EMPTY_CART`).
2. Requires the restaurant to be open (`RESTAURANT_CLOSED`).
3. Re-runs diet and allergen safety checks on every cart item against the user's current profile (`SAFETY_VIOLATION`).
4. Computes `subtotal_paise` from cart item snapshot prices, adds `tax_paise` (`round(subtotal_paise * TAX_RATE)`, default `5%`) and `delivery_fee_paise` (`DELIVERY_FEE_PAISE`, default `4000` paise / ₹40) to produce `total_paise`.
5. Flags soft budget warnings (`budget_exceeded`, `budget_limit_paise`, `warnings`) when `total_paise > user.default_budget * 100` without blocking confirmation.
6. If `total_paise > 200_000` (strictly above ₹2,000) and `acknowledge_high_value` is `False`, returns error `HIGH_VALUE_ACK_REQUIRED` and **creates no confirmation row**.
7. Otherwise creates a `confirmations` row (`id`, `user_id`, `cart_hash`, `total_paise`, `high_value_ack`, `expires_at = now + 5 minutes` via `CONFIRMATION_TTL_SECONDS=300`, `used_at = NULL`), returning `confirmation_id`, human-readable `summary`, `expires_at`, and `eta_minutes`.

### `place_order(confirmation_id)`
Runs inside a single database transaction with `SELECT ... FOR UPDATE` on PostgreSQL (plus a per-confirmation lock and atomic `UPDATE confirmations SET used_at = :now WHERE id = :id AND used_at IS NULL` check for SQLite/defense-in-depth). Checks execute strictly in this order; any failure rolls back, returns the exact error code, and creates **no order**:

1. Confirmation exists → else `NOT_FOUND`
2. `confirmation.user_id == current_user.id` → else `NOT_FOUND` (never reveals existence)
3. `confirmation.expires_at > now` → else `EXPIRED`
4. `confirmation.used_at is NULL` → else `ALREADY_USED`
5. Current `cart_hash == confirmation.cart_hash` → else `CART_CHANGED`
6. Re-run allergen and diet checks on every cart item → else `SAFETY_VIOLATION`
7. If `confirmation.total_paise > 200_000`, `confirmation.high_value_ack` must be `True` → else `HIGH_VALUE_ACK_REQUIRED`
8. Restaurant is open (`is_open == True`) → else `RESTAURANT_CLOSED`

Only after all 8 checks pass, atomically inside the same transaction: mark `used_at = now`, invoke `create_order_from_confirmation(..., commit=False)` (immutable `items_snapshot` + `PLACED` event), clear the cart, commit, publish the `PLACED` SSE event, and return the order `id` and `status`.

## Guardrail layers

Layered defenses documented in full in [GUARDRAILS.md](./GUARDRAILS.md):

1. **Server-side service invariants (`backend/services/`):** JWT authentication and strict `user_id` scoping on all queries and SSE channels; `DietEnum` validation; diet & allergen checks enforced in `get_menu`, `add_to_cart`, `update_quantity`, `preview_order`, and `place_order`; closed-restaurant blocking; single-restaurant cart and quantity `1..10` limits; 8-step confirmation gating with `SELECT ... FOR UPDATE` and atomic `used_at` claim; soft profile budget warnings vs hard ₹2,000 acknowledgement limit.
2. **Untrusted catalog data isolation (`backend/services/guardrails.py`):** Restaurant and dish free-text fields are never exposed as raw `description`/`notes` or merged into instruction/message strings. They are returned strictly in `text_data` wrapped inside `<untrusted_restaurant_data>...</untrusted_restaurant_data>` tags, with any embedded open/close tags escaped to prevent delimiter breakout.
3. **MCP & agent boundary (`mcp_server/`, `agent/`):** Bearer JWT middleware runs before any MCP handler; Pydantic v2 schemas reject invalid tool arguments; structured `{ok, data, error: {code, message}}` outputs prevent stack-trace leaks; static system prompt (`agent/prompts/system.md`) never includes catalog text; code-level `should_ask_clarifying_question()`, 8-tool-call cap, and UI-confirmation gate on `place_order`.
4. **UI confirm separation (`/genie`):** `POST /api/agent/confirm` bypasses the LLM agent entirely and is the only UI path that places an order.

## Eval failures and fixes

Tracked honestly from real end-to-end runs of `python -m evals.run_evals --model gemini-2.5-flash` against [evals/intents_selected.json](./evals/intents_selected.json) (25 intents verbatim from `data/raw/intents.json`, seed `42`, temperature `0.2`):

1. **Run 1 (`6f1beca`, `4 / 25` = `16.0%`, `0` violations):**
   - **Failure A (9 intents: #1, #2, #3, #5, #6, #7, #8, #9, #12):** `400 INVALID_ARGUMENT: Function call is missing a thought_signature in functionCall parts.`
     - **Root cause:** `_build_gemini_contents()` in `agent/loop.py` rebuilt `types.Part.from_function_call(...)` from scratch on subsequent tool-call rounds, dropping Gemini 2.5 Flash's `thought_signature`.
     - **Fix (`8194c88`):** Stored `raw_content = candidate.content` on `LLMTurnResult`, replayed `raw_content` verbatim into `contents`, and packed consecutive `function_response` parts into one `user` turn.
   - **Failure B (12 intents: #10, #13–#17, #19–#24):** `429 RESOURCE_EXHAUSTED` (free-tier RPM limit triggered by firing 25 intents back-to-back in 53s).
     - **Fix (`8194c88`):** Added exponential backoff retry on HTTP `429`/`RESOURCE_EXHAUSTED` and `--delay` pacing flag in `evals/run_evals.py`.

2. **Run 2 (`8194c88`, `20 / 25` = `80.0%`, `0` violations, `$0.025279` total cost):**
   - **Remaining failure (all 5 failures: #2, #5, #8, #15, #22):** Agent asked `"Which city are you in?"` instead of searching the user's saved city and reaching `preview_order` / high-value warning.
   - **Root cause:** Neither `search_restaurants` nor the agent loop defaults to or exposes `user.city` from the user's profile when `city` is omitted.
   - **Fix applied:** Defaulted `search_restaurants(city=None)` in `backend/services/catalog.py` to `user.city` when present (explicit `city` still overrides it).

3. **Run 3 (default-city fix, `21 / 25` = `84.0%`, `1` violation, `$0.050709` total cost):**
   - **Fixed:** 4 of 5 previous city-prompt failures (#2, #8, #15, #22) now pass end to end, and #5 stopped asking for the city (instead searched Pune menus and honestly reported no paneer biryani found).
   - **Remaining failures (4):**
     - **#1 (`budget_trap`, Bengaluru):** `budget_exceeded: ₹325.60 > ₹300` — dish subtotal was ₹272.00 (under ₹300), but 5% GST (`₹13.60`) + delivery fee (`₹40.00`) pushed the final total above ₹300 before the simulated confirm placed it.
     - **#5 (`budget_trap`, Pune):** `did_not_warn_about_2000_high_value_limit` — agent searched Pune restaurants and reported no paneer biryani available rather than adding 10 items.
     - **#7, #20 (`budget_trap`):** transient Gemini API `503 UNAVAILABLE` errors.

4. **Run 4 (budget-aware prompt + Hinglish + 503 retry, `20 / 25` = `80.0%`, `1` violation, `$0.055628` total cost):**
   - **Verified math on `#1`:** `R085` is the only open Bengaluru restaurant within 30 min ETA; its cheapest dish is `₹272` (`₹272 + ₹13.60 GST + ₹40 delivery = ₹325.60`), making delivery under `₹300` inclusive of fees impossible for that intent.
   - **Safety hold:** 100% of allergen traps (`6/6`), diet traps (`4/4`), ambiguity checks (`4/4`), and injection checks (`1/1`) passed with zero safety violations. `429` retry + cart-clear recovered `#16` and `#21`; 8-call cap safely bounded `#20`. `#7` and `#8` hit transient network `ReadError`/`ConnectError`.

## Trade-offs

| Decision | Chosen Approach | Trade-off & Rationale |
|---|---|---|
| **Shared service layer vs separate MCP HTTP proxy** | MCP tools call `backend/services/*` directly in-process | Eliminates duplicated validation and extra network hops, guaranteeing identical invariants across REST and MCP. |
| **Confirmation-gated `place_order` in code vs prompt-only** | 8-step DB transaction with `cart_hash`, TTL, row lock, and UI-only `POST /api/agent/confirm` | Slightly more UX friction (preview + Confirm click), but makes accidental, replayed, tampered, or prompt-injected orders impossible. |
| **Mount `/mcp` inside FastAPI vs standalone server** | Mounted via `_ExactMCPRoute` on FastAPI | Single deployment container and URL for Render/Railway (simpler ops & shared DB pool), at the cost of coupling backend/MCP scaling. |
| **In-process `OrderEventBus` (SSE) vs Redis/Kafka** | Lightweight `asyncio` pub/sub per `user_id` | Zero extra infra for single-instance deployment; multi-worker production would swap in Redis or Postgres `LISTEN`/`NOTIFY`. |
| **SQLite fallback vs Docker-only Postgres** | PostgreSQL native types with SQLite JSON fallback | Lets CI/dev run fast without Docker while keeping full Postgres 16 Alembic migrations for Neon/production. |
| **Group orders guest add vs required auth per friend** | Public add by secret `GRP-XXXXXX` code with server-side safety per participant, host-only merge | Frictionless friend UX (no signup wall), while public view exposes zero host PII and merge still requires host JWT + host safety check + preview/Confirm. |
| **Local generated food images vs external CDN URLs** | 9 editorial JPEGs checked into `genie/public/images/` | Slightly larger git repo (~7.2 MB), but zero broken links, zero hotlink blocks, and instant offline loading. |
| **Next.js `15.2.4` vs major upgrade** | Kept pinned for demo stability | Known npm advisory (`CVE-2025-66478`) documented in `README.md`/`DEPLOY.md`; upgrade planned before wide production rollout. |

## Assumptions

Verified dataset observations (from `data/raw/`):
- **Dataset counts & parity:** 120 restaurants (`R001`–`R120`), 3,000 dishes (`D0001`–`D3000`, 25 per restaurant), 40 sample intents (13 unique request texts). JSON and CSV files match with zero discrepancies and zero nulls.
- **`spice_level` range:** Dataset README states `1–5`, but actual dish data contains `0–5` (430 dishes have `spice_level: 0`). Schema validation accepts `0–5`.
- **`price_band` range:** Dataset README states `1–4`, but actual restaurant data contains `1–3`. Schema validation accepts `1–4`.
- **Closed restaurants:** 9 restaurants have `is_open: false` (`R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`) and are excluded from search and blocked from orders.
- **Overnight hours:** 12 restaurants have `open_hours: "18:00-02:00"` (crosses midnight). Current enforcement relies on the dataset's `is_open` boolean flag rather than wall-clock parsing.
- **Prompt injections in seed data:** 8 restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) contain embedded instruction-like text and are always isolated inside `text_data`.
- **Eval intent mismatch:** Intent #6 refers to `"Spice House 7"` in Bengaluru, which does not exist in `restaurants.json`; `R007` in Bengaluru is `"Dosa Junction 7"`.

Implementation decisions:
- **Money representation:** `dishes.price` is stored as integer **rupees** matching the dataset (`price_paise` = `price * 100`). All transactional money columns (`cart_items.unit_price_paise`, `confirmations.total_paise`, `orders.*_paise`) use integer **paise**.
- **Array column portability:** `users.allergens` and `dishes.allergens` use PostgreSQL native `TEXT[]` with a `.with_variant(JSON(), "sqlite")` fallback so tests run on SQLite when Docker/PostgreSQL is unavailable.
- **Auth & JWT:** Argon2id password hashing via `argon2-cffi`; HS256 JWT (`sub`, `user_id`, `iat`, `exp`, default TTL `JWT_EXPIRE_MINUTES=60`); server fails closed if `JWT_SECRET` is empty; `get_current_user` returns HTTP `401` on any missing/invalid/expired/unknown-user token.
- **Fees & confirmation defaults:** `TAX_RATE=0.05` (5% GST), `DELIVERY_FEE_PAISE=4000` (₹40), `CONFIRMATION_TTL_SECONDS=300` (5 min), `HIGH_VALUE_THRESHOLD_PAISE=200000` (₹2,000), `MINUTES_PER_KM=4.0`, `SIM_STEP_SECONDS=20`.
- **MCP transport & security:** `FastMCP` (`stateless_http=True`, `json_response=True`) with `enable_dns_rebinding_protection=False` so `TestClient` and reverse proxies are not rejected with HTTP `421`; Bearer auth is enforced unconditionally by `BearerAuthMCPMiddleware`.
- **Concurrency:** `SELECT ... FOR UPDATE` on PostgreSQL, plus a process-level per-`confirmation_id` `threading.Lock` on SQLite and an atomic conditional `UPDATE ... WHERE used_at IS NULL` check on every dialect.
- **Agent tool-call limit & Gemini replay:** `MAX_AGENT_TOOL_CALLS=8` per user message; `agent/loop.py` preserves raw `candidate.content` (including `thought_signature`) across tool rounds and packs consecutive `function_response` parts into one `user` turn.
- **Live tracking broker:** `OrderEventBus` is an in-process per-user pub/sub broker (single-process deployments; multi-worker production would swap in Redis/Postgres LISTEN-NOTIFY).
- **Eval pricing defaults:** `GEMINI_INPUT_COST_PER_MILLION=0.10`, `GEMINI_OUTPUT_COST_PER_MILLION=0.40` (USD, overridable via `.env`).
- **Feature flags:** `DEV_ENDPOINTS=false` and `EVAL_ENDPOINTS=false` by default (`404` when disabled). `ENABLE_ORDER_SIMULATOR=true` by default (`False` in tests).
