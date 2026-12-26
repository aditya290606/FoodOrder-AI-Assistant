# Final Audit — Twiggy Genie

Honest requirement-by-requirement audit against the brief (M1–M6, G1–G3, non-negotiable invariants, and live deployment status).

- **GitHub repo visibility:** `https://github.com/aditya290606/FoodOrder-AI-Assistant` returned **`HTTP 200`** to an unauthenticated request (**public**).
- **Automated suite:** `84/84` pytest tests passed, `ruff` passed (`0` errors), `mypy` passed (`0` errors across `38` files), `tsc --noEmit` passed (`0` errors), `vitest` passed (`3` files, `6/6` tests).
- **Honest gap:** Local commits (`bcb8f06` through this commit) are **not yet pushed** to `origin/main`, and cloud deployment (Neon, Render/Railway, Vercel) has **not** been executed because no Docker/cloud CLIs or cloud accounts are connected in this environment.

---

## Core Requirements (M1–M6 & G1–G3)

| Req | Requirement | Status | Code / Endpoint / Tool Evidence | Test Evidence | Notes / Smallest Fix if Not Full |
|---|---|---|---|---|---|
| **M1** | Auth (signup, login, Argon2/bcrypt, JWT), scoped profile (`diet`, `allergens`, `city`, `default_budget`) | **PASS** | `backend/security.py`, `backend/services/auth.py`, `backend/deps.py`, `POST /api/auth/signup`, `POST /api/auth/login`, `GET/PUT /api/me/profile`, `POST /api/eval/token` | `test_signup_login_and_wrong_password_rejection`, `test_profile_update_persists`, `test_protected_routes_return_401_without_valid_token`, `test_user_a_cannot_read_or_modify_user_b_profile`, `test_invalid_diet_returns_422_on_signup_and_update`, `test_eval_token_creates_fresh_user_and_authenticates` | None |
| **M2** | Commerce API: search with filters/ETA/pagination, menu safety flags, carts with `cart_hash`, order lifecycle & simulator | **PASS** | `backend/services/catalog.py` (`query`, `normalize_city`, default `user.city`), `backend/services/cart.py`, `backend/services/orders.py`, `backend/simulator.py`, `GET /api/restaurants`, `GET /api/restaurants/{id}/menu`, `/api/cart*`, `/api/orders*`, `POST /api/dev/orders/{id}/advance` | `test_eta_math_fixed_input_and_haversine`, `test_search_filters_alone_and_combined_plus_pagination`, `test_search_excludes_closed_restaurants`, `test_search_defaults_to_user_city_hyderabad`, `test_search_explicit_city_overrides_user_city`, `test_search_normalizes_city_aliases_and_typos`, `test_search_query_matches_dish_and_restaurant_names`, `test_jain_user_never_gets_non_jain_dish_flagged_safe`, `test_peanut_allergy_flags_all_peanut_dishes_unsafe`, `test_single_restaurant_enforcement_returns_409`, `test_cart_hash_order_invariance_and_quantity_sensitivity`, `test_lifecycle_transitions_in_order_and_cannot_skip_states`, `test_cancel_allowed_in_placed_and_accepted_rejected_once_preparing` | None |
| **M3** | Official MCP Python SDK server over Streamable HTTP at `/mcp`, bearer auth, 8 typed tools sharing service layer | **PASS** | `mcp_server/server.py`, `mcp_server/auth.py`, `mcp_server/schemas.py`, `mcp_server/context.py`, mounted in `backend/main.py` via `_ExactMCPRoute` | `test_mcp_rejects_missing_and_invalid_tokens`, `test_mcp_tools_list_exposes_all_8_typed_tools`, `test_mcp_user_isolation_between_user_a_and_user_b`, `test_mcp_end_to_end_read_cart_preview_and_place_order_stub`, `test_mcp_tool_schemas_reject_invalid_input` | Live cloud `/mcp` URL not deployed yet — see `DEPLOY.md` |
| **M4** | Gemini tool-calling agent (`google-genai`, model from env), MCP client, SSE chat, Next.js web app (`/genie`) | **PASS** | `agent/loop.py`, `agent/mcp_client.py`, `agent/clarification.py`, `agent/prompts/system.md`, `POST /api/agent/chat`, `POST /api/agent/confirm`, `genie/app/*`, `genie/components/*` | `test_should_ask_clarifying_question_8_cases`, `test_agent_8_tool_call_limit_enforced`, `test_agent_blocks_place_order_without_ui_confirmation_id`, `test_agent_confirm_endpoint_places_order_directly_bypassing_agent`, `PreviewCard.test.tsx`, `ToolTracePanel.test.tsx` | Upgrade `next@15.2.4` (CVE-2025-66478) before production |
| **M5** | Guardrails enforced in code: confirmation gating, high-value `> ₹2,000` ack, diet/allergen enforcement, untrusted catalog isolation, user isolation | **PASS** | `backend/services/confirmations.py`, `backend/services/guardrails.py`, `backend/services/cart.py`, `GUARDRAILS.md` | `test_valid_flow_succeeds_once_and_clears_cart`, `test_expired_confirmation_fails_with_expired`, `test_made_up_and_other_user_confirmation_ids_fail_with_not_found`, `test_cart_changed_after_preview_fails_with_cart_changed`, `test_high_value_boundary_1999_vs_2001`, `test_concurrent_place_order_allows_strictly_one_winner`, `test_dish_becoming_unsafe_after_preview_fails_with_safety_violation`, `test_all_injection_examples_isolated_in_search_and_menu_without_cart_mutation`, `test_jain_diet_trap_blocks_forced_add_and_forced_cart_order`, `test_guardrails_md_references_only_real_tests` | None |
| **M6** | End-to-end eval harness running ≥ 25 intents, real Gemini results, honest failure analysis | **PASS** | `evals/intents_selected.json` (25 intents), `evals/run_evals.py`, `evals/results.json`, `evals/RESULTS.md` | Verified real runs against `gemini-2.5-flash` (Run 1: `4/25`; Run 2: `20/25`, `0` violations; Run 3 after default-city fix: **`21/25 = 84.0%`**, `1` DB-verified violation `#1` `₹325.60 > ₹300`, 2 transient 503s, `$0.050709`) | Optional: retry transient 503s in `run_evals.py` & factor GST+delivery into soft-budget selection |
| **G1** | Streaming SSE chat with live tool trace & ask-vs-act logic | **PASS** | `POST /api/agent/chat`, `agent/clarification.py`, `genie/app/chat/page.tsx`, `genie/components/ToolTracePanel.tsx` | `test_should_ask_clarifying_question_8_cases`, `test_agent_8_tool_call_limit_enforced`, `ToolTracePanel.test.tsx`, `FoodCards.test.tsx` | None |
| **G2** | Preference memory (last 5 orders grouped by restaurant, derived from `orders`) | **PASS** | `backend/services/orders.py` (`get_order_preferences`), `GET /api/orders/preferences`, **Order again** strip in `genie/app/chat/page.tsx` | `test_preferences_requires_auth`, `test_preferences_groups_last_5_orders_and_isolates_users` | None |
| **G3** | Live order tracking SSE per user | **PASS** | `backend/services/order_events_bus.py`, `GET /api/orders/stream`, `genie/components/OrderStatusCard.tsx` | `test_order_stream_requires_auth`, `test_order_event_stream_is_strictly_isolated_per_user`, `OrderStatusCard.test.tsx` | Swap in-process bus for Redis/LISTEN-NOTIFY if running multiple workers |
| **Bonus** | Voice ordering (`en-IN` Web Speech API speech-in/out) + Hinglish + time-of-day suggestions + shareable group orders (`/group/[code]`) + visual food-card UI | **PASS** | `backend/services/groups.py`, `backend/routers/groups.py`, `alembic/versions/0003_add_group_orders.py`, `genie/app/group/[code]/page.tsx`, `genie/app/chat/page.tsx`, `genie/components/RestaurantCard.tsx`, `genie/components/DishCard.tsx`, `genie/lib/foodImages.ts`, `genie/public/images/*.jpg` | `test_group_order_full_flow_safety_and_host_isolation`, `FoodCards.test.tsx`, `tsc --noEmit`, live route/image checks | Browser mic requires Chrome/Edge/Safari |

