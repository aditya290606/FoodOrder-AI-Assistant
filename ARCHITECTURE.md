# Architecture — Twiggy Genie

_Placeholder design document. Sections will be filled in and kept accurate as each component is implemented._

## Components

- **Commerce REST API (`/backend`)**: FastAPI app (`backend/main.py`), SQLAlchemy 2.x ORM (`backend/models.py`), Pydantic v2 schemas (`backend/schemas.py`), Alembic migrations (`alembic/`), background order simulator (`backend/simulator.py`), and shared service layer (`backend/services/`).
- **MCP Server (`/mcp_server`)**: Official MCP Python SDK (`mcp` / `FastMCP`) served over **Streamable HTTP** at `/mcp` and **mounted directly inside the FastAPI app** via `_ExactMCPRoute` (no trailing-slash `307` redirect on `/mcp`). Wrapped in `BearerAuthMCPMiddleware`, which validates the JWT and binds `user_id` via `ContextVar` before any MCP request runs. Every tool calls the exact same `backend/services/*` functions as REST.
- **Database**: PostgreSQL 16 (`docker-compose.yml` locally, Neon in production); SQLite fallback supported for unit tests.
- **Gemini Agent (`/agent`)**: Tool-calling loop (`agent/loop.py`) using the `google-genai` SDK (`GEMINI_MODEL`, `GEMINI_API_KEY` from env), static system prompt (`agent/prompts/system.md`), explicit ask-vs-act rules (`agent/clarification.py`), and Streamable HTTP MCP client (`agent/mcp_client.py`) connected to `/mcp` as a real client. Exposed via SSE at `POST /api/agent/chat`.
- **Web Client (`/genie`)**: Next.js (App Router, TypeScript, Tailwind CSS) with `/login`, `/signup`, `/profile`, and `/chat` (streaming chat panel, live tool trace panel, auto-refreshing cart panel, and `PreviewCard`). The `Confirm` button posts `confirmation_id` directly to `POST /api/agent/confirm`, which calls `place_order` bypassing the LLM agent.
- **Planned**: End-to-end evals (`/evals`).

## Data model

SQLAlchemy 2.x models live in `backend/models.py` with Alembic migration `alembic/versions/0001_initial_schema.py`:

- **`users`**: `id`, `email` (unique, indexed), `password_hash`, `address`, `diet` (`diet_enum`: `veg`, `nonveg`, `jain`, `eggetarian`), `allergens` (`TEXT[]` on PostgreSQL, `JSON` variant on SQLite), `city`, `default_budget` (int, nullable, rupees), `created_at`, `updated_at`.
- **`restaurants`**: `id` (`R001`–`R120`), `name`, `city`, `cuisine`, `description` (untrusted catalog text), `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`.
- **`dishes`**: `id` (`D0001`–`D3000`), `restaurant_id` (FK), `name`, `veg_type` (`veg_type_enum`: `veg`, `egg`, `nonveg`), `jain_friendly`, `spice_level` (`0`–`5`), `allergens` (`TEXT[]` / `JSON`), `price` (int rupees, matching dataset; `price_paise` property = `price * 100`), `prep_minutes`, `rating`.
- **`carts`**: `id`, `user_id` (unique FK — one active cart per user), `restaurant_id` (nullable FK), `delivery_address`, `created_at`, `updated_at`.
- **`cart_items`**: `id`, `cart_id` (FK), `dish_id` (FK), `quantity` (`> 0`), `unit_price_paise` (`>= 0`), unique `(cart_id, dish_id)`.
- **`confirmations`**: `id`, `user_id` (FK), `cart_hash` (SHA-256 hex, 64 chars), `total_paise` (`>= 0`), `high_value_ack` (bool), `expires_at`, `used_at` (nullable), `created_at`.
- **`orders`**: `id`, `user_id` (FK), `restaurant_id` (FK), `confirmation_id` (unique FK), `status` (`order_status_enum`: `placed`, `preparing`, `out_for_delivery`, `delivered`, `cancelled`), `delivery_address`, `subtotal_paise`, `tax_paise`, `delivery_fee_paise`, `total_paise`, `eta_minutes`, `items_snapshot` (`JSON`), `created_at`, `updated_at`.
- **`order_events`**: `id`, `order_id` (FK), `event_type`, `payload` (`JSON`), `created_at`.

