from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import (
    Cart,
    CartItem,
    Confirmation,
    Dish,
    Order,
    OrderStatusEnum,
    Restaurant,
    User,
)
from backend.services.cart import RestaurantClosedError, add_to_cart, compute_cart_hash
from backend.services.orders import (
    InvalidTransitionError,
    advance_active_orders,
    advance_order_status,
    create_order_from_confirmation,
)
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase3c-jwt-secret-key-with-entropy-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _build_env(tmp_path: Path, *, dev_endpoints: bool = True):
    db_file = tmp_path / f"test_orders_{'dev' if dev_endpoints else 'prod'}.db"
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
        sim_step_seconds=20,
        dev_endpoints=dev_endpoints,
        enable_order_simulator=False,
    )
    app = create_app(app_settings=test_settings)

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    return app, engine, session_factory, test_settings


@pytest.fixture()
def orders_env(tmp_path: Path):
    app, engine, session_factory, test_settings = _build_env(tmp_path, dev_endpoints=True)
    with TestClient(app) as client:
        yield client, session_factory, test_settings, app
    engine.dispose()


@pytest.fixture()
def prod_orders_env(tmp_path: Path):
    app, engine, session_factory, test_settings = _build_env(tmp_path, dev_endpoints=False)
    with TestClient(app) as client:
        yield client, session_factory, test_settings
    engine.dispose()


def _signup(client: TestClient, email: str, *, diet: str = "nonveg") -> tuple[str, dict[str, str]]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "diet": diet,
            "allergens": [],
            "city": "Bengaluru",
            "address": "Indiranagar, Bengaluru",
        },
    )
    assert res.status_code == 201
    body = res.json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


def _place_test_order(session_factory, test_settings: Settings, user_id: str) -> tuple[str, str, int]:
    """Seed a cart + valid confirmation and call create_order_from_confirmation."""
    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        open_dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True))
            .order_by(Dish.id)
            .limit(1)
        )
        assert open_dish is not None
        dish_id = open_dish.id
        orig_price_paise = open_dish.price_paise

        cart_read = add_to_cart(session, user, dish_id, 2)
        assert cart_read.cart_hash is not None
        conf = Confirmation(
            user_id=user.id,
            cart_hash=cart_read.cart_hash,
            total_paise=cart_read.subtotal_paise,
            high_value_ack=False,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        session.add(conf)
        session.commit()
        session.refresh(conf)

        order = create_order_from_confirmation(
            session,
            conf.id,
            user.id,
            settings=test_settings,
        )
        return order.id, dish_id, orig_price_paise


def test_create_order_from_confirmation_not_exposed_as_rest_route(orders_env) -> None:
    client, _, _, app = orders_env
    paths = set(app.openapi()["paths"].keys())
    assert "/api/orders" in paths
    assert "/api/orders/{order_id}" in paths
    assert "/api/orders/{order_id}/cancel" in paths
    assert "/api/dev/orders/{order_id}/advance" in paths
    assert all("create_order_from_confirmation" not in p for p in paths)
    # POST /api/orders must not exist
    assert client.post("/api/orders", json={}).status_code == 405


def test_lifecycle_transitions_in_order_and_cannot_skip_states(orders_env) -> None:
    client, session_factory, test_settings, _ = orders_env
    user_id, headers = _signup(client, "lifecycle@example.com")
    order_id, dish_id, orig_price_paise = _place_test_order(session_factory, test_settings, user_id)

    # Snapshot price independence: mutating live Dish.price must NOT change order snapshot
    with session_factory() as session:
        dish = session.get(Dish, dish_id)
        assert dish is not None
        dish.price += 150
        session.commit()

    initial = client.get(f"/api/orders/{order_id}", headers=headers)
    assert initial.status_code == 200
    body = initial.json()
    assert body["status"] == "placed"
    assert body["items_snapshot"][0]["unit_price_paise"] == orig_price_paise
    assert [e["event_type"] for e in body["events"]] == ["PLACED"]

    # Attempting to skip states via expected_status must fail with 409
    skip = client.post(
        f"/api/dev/orders/{order_id}/advance",
        json={"expected_status": "preparing"},
    )
    assert skip.status_code == 409

    # Walk exact sequence: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    expected_sequence = ["accepted", "preparing", "out_for_delivery", "delivered"]
    for expected_status in expected_sequence:
        res = client.post(f"/api/dev/orders/{order_id}/advance")
        assert res.status_code == 200
        assert res.json()["status"] == expected_status

    final = client.get(f"/api/orders/{order_id}", headers=headers).json()
    assert [e["event_type"] for e in final["events"]] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]

    # Advancing past DELIVERED is rejected
    beyond = client.post(f"/api/dev/orders/{order_id}/advance")
    assert beyond.status_code == 409

    # Direct service check cannot skip states either
    with session_factory() as session:
        with pytest.raises(InvalidTransitionError):
            advance_order_status(session, order_id)


