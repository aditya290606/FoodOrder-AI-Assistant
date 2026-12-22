from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from backend.db import create_db_engine, get_session_factory
from backend.main import app
from backend.models import (
    Cart,
    CartItem,
    Confirmation,
    DietEnum,
    Dish,
    Order,
    OrderEvent,
    OrderStatusEnum,
    Restaurant,
    User,
    VegTypeEnum,
)
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def migrated_session(tmp_path: Path):
    db_file = tmp_path / "test_twiggy.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    _alembic_upgrade(db_url)
    engine = create_db_engine(db_url)
    session_factory = get_session_factory(engine)
    with session_factory() as session:
        yield session, engine
    engine.dispose()


def test_health_endpoint() -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "environment" in body


def test_alembic_creates_all_required_tables(migrated_session) -> None:
    _, engine = migrated_session
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    expected = {
        "users",
        "restaurants",
        "dishes",
        "carts",
        "cart_items",
        "orders",
        "order_events",
        "confirmations",
        "alembic_version",
    }
    assert expected.issubset(tables)


def test_seed_is_idempotent_and_matches_dataset_counts(migrated_session) -> None:
    session, _ = migrated_session
    raw_restaurants = json.loads((DATA_RAW_DIR / "restaurants.json").read_text(encoding="utf-8"))
    raw_dishes = json.loads((DATA_RAW_DIR / "dishes.json").read_text(encoding="utf-8"))

    first_r, first_d = seed_database(session, data_dir=DATA_RAW_DIR)
    second_r, second_d = seed_database(session, data_dir=DATA_RAW_DIR)

    assert first_r == len(raw_restaurants) == 120
    assert first_d == len(raw_dishes) == 3000
    assert second_r == first_r
    assert second_d == first_d

    db_r_count = session.scalar(select(func.count()).select_from(Restaurant))
    db_d_count = session.scalar(select(func.count()).select_from(Dish))
    assert db_r_count == len(raw_restaurants)
    assert db_d_count == len(raw_dishes)

    # Verify exact IDs preserved and key fields match (including spice_level=0 and closed restaurants)
    r001 = session.get(Restaurant, "R001")
    assert r001 is not None
    assert r001.city == "Bengaluru"
    r013 = session.get(Restaurant, "R013")
    assert r013 is not None
    assert r013.is_open is False

    d0001 = session.get(Dish, "D0001")
    assert d0001 is not None
    assert d0001.restaurant_id == "R001"
    assert d0001.veg_type == VegTypeEnum.veg
    assert d0001.price_paise == d0001.price * 100

    zero_spice_count = session.scalar(
        select(func.count()).select_from(Dish).where(Dish.spice_level == 0)
    )
    assert zero_spice_count == 430

    closed_count = session.scalar(
        select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False))
    )
    assert closed_count == 9


def test_models_roundtrip_and_constraints(migrated_session) -> None:
    session, _ = migrated_session
    seed_database(session, data_dir=DATA_RAW_DIR)

    user = User(
        email="alice@example.com",
        password_hash="hashed-secret",
        address="Indiranagar, Bengaluru",
        diet=DietEnum.eggetarian,
        allergens=["peanut", "dairy"],
        city="Bengaluru",
        default_budget=500,
    )
    session.add(user)
    session.flush()

    cart = Cart(user_id=user.id, restaurant_id="R001", delivery_address=user.address)
    session.add(cart)
    session.flush()

    d0001 = session.get(Dish, "D0001")
    assert d0001 is not None
    item = CartItem(
        cart_id=cart.id,
        dish_id=d0001.id,
        quantity=2,
        unit_price_paise=d0001.price_paise,
    )
    session.add(item)

    now = datetime.now(timezone.utc)
    conf = Confirmation(
        user_id=user.id,
        cart_hash="a" * 64,
        total_paise=d0001.price_paise * 2,
        high_value_ack=False,
        expires_at=now + timedelta(minutes=10),
        used_at=None,
    )
    session.add(conf)
    session.flush()

    order = Order(
        user_id=user.id,
        restaurant_id="R001",
        confirmation_id=conf.id,
        status=OrderStatusEnum.placed,
        delivery_address=user.address,
        subtotal_paise=d0001.price_paise * 2,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=d0001.price_paise * 2,
        eta_minutes=25,
        items_snapshot=[{"dish_id": d0001.id, "name": d0001.name, "quantity": 2}],
    )
    session.add(order)
    session.flush()

    event = OrderEvent(order_id=order.id, event_type="order_placed", payload={"note": "created"})
    session.add(event)
    session.commit()

    fetched_user = session.get(User, user.id)
    assert fetched_user is not None
    assert fetched_user.allergens == ["peanut", "dairy"]
    assert fetched_user.diet == DietEnum.eggetarian

    # Email uniqueness must be enforced at the DB level
    dup_user = User(
        email="alice@example.com",
        password_hash="other",
        address="Koramangala",
        diet=DietEnum.veg,
        allergens=[],
        city="Bengaluru",
    )
    session.add(dup_user)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