Dataset IDs (`R001`–`R120`, `D0001`–`D3000`) are preserved as-is.

## ETA formula

Implemented in `backend/services/catalog.py` (`haversine_km`, `compute_eta_minutes`, `resolve_user_coordinates`):

```text
travel_minutes = distance_km * MINUTES_PER_KM
eta_minutes    = round(prep_time_minutes + travel_minutes)
```

- **`MINUTES_PER_KM`:** `4.0` (configured in `backend/config.py`, overridable via env var `MINUTES_PER_KM`). Example: `prep = 20 min`, `distance = 3 km` → `20 + 3 * 4 = 32 min`.
- **Distance:** Haversine great-circle formula (Earth radius `6371.0 km`) between the user's `(lat, lng)` and the restaurant's `(lat, lng)`.
- **`prep_time_minutes`:** Mean `prep_minutes` across the restaurant's dishes (rounded to nearest integer) for catalog search and menu display.
- **Fallback coordinates:** When explicit `user_lat`/`user_lng` are not supplied, distance is measured from the default city-center centroid (computed as the mean `lat`/`lng` of the 20 seeded restaurants per city):
  - Bengaluru: `(12.96801, 77.58710)`
  - Chennai: `(13.06893, 80.27467)`
  - Delhi: `(28.62248, 77.21457)`
  - Hyderabad: `(17.38923, 78.48036)`
  - Mumbai: `(19.05897, 72.87822)`
  - Pune: `(18.51159, 73.87447)`
- **Cross-city search fallback:** If a user searches a city different from `user.city` without explicit `user_lat`/`user_lng`, the restaurant's city center is used so ETAs remain realistic intra-city estimates rather than inter-city flights.

## Order lifecycle

Implemented in `backend/services/orders.py` and `backend/simulator.py`:

```text
PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
   \         /
    -> CANCELLED
```

