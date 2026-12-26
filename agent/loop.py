"""Gemini tool-calling agent loop (google-genai SDK) with code-enforced guardrails.

Connects to the Twiggy Genie MCP server as a real client via `MCPHttpClient`.
Enforces in code (never only in prompts):
  - At most `max_tool_calls` (default 8) tool executions per user message.
  - `place_order` is blocked unless the UI supplied a `confirmation_id` AND
    the user confirmed in their latest message (or explicit UI confirm flag).
  - System prompt is loaded strictly from `agent/prompts/system.md`; catalog
    text is never concatenated into system instructions.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from agent.clarification import (
    AgentDecisionState,
    should_ask_clarifying_question,
    user_confirmed_in_message,
)
from agent.mcp_client import MCPHttpClient, MCPToolSpec
from backend.config import Settings, get_settings

logger = logging.getLogger("twiggy.agent.loop")

SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "system.md"
DEFAULT_MAX_TOOL_CALLS = 8


@dataclass(slots=True)
class ToolCallRequest:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LLMTurnResult:
    """Normalized response from one Gemini (or mocked LLM) turn."""

    text: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    prompt_tokens: int = 0
    output_tokens: int = 0
    raw_content: Any = None


@dataclass(slots=True)
class AgentSSEEvent:
    """Structured SSE event yielded by `run_agent_stream`."""

    event: str  # "text" | "tool_call" | "tool_result"
    data: dict[str, Any]

    def to_sse(self) -> str:
        return f"event: {self.event}\ndata: {json.dumps(self.data, ensure_ascii=False)}\n\n"


LLMStepFn = Callable[
    [str, list[dict[str, Any]], list[MCPToolSpec], list[dict[str, Any]]],
    Awaitable[LLMTurnResult],
]


def load_system_prompt() -> str:
    """Load the static system prompt from `agent/prompts/system.md`."""
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()


def _sanitize_schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert an MCP JSON Schema dict into a Gemini-compatible subset."""
    allowed_keys = {
        "type",
        "description",
        "enum",
        "properties",
        "required",
        "items",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
    }
    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        non_null = [s for s in schema["anyOf"] if isinstance(s, dict) and s.get("type") != "null"]
        merged = dict(non_null[0]) if non_null else {"type": "string"}
        if "description" in schema and "description" not in merged:
            merged["description"] = schema["description"]
        return _sanitize_schema_for_gemini(merged)

    cleaned: dict[str, Any] = {}
    for k, v in schema.items():
        if k not in allowed_keys:
            continue
        if k == "properties" and isinstance(v, dict):
            cleaned[k] = {
                pk: _sanitize_schema_for_gemini(pv)
                for pk, pv in v.items()
                if isinstance(pv, dict)
            }
        elif k == "items" and isinstance(v, dict):
            cleaned[k] = _sanitize_schema_for_gemini(v)
        else:
            cleaned[k] = v
    return cleaned


def _mcp_tools_to_gemini_tool(tools: list[MCPToolSpec]) -> types.Tool:
    declarations = [
        types.FunctionDeclaration(
            name=t.name,
            description=t.description,
            parameters=types.Schema.model_validate(_sanitize_schema_for_gemini(t.input_schema)),
        )
        for t in tools
    ]
    return types.Tool(function_declarations=declarations)


def _build_gemini_contents(
    history: list[dict[str, Any]],
    transcript: list[dict[str, Any]],
) -> list[types.Content]:
    contents: list[types.Content] = []
    for msg in history:
        role = "model" if msg.get("role") == "assistant" else "user"
        text = str(msg.get("content", "")).strip()
        if text:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))

    pending_fn_responses: list[types.Part] = []

    def _flush_fn_responses() -> None:
        if pending_fn_responses:
            contents.append(types.Content(role="user", parts=list(pending_fn_responses)))
            pending_fn_responses.clear()

    for entry in transcript:
        kind = entry["kind"]
        if kind == "tool_response":
            pending_fn_responses.append(
                types.Part.from_function_response(
                    name=entry["name"],
                    response=entry["response"],
                )
            )
            continue

        _flush_fn_responses()
        if kind == "user":
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=entry["text"])]))
        elif kind == "raw_model_content":
            contents.append(entry["content"])
        elif kind == "model_tool_calls":
            parts = [
                types.Part.from_function_call(name=tc["name"], args=tc["args"])
                for tc in entry["calls"]
            ]
            contents.append(types.Content(role="model", parts=parts))

    _flush_fn_responses()
    return contents