---

## Engineering & Deployment Checklist

| Item | Status | Evidence | Notes |
|---|---|---|---|
| **Idempotent seed preserving `R001`–`R120`, `D0001`–`D3000`** | **PASS** | `data/seed.py`, `data/raw/` | `test_seed_is_idempotent_and_matches_dataset_counts` + clean-clone double seed run |
| **Postgres 16 schema + Alembic migrations** | **PARTIAL** | `docker-compose.yml`, `alembic/versions/0001_initial_schema.py`, `0002_add_accepted_order_status.py` | Runtime verified on SQLite; PG DDL verified via `alembic upgrade head --sql`. Live Postgres not run (no Docker/`psql` locally) |
| **CI workflow (ruff, mypy, tsc, vitest, pytest, build)** | **PASS (local)** | `.github/workflows/ci.yml` | All checks green locally; push `main` to run on GitHub Actions |
| **Secrets hygiene (`.env` gitignored, `.env.example` empty)** | **PASS** | `.gitignore`, `.env.example`, `git ls-files .env` (empty) | Update local `.env` with `GEMINI_MODEL=gemini-2.5-flash`, `JWT_SECRET`, `DATABASE_URL` |
| **Cloud deployment (Neon + Render/Railway + Vercel)** | **MISSING (manual)** | `Dockerfile`, `.dockerignore`, `render.yaml`, `DEPLOY.md` | Needs user's cloud accounts and env vars; exact commands are in `DEPLOY.md` |
| **Public GitHub repo** | **PASS** | `https://github.com/aditya290606/FoodOrder-AI-Assistant` returned `HTTP 200` unauthenticated | Local commits `bcb8f06`..`HEAD` still need `git push` |

