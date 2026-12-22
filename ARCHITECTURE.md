# Architecture — Twiggy Genie

_Placeholder design document. Sections will be filled in and kept accurate as each component is implemented._

## Components

_TBD: FastAPI backend (`/backend`), PostgreSQL (local `docker-compose` / Neon), shared service layer, MCP server (`/mcp_server`), Gemini agent (`/agent`), Next.js frontend (`/genie`), and evaluation harness (`/evals`)._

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

_TBD: `prep_minutes` + travel time from restaurant (`lat`, `lng`) to user address coordinates. Record exact distance formula, average speed, minimum/rounding rules, and default address handling under **Assumptions** once finalized._

## Order lifecycle

_TBD: State transitions (e.g., draft cart → previewed → confirmed → placed → rejected/cancelled) and invariants enforced at each transition, including `is_open` and open-hours checks._

## Confirmation flow

_TBD: How `preview_order` produces a deterministic cart hash and creates/returns confirmation metadata, how `acknowledge_high_value=true` is required for orders strictly above ₹2,000, and how `place_order` validates ownership (`user_id`), expiry, single-use consumption, and cart-hash match inside a transaction._

## Guardrail layers

_TBD: Layered defenses across (1) server-side service invariants (auth/scoping, diet & allergen enforcement, closed-restaurant blocking, confirmation & high-value gating), (2) tool boundary / structured data isolation (treating restaurant/dish text as untrusted data, never system prompt instructions), and (3) agent prompt & output/action validation._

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

_Remaining implementation assumptions (ETA formula, delivery fees/taxes, open-hours check vs `is_open`) will be recorded here as they are decided._
