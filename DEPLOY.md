# Deployment Guide — Twiggy Genie

Deploy the backend (FastAPI + mounted `/mcp` Streamable HTTP server + Gemini agent) to **Render** or **Railway**, PostgreSQL 16 to **Neon**, and the Next.js frontend (`/genie`) to **Vercel**.

> **Secrets hygiene:** Never commit real passwords, `JWT_SECRET`, `DATABASE_URL`, or `GEMINI_API_KEY` into the repository. Set all secrets in each platform's dashboard/CLI.

---

## 1. Database: Neon (PostgreSQL 16)

1. Create a new project in [Neon](https://neon.tech) with PostgreSQL 16.
2. Copy the pooled or direct connection string and **replace the scheme** with `postgresql+psycopg://` (matching SQLAlchemy + `psycopg` v3):
   ```text
   postgresql+psycopg://<USER>:<PASSWORD>@<HOST>/<DB>?sslmode=require
   ```
3. Run Alembic migrations and the idempotent seed script against Neon from your machine:
   ```powershell
   $env:DATABASE_URL="postgresql+psycopg://<USER>:<PASSWORD>@<HOST>/<DB>?sslmode=require"
   .venv\Scripts\alembic.exe upgrade head
   .venv\Scripts\python.exe -m data.seed
   .venv\Scripts\python.exe -m data.seed
   ```
   Expected output (both runs):
   ```text
   Seed complete: 120 restaurants, 3000 dishes.
   ```

---

## 2. Backend: Render (recommended) or Railway

The repository includes a production [Dockerfile](./Dockerfile) (Python 3.12-slim, non-root user, runs `alembic upgrade head` on startup, listens on `$PORT`) and a Render Blueprint ([render.yaml](./render.yaml)).

### Option A — Render
1. Push your `main` branch to GitHub.
2. In Render Dashboard → **New + → Blueprint** (or **Web Service → Docker** pointing to `./Dockerfile`).
3. Set Health Check Path to `/health`.
4. Configure the environment variables listed below.

### Option B — Railway
```powershell
railway login
railway init
railway up
# Set env vars via `railway variables set KEY=VALUE` or the Railway dashboard.
```

### Backend Environment Variables (Render / Railway)

| Variable | Example / Value | Required | Notes |
|---|---|---|---|
| `ENVIRONMENT` | `production` | Yes | Returned in `GET /health` |
| `DATABASE_URL` | `postgresql+psycopg://...sslmode=require` | Yes | Secret — from Neon |
| `JWT_SECRET` | `<32+ random chars>` | Yes | Secret — generate via `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `JWT_ALGORITHM` | `HS256` | No | Default `HS256` |
| `JWT_EXPIRE_MINUTES` | `60` | No | Default `60` |
| `GEMINI_API_KEY` | `<your Gemini API key>` | Yes | Secret |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Yes | Use exact API model ID (not display name) |
| `GEMINI_TEMPERATURE` | `0.2` | No | Default `0.2` |
| `MCP_URL` | `https://<YOUR-BACKEND-DOMAIN>/mcp` | Yes | Self-URL for the agent's MCP client |
| `CORS_ORIGINS` | `https://<YOUR-VERCEL-DOMAIN>` | Yes | Exact frontend origin (comma-separated if multiple) |
| `EVAL_ENDPOINTS` | `true` | Yes (hidden evals) | Enables `POST /api/eval/token` for automated/hidden tests; set `false` when not needed |
| `DEV_ENDPOINTS` | `false` | Yes | Keep `false` in production so `/api/dev/orders/{id}/advance` returns `404` |
| `ENABLE_ORDER_SIMULATOR` | `true` | No | Advances active orders every `SIM_STEP_SECONDS` |
| `SIM_STEP_SECONDS` | `20` | No | Default `20` |
| `CONFIRMATION_TTL_SECONDS` | `300` | No | Default `300` (5 min) |
| `HIGH_VALUE_THRESHOLD_PAISE` | `200000` | No | Default `200000` (₹2,000) |
| `DELIVERY_FEE_PAISE` | `4000` | No | Default `4000` (₹40) |
| `TAX_RATE` | `0.05` | No | Default `0.05` (5% GST) |
| `MINUTES_PER_KM` | `4.0` | No | Default `4.0` |
| `MAX_AGENT_TOOL_CALLS` | `8` | No | Default `8` |

---

## 3. Frontend: Vercel (`/genie`)

1. In Vercel Dashboard → **Add New → Project** and import `https://github.com/aditya290606/FoodOrder-AI-Assistant`.
2. Set **Root Directory** to `genie`.
3. Framework preset: **Next.js** (auto-detected).
4. Set environment variable:

| Variable | Value | Required |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `https://<YOUR-BACKEND-DOMAIN>` | Yes |

*(The frontend accepts either `NEXT_PUBLIC_API_URL` or `NEXT_PUBLIC_API_BASE_URL`.)*

5. Deploy, then copy the resulting Vercel URL into the backend's `CORS_ORIGINS` env var and redeploy/restart the backend.

*(Security note: upgrade `next` in `genie/package.json` from `15.2.4` to a patched 15.x release for CVE-2025-66478 before production launch.)*

---

## 4. Verify the Live Deployment & MCP Endpoint

Replace `<BACKEND>` with your deployed URL (e.g. `https://twiggy-genie-api.onrender.com`):

### 4.1 Health check
```bash
curl -sS https://<BACKEND>/health
```
Expected: `{"status":"ok","environment":"production"}`

### 4.2 Get an eval Bearer token (`EVAL_ENDPOINTS=true` required)
```bash
TOKEN=$(curl -sS -X POST https://<BACKEND>/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":400}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['token'])")
```

### 4.3 Call `search_restaurants` against live `/mcp`
```bash
curl -sS -X POST https://<BACKEND>/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H "Accept: application/json, text/event-stream" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_restaurants","arguments":{"city":"Bengaluru","veg_only":true,"limit":2}}}'
```

### 4.4 PowerShell equivalent
```powershell
$tok = (Invoke-RestMethod -Method Post -Uri "https://<BACKEND>/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":400}').token

Invoke-RestMethod -Method Post -Uri "https://<BACKEND>/mcp" `
  -Headers @{ Authorization = "Bearer $tok"; Accept = "application/json, text/event-stream" } `
  -ContentType "application/json" `
  -Body '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_restaurants","arguments":{"city":"Bengaluru","veg_only":true,"limit":2}}}' | ConvertTo-Json -Depth 10
```

### 4.5 Unauthenticated guard check (must return `401`)
```bash
curl -i -sS -X POST https://<BACKEND>/mcp \
  -H "Accept: application/json, text/event-stream" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```
Expected: `HTTP/1.1 401 Unauthorized` with `{"error":{"code":"UNAUTHORIZED",...}}`.

### 4.6 MCP Inspector config
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "streamable-http",
      "url": "https://<BACKEND>/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      }
    }
  }
}
```
