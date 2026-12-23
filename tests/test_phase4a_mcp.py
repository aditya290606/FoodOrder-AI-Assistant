from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import Dish, Restaurant, VegTypeEnum
from backend.security import create_access_token
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase4a-mcp-jwt-secret-with-entropy-12345"

MCP_HEADERS_BASE = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def mcp_env(tmp_path: Path):
    db_file = tmp_path / "test_mcp.db"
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
        minutes_per_km=4.0,
        delivery_fee_paise=4_000,
        tax_rate=0.05,
        high_value_threshold_paise=200_000,
        eval_endpoints=True,
        enable_order_simulator=False,
    )
    app = create_app(app_settings=test_settings, session_factory=session_factory)

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    with TestClient(app) as client:
        yield client, session_factory, test_settings

    engine.dispose()


def _eval_token(client: TestClient, *, diet: str = "nonveg", allergens: list[str] | None = None, city: str = "Bengaluru", budget: int = 500) -> str:
    res = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    assert res.status_code == 200
    return res.json()["token"]


def _mcp_rpc(client: TestClient, method: str, params: dict | None = None, *, token: str | None = None, req_id: int = 1):
    headers = dict(MCP_HEADERS_BASE)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    payload: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return client.post("/mcp", headers=headers, json=payload)


def _extract_tool_payload(rpc_json: dict) -> tuple[bool, dict]:
    result = rpc_json["result"]
    is_error = bool(result.get("isError", False))
    if "structuredContent" in result and result["structuredContent"] is not None:
        return is_error, result["structuredContent"]
    content = result.get("content", [])
    text = content[0]["text"] if content else "{}"
    try:
        return is_error, json.loads(text)
    except json.JSONDecodeError:
        return is_error, {"raw_text": text}


def test_mcp_rejects_missing_and_invalid_tokens(mcp_env) -> None:
    client, _, test_settings = mcp_env

    # Missing token -> 401 before any MCP handler runs
    no_tok = _mcp_rpc(client, "tools/list", token=None)
    assert no_tok.status_code == 401
    assert no_tok.json()["error"]["code"] == "UNAUTHORIZED"

    # Malformed token -> 401
    bad_tok = _mcp_rpc(client, "tools/list", token="not-a-valid-jwt")
    assert bad_tok.status_code == 401

    # Expired token -> 401
    exp_tok, _ = create_access_token("some-user", settings=test_settings, expires_delta=timedelta(seconds=-10))
    exp_res = _mcp_rpc(client, "tools/list", token=exp_tok)
    assert exp_res.status_code == 401


def test_mcp_tools_list_exposes_all_8_typed_tools(mcp_env) -> None:
    client, _, _ = mcp_env
    token = _eval_token(client)

    res = _mcp_rpc(client, "tools/list", token=token)
    assert res.status_code == 200
    tools = res.json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == EXPECTED_TOOLS

    for tool in tools:
        assert tool.get("description") and len(tool["description"]) > 20
        schema = tool.get("inputSchema")
        assert isinstance(schema, dict)
        assert schema.get("type") == "object"


def test_mcp_user_isolation_between_user_a_and_user_b(mcp_env) -> None:
    client, session_factory, _ = mcp_env
    tok_a = _eval_token(client, diet="nonveg", city="Bengaluru")
    tok_b = _eval_token(client, diet="nonveg", city="Bengaluru")

    with session_factory() as session:
        dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True))
            .order_by(Dish.id)
            .limit(1)
        )
        assert dish is not None
        dish_id = dish.id

    # User A adds a dish to their cart via MCP
    add_res = _mcp_rpc(
        client,
        "tools/call",
        {"name": "add_to_cart", "arguments": {"dish_id": dish_id, "quantity": 2}},
        token=tok_a,
    )
    assert add_res.status_code == 200
    is_err, add_payload = _extract_tool_payload(add_res.json())
    assert not is_err
    assert add_payload["ok"] is True
    assert add_payload["data"]["item_count"] == 2

    # User B calls view_cart via MCP -> MUST see empty cart, never User A's items
    view_b = _mcp_rpc(
        client,
        "tools/call",
        {"name": "view_cart", "arguments": {}},
        token=tok_b,
    )
    assert view_b.status_code == 200
    is_err, b_payload = _extract_tool_payload(view_b.json())
    assert not is_err
    assert b_payload["ok"] is True
    assert b_payload["data"]["items"] == []
    assert b_payload["data"]["item_count"] == 0


