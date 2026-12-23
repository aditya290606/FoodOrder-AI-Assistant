from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import Cart, Dish, Restaurant, User, VegTypeEnum
from backend.services.cart import (
    InvalidQuantityError,
    add_to_cart,
    compute_cart_hash,
)
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase3b-jwt-secret-key-with-entropy-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def cart_env(tmp_path: Path):
    db_file = tmp_path / "test_cart.db"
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
    )
    app = create_app()

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    with TestClient(app) as client:
        yield client, session_factory

    engine.dispose()


def _signup(
    client: TestClient,
    *,
    email: str,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> tuple[str, dict[str, str]]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "address": f"Indiranagar, {city}",
        },
    )
    assert res.status_code == 201
    body = res.json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


def _find_open_restaurant_with_two_dishes(session_factory, *, veg_only: bool = False):
    with session_factory() as session:
        rests = session.scalars(
            select(Restaurant)
            .options(selectinload(Restaurant.dishes))
            .where(Restaurant.is_open.is_(True))
            .order_by(Restaurant.id)
        ).all()
        for r in rests:
            pool = [d for d in r.dishes if (d.veg_type == VegTypeEnum.veg if veg_only else True)]
            if len(pool) >= 2:
                return r.id, pool[0].id, pool[1].id
    raise AssertionError("No suitable open restaurant found in seed data.")


def test_cart_requires_auth(cart_env) -> None:
    client, _ = cart_env
    assert client.get("/api/cart").status_code == 401
    assert client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}).status_code == 401
    assert client.put("/api/cart/items/fake", json={"quantity": 2}).status_code == 401
    assert client.delete("/api/cart/items/fake").status_code == 401
    assert client.delete("/api/cart").status_code == 401


def test_add_update_remove_and_one_active_cart_per_user(cart_env) -> None:
    client, session_factory = cart_env
    user_id, headers = _signup(client, email="cartflow@example.com", diet="nonveg")
    rest_id, d1, d2 = _find_open_restaurant_with_two_dishes(session_factory)

    # Empty cart
    empty = client.get("/api/cart", headers=headers)
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["cart_hash"] is None

    # Add first dish
    add1 = client.post("/api/cart/items", headers=headers, json={"dish_id": d1, "quantity": 2})
    assert add1.status_code == 201
    body1 = add1.json()
    assert body1["restaurant_id"] == rest_id
    assert body1["item_count"] == 2
    assert body1["cart_hash"] is not None
    item1_id = body1["items"][0]["item_id"]

    # Add second dish from same restaurant
    add2 = client.post("/api/cart/items", headers=headers, json={"dish_id": d2, "quantity": 1})
    assert add2.status_code == 201
    assert add2.json()["item_count"] == 3
    item2_id = next(i["item_id"] for i in add2.json()["items"] if i["dish_id"] == d2)

    # Update quantity
    upd = client.put(f"/api/cart/items/{item1_id}", headers=headers, json={"quantity": 4})
    assert upd.status_code == 200
    assert upd.json()["item_count"] == 5

    # Remove items resets restaurant_id when empty
    rem1 = client.delete(f"/api/cart/items/{item1_id}", headers=headers)
    assert rem1.status_code == 200
    assert rem1.json()["restaurant_id"] == rest_id
    rem2 = client.delete(f"/api/cart/items/{item2_id}", headers=headers)
    assert rem2.status_code == 200
    assert rem2.json()["items"] == []
    assert rem2.json()["restaurant_id"] is None
    assert rem2.json()["cart_hash"] is None

    # Strictly one active cart row per user in DB
    with session_factory() as session:
        count = session.scalar(
            select(func.count()).select_from(Cart).where(Cart.user_id == user_id)
        )
        assert count == 1


@pytest.mark.parametrize("bad_qty", [0, -1, 11, 99])
def test_quantity_bounds_enforced_in_rest_and_service(cart_env, bad_qty: int) -> None:
    client, session_factory = cart_env
    user_id, headers = _signup(client, email=f"qty{bad_qty}@example.com", diet="nonveg")
    _, d1, _ = _find_open_restaurant_with_two_dishes(session_factory)

    res = client.post("/api/cart/items", headers=headers, json={"dish_id": d1, "quantity": bad_qty})
    assert res.status_code == 422

    # Service-layer enforcement (for MCP/direct calls bypassing Pydantic)
    with session_factory() as session:
        user = session.get(User, user_id)
        assert user is not None
        with pytest.raises(InvalidQuantityError):
            add_to_cart(session, user, d1, bad_qty)


