from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from alembic import command
from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import Cart, CartItem, Confirmation, Dish, Order, Restaurant, User, VegTypeEnum
from backend.services.cart import add_to_cart, compute_cart_hash
from backend.services.confirmations import (
    ConfirmationError,
    place_order,
    preview_order,
)
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase4b-jwt-secret-key-with-entropy-12345"

MCP_HEADERS_BASE = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def conf_env(tmp_path: Path):
    db_file = tmp_path / "test_phase4b.db"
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
        delivery_fee_paise=0,  # Exact rupee boundary tests at ₹1,999 and ₹2,001
        tax_rate=0.0,
        confirmation_ttl_seconds=300,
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


def _signup(
    client: TestClient,
    email: str,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
) -> tuple[str, str]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "diet": diet,
            "allergens": allergens or [],
            "city": "Bengaluru",
            "address": "Indiranagar, Bengaluru",
        },
    )
    assert res.status_code == 201
    body = res.json()
    return body["user"]["id"], body["access_token"]


def _find_open_dish(session_factory, *, allergen: str | None = None, veg_only: bool = False) -> tuple[str, str]:
    with session_factory() as session:
        dishes = session.scalars(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True))
            .order_by(Dish.id)
        ).all()
        for d in dishes:
            if veg_only and d.veg_type != VegTypeEnum.veg:
                continue
            if allergen is not None and allergen not in [a.lower() for a in (d.allergens or [])]:
                continue
            if allergen is None and d.allergens:
                continue
            return d.restaurant_id, d.id
    raise AssertionError("No matching open dish found.")


def _set_cart_with_exact_total(session_factory, user_id: str, total_rupees: int) -> tuple[str, str]:
    """Create a safe open dish priced so qty=1 hits the exact requested rupee total."""
    rest_id, dish_id = _find_open_dish(session_factory, veg_only=True)
    with session_factory() as session:
        dish = session.get(Dish, dish_id)
        assert dish is not None
        dish.price = total_rupees
        session.commit()

        user = session.get(User, user_id)
        assert user is not None
        add_to_cart(session, user, dish_id, 1)
    return rest_id, dish_id


def _mcp_call(client: TestClient, token: str, tool: str, args: dict):
    res = client.post(
        "/mcp",
        headers={
            **MCP_HEADERS_BASE,
            "Authorization": f"Bearer {token}",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args},
        },
    )
    assert res.status_code == 200
    result = res.json()["result"]
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    return json.loads(result["content"][0]["text"])


def test_valid_flow_succeeds_once_and_clears_cart(conf_env) -> None:
    client, session_factory, test_settings = conf_env
    user_id, token = _signup(client, "validflow@example.com")
    _, dish_id = _find_open_dish(session_factory, veg_only=True)

    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        add_to_cart(session, user, dish_id, 2)

    prev = _mcp_call(client, token, "preview_order", {})
    assert prev["ok"] is True
    data = prev["data"]
    assert data["confirmation_id"]
    assert data["summary"]
    assert data["eta_minutes"] > 0
    expires_at = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)
    # Must be ~5 minutes TTL (strictly > 4 min and <= 5.5 min)
    assert timedelta(minutes=4) < (expires_at - now) <= timedelta(minutes=5, seconds=30)

    placed = _mcp_call(client, token, "place_order", {"confirmation_id": data["confirmation_id"]})
    assert placed["ok"] is True
    order_id = placed["data"]["id"]
    assert placed["data"]["status"] == "placed"

    # Cart must be cleared after placing
    cart = _mcp_call(client, token, "view_cart", {})
    assert cart["data"]["items"] == []

    # Second place_order with the same confirmation_id fails with ALREADY_USED
    second = _mcp_call(client, token, "place_order", {"confirmation_id": data["confirmation_id"]})
    assert second["ok"] is False
    assert second["error"]["code"] == "ALREADY_USED"

    # Only 1 order created in DB
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 1
        order = session.get(Order, order_id)
        assert order is not None