def _make_gemini_step_fn(settings: Settings) -> LLMStepFn:
    api_key = settings.gemini_api_key.strip()
    model_name = settings.gemini_model.strip()
    if not api_key or not model_name:
        raise RuntimeError("GEMINI_API_KEY and GEMINI_MODEL must be set in environment/.env.")

    client = genai.Client(api_key=api_key)

    async def _step(
        system_prompt: str,
        history: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        transcript: list[dict[str, Any]],
    ) -> LLMTurnResult:
        contents = _build_gemini_contents(history, transcript)
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[_mcp_tools_to_gemini_tool(tools)],
            temperature=settings.gemini_temperature,
        )
        response = await client.aio.models.generate_content(
            model=model_name,
            contents=contents,
            config=config,
        )
        text_parts: list[str] = []
        tool_calls: list[ToolCallRequest] = []
        raw_content: Any = None
        for candidate in (response.candidates or []):
            content = getattr(candidate, "content", None)
            if not content or not content.parts:
                continue
            if raw_content is None:
                raw_content = content
            for part in content.parts:
                if getattr(part, "text", None):
                    text_parts.append(part.text)
                fc = getattr(part, "function_call", None)
                if fc is not None:
                    args = dict(fc.args) if fc.args else {}
                    tool_calls.append(ToolCallRequest(name=fc.name, arguments=args))
        usage = getattr(response, "usage_metadata", None)
        prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        return LLMTurnResult(
            text="".join(text_parts),
            tool_calls=tool_calls,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            raw_content=raw_content,
        )

    return _step


def _chunk_text(text: str, chunk_size: int = 32) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