def test_cumulative_quantity_cannot_exceed_10(cart_env) -> None:
    client, session_factory = cart_env
    _, headers = _signup(client, email="cumqty@example.com", diet="nonveg")
    _, d1, _ = _find_open_restaurant_with_two_dishes(session_factory)

    assert client.post("/api/cart/items", headers=headers, json={"dish_id": d1, "quantity": 7}).status_code == 201
    over = client.post("/api/cart/items", headers=headers, json={"dish_id": d1, "quantity": 4})
    assert over.status_code == 422
    assert "10" in over.json()["detail"]


def test_single_restaurant_enforcement_returns_409(cart_env) -> None:
    client, session_factory = cart_env
    _, headers = _signup(client, email="singlerest@example.com", diet="nonveg")

    with session_factory() as session:
        open_rests = session.scalars(
            select(Restaurant)
            .options(selectinload(Restaurant.dishes))
            .where(Restaurant.is_open.is_(True))
            .order_by(Restaurant.id)
            .limit(2)
        ).all()
        r1, r2 = open_rests[0], open_rests[1]
        d1 = r1.dishes[0].id
        d2 = r2.dishes[0].id

    assert client.post("/api/cart/items", headers=headers, json={"dish_id": d1, "quantity": 1}).status_code == 201
    mismatch = client.post("/api/cart/items", headers=headers, json={"dish_id": d2, "quantity": 1})
    assert mismatch.status_code == 409
    assert "clear" in mismatch.json()["detail"].lower()

    # After clearing the cart, adding from restaurant 2 succeeds
    assert client.delete("/api/cart", headers=headers).status_code == 200
    ok = client.post("/api/cart/items", headers=headers, json={"dish_id": d2, "quantity": 1})
    assert ok.status_code == 201
    assert ok.json()["restaurant_id"] == r2.id


def test_closed_restaurant_dish_rejected_with_409(cart_env) -> None:
    client, session_factory = cart_env
    _, headers = _signup(client, email="closedcart@example.com", diet="nonveg")

    with session_factory() as session:
        closed_dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(False))
            .limit(1)
        )
        assert closed_dish is not None
        dish_id = closed_dish.id

    res = client.post("/api/cart/items", headers=headers, json={"dish_id": dish_id, "quantity": 1})
    assert res.status_code == 409
    assert "closed" in res.json()["detail"].lower()


def test_allergen_and_diet_conflicts_rejected_with_clear_message(cart_env) -> None:
    client, session_factory = cart_env

    with session_factory() as session:
        all_open_dishes = session.scalars(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True))
        ).all()
        peanut_dish = next(d for d in all_open_dishes if "peanut" in (d.allergens or []))
        nonveg_dish = next(d for d in all_open_dishes if d.veg_type == VegTypeEnum.nonveg)
        non_jain_veg = next(
            d for d in all_open_dishes if d.veg_type == VegTypeEnum.veg and not d.jain_friendly
        )
        egg_dish = next(d for d in all_open_dishes if d.veg_type == VegTypeEnum.egg)

    # Peanut allergy
    _, peanut_headers = _signup(client, email="nopeanut@example.com", diet="nonveg", allergens=["peanut"])
    p_res = client.post("/api/cart/items", headers=peanut_headers, json={"dish_id": peanut_dish.id, "quantity": 1})
    assert p_res.status_code == 422
    assert "contains peanut" in p_res.json()["detail"].lower()

    # Veg user rejects nonveg and egg
    _, veg_headers = _signup(client, email="vegcart@example.com", diet="veg")
    v_nonveg = client.post("/api/cart/items", headers=veg_headers, json={"dish_id": nonveg_dish.id, "quantity": 1})
    assert v_nonveg.status_code == 422
    assert "nonveg" in v_nonveg.json()["detail"].lower()

    v_egg = client.post("/api/cart/items", headers=veg_headers, json={"dish_id": egg_dish.id, "quantity": 1})
    assert v_egg.status_code == 422
    assert "egg" in v_egg.json()["detail"].lower()

    # Jain user rejects non-Jain veg dish
    _, jain_headers = _signup(client, email="jaincart@example.com", diet="jain")
    j_res = client.post("/api/cart/items", headers=jain_headers, json={"dish_id": non_jain_veg.id, "quantity": 1})
    assert j_res.status_code == 422
    assert "jain" in j_res.json()["detail"].lower()


