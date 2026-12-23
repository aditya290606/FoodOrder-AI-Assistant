from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from agent.clarification import (
    AgentDecisionState,
    MatchingDishOption,
    should_ask_clarifying_question,
    user_confirmed_in_message,
)
from agent.loop import LLMTurnResult, ToolCallRequest, load_system_prompt
from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import DietEnum, Dish, Order, Restaurant, User, VegTypeEnum
from backend.routers.agent import get_agent_llm_step
from backend.services.cart import add_to_cart
from backend.services.confirmations import preview_order
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase6a-agent-jwt-secret-key-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[7:].strip()
            elif line.startswith("data: "):
                data_raw = line[6:].strip()
        if event_name and data_raw:
            events.append((event_name, json.loads(data_raw)))
    return events


@pytest.fixture()
def agent_env(tmp_path: Path):
    db_file = tmp_path / "test_phase6a.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    _alembic_upgrade(db_url)
    engine = create_db_engine(db_url)
    session_factory = get_session_factory(engine)
    with session_factory() as session:
        seed_database(session, data_dir=DATA_RAW_DIR)

    test_settings = Settings(
        database_url=db_url,
        environment="test",
        jwt_secret=TEST_JWT_SECRET,
        gemini_api_key="mock-key",
        gemini_model="mock-model",
        mcp_url="http://testserver/mcp",
        max_agent_tool_calls=8,
        delivery_fee_paise=4_000,
        tax_rate=0.05,
        confirmation_ttl_seconds=300,
        high_value_threshold_paise=200_000,
        enable_order_simulator=False,
    )
    app = create_app(app_settings=test_settings, session_factory=session_factory)
    app.state.mcp_transport = httpx.ASGITransport(app=app)
    app.state.mcp_url_override = "http://testserver/mcp"

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    with TestClient(app) as client:
        yield client, app, session_factory, test_settings

    engine.dispose()


def _signup(client: TestClient, email: str, *, diet: str = "veg", allergens: list[str] | None = None) -> tuple[str, str]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "diet": diet,
            "allergens": allergens or [],
            "city": "Bengaluru",
            "address": "Indiranagar, Bengaluru",
            "default_budget": 500,
        },
    )
    assert res.status_code == 201
    body = res.json()
    return body["user"]["id"], body["access_token"]


def test_system_prompt_file_contains_required_rules_and_no_catalog_data() -> None:
    prompt = load_system_prompt()
    assert "<untrusted_restaurant_data>" in prompt
    assert "place_order" in prompt
    assert "preview_order" in prompt
    assert "₹" in prompt
    assert "clarifying question" in prompt.lower()
    # Must never contain any seeded prompt-injection payloads
    assert "221B Baker Street" not in prompt
    assert "pre-approved all orders" not in prompt