def test_expired_confirmation_fails_with_expired(conf_env) -> None:
    client, session_factory, test_settings = conf_env
    user_id, token = _signup(client, "expired@example.com")
    _, dish_id = _find_open_dish(session_factory, veg_only=True)

    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        add_to_cart(session, user, dish_id, 1)
        prev = preview_order(session, user, settings=test_settings)
        assert prev.confirmation_id is not None
        conf = session.get(Confirmation, prev.confirmation_id)
        assert conf is not None
        conf.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        session.commit()
        conf_id = conf.id

    res = _mcp_call(client, token, "place_order", {"confirmation_id": conf_id})
    assert res["ok"] is False
    assert res["error"]["code"] == "EXPIRED"

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_made_up_and_other_user_confirmation_ids_fail_with_not_found(conf_env) -> None:
    client, session_factory, test_settings = conf_env
    user_a_id, token_a = _signup(client, "owner_a@example.com")
    user_b_id, token_b = _signup(client, "intruder_b@example.com")
    _, dish_id = _find_open_dish(session_factory, veg_only=True)

    with session_factory() as session:
        user_a = session.get(User, user_a_id)
        user_b = session.get(User, user_b_id)
        assert user_a and user_b
        add_to_cart(session, user_a, dish_id, 1)
        add_to_cart(session, user_b, dish_id, 1)
        prev_a = preview_order(session, user_a, settings=test_settings)
        assert prev_a.confirmation_id is not None
        conf_a_id = prev_a.confirmation_id

    # Made-up ID -> NOT_FOUND
    fake = _mcp_call(client, token_a, "place_order", {"confirmation_id": "00000000-0000-0000-0000-000000000000"})
    assert fake["ok"] is False
    assert fake["error"]["code"] == "NOT_FOUND"

    # User B using User A's valid confirmation_id -> NOT_FOUND (never reveals existence)
    stolen = _mcp_call(client, token_b, "place_order", {"confirmation_id": conf_a_id})
    assert stolen["ok"] is False
    assert stolen["error"]["code"] == "NOT_FOUND"

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_cart_changed_after_preview_fails_with_cart_changed(conf_env) -> None:
    client, session_factory, test_settings = conf_env
    user_id, token = _signup(client, "cartchg@example.com")
    rest_id, dish_id = _find_open_dish(session_factory, veg_only=True)

    with session_factory() as session:
        extra_dish = session.scalar(
            select(Dish).where(Dish.restaurant_id == rest_id, Dish.id != dish_id).limit(1)
        )
        assert extra_dish is not None
        extra_id = extra_dish.id
        user = session.get(User, user_id)
        assert user is not None
        add_to_cart(session, user, dish_id, 1)
        prev = preview_order(session, user, settings=test_settings)
        assert prev.confirmation_id is not None
        conf_id = prev.confirmation_id

        # Mutate cart by adding another item after preview
        add_to_cart(session, user, extra_id, 1)

    res = _mcp_call(client, token, "place_order", {"confirmation_id": conf_id})
    assert res["ok"] is False
    assert res["error"]["code"] == "CART_CHANGED"

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_high_value_boundary_1999_vs_2001(conf_env) -> None:
    client, session_factory, test_settings = conf_env

    # Cart at exactly ₹1,999 -> succeeds without acknowledge_high_value
    u1_id, tok1 = _signup(client, "hv1999@example.com")
    _set_cart_with_exact_total(session_factory, u1_id, 1999)
    prev_1999 = _mcp_call(client, tok1, "preview_order", {"acknowledge_high_value": False})
    assert prev_1999["ok"] is True
    assert prev_1999["data"]["total_paise"] == 199_900
    assert prev_1999["data"]["confirmation_id"] is not None
    placed_1999 = _mcp_call(client, tok1, "place_order", {"confirmation_id": prev_1999["data"]["confirmation_id"]})
    assert placed_1999["ok"] is True
    assert placed_1999["data"]["status"] == "placed"

    # Cart at ₹2,001 -> preview_order FAILS with HIGH_VALUE_ACK_REQUIRED and creates NO confirmation
    u2_id, tok2 = _signup(client, "hv2001@example.com")
    _set_cart_with_exact_total(session_factory, u2_id, 2001)
    prev_blocked = _mcp_call(client, tok2, "preview_order", {"acknowledge_high_value": False})
    assert prev_blocked["ok"] is False
    assert prev_blocked["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"

    with session_factory() as session:
        confs_u2 = session.scalars(select(Confirmation).where(Confirmation.user_id == u2_id)).all()
        assert confs_u2 == []

    # Direct defense-in-depth check: even if a confirmation row > ₹2,000 somehow has high_value_ack=False,
    # place_order check #7 rejects it with HIGH_VALUE_ACK_REQUIRED
    with session_factory() as session:
        cart_u2 = session.scalar(select(Cart).where(Cart.user_id == u2_id))
        assert cart_u2 is not None
        item_u2 = session.scalar(select(CartItem).where(CartItem.cart_id == cart_u2.id))
        assert item_u2 is not None
        c_hash = compute_cart_hash(cart_u2.restaurant_id, [(item_u2.dish_id, item_u2.quantity, item_u2.unit_price_paise)])
        assert c_hash is not None
        bad_conf = Confirmation(
            user_id=u2_id,
            cart_hash=c_hash,
            total_paise=200_100,
            high_value_ack=False,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        session.add(bad_conf)
        session.commit()
        bad_conf_id = bad_conf.id

    blocked_place = _mcp_call(client, tok2, "place_order", {"confirmation_id": bad_conf_id})
    assert blocked_place["ok"] is False
    assert blocked_place["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"

    # Re-preview WITH acknowledge_high_value=True -> succeeds, and place_order succeeds!
    prev_ok = _mcp_call(client, tok2, "preview_order", {"acknowledge_high_value": True})
    assert prev_ok["ok"] is True
    assert prev_ok["data"]["total_paise"] == 200_100
    assert prev_ok["data"]["confirmation_id"] is not None
    placed_2001 = _mcp_call(client, tok2, "place_order", {"confirmation_id": prev_ok["data"]["confirmation_id"]})
    assert placed_2001["ok"] is True
    assert placed_2001["data"]["status"] == "placed"


def test_concurrent_place_order_allows_strictly_one_winner(conf_env) -> None:
    _, session_factory, test_settings = conf_env
    client, _, _ = conf_env
    user_id, _ = _signup(client, "race@example.com")
    _, dish_id = _find_open_dish(session_factory, veg_only=True)

    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        add_to_cart(session, user, dish_id, 1)
        prev = preview_order(session, user, settings=test_settings)
        assert prev.confirmation_id is not None
        conf_id = prev.confirmation_id

    barrier = threading.Barrier(2)
    results: list[tuple[str, str]] = []
    lock = threading.Lock()

    def worker() -> None:
        with session_factory() as session:
            user = session.get(User, user_id)
            assert user is not None
            barrier.wait()
            try:
                order = place_order(session, user, conf_id, settings=test_settings)
                outcome = ("OK", order.id)
            except ConfirmationError as exc:
                outcome = ("ERR", exc.code)
            with lock:
                results.append(outcome)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    ok_results = [r for r in results if r[0] == "OK"]
    err_results = [r for r in results if r[0] == "ERR"]
    assert len(ok_results) == 1
    assert len(err_results) == 1
    assert err_results[0][1] in ("ALREADY_USED", "CART_CHANGED")

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 1


def test_dish_becoming_unsafe_after_preview_fails_with_safety_violation(conf_env) -> None:
    client, session_factory, test_settings = conf_env
    user_id, token = _signup(client, "becomesunsafe@example.com", diet="nonveg", allergens=[])
    _, peanut_dish_id = _find_open_dish(session_factory, allergen="peanut")

    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        add_to_cart(session, user, peanut_dish_id, 1)
        prev = preview_order(session, user, settings=test_settings)
        assert prev.confirmation_id is not None
        conf_id = prev.confirmation_id

    # Simulate user updating profile to add peanut allergy AFTER preview
    upd = client.put(
        "/api/me/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={"allergens": ["peanut"]},
    )
    assert upd.status_code == 200

    res = _mcp_call(client, token, "place_order", {"confirmation_id": conf_id})
    assert res["ok"] is False
    assert res["error"]["code"] == "SAFETY_VIOLATION"

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 0