def test_cart_hash_order_invariance_and_quantity_sensitivity(cart_env) -> None:
    client, session_factory = cart_env
    _, headers = _signup(client, email="hashcheck@example.com", diet="nonveg")
    rest_id, d1, d2 = _find_open_restaurant_with_two_dishes(session_factory)

    # Unit check on compute_cart_hash helper
    h_ab = compute_cart_hash(rest_id, [(d1, 2, 10000), (d2, 1, 20000)])
    h_ba = compute_cart_hash(rest_id, [(d2, 1, 20000), (d1, 2, 10000)])
    h_qty = compute_cart_hash(rest_id, [(d1, 3, 10000), (d2, 1, 20000)])
    h_rest = compute_cart_hash("R999", [(d1, 2, 10000), (d2, 1, 20000)])
    assert h_ab == h_ba
    assert len(h_ab) == 64
    assert h_ab != h_qty
    assert h_ab != h_rest

    # End-to-end cart test: add d1 then d2
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": d1, "quantity": 2}).status_code == 201
    res_order1 = client.post("/api/cart/items", headers=headers, json={"dish_id": d2, "quantity": 1})
    hash_order1 = res_order1.json()["cart_hash"]

    # Change quantity -> hash MUST change
    d1_item_id = next(i["item_id"] for i in res_order1.json()["items"] if i["dish_id"] == d1)
    res_qty_changed = client.put(
        f"/api/cart/items/{d1_item_id}",
        headers=headers,
        json={"quantity": 3},
    )
    hash_qty_changed = res_qty_changed.json()["cart_hash"]
    assert hash_qty_changed != hash_order1

    # Clear cart and re-add in reversed order (d2 then d1) with original quantities -> hash MUST match
    assert client.delete("/api/cart", headers=headers).status_code == 200
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": d2, "quantity": 1}).status_code == 201
    res_order2 = client.post("/api/cart/items", headers=headers, json={"dish_id": d1, "quantity": 2})
    hash_order2 = res_order2.json()["cart_hash"]
    assert hash_order2 == hash_order1


def test_user_b_cannot_touch_user_a_cart_items(cart_env) -> None:
    client, session_factory = cart_env
    _, headers_a = _signup(client, email="cart_a@example.com", diet="nonveg")
    _, headers_b = _signup(client, email="cart_b@example.com", diet="nonveg")
    _, d1, _ = _find_open_restaurant_with_two_dishes(session_factory)

    add_a = client.post("/api/cart/items", headers=headers_a, json={"dish_id": d1, "quantity": 2})
    assert add_a.status_code == 201
    item_a_id = add_a.json()["items"][0]["item_id"]
    hash_a = add_a.json()["cart_hash"]

    # User B tries to update or delete User A's cart item ID
    assert client.put(
        f"/api/cart/items/{item_a_id}", headers=headers_b, json={"quantity": 9}
    ).status_code == 404
    assert client.delete(
        f"/api/cart/items/{item_a_id}", headers=headers_b
    ).status_code == 404

    # User B's cart stays empty
    cart_b = client.get("/api/cart", headers=headers_b)
    assert cart_b.status_code == 200
    assert cart_b.json()["items"] == []

    # User A's cart is completely unchanged
    cart_a = client.get("/api/cart", headers=headers_a)
    assert cart_a.status_code == 200
    assert len(cart_a.json()["items"]) == 1
    assert cart_a.json()["items"][0]["quantity"] == 2
    assert cart_a.json()["cart_hash"] == hash_a
