"""MCP Streamable HTTP client used by the Genie agent.

Calls the exact same `/mcp` endpoint (with the user's Bearer JWT) that any
external MCP client uses, logs every tool call with timestamp and latency, and
produces concise human-readable summaries for SSE `tool_result` events.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger("twiggy.agent.mcp")

_MCP_ACCEPT_HEADER = "application/json, text/event-stream"


@dataclass(slots=True)
class MCPToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(slots=True)
class MCPCallResult:
    name: str
    ok: bool
    payload: dict[str, Any]
    summary: str
    timestamp: str
    latency_ms: float
    error_code: str | None = None


def summarize_tool_result(tool_name: str, payload: dict[str, Any]) -> str:
    """Create a concise, non-raw summary suitable for the SSE `tool_result` event."""
    if not payload.get("ok", False):
        err = payload.get("error") or {}
        code = err.get("code", "ERROR")
        msg = err.get("message", "Tool call failed.")
        return f"{tool_name} failed ({code}): {msg[:180]}"

    data = payload.get("data") or {}
    if tool_name == "search_restaurants":
        items = data.get("items") or []
        total = data.get("total", len(items))
        if not items:
            return "No matching open restaurants found."
        top = items[0]
        return (
            f"Found {total} open restaurant(s) (showing {len(items)}); "
            f"top match: {top.get('name', top.get('id'))} ({top.get('rating')}★, ETA {top.get('eta_minutes')} min)."
        )
    if tool_name == "get_menu":
        rest = data.get("restaurant") or {}
        dishes = data.get("dishes") or []
        safe_count = sum(1 for d in dishes if d.get("safe_for_user"))
        return (
            f"Loaded menu for {rest.get('name', rest.get('id', 'restaurant'))}: "
            f"{len(dishes)} dish(es), {safe_count} safe for your profile."
        )
    if tool_name in ("add_to_cart", "view_cart"):
        count = data.get("item_count", 0)
        subtotal = data.get("subtotal_paise", 0) / 100
        rest_name = data.get("restaurant_name")
        if count == 0:
            return "Cart is empty."
        where = f" from {rest_name}" if rest_name else ""
        return f"Cart has {count} item(s){where}, subtotal ₹{subtotal:.2f}."
    if tool_name == "preview_order":
        total = data.get("total_paise", 0) / 100
        eta = data.get("eta_minutes")
        conf_id = data.get("confirmation_id")
        warn = " (over soft budget)" if data.get("budget_exceeded") else ""
        return f"Preview ready: total ₹{total:.2f}, ETA {eta} min, confirmation_id={conf_id}{warn}."
    if tool_name == "place_order":
        return f"Order {data.get('id')} placed (status: {data.get('status')})."
    if tool_name == "track_order":
        return f"Order {data.get('id')} status: {data.get('status')} (ETA {data.get('eta_minutes')} min)."
    if tool_name == "cancel_order":
        return f"Order {data.get('id')} status: {data.get('status')}."
    return f"{tool_name} succeeded."


def _extract_mcp_payload(rpc_json: dict[str, Any]) -> dict[str, Any]:
    if "error" in rpc_json:
        err = rpc_json["error"]
        return {
            "ok": False,
            "data": None,
            "error": {
                "code": "INVALID_INPUT",
                "message": str(err.get("message", "Invalid MCP request.")),
            },
        }
    result = rpc_json.get("result") or {}
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    content = result.get("content") or []
    if content:
        text = content[0].get("text", "")
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {
                "ok": not result.get("isError", False),
                "data": None,
                "error": {"code": "INVALID_INPUT", "message": text[:200]}
                if result.get("isError")
                else None,
            }
    return {"ok": False, "data": None, "error": {"code": "EMPTY_RESPONSE", "message": "Empty MCP response."}}


class MCPHttpClient:
    """Async Streamable HTTP MCP client scoped to one user's Bearer JWT."""

    def __init__(
        self,
        url: str,
        bearer_token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.url = url
        self.bearer_token = bearer_token
        self.transport = transport
        self.timeout = timeout
        self._req_id = 0

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": _MCP_ACCEPT_HEADER,
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.bearer_token}",
        }

    async def list_tools(self) -> list[MCPToolSpec]:
        payload = {"jsonrpc": "2.0", "id": self._next_id(), "method": "tools/list"}
        async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout) as client:
            resp = await client.post(self.url, headers=self._headers(), json=payload)
            resp.raise_for_status()
            tools_raw = resp.json().get("result", {}).get("tools", [])
        return [
            MCPToolSpec(
                name=t["name"],
                description=t.get("description", ""),
                input_schema=t.get("inputSchema") or {"type": "object", "properties": {}},
            )
            for t in tools_raw
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPCallResult:
        started_ts = datetime.now(timezone.utc).isoformat()
        t0 = time.perf_counter()
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout) as client:
                resp = await client.post(self.url, headers=self._headers(), json=payload)
                resp.raise_for_status()
                rpc_json = resp.json()
            parsed = _extract_mcp_payload(rpc_json)
        except httpx.HTTPStatusError as exc:
            parsed = {
                "ok": False,
                "data": None,
                "error": {
                    "code": f"HTTP_{exc.response.status_code}",
                    "message": f"MCP server returned HTTP {exc.response.status_code}.",
                },
            }
        except Exception as exc:
            parsed = {
                "ok": False,
                "data": None,
                "error": {"code": "MCP_ERROR", "message": f"MCP call failed: {type(exc).__name__}."},
            }

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        ok = bool(parsed.get("ok", False))
        error_code = (parsed.get("error") or {}).get("code") if not ok else None
        summary = summarize_tool_result(name, parsed)

        logger.info(
            "mcp_tool_call timestamp=%s tool=%s ok=%s error_code=%s latency_ms=%.2f",
            started_ts,
            name,
            ok,
            error_code,
            latency_ms,
        )
        return MCPCallResult(
            name=name,
            ok=ok,
            payload=parsed,
            summary=summary,
            timestamp=started_ts,
            latency_ms=latency_ms,
            error_code=error_code,
        )