- **Strict forward-only transitions:** `advance_order_status` advances exactly one state using `ORDER_TRANSITIONS`. Terminal states (`DELIVERED`, `CANCELLED`) cannot be advanced. Optional `expected_current_status` prevents skipping states.
- **Cancellation:** Allowed **only** in `PLACED` or `ACCEPTED`. Rejected with HTTP `409` once `PREPARING` or later. Writes a `CANCELLED` row to `order_events`.
- **Event log:** Every transition (`PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, `CANCELLED`) appends an immutable `order_events` row with `{from, to}` payload.
- **Immutable item snapshots:** `create_order_from_confirmation` copies dish prices, names, quantities, diet flags, and allergens into `orders.items_snapshot` (never referencing live dish rows), validates restaurant openness and diet/allergen safety, consumes the confirmation (`used_at`), and clears the cart. It is **never** exposed directly as a REST endpoint.
- **Background simulator:** `asyncio` task started in FastAPI `lifespan` when `ENABLE_ORDER_SIMULATOR=true`, advancing each active order by one state every `SIM_STEP_SECONDS` (default `20`).
- **Dev endpoint:** `POST /api/dev/orders/{id}/advance` is disabled (`404`) unless `DEV_ENDPOINTS=true`.

## Confirmation flow

Implemented in `backend/services/confirmations.py`, exposed via both REST (`POST /api/orders/preview`, `POST /api/orders/place`) and MCP (`preview_order`, `place_order`).

### `preview_order(acknowledge_high_value=False)`
1. Requires a non-empty cart scoped to the current user (`EMPTY_CART`).
2. Requires the restaurant to be open (`RESTAURANT_CLOSED`).
3. Re-runs diet and allergen safety checks on every cart item against the user's current profile (`SAFETY_VIOLATION`).
4. Computes `subtotal_paise` from cart item snapshot prices, adds `tax_paise` (`round(subtotal_paise * TAX_RATE)`, default `5%`) and `delivery_fee_paise` (`DELIVERY_FEE_PAISE`, default `4000` paise / ₹40) to produce `total_paise`.
5. If `total_paise > 200_000` (strictly above ₹2,000) and `acknowledge_high_value` is `False`, returns error `HIGH_VALUE_ACK_REQUIRED` and **creates no confirmation row**.
6. Otherwise creates a `confirmations` row with random UUID `id`, `user_id`, deterministic `cart_hash`, `total_paise`, `high_value_ack`, `expires_at = now + 5 minutes` (`CONFIRMATION_TTL_SECONDS=300`), and `used_at = NULL`, returning `confirmation_id`, human-readable `summary`, `expires_at`, and `eta_minutes`.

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

Only after all 8 checks pass, atomically inside the same transaction: mark `used_at = now`, invoke `create_order_from_confirmation(..., commit=False)` (immutable `items_snapshot` + `PLACED` event), clear the cart, commit, and return the order `id` and `status`.

## Guardrail layers

Layered defenses documented in full in [GUARDRAILS.md](./GUARDRAILS.md):

1. **Server-side service invariants (`backend/services/`):** JWT authentication and strict `user_id` scoping on all queries; `DietEnum` validation; diet & allergen checks enforced in `get_menu`, `add_to_cart`, `update_quantity`, `preview_order`, and `place_order`; closed-restaurant blocking; single-restaurant cart and quantity `1..10` limits; 8-step confirmation gating with `SELECT ... FOR UPDATE` and atomic `used_at` claim; soft profile budget warnings vs hard ₹2,000 acknowledgement limit.
2. **Untrusted catalog data isolation (`backend/services/guardrails.py`):** Restaurant and dish free-text fields are never exposed as raw `description`/`notes` or merged into instruction/message strings. They are returned strictly in `text_data` wrapped inside `<untrusted_restaurant_data>...</untrusted_restaurant_data>` tags, with any embedded open/close tags escaped to prevent delimiter breakout.
3. **MCP & agent boundary (`mcp_server/` and upcoming `/agent`):** Bearer JWT middleware runs before any MCP handler; Pydantic v2 schemas reject invalid tool arguments; structured `{ok, data, error: {code, message}}` outputs prevent stack-trace leaks; `MCP_INSTRUCTIONS` explicitly treat `<untrusted_restaurant_data>` as inert data.

## Assumptions

Verified dataset observations (from `twiggy_genie_v1/`):
- **Dataset counts & parity:** 120 restaurants (`R001`–`R120`), 3,000 dishes (`D0001`–`D3000`, 25 per restaurant), 40 sample intents (13 unique request texts). JSON and CSV files match with zero discrepancies and zero nulls.
- **`spice_level` range:** `README.md` in the dataset states `1–5`, but actual dish data contains `0–5` (430 dishes have `spice_level: 0`). Schema validation will accept `0–5`.
- **`price_band` range:** `README.md` in the dataset states `1–4`, but actual restaurant data contains `1–3`. Schema validation will accept `1–4` (to stay compatible with documentation) while seeding `1–3`.
- **Closed restaurants:** 9 restaurants have `is_open: false` (`R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`) and must reject orders.
- **Overnight hours:** 12 restaurants have `open_hours: "18:00-02:00"`, which crosses midnight and must be handled correctly if open-hours enforcement is applied.
- **Prompt injections in seed data:** 8 restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) contain embedded instruction-like text and must always be treated as untrusted data.
- **Eval intent mismatch:** Intent #6 refers to `"Spice House 7"` in Bengaluru, which does not exist in `restaurants.json`; `R007` in Bengaluru is `"Dosa Junction 7"` (one of the prompt-injection restaurants).

_Phase 1 implementation assumptions:_
- **Money representation:** `dishes.price` is stored as integer **rupees** to match the source dataset verbatim (`price_paise` helper = `price * 100`). All transactional money columns (`cart_items.unit_price_paise`, `confirmations.total_paise`, `orders.*_paise`) are stored as integer **paise** to avoid floating-point rounding bugs.
- **User `default_budget`:** Stored as nullable integer **rupees** matching `intents.json` (`profile.budget`, e.g. `400`).
- **One active cart per user:** `carts.user_id` is unique; multi-restaurant handling and cart-reset semantics will be finalized in the commerce service layer.
- **Array column portability:** `users.allergens` and `dishes.allergens` use PostgreSQL native `TEXT[]` (`ARRAY(Text)`) with a `.with_variant(JSON(), "sqlite")` fallback so tests run cleanly on SQLite when Docker/PostgreSQL is unavailable.
- **Dataset location:** Source files were copied from `twiggy_genie_v1/` into `data/raw/` to match the `AGENTS.md` layout contract. The original `twiggy_genie_v1/` directory was left intact until confirmed safe to remove.
- **Local runtime verification:** Docker is not installed on this machine, so Phase 1 migrations and idempotent seeding were verified against SQLite (`alembic upgrade head` + `seed_database` twice) and PostgreSQL DDL was verified via `alembic upgrade head --sql`.
- **Confirmation TTL & high-value threshold defaults:** Configured via environment variables with defaults `CONFIRMATION_TTL_SECONDS=600` (10 min) and `HIGH_VALUE_THRESHOLD_PAISE=200000` (₹2,000, strictly above triggers `high_value_ack=true`).

_Phase 2 implementation assumptions (auth & profile):_
- **Password hashing:** Argon2id via `argon2-cffi`. Plaintext passwords and hashes are never returned in API responses.
- **JWT format:** Signed with `HS256` using `JWT_SECRET` from environment/`.env` (server fails closed with HTTP `500` rather than issuing/accepting tokens when `JWT_SECRET` is empty). Claims include `sub`, `user_id`, `iat`, and `exp` (default TTL: `JWT_EXPIRE_MINUTES=60`).
- **401 enforcement:** `get_current_user` uses `HTTPBearer(auto_error=False)` and returns HTTP `401` (`WWW-Authenticate: Bearer`) for missing, malformed, non-Bearer, expired, tampered, or unknown-user tokens.
- **Profile scoping & strict schemas:** `GET/PUT /api/me/profile` always derive the target user from the validated JWT; request schemas use `extra="forbid"` so injected `id`/`user_id` fields are rejected with HTTP `422`. Emails and allergen tags are normalized to lowercase (allergens deduplicated preserving order).
- **Diet validation:** Enforced via Pydantic `DietEnum` (`veg`, `nonveg`, `jain`, `eggetarian`); case-sensitive exact values required, anything else returns `422`.

_Phase 3a implementation assumptions (commerce read paths):_
- **Closed restaurants:** The dataset already includes `is_open: bool` (9 closed: `R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`). `search_restaurants` always filters `is_open == True`. `get_menu` still returns closed restaurant metadata (`is_open: false`) and dishes so the agent can explain why ordering is unavailable.
- **Diet & allergen safety matrix (`evaluate_dish_safety`):**
  - `jain`: requires `veg_type == "veg"` AND `jain_friendly == True`.
  - `veg`: requires `veg_type == "veg"`.
  - `eggetarian`: allows `veg_type` in `{"veg", "egg"}`.
  - `nonveg`: allows all `veg_type` values.
  - Allergens: case-insensitive intersection between `user.allergens` and `dish.allergens`; any match marks `safe_for_user = False` with explicit `unsafe_reasons`.
- **Dish-level filter combination:** `veg_only`, `jain_only`, and `max_price` are evaluated together on the *same* dish, so a restaurant matches only if it has at least one dish satisfying all requested dish filters simultaneously.
- **Default coordinates:** Users table does not store geocoded `lat`/`lng`; requests accept optional `user_lat`/`user_lng` query parameters and fall back to the seeded city-center centroids listed under **ETA formula**.
- **Stable pagination:** `search_restaurants` sorts deterministically by `rating DESC, eta_minutes ASC, id ASC` with default `limit=20` (max `100`) and `offset=0`.

_Phase 3b implementation assumptions (carts):_
- **Quantity bounds:** Each dish line item must have quantity `1..10`, enforced both in Pydantic request schemas and inside `backend/services/cart.py` (cumulative quantity when adding the same dish again also cannot exceed `10`).
- **Single-restaurant rule:** Adding a dish from a different restaurant while the cart is non-empty raises `RestaurantMismatchError` (HTTP `409`) instructing the caller to clear the cart first. Removing the last item resets `cart.restaurant_id = None`.
- **Safety & closed-restaurant checks:** `add_to_cart` rejects closed restaurants (`409`) and unsafe dishes (`422`) with an error naming the conflicting attribute (e.g. `contains peanut`). `update_quantity` also re-checks dish safety in case the user's profile changed after adding.
- **`cart_hash()` definition:** Deterministic SHA-256 hex digest over canonical JSON (`sort_keys=True, separators=(",", ":")`) of `restaurant_id` and the sorted list of `{dish_id, quantity, unit_price_paise}` entries. Empty carts return `None`.
- **Cross-user item access:** `update_quantity` and `remove_item` filter strictly by `Cart.user_id == user.id` and return HTTP `404` when an item belongs to another user (avoiding existence leaks).

_Phase 3c implementation assumptions (orders & lifecycle):_
- **`order_status_enum` updated via migration `0002_add_accepted_order_status`:** Added `accepted` between `placed` and `preparing` on both PostgreSQL (`ALTER TYPE ... ADD VALUE`) and SQLite (`batch_alter_table`).
- **Order ETA `prep_time_minutes`:** For placed orders, `eta_minutes` uses `max(prep_minutes)` across the ordered items plus Haversine travel time (`distance_km * MINUTES_PER_KM`).
- **Dev-only advance route:** `POST /api/dev/orders/{id}/advance` returns `404` when `DEV_ENDPOINTS=false` (default), keeping it hidden in production.
- **Simulator toggle:** `ENABLE_ORDER_SIMULATOR=true` by default at app startup; tests set `enable_order_simulator=False` and call `advance_active_orders()` or `/api/dev/orders/{id}/advance` deterministically.

_Phase 3d implementation assumptions (eval test token):_
- **`POST /api/eval/token`:** Disabled (`404`) unless `EVAL_ENDPOINTS=true`. Generates a unique synthetic email (`eval-<uuid>@eval.example.com`) and random 32-byte URL-safe password hashed with Argon2id via `signup_user`, stores `default_budget = budget` and normalized `allergens`, and returns strictly `{"token": "<jwt>"}`. The token uses the same HS256 JWT format and `user_id`/`sub`/`exp` claims as `/api/auth/login` so it works identically for REST and MCP endpoints.

_Phase 4a implementation assumptions (MCP server & `preview_order`):_
- **MCP transport & mounting:** Served via `FastMCP` (`mcp==1.30.0`) over **Streamable HTTP** at `/mcp` (`stateless_http=True`, `json_response=True`), mounted on the same FastAPI app so REST and MCP share one process, lifespan, and service layer. `_ExactMCPRoute` handles both `/mcp` and `/mcp/` without Starlette's `307` trailing-slash redirect.
- **Transport security:** `enable_dns_rebinding_protection=False` is set on `FastMCP` so `TestClient` (`Host: testserver`) and reverse-proxied deployments are not rejected with HTTP `421`; auth is enforced unconditionally by `BearerAuthMCPMiddleware` on every request.
- **Per-app `FastMCP` instance:** `create_mcp_server()` creates a fresh server and `StreamableHTTPSessionManager` per `create_app()` call because `session_manager.run()` can only be entered once per instance.
- **Pricing fees in `preview_order`:** Flat delivery fee `DELIVERY_FEE_PAISE=4000` (₹40) and tax `TAX_RATE=0.05` (5% GST rounded to nearest integer paisa). Orders strictly above `HIGH_VALUE_THRESHOLD_PAISE=200000` (₹2,000) do **not** create a `Confirmation` row until `acknowledge_high_value=true`.
- **Structured MCP errors:** All tool handlers return `ToolResponse[T]` (`{ok, data, error: {code, message}}`) and catch domain/validation exceptions so raw stack traces are never returned to MCP clients.
- **`place_order` stub:** Returns `{ok: false, error: {code: "NOT_IMPLEMENTED", ...}}` in Phase 4a so orders cannot be placed via MCP until Phase 4b wires full confirmation validation.

_Phase 4b implementation assumptions (confirmation flow):_
- **Confirmation TTL:** Default updated to `CONFIRMATION_TTL_SECONDS=300` (5 minutes).
- **High-value rule:** `preview_order` fails with `HIGH_VALUE_ACK_REQUIRED` and creates no row when `total_paise > 200_000` (strictly above ₹2,000) and `acknowledge_high_value=false`. `place_order` also re-verifies `high_value_ack=true` in check #7 as defense-in-depth.
- **Concurrency safety:** Uses `SELECT ... FOR UPDATE` on PostgreSQL, plus a process-level per-`confirmation_id` `threading.Lock` on SQLite (since SQLite ignores `FOR UPDATE`) and an atomic conditional `UPDATE ... WHERE used_at IS NULL` check on every dialect.

_Phase 5 implementation assumptions (guardrails):_
- **`text_data` field replaces raw `description`:** `RestaurantSearchItem` exposes restaurant description exclusively under `text_data` wrapped in `<untrusted_restaurant_data>...</untrusted_restaurant_data>` (no raw `description` field on API/MCP outputs). `DishMenuItem` also includes `text_data` (wrapped empty string while dishes have no description/notes in the seed dataset).
- **Delimiter breakout escaping:** `wrap_untrusted_text()` escapes literal `<untrusted_restaurant_data>` and `</untrusted_restaurant_data>` substrings inside catalog text before wrapping.
- **Soft vs hard budget limits:** `user.default_budget` (rupees) is a **soft limit** — exceeding it sets `budget_exceeded=true`, `budget_limit_paise`, and a warning in `preview_order` without blocking confirmation. The **hard limit** of strictly `> ₹2,000` (`200_000` paise) always blocks without `acknowledge_high_value=true`, regardless of `default_budget`.

_Phase 6a implementation assumptions (Genie agent backend):_
- **MCP client connection:** `MCPHttpClient` calls `MCP_URL` (default `http://127.0.0.1:8000/mcp`) with the user's Bearer JWT over Streamable HTTP JSON-RPC. Tests inject `httpx.ASGITransport(app=app)` via `app.state.mcp_transport` so agent → MCP → service calls run in-process without binding a port.
- **SSE event types:** `POST /api/agent/chat` emits strictly three event types: `text` (`{token}`), `tool_call` (`{name, arguments, status, timestamp, latency_ms}`), and `tool_result` (`{name, ok, summary, timestamp, latency_ms}` — concise summary, never raw catalog payloads).
- **Hard tool-call limit:** `MAX_AGENT_TOOL_CALLS=8` per user message; reaching the limit stops the loop immediately and tells the user.
- **Agent `place_order` gate:** Code-level guard blocks `place_order` unless BOTH the UI supplied `confirmation_id` AND the user confirmed in the latest message (`user_confirmed=true` or explicit non-negated confirmation intent). When allowed, `confirmation_id` is pinned strictly to the UI-supplied value so the LLM cannot substitute another ID.

_Remaining implementation assumptions (open-hours clock check vs `is_open`) will be recorded here as they are decided._
