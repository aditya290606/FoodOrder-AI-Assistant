from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import Dish, Restaurant, User
from backend.services.cart import add_to_cart
from backend.services.confirmations import place_order, preview_order
from backend.services.order_events_bus import order_event_bus
from backend.services.orders import advance_order_status, cancel_order
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase7-g3-tracking-jwt-secret-key-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def tracking_env(tmp_path: Path):
    order_event_bus.clear()
    db_file = tmp_path / "test_phase7_g3.db"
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
        dev_endpoints=True,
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

    order_event_bus.clear()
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
            "address": "Indiranagar, Bengaluru",
        },
    )
    assert res.status_code == 201
    body = res.json()
    return body["user"]["id"], body["access_token"]


def _place_order_for_user(session_factory, test_settings: Settings, user_id: str) -> str:
    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True))
            .order_by(Dish.id)
            .limit(1)
        )
        assert dish is not None
        add_to_cart(session, user, dish.id, 1)
        prev = preview_order(session, user, settings=test_settings)
        order = place_order(session, user, prev.confirmation_id, settings=test_settings)
        return order.id


def test_order_stream_requires_auth(tracking_env) -> None:
    client, _, _ = tracking_env
    res = client.get("/api/orders/stream")
    assert res.status_code == 401


def test_order_event_stream_is_strictly_isolated_per_user(tracking_env) -> None:
    client, session_factory, test_settings = tracking_env
    user_a_id, _ = _signup(client, "track_a@example.com")
    user_b_id, _ = _signup(client, "track_b@example.com")

    async def _run_scenario():
        q_a = order_event_bus.subscribe(user_a_id)
        q_b = order_event_bus.subscribe(user_b_id)
        try:
            order_a_id = await asyncio.to_thread(
                _place_order_for_user, session_factory, test_settings, user_a_id
            )
            order_b_id = await asyncio.to_thread(
                _place_order_for_user, session_factory, test_settings, user_b_id
            )

            # Advance User A through full lifecycle
            def _advance_a():
                with session_factory() as session:
                    for _ in range(4):
                        advance_order_status(session, order_a_id)

            # Advance User B once, then cancel
            def _advance_and_cancel_b():
                with session_factory() as session:
                    advance_order_status(session, order_b_id)
                    user_b = session.get(User, user_b_id)
                    assert user_b is not None
                    cancel_order(session, user_b, order_b_id)

            await asyncio.to_thread(_advance_a)
            await asyncio.to_thread(_advance_and_cancel_b)
            # Let queued loop.call_soon_threadsafe callbacks flush
            await asyncio.sleep(0.05)

            events_a = []
            while not q_a.empty():
                events_a.append(q_a.get_nowait())
            events_b = []
            while not q_b.empty():
                events_b.append(q_b.get_nowait())

            return order_a_id, order_b_id, events_a, events_b
        finally:
            order_event_bus.unsubscribe(user_a_id, q_a)
            order_event_bus.unsubscribe(user_b_id, q_b)

    order_a_id, order_b_id, events_a, events_b = asyncio.run(_run_scenario())

    # User A receives ONLY User A's events in exact lifecycle order
    assert all(e["order_id"] == order_a_id for e in events_a)
    assert [e["event_type"] for e in events_a] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]

    # User B receives ONLY User B's events in exact order
    assert all(e["order_id"] == order_b_id for e in events_b)
    assert [e["event_type"] for e in events_b] == ["PLACED", "ACCEPTED", "CANCELLED"]