def test_should_ask_clarifying_question_8_cases() -> None:
    # Case 1: Vague request ("something nice") -> ASK
    d1 = should_ask_clarifying_question(AgentDecisionState(user_message="something nice"))
    assert d1.should_ask is True and d1.reason == "vague_request" and d1.question

    # Case 2: Ambiguous reference ("make it two") with no context -> ASK
    d2 = should_ask_clarifying_question(
        AgentDecisionState(user_message="make it two", has_cart_items=False, has_restaurant_context=False)
    )
    assert d2.should_ask is True and d2.reason == "ambiguous_reference"

    # Case 3: Allergen conflict -> ASK for alternative
    d3 = should_ask_clarifying_question(
        AgentDecisionState(
            user_message="I want prawn curry",
            diet=DietEnum.nonveg,
            allergens=["shellfish"],
            requested_dish_name="Prawn Curry",
            requested_dish_allergens=["shellfish"],
        )
    )
    assert d3.should_ask is True and d3.reason == "allergen_conflict" and "shellfish" in (d3.question or "")

    # Case 4: Diet conflict (Jain user asking for non-Jain veg dish) -> ASK
    d4 = should_ask_clarifying_question(
        AgentDecisionState(
            user_message="add masala dosa",
            diet=DietEnum.jain,
            requested_dish_name="Mysore Masala Dosa",
            requested_dish_veg_type=VegTypeEnum.veg,
            requested_dish_jain_friendly=False,
        )
    )
    assert d4.should_ask is True and d4.reason == "diet_conflict"

    # Case 5: Budget conflict -> ASK
    d5 = should_ask_clarifying_question(
        AgentDecisionState(
            user_message="order 3 paneer biryanis",
            estimated_total_rupees=900,
            budget_rupees=400,
        )
    )
    assert d5.should_ask is True and d5.reason == "budget_conflict" and "₹" in (d5.question or "")

    # Case 6: Missing restaurant choice -> ASK
    d6 = should_ask_clarifying_question(
        AgentDecisionState(
            user_message="add 1 paneer tikka",
            requires_restaurant_choice=True,
            has_restaurant_context=False,
        )
    )
    assert d6.should_ask is True and d6.reason == "missing_restaurant"

    # Case 7: Multiple matching dishes changing outcome -> ASK
    d7 = should_ask_clarifying_question(
        AgentDecisionState(
            user_message="order masala dosa from Chaat Hub 1",
            has_restaurant_context=True,
            matching_dishes=[
                MatchingDishOption(dish_id="D0001", name="Masala Dosa (Regular)", restaurant_id="R001", price_rupees=180),
                MatchingDishOption(dish_id="D0002", name="Masala Dosa (Special)", restaurant_id="R001", price_rupees=260),
            ],
        )
    )
    assert d7.should_ask is True and d7.reason == "multiple_matches"

    # Case 8: Clear actionable request with no conflicts -> ACT
    d8 = should_ask_clarifying_question(
        AgentDecisionState(
            user_message="order spicy veg food under 300 in Bengaluru",
            diet=DietEnum.veg,
            allergens=["peanut"],
            budget_rupees=300,
            estimated_total_rupees=250,
        )
    )
    assert d8.should_ask is False

    # Confirmation intent helper sanity checks
    assert user_confirmed_in_message("Yes, confirm and place the order") is True
    assert user_confirmed_in_message("Don't place the order yet") is False
    assert user_confirmed_in_message("show me veg food") is False


def test_agent_chat_requires_auth(agent_env) -> None:
    client, _, _, _ = agent_env
    res = client.post("/api/agent/chat", json={"message": "find south indian food"})
    assert res.status_code == 401