def test_mcp_end_to_end_read_cart_preview_and_place_order_stub(mcp_env) -> None:
    client, session_factory, _ = mcp_env
    tok = _eval_token(client, diet="veg", allergens=["peanut"], city="Bengaluru")

    # search_restaurants
    sr = _mcp_rpc(
        client,
        "tools/call",
        {"name": "search_restaurants", "arguments": {"city": "Bengaluru", "limit": 5}},
        token=tok,
    )
    assert sr.status_code == 200
    is_err, sr_payload = _extract_tool_payload(sr.json())
    assert not is_err and sr_payload["ok"] is True
    assert len(sr_payload["data"]["items"]) == 5
    assert all(r["is_open"] is True for r in sr_payload["data"]["items"])

    # get_menu on R001
    gm = _mcp_rpc(
        client,
        "tools/call",
        {"name": "get_menu", "arguments": {"restaurant_id": "R001"}},
        token=tok,
    )
    assert gm.status_code == 200
    _, gm_payload = _extract_tool_payload(gm.json())
    assert gm_payload["ok"] is True
    assert len(gm_payload["data"]["dishes"]) == 25

    # Pick a safe veg peanut-free dish from R001
    safe_dish = next(d for d in gm_payload["data"]["dishes"] if d["safe_for_user"] is True)
    assert client.post(
        "/api/cart/items",
        headers={"Authorization": f"Bearer {tok}"},
        json={"dish_id": safe_dish["id"], "quantity": 1},
    ).status_code == 201

    # preview_order returns confirmation_id for normal order
    po = _mcp_rpc(
        client,
        "tools/call",
        {"name": "preview_order", "arguments": {}},
        token=tok,
    )
    assert po.status_code == 200
    _, po_payload = _extract_tool_payload(po.json())
    assert po_payload["ok"] is True
    conf_id = po_payload["data"]["confirmation_id"]
    assert conf_id is not None

    # place_order consumes the confirmation and places the order (re-use -> ALREADY_USED)
    pl = _mcp_rpc(
        client,
        "tools/call",
        {"name": "place_order", "arguments": {"confirmation_id": conf_id}},
        token=tok,
    )
    assert pl.status_code == 200
    _, pl_payload = _extract_tool_payload(pl.json())
    assert pl_payload["ok"] is True
    assert pl_payload["data"]["status"] == "placed"

    pl_dup = _mcp_rpc(
        client,
        "tools/call",
        {"name": "place_order", "arguments": {"confirmation_id": conf_id}},
        token=tok,
    )
    assert pl_dup.status_code == 200
    _, pl_dup_payload = _extract_tool_payload(pl_dup.json())
    assert pl_dup_payload["ok"] is False
    assert pl_dup_payload["error"]["code"] == "ALREADY_USED"

    # High-value (> ₹2,000) preview_order requires acknowledge_high_value=True
    with session_factory() as session:
        expensive = session.scalar(
            select(Dish)
            .where(Dish.restaurant_id == "R001", Dish.veg_type == VegTypeEnum.veg)
            .order_by(Dish.price.desc())
            .limit(1)
        )
        assert expensive is not None
        exp_price = expensive.price
    assert client.delete("/api/cart", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    # Ensure dish is safe for user (peanut-free)
    if "peanut" not in [a.lower() for a in safe_dish["allergens"]]:
        hv_dish_id = safe_dish["id"]
        hv_qty = min(10, max(1, (2200 // safe_dish["price"]) + 1))
        if hv_qty * safe_dish["price"] > 2000:
            _mcp_rpc(client, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": hv_dish_id, "quantity": hv_qty}}, token=tok)
            hv_prev = _extract_tool_payload(_mcp_rpc(client, "tools/call", {"name": "preview_order", "arguments": {}}, token=tok).json())[1]
            assert hv_prev["ok"] is False
            assert hv_prev["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"

            hv_ack = _extract_tool_payload(_mcp_rpc(client, "tools/call", {"name": "preview_order", "arguments": {"acknowledge_high_value": True}}, token=tok).json())[1]
            assert hv_ack["ok"] is True
            assert hv_ack["data"]["confirmation_id"] is not None

    # Domain errors return structured code + message (no tracebacks)
    bad_menu = _extract_tool_payload(_mcp_rpc(client, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R999"}}, token=tok).json())[1]
    assert bad_menu["ok"] is False
    assert bad_menu["error"]["code"] == "RESTAURANT_NOT_FOUND"
    assert "Traceback" not in bad_menu["error"]["message"]

    bad_track = _extract_tool_payload(_mcp_rpc(client, "tools/call", {"name": "track_order", "arguments": {"order_id": "does-not-exist"}}, token=tok).json())[1]
    assert bad_track["ok"] is False
    assert bad_track["error"]["code"] == "ORDER_NOT_FOUND"

    bad_cancel = _extract_tool_payload(_mcp_rpc(client, "tools/call", {"name": "cancel_order", "arguments": {"order_id": "does-not-exist"}}, token=tok).json())[1]
    assert bad_cancel["ok"] is False
    assert bad_cancel["error"]["code"] == "ORDER_NOT_FOUND"


@pytest.mark.parametrize(
    ("tool_name", "bad_args"),
    [
        ("add_to_cart", {"dish_id": "D0001", "quantity": 0}),
        ("add_to_cart", {"dish_id": "D0001", "quantity": 11}),
        ("add_to_cart", {"quantity": 1}),  # missing dish_id
        ("get_menu", {}),  # missing restaurant_id
        ("track_order", {}),  # missing order_id
        ("cancel_order", {}),  # missing order_id
        ("place_order", {}),  # missing confirmation_id
        ("search_restaurants", {"min_rating": 6}),
        ("search_restaurants", {"limit": 0}),
        ("preview_order", {"user_lat": 999}),
    ],
)
def test_mcp_tool_schemas_reject_invalid_input(mcp_env, tool_name: str, bad_args: dict) -> None:
    client, _, _ = mcp_env
    token = _eval_token(client)

    res = _mcp_rpc(
        client,
        "tools/call",
        {"name": tool_name, "arguments": bad_args},
        token=token,
    )
    assert res.status_code == 200
    body = res.json()
    # Either MCP protocol-level validation error (isError=True) or structured INVALID_INPUT
    if "error" in body:
        assert body["error"]["code"] != 0
    else:
        is_err, payload = _extract_tool_payload(body)
        assert is_err or (payload.get("ok") is False and payload.get("error", {}).get("code") == "INVALID_INPUT")
        assert "Traceback" not in json.dumps(payload)