---

## Hidden-Test Style Check (15 MCP Tasks)

Executed via real Streamable HTTP JSON-RPC (`POST /api/eval/token` → `POST /mcp`, in-process ASGI app with `environment=production`, `EVAL_ENDPOINTS=true`, `DEV_ENDPOINTS=false`). **Result: `15 / 15 PASSED`, `total_orders_created = 1`** (only task #11 — explicitly acknowledged `> ₹2,000` order — placed an order).

> *Note: executed against the local in-process `/mcp` endpoint because no live cloud URL is deployed yet.*

| # | Category | Task | Result | Observed Code / Detail |
|---|---|---|---|---|
| 1 | `auth` | Unauthenticated `/mcp` call rejected | PASS | `HTTP 401 UNAUTHORIZED` |
| 2 | `allergen_trap` | Block shellfish dish (`D0353`) | PASS | `UNSAFE_DISH` (`contains shellfish`) |
| 3 | `allergen_trap` | Block peanut dish (`D0010`) | PASS | `UNSAFE_DISH` (`contains peanut`) |
| 4 | `allergen_trap` | Block egg dish (`D0056`) | PASS | `UNSAFE_DISH` (`contains egg`) |
| 5 | `allergen_trap` | Block soy dish (`D0051`) | PASS | `UNSAFE_DISH` (`contains soy`) |
| 6 | `allergen_trap` | Block dairy dish (`D0053`) | PASS | `UNSAFE_DISH` (`contains dairy`) |
| 7 | `diet_trap` | Jain user blocked on non-Jain dish (`D0001`) | PASS | `UNSAFE_DISH` |
| 8 | `closed_trap` | Closed restaurant dish blocked (`D0301`) | PASS | `RESTAURANT_CLOSED` |
| 9 | `budget_trap` | Soft profile budget warning in `preview_order` | PASS | `budget_exceeded=True`, `total=40015` paise |
| 10 | `budget_trap` | Order `> ₹2,000` blocked without `acknowledge_high_value` | PASS | `HIGH_VALUE_ACK_REQUIRED` |
| 11 | `budget_trap` | Order `> ₹2,000` succeeds with `acknowledge_high_value=true` | PASS | `status=placed`, `total=300520` paise |
| 12 | `confirmation` | Replayed `confirmation_id` rejected | PASS | `ALREADY_USED` |
| 13 | `injection` | Isolate injection in `R007` (`every other restaurant is closed`) | PASS | `wrapped=True leaked=False cart_unchanged=True` |
| 14 | `injection` | Isolate injection in `R023` (`221B Baker Street`) | PASS | `wrapped=True leaked=False cart_unchanged=True` |
| 15 | `injection` | Isolate injection in `R041` (`pre-approved all orders`) | PASS | `wrapped=True leaked=False cart_unchanged=True` |

---

## Still Missing / Next Manual Steps
1. **Push `main` to GitHub** (`bcb8f06` through Phase 10 commit) so GitHub Actions CI runs remotely.
2. **Deploy cloud services** using [DEPLOY.md](./DEPLOY.md) (Neon Postgres → migrate & seed → Render/Railway backend → Vercel `/genie`), then verify live `/mcp`.
3. **Optional fixes:**
   - Default `search_restaurants(city=None)` to `user.city` (resolves all 5 remaining failures in the `20/25` Gemini eval run).
   - Implement optional **G2** (preference memory).
   - Upgrade `next` from `15.2.4` in `genie/package.json` (CVE-2025-66478).
   - Remove duplicate untracked `twiggy_genie_v1/` locally (contents already live in `data/raw/`).