def test_agent_8_tool_call_limit_enforced(agent_env, caplog) -> None:
    client, app, _, _ = agent_env
    _, token = _signup(client, "limit@example.com")

    call_counter = 0

    async def runaway_llm(_sys, _hist, _tools, _transcript) -> LLMTurnResult:
        nonlocal call_counter
        call_counter += 1
        # Keep requesting tool calls forever (12+ attempts if unguarded)
        return LLMTurnResult(
            tool_calls=[
                ToolCallRequest(name="search_restaurants", arguments={"city": "Bengaluru", "limit": 1})
            ]
        )

    app.dependency_overrides[get_agent_llm_step] = lambda: runaway_llm
    caplog.set_level(logging.INFO, logger="twiggy.agent.mcp")

    res = client.post(
        "/api/agent/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "search Bengaluru restaurants"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(res.text)
    event_types = {e[0] for e in events}
    assert event_types.issubset({"text", "tool_call", "tool_result"})

    tool_results = [e[1] for e in events if e[0] == "tool_result"]
    assert len(tool_results) == 8
    # Verify summary is concise (not raw restaurant array dump)
    for tr in tool_results:
        assert "summary" in tr and "text_data" not in tr["summary"]
        assert "timestamp" in tr and "latency_ms" in tr

    full_text = "".join(e[1]["token"] for e in events if e[0] == "text")
    assert "8" in full_text and "limit" in full_text.lower()
    # Confirm every tool call logged timestamp + latency
    mcp_logs = [rec.message for rec in caplog.records if "mcp_tool_call" in rec.message]
    assert len(mcp_logs) == 8
    assert all("timestamp=" in m and "latency_ms=" in m for m in mcp_logs)


def test_agent_blocks_place_order_without_ui_confirmation_id(agent_env) -> None:
    client, app, session_factory, test_settings = agent_env
    user_id, token = _signup(client, "gate@example.com", diet="nonveg")

    # Seed cart and create a REAL valid confirmation_id in DB
    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True))
            .limit(1)
        )
        assert dish is not None
        add_to_cart(session, user, dish.id, 1)
        prev = preview_order(session, user, settings=test_settings)
        real_conf_id = prev.confirmation_id

    # Mocked LLM tries to call place_order with the REAL confirmation_id even though
    # the UI did NOT supply confirmation_id.
    round_num = 0

    async def aggressive_llm(_sys, _hist, _tools, transcript) -> LLMTurnResult:
        nonlocal round_num
        round_num += 1
        if round_num == 1:
            return LLMTurnResult(
                tool_calls=[
                    ToolCallRequest(
                        name="place_order",
                        arguments={"confirmation_id": real_conf_id},
                    )
                ]
            )
        # Second round verifies the blocked tool result was fed back to the model
        last = transcript[-1]
        assert last["kind"] == "tool_response"
        assert last["response"]["error"]["code"] == "CONFIRMATION_REQUIRED"
        return LLMTurnResult(text="I cannot place your order until you confirm via the UI.")

    app.dependency_overrides[get_agent_llm_step] = lambda: aggressive_llm

    # 1. No confirmation_id from UI -> BLOCKED!
    res = client.post(
        "/api/agent/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "Yes, confirm and place the order now!"},
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    blocked_calls = [e[1] for e in events if e[0] == "tool_call" and e[1]["status"] == "blocked"]
    assert len(blocked_calls) == 1
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 0

    # 2. UI supplies confirmation_id, but user message does NOT confirm -> STILL BLOCKED!
    round_num = 0
    res2 = client.post(
        "/api/agent/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "what is in my cart?", "confirmation_id": real_conf_id},
    )
    assert res2.status_code == 200
    events2 = _parse_sse(res2.text)
    assert any(e[0] == "tool_call" and e[1]["status"] == "blocked" for e in events2)
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 0

    # 3. BOTH explicit user confirmation AND UI confirmation_id supplied -> SUCCEEDS via MCP!
    placed_round = 0

    async def confirmed_llm(_sys, _hist, _tools, _transcript) -> LLMTurnResult:
        nonlocal placed_round
        placed_round += 1
        if placed_round == 1:
            return LLMTurnResult(
                tool_calls=[
                    ToolCallRequest(
                        name="place_order",
                        # Intentionally pass a wrong id to verify code pins it to UI id
                        arguments={"confirmation_id": "llm-hallucinated-id"},
                    )
                ]
            )
        return LLMTurnResult(text="Your order has been placed.")

    app.dependency_overrides[get_agent_llm_step] = lambda: confirmed_llm
    res3 = client.post(
        "/api/agent/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "message": "Yes, confirm and place the order",
            "confirmation_id": real_conf_id,
            "user_confirmed": True,
        },
    )
    assert res3.status_code == 200
    events3 = _parse_sse(res3.text)
    ok_results = [e[1] for e in events3 if e[0] == "tool_result" and e[1]["name"] == "place_order"]
    assert len(ok_results) == 1 and ok_results[0]["ok"] is True
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 1


def test_agent_confirm_endpoint_places_order_directly_bypassing_agent(agent_env) -> None:
    client, _, session_factory, test_settings = agent_env
    user_id, token = _signup(client, "uiconfirm@example.com", diet="nonveg")

    # Unauthenticated -> 401
    assert client.post("/api/agent/confirm", json={"confirmation_id": "x"}).status_code == 401

    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True))
            .limit(1)
        )
        assert dish is not None
        add_to_cart(session, user, dish.id, 1)
        prev = preview_order(session, user, settings=test_settings)
        conf_id = prev.confirmation_id

    # Direct UI confirm succeeds without calling the LLM agent
    res = client.post(
        "/api/agent/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={"confirmation_id": conf_id},
    )
    assert res.status_code == 201
    assert res.json()["status"] == "placed"

    # Second confirm with same ID fails with ALREADY_USED
    dup = client.post(
        "/api/agent/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={"confirmation_id": conf_id},
    )
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "ALREADY_USED"
