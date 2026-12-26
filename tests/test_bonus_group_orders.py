from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from alembic import command
from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import Dish, Order, Restaurant, VegTypeEnum
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-bonus-group-orders-jwt-secret-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def group_env(tmp_path: Path):
    db_file = tmp_path / "test_groups.db"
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


def _signup(client: TestClient, email: str, diet: str = "nonveg", allergens: list[str] | None = None) -> tuple[str, str]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "diet": diet,
            "allergens": allergens or [],
            "city": "Bengaluru",
            "address": "Indiranagar",
        },
    )
    assert res.status_code == 201
    return res.json()["user"]["id"], res.json()["access_token"]


def test_group_order_full_flow_safety_and_host_isolation(group_env) -> None:
    client, session_factory = group_env
    _, host_tok = _signup(client, "host_grp@example.com", diet="nonveg")
    _, other_tok = _signup(client, "stranger_grp@example.com", diet="nonveg")
    host_hdr = {"Authorization": f"Bearer {host_tok}"}
    other_hdr = {"Authorization": f"Bearer {other_tok}"}

    with session_factory() as session:
        closed_rest = session.scalar(select(Restaurant).where(Restaurant.is_open.is_(False)))
        assert closed_rest is not None
        open_rest = session.scalar(select(Restaurant).where(Restaurant.is_open.is_(True)).order_by(Restaurant.id))
        assert open_rest is not None
        dishes = session.scalars(select(Dish).where(Dish.restaurant_id == open_rest.id)).all()
        safe_jain = next(d for d in dishes if d.veg_type == VegTypeEnum.veg and d.jain_friendly and "peanut" not in (d.allergens or []))
        unsafe_dish = next(d for d in dishes if not d.jain_friendly or d.veg_type != VegTypeEnum.veg)

    # 1. Closed restaurant cannot start a group order
    closed_res = client.post("/api/groups", json={"restaurant_id": closed_rest.id}, headers=host_hdr)
    assert closed_res.status_code == 409

    # 2. Host creates group order
    create_res = client.post("/api/groups", json={"restaurant_id": open_rest.id}, headers=host_hdr)
    assert create_res.status_code == 201
    code = create_res.json()["code"]
    assert code.startswith("GRP-")
    assert create_res.json()["is_host"] is True

    # 3. Public view never leaks host email/address/user_id
    pub_res = client.get(f"/api/groups/{code}")
    assert pub_res.status_code == 200
    pub_text = pub_res.text
    assert "host_grp@example.com" not in pub_text
    assert "Indiranagar" not in pub_text
    assert pub_res.json()["is_host"] is False

    # 4. Jain friend blocked from adding non-Jain dish server-side (422)
    bad_add = client.post(
        f"/api/groups/{code}/items",
        json={
            "participant_name": "Priya",
            "participant_diet": "jain",
            "participant_allergens": ["peanut"],
            "dish_id": unsafe_dish.id,
            "quantity": 1,
        },
    )
    assert bad_add.status_code == 422

    # 5. Jain friend succeeds with safe Jain dish
    good_add = client.post(
        f"/api/groups/{code}/items",
        json={
            "participant_name": "Priya",
            "participant_diet": "jain",
            "participant_allergens": ["peanut"],
            "dish_id": safe_jain.id,
            "quantity": 2,
        },
    )
    assert good_add.status_code == 201
    assert len(good_add.json()["items"]) == 1

    # 6. Non-host user CANNOT merge into their cart (403)
    forbidden_merge = client.post(f"/api/groups/{code}/merge", headers=other_hdr)
    assert forbidden_merge.status_code == 403

    # 7. Host merges into cart -> populates cart, does NOT place an order!
    merge_res = client.post(f"/api/groups/{code}/merge", headers=host_hdr)
    assert merge_res.status_code == 200
    cart = merge_res.json()
    assert cart["item_count"] == 2
    assert cart["restaurant_id"] == open_rest.id
    with session_factory() as session:
        assert session.scalars(select(Order)).all() == []

    # 8. Merging a second time fails cleanly (already merged)
    second_merge = client.post(f"/api/groups/{code}/merge", headers=host_hdr)
    assert second_merge.status_code == 409
