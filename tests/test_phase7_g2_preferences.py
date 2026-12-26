from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from alembic import command
from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import Confirmation, Dish, Order, OrderStatusEnum, Restaurant, User
from backend.services.orders import get_order_preferences
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase7-g2-preferences-jwt-secret-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def pref_env(tmp_path: Path):
    db_file = tmp_path / "test_prefs.db"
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
        enable_order_simulator=False,
    )
    app = create_app(app_settings=test_settings, session_factory=session_factory)

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    with TestClient(app) as client:
        yield client, session_factory

    engine.dispose()


def _signup(client: TestClient, email: str) -> tuple[str, str]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "diet": "nonveg",
            "allergens": [],
            "city": "Bengaluru",
            "address": "Indiranagar",
        },
    )
    assert res.status_code == 201
    body = res.json()
    return body["user"]["id"], body["access_token"]


def _insert_order(session, user_id: str, restaurant: Restaurant, dish: Dish, minutes_ago: int) -> None:
    ts = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    conf = Confirmation(
        user_id=user_id,
        cart_hash=f"hash-{user_id}-{minutes_ago}",
        total_paise=dish.price_paise + 4000,
        high_value_ack=False,
        expires_at=ts + timedelta(minutes=5),
        used_at=ts,
    )
    session.add(conf)
    session.flush()
    order = Order(
        user_id=user_id,
        restaurant_id=restaurant.id,
        confirmation_id=conf.id,
        status=OrderStatusEnum.delivered,
        delivery_address="Indiranagar",
        subtotal_paise=dish.price_paise,
        tax_paise=0,
        delivery_fee_paise=4000,
        total_paise=dish.price_paise + 4000,
        eta_minutes=25,
        items_snapshot=[
            {
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": 1,
                "unit_price_paise": dish.price_paise,
                "line_total_paise": dish.price_paise,
            }
        ],
        created_at=ts,
        updated_at=ts,
    )
    session.add(order)


def test_preferences_requires_auth(pref_env) -> None:
    client, _ = pref_env
    assert client.get("/api/orders/preferences").status_code == 401


def test_preferences_groups_last_5_orders_and_isolates_users(pref_env) -> None:
    client, session_factory = pref_env
    uid_a, tok_a = _signup(client, "alice_prefs@example.com")
    _, tok_b = _signup(client, "bob_prefs@example.com")

    with session_factory() as session:
        open_rests = session.scalars(
            select(Restaurant).where(Restaurant.is_open.is_(True)).order_by(Restaurant.id).limit(3)
        ).all()
        r1, r2, r3 = open_rests
        d1 = session.scalar(select(Dish).where(Dish.restaurant_id == r1.id).order_by(Dish.id))
        d2 = session.scalar(select(Dish).where(Dish.restaurant_id == r2.id).order_by(Dish.id))
        d3 = session.scalar(select(Dish).where(Dish.restaurant_id == r3.id).order_by(Dish.id))
        assert d1 and d2 and d3

        # 6 orders for Alice: oldest one (r3, 600 min ago) must fall outside last 5!
        _insert_order(session, uid_a, r3, d3, minutes_ago=600)
        _insert_order(session, uid_a, r1, d1, minutes_ago=50)
        _insert_order(session, uid_a, r1, d1, minutes_ago=40)
        _insert_order(session, uid_a, r2, d2, minutes_ago=30)
        _insert_order(session, uid_a, r2, d2, minutes_ago=20)
        _insert_order(session, uid_a, r1, d1, minutes_ago=10)
        session.commit()

        # Service check for Alice
        alice = session.get(User, uid_a)
        assert alice is not None
        svc_prefs = get_order_preferences(session, alice, limit=5)
        assert svc_prefs.total_orders_considered == 5
        assert {g.restaurant_id for g in svc_prefs.groups} == {r1.id, r2.id}

    # REST check for Alice: most recent restaurant first (r1, 3 orders), r2 second (2 orders)
    res_a = client.get("/api/orders/preferences", headers={"Authorization": f"Bearer {tok_a}"})
    assert res_a.status_code == 200
    body_a = res_a.json()
    assert body_a["total_orders_considered"] == 5
    assert [g["restaurant_id"] for g in body_a["groups"]] == [r1.id, r2.id]
    assert body_a["groups"][0]["order_count"] == 3
    assert body_a["groups"][0]["items"][0]["times_ordered"] == 3
    assert body_a["groups"][1]["order_count"] == 2

    # User B MUST see zero orders — strict user isolation
    res_b = client.get("/api/orders/preferences", headers={"Authorization": f"Bearer {tok_b}"})
    assert res_b.status_code == 200
    body_b = res_b.json()
    assert body_b["total_orders_considered"] == 0
    assert body_b["groups"] == []