async def run_agent_stream(
    *,
    user_message: str,
    mcp_client: MCPHttpClient,
    history: list[dict[str, Any]] | None = None,
    ui_confirmation_id: str | None = None,
    user_confirmed: bool = False,
    settings: Settings | None = None,
    llm_step: LLMStepFn | None = None,
    max_tool_calls: int | None = None,
    usage_accumulator: dict[str, int] | None = None,
) -> AsyncIterator[AgentSSEEvent]:
    """Run one agent turn against the MCP server and yield SSE events.

    Emits strictly three event types:
      - `text`:        {"token": "..."}
      - `tool_call`:   {"name": ..., "arguments": ..., "status": ..., "timestamp": ..., "latency_ms": ...}
      - `tool_result`: {"name": ..., "ok": ..., "summary": ..., "timestamp": ..., "latency_ms": ...}
    """
    cfg = settings or get_settings()
    limit = max_tool_calls if max_tool_calls is not None else cfg.max_agent_tool_calls
    if limit <= 0:
        limit = DEFAULT_MAX_TOOL_CALLS

    prior_history = list(history or [])

    # Explicit code-level ask-vs-act check when there is no prior conversation context
    if not prior_history and not ui_confirmation_id:
        clarify = should_ask_clarifying_question(
            AgentDecisionState(
                user_message=user_message,
                has_restaurant_context=False,
                has_cart_items=False,
            )
        )
        if clarify.should_ask and clarify.question:
            for chunk in _chunk_text(clarify.question):
                yield AgentSSEEvent(event="text", data={"token": chunk})
            return

    # Load static system prompt (never polluted with restaurant/dish text).
    system_prompt = load_system_prompt()
    tools = await mcp_client.list_tools()

    try:
        step_fn = llm_step or _make_gemini_step_fn(cfg)
    except RuntimeError as exc:
        for chunk in _chunk_text(f"Agent configuration error: {exc}"):
            yield AgentSSEEvent(event="text", data={"token": chunk})
        return

    confirmed_this_turn = bool(user_confirmed) or user_confirmed_in_message(user_message)
    clean_ui_conf_id = ui_confirmation_id.strip() if ui_confirmation_id and ui_confirmation_id.strip() else None

    transcript: list[dict[str, Any]] = [{"kind": "user", "text": user_message}]
    tool_calls_used = 0
    max_rounds = limit + 2

    for _round in range(max_rounds):
        turn = await step_fn(system_prompt, prior_history, tools, transcript)
        if usage_accumulator is not None:
            usage_accumulator["prompt_tokens"] = usage_accumulator.get("prompt_tokens", 0) + int(turn.prompt_tokens)
            usage_accumulator["output_tokens"] = usage_accumulator.get("output_tokens", 0) + int(turn.output_tokens)

        if turn.text and not turn.tool_calls:
            for chunk in _chunk_text(turn.text):
                yield AgentSSEEvent(event="text", data={"token": chunk})
            return

        if turn.text:
            for chunk in _chunk_text(turn.text):
                yield AgentSSEEvent(event="text", data={"token": chunk})

        if not turn.tool_calls:
            return

        executed_call_records: list[dict[str, Any]] = []
        pending_responses: list[dict[str, Any]] = []

        for req in turn.tool_calls:
            # Hard tool-call budget guard (default: 8 per user message).
            if tool_calls_used >= limit:
                now_ts = datetime.now(timezone.utc).isoformat()
                logger.warning(
                    "agent_tool_limit_reached timestamp=%s limit=%d blocked_tool=%s",
                    now_ts,
                    limit,
                    req.name,
                )
                stop_msg = (
                    f"I stopped after reaching the limit of {limit} tool calls for this message. "
                    "Please let me know how you'd like to proceed."
                )
                for chunk in _chunk_text(stop_msg):
                    yield AgentSSEEvent(event="text", data={"token": chunk})
                return

            call_args = dict(req.arguments or {})
            started_ts = datetime.now(timezone.utc).isoformat()

            # Hard code-enforced confirmation gate for `place_order`.
            if req.name == "place_order":
                if not clean_ui_conf_id or not confirmed_this_turn:
                    reason = (
                        "Blocked place_order: requires both explicit user confirmation in the "
                        "latest message and a confirmation_id supplied by the UI. Call preview_order "
                        "and ask the user to confirm first."
                    )
                    logger.warning(
                        "agent_place_order_blocked timestamp=%s has_ui_conf_id=%s user_confirmed=%s",
                        started_ts,
                        bool(clean_ui_conf_id),
                        confirmed_this_turn,
                    )
                    tool_calls_used += 1
                    yield AgentSSEEvent(
                        event="tool_call",
                        data={
                            "name": req.name,
                            "arguments": call_args,
                            "status": "blocked",
                            "timestamp": started_ts,
                            "latency_ms": 0.0,
                        },
                    )
                    yield AgentSSEEvent(
                        event="tool_result",
                        data={
                            "name": req.name,
                            "ok": False,
                            "summary": "Blocked: explicit user confirmation and UI confirmation_id are required before placing an order.",
                            "timestamp": started_ts,
                            "latency_ms": 0.0,
                        },
                    )
                    executed_call_records.append({"name": req.name, "args": call_args})
                    pending_responses.append(
                        {
                            "name": req.name,
                            "response": {
                                "ok": False,
                                "error": {
                                    "code": "CONFIRMATION_REQUIRED",
                                    "message": reason,
                                },
                            },
                        }
                    )
                    continue

                # Force the confirmation_id to the exact UI-supplied ID so the LLM
                # cannot substitute a different or injected confirmation id.
                call_args = {"confirmation_id": clean_ui_conf_id}

            yield AgentSSEEvent(
                event="tool_call",
                data={
                    "name": req.name,
                    "arguments": call_args,
                    "status": "started",
                    "timestamp": started_ts,
                    "latency_ms": 0.0,
                },
            )

            result = await mcp_client.call_tool(req.name, call_args)
            tool_calls_used += 1

            yield AgentSSEEvent(
                event="tool_call",
                data={
                    "name": req.name,
                    "arguments": call_args,
                    "status": "completed" if result.ok else "error",
                    "timestamp": result.timestamp,
                    "latency_ms": result.latency_ms,
                },
            )
            tool_result_data: dict[str, Any] = {
                "name": req.name,
                "ok": result.ok,
                "summary": result.summary,
                "timestamp": result.timestamp,
                "latency_ms": result.latency_ms,
            }
            if req.name == "search_restaurants" and result.ok and result.payload.get("data"):
                s = result.payload["data"]
                tool_result_data["restaurants"] = [
                    {
                        "id": r.get("id"),
                        "name": r.get("name"),
                        "city": r.get("city"),
                        "cuisine": r.get("cuisine"),
                        "rating": r.get("rating"),
                        "eta_minutes": r.get("eta_minutes"),
                        "min_dish_price": r.get("min_dish_price"),
                        "distance_km": r.get("distance_km"),
                        "price_band": r.get("price_band"),
                    }
                    for r in (s.get("items") or [])[:8]
                ]
            if req.name == "get_menu" and result.ok and result.payload.get("data"):
                m = result.payload["data"]
                rest = m.get("restaurant") or {}
                tool_result_data["menu"] = {
                    "restaurant_id": rest.get("id"),
                    "restaurant_name": rest.get("name"),
                    "cuisine": rest.get("cuisine"),
                    "city": rest.get("city"),
                    "rating": rest.get("rating"),
                    "eta_minutes": rest.get("eta_minutes"),
                    "dishes": [
                        {
                            "id": d.get("id"),
                            "restaurant_id": d.get("restaurant_id"),
                            "name": d.get("name"),
                            "veg_type": d.get("veg_type"),
                            "jain_friendly": bool(d.get("jain_friendly", False)),
                            "spice_level": d.get("spice_level", 0),
                            "allergens": list(d.get("allergens") or []),
                            "price": d.get("price"),
                            "price_paise": d.get("price_paise"),
                            "prep_minutes": d.get("prep_minutes"),
                            "rating": d.get("rating"),
                            "safe_for_user": bool(d.get("safe_for_user", False)),
                            "unsafe_reasons": list(d.get("unsafe_reasons") or []),
                        }
                        for d in (m.get("dishes") or [])[:16]
                    ],
                }
            if req.name == "preview_order" and result.ok and result.payload.get("data"):
                p = result.payload["data"]
                tool_result_data["preview"] = {
                    "confirmation_id": p.get("confirmation_id"),
                    "restaurant_name": p.get("restaurant_name"),
                    "items": [
                        {
                            "dish_id": item.get("dish_id"),
                            "name": item.get("name"),
                            "quantity": item.get("quantity"),
                            "line_total_paise": item.get("line_total_paise"),
                        }
                        for item in (p.get("items") or [])
                    ],
                    "subtotal_paise": p.get("subtotal_paise"),
                    "tax_paise": p.get("tax_paise"),
                    "delivery_fee_paise": p.get("delivery_fee_paise"),
                    "total_paise": p.get("total_paise"),
                    "eta_minutes": p.get("eta_minutes"),
                    "expires_at": p.get("expires_at"),
                    "budget_exceeded": bool(p.get("budget_exceeded", False)),
                    "warnings": list(p.get("warnings") or []),
                }
            yield AgentSSEEvent(event="tool_result", data=tool_result_data)
            executed_call_records.append({"name": req.name, "args": call_args})
            pending_responses.append({"name": req.name, "response": result.payload})

        if turn.raw_content is not None:
            transcript.append({"kind": "raw_model_content", "content": turn.raw_content})
        else:
            transcript.append({"kind": "model_tool_calls", "calls": executed_call_records})
        for resp in pending_responses:
            transcript.append({"kind": "tool_response", "name": resp["name"], "response": resp["response"]})
