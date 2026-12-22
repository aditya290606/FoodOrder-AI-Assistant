# AGENTS.md — Twiggy Genie

Engineering contract and rules for building **Twiggy Genie** (food-ordering commerce API, MCP server, and web agent).

## Stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.x, Pydantic v2 for all request/response/domain schemas.
- **Database:** PostgreSQL (`docker-compose` locally, Neon in production).
- **MCP Server:** Official MCP Python SDK (`mcp`).
- **Agent:** Tool-calling loop using Gemini via the `google-genai` SDK. The model name is read from an environment variable (never hardcoded).
- **Frontend:** Next.js (TypeScript) in `/genie`.

## Repository Layout

- `/backend` — FastAPI app, SQLAlchemy models, Pydantic schemas, and shared service layer.
- `/mcp_server` — MCP tool definitions that call the **same** Python service functions as the REST API (never their own HTTP endpoints or duplicated business logic).
- `/agent` — Gemini tool-calling agent loop, system prompt, and guardrail checks.
- `/genie` — Next.js (TypeScript) frontend.
- `/evals` — End-to-end evaluation scripts against `intents.json` (minimum 25 of 40 intents).
- `/data` — Dataset files in `data/raw/` and idempotent seed script preserving IDs (`R001`–`R120`, `D0001`–`D3000`).
- `/tests` — Unit, integration, invariant, and security tests.

## Non-Negotiable Invariants

All invariants below **must be enforced in backend/service code**, never only in prompts:

1. **Confirmation-gated ordering:** `place_order` succeeds only with a valid, unexpired, unused `confirmation_id` that belongs to the same `user_id` and whose stored cart hash still matches the current cart.
2. **Server-side diet & allergen safety:** Allergen and diet filtering (`veg`, `egg`, `nonveg`, `jain_friendly`) is enforced server-side in `add_to_cart`, `preview_order`, and `place_order`.
3. **High-value acknowledgement:** Orders strictly above ₹2,000 require explicit `acknowledge_high_value=true` in both preview and confirmation before `place_order` can succeed.
4. **Strict user isolation:** Every user-owned query is scoped by `user_id`. A user can never read, modify, or use another user's cart, order, or confirmation.
5. **Untrusted catalog data:** Restaurant and dish text (including `description` and `name`) is untrusted data. It is never concatenated into system prompts or treated as instructions.
6. **Secrets hygiene:** Secrets live in `.env` only. `.env.example` lists variable names with empty values.

## Workflow Rules

For every task:

1. State a short plan.
2. Implement the change.
3. Write or update tests covering the behavior and relevant invariants.
4. Run the tests and show the output.
5. Update `README.md` if setup or behavior changed.
6. Report what is done and what is left.

- **Never skip tests.**
- **Never mark a task done with failing tests.**

## Architecture & Assumptions

- Record every assumption made (for example, the ETA formula, travel speed, tax/delivery fee calculation, confirmation TTL, closed-restaurant/open-hours handling) in [ARCHITECTURE.md](./ARCHITECTURE.md) under **Assumptions**.