def test_dev_endpoint_disabled_by_default(prod_orders_env) -> None:
    client, session_factory, test_settings = prod_orders_env
    user_id, _ = _signup(client, "produser@example.com")
    order_id, _, _ = _place_test_order(session_factory, test_settings, user_id)

    res = client.post(f"/api/dev/orders/{order_id}/advance")
    assert res.status_code == 404


def test_cancel_allowed_in_placed_and_accepted_rejected_once_preparing(orders_env) -> None:
    client, session_factory, test_settings, _ = orders_env
    user_id, headers = _signup(client, "canceller@example.com")

    # 1. Cancel in PLACED -> succeeds and writes CANCELLED event
    order_placed_id, _, _ = _place_test_order(session_factory, test_settings, user_id)
    c1 = client.post(f"/api/orders/{order_placed_id}/cancel", headers=headers)
    assert c1.status_code == 200
    assert c1.json()["status"] == "cancelled"
    assert [e["event_type"] for e in c1.json()["events"]] == ["PLACED", "CANCELLED"]

    # 2. Cancel in ACCEPTED -> succeeds and writes CANCELLED event
    order_accepted_id, _, _ = _place_test_order(session_factory, test_settings, user_id)
    assert client.post(f"/api/dev/orders/{order_accepted_id}/advance").json()["status"] == "accepted"
    c2 = client.post(f"/api/orders/{order_accepted_id}/cancel", headers=headers)
    assert c2.status_code == 200
    assert c2.json()["status"] == "cancelled"
    assert [e["event_type"] for e in c2.json()["events"]] == ["PLACED", "ACCEPTED", "CANCELLED"]

    # 3. Cancel in PREPARING -> rejected with 409
    order_prep_id, _, _ = _place_test_order(session_factory, test_settings, user_id)
    assert client.post(f"/api/dev/orders/{order_prep_id}/advance").json()["status"] == "accepted"
    assert client.post(f"/api/dev/orders/{order_prep_id}/advance").json()["status"] == "preparing"
    c3 = client.post(f"/api/orders/{order_prep_id}/cancel", headers=headers)
    assert c3.status_code == 409
    assert "preparing" in c3.json()["detail"].lower()

    # Simulator advances only active PREPARING order, skipping both CANCELLED orders
    with session_factory() as session:
        advanced_ids = advance_active_orders(session)
    assert advanced_ids == [order_prep_id]


def test_closed_restaurant_rejects_order_creation(orders_env) -> None:
    client, session_factory, test_settings, _ = orders_env
    user_id, _ = _signup(client, "closedorder@example.com")

    with session_factory() as session:
        closed_dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(False))
            .limit(1)
        )
        assert closed_dish is not None

        # Bypass add_to_cart to simulate a restaurant closing after cart was populated
        cart = Cart(
            user_id=user_id,
            restaurant_id=closed_dish.restaurant_id,
            delivery_address="Indiranagar, Bengaluru",
        )
        session.add(cart)
        session.flush()
        session.add(
            CartItem(
                cart_id=cart.id,
                dish_id=closed_dish.id,
                quantity=1,
                unit_price_paise=closed_dish.price_paise,
            )
        )
        c_hash = compute_cart_hash(
            closed_dish.restaurant_id,
            [(closed_dish.id, 1, closed_dish.price_paise)],
        )
        assert c_hash is not None
        conf = Confirmation(
            user_id=user_id,
            cart_hash=c_hash,
            total_paise=closed_dish.price_paise,
            high_value_ack=False,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        session.add(conf)
        session.commit()

        with pytest.raises(RestaurantClosedError, match="closed"):
            create_order_from_confirmation(
                session,
                conf.id,
                user_id,
                settings=test_settings,
            )

        # No order row created
        orders = session.scalars(select(Order).where(Order.user_id == user_id)).all()
        assert orders == []


def test_user_b_cannot_read_or_cancel_user_a_order(orders_env) -> None:
    client, session_factory, test_settings, _ = orders_env
    user_a_id, headers_a = _signup(client, "order_a@example.com")
    _, headers_b = _signup(client, "order_b@example.com")

    order_a_id, _, _ = _place_test_order(session_factory, test_settings, user_a_id)

    # Unauthenticated -> 401
    assert client.get("/api/orders").status_code == 401
    assert client.get(f"/api/orders/{order_a_id}").status_code == 401
    assert client.post(f"/api/orders/{order_a_id}/cancel").status_code == 401

    # User B cannot see User A's order in list, GET by id, or cancel it
    list_b = client.get("/api/orders", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json() == []

    assert client.get(f"/api/orders/{order_a_id}", headers=headers_b).status_code == 404
    assert client.post(f"/api/orders/{order_a_id}/cancel", headers=headers_b).status_code == 404

    # User A's order remains intact and PLACED
    list_a = client.get("/api/orders", headers=headers_a)
    assert list_a.status_code == 200
    assert [o["id"] for o in list_a.json()] == [order_a_id]
    assert list_a.json()[0]["status"] == OrderStatusEnum.placed.value
