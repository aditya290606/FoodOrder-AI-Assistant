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
from backend.models import Dish, Restaurant
from backend.services.catalog import compute_eta_minutes, haversine_km
from data.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_RAW_DIR = ROOT_DIR / "data" / "raw"
TEST_JWT_SECRET = "test-only-phase3a-jwt-secret-key-with-entropy-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def catalog_env(tmp_path: Path):
    db_file = tmp_path / "test_catalog.db"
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
        yield client, session_factory, test_settings

    engine.dispose()


def _signup_and_headers(
    client: TestClient,
    *,
    email: str,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> dict[str, str]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "address": f"Center, {city}",
        },
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_eta_math_fixed_input_and_haversine() -> None:
    # Fixed example: prep 20 min, 3 km away, MINUTES_PER_KM = 4 -> 32 min
    assert compute_eta_minutes(20, 3.0, minutes_per_km=4.0) == 32
    assert compute_eta_minutes(15, 2.5, minutes_per_km=4.0) == 25
    assert compute_eta_minutes(10, 0.0, minutes_per_km=4.0) == 10

    # Haversine sanity: identical point is 0 km; ~1 deg latitude is ~111.19 km
    assert haversine_km(12.97, 77.59, 12.97, 77.59) == pytest.approx(0.0, abs=1e-9)
    assert haversine_km(12.0, 77.0, 13.0, 77.0) == pytest.approx(111.19, rel=1e-2)


def test_search_requires_auth(catalog_env) -> None:
    client, _, _ = catalog_env
    assert client.get("/api/restaurants").status_code == 401
    assert client.get("/api/restaurants/R001/menu").status_code == 401


def test_search_excludes_closed_restaurants(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(client, email="closedcheck@example.com")

    with session_factory() as session:
        closed_ids = set(
            session.scalars(select(Restaurant.id).where(Restaurant.is_open.is_(False))).all()
        )
    assert len(closed_ids) == 9

    res = client.get("/api/restaurants?limit=100", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 111
    returned_ids = {item["id"] for item in body["items"]}
    assert returned_ids.isdisjoint(closed_ids)
    assert all(item["is_open"] is True for item in body["items"])

    # Even explicitly targeting a closed restaurant's city/cuisine never includes it
    r013_res = client.get(
        "/api/restaurants?city=Bengaluru&cuisine=Street%20Food&limit=100",
        headers=headers,
    )
    assert r013_res.status_code == 200
    assert "R013" not in {item["id"] for item in r013_res.json()["items"]}


def test_search_filters_alone_and_combined_plus_pagination(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(client, email="filteruser@example.com", city="Bengaluru")

    # Default pagination: limit=20, offset=0
    default_res = client.get("/api/restaurants", headers=headers)
    assert default_res.status_code == 200
    default_body = default_res.json()
    assert default_body["limit"] == 20
    assert default_body["offset"] == 0
    assert len(default_body["items"]) == 20
    assert default_body["total"] == 111

    # Second page has no overlap with first page
    page2_res = client.get("/api/restaurants?limit=20&offset=20", headers=headers)
    assert page2_res.status_code == 200
    ids_p1 = {x["id"] for x in default_body["items"]}
    ids_p2 = {x["id"] for x in page2_res.json()["items"]}
    assert ids_p1.isdisjoint(ids_p2)

    # Filter: city alone
    city_res = client.get("/api/restaurants?city=mumbai&limit=100", headers=headers)
    assert city_res.status_code == 200
    assert all(item["city"] == "Mumbai" for item in city_res.json()["items"])
    assert city_res.json()["total"] > 0

    # Filter: cuisine alone
    cuisine_res = client.get("/api/restaurants?cuisine=south%20indian&limit=100", headers=headers)
    assert cuisine_res.status_code == 200
    assert all(item["cuisine"] == "South Indian" for item in cuisine_res.json()["items"])
    assert cuisine_res.json()["total"] > 0

    # Filter: min_rating alone
    rating_res = client.get("/api/restaurants?min_rating=4.5&limit=100", headers=headers)
    assert rating_res.status_code == 200
    assert all(item["rating"] >= 4.5 for item in rating_res.json()["items"])
    assert rating_res.json()["total"] > 0

    # Filter: veg_only alone
    veg_res = client.get("/api/restaurants?veg_only=true&limit=100", headers=headers)
    assert veg_res.status_code == 200
    assert veg_res.json()["total"] > 0
    with session_factory() as session:
        for item in veg_res.json()["items"]:
            veg_dish = session.scalar(
                select(Dish.id).where(Dish.restaurant_id == item["id"], Dish.veg_type == "veg")
            )
            assert veg_dish is not None

    # Filter: jain_only alone
    jain_res = client.get("/api/restaurants?jain_only=true&limit=100", headers=headers)
    assert jain_res.status_code == 200
    assert jain_res.json()["total"] > 0
    with session_factory() as session:
        for item in jain_res.json()["items"]:
            jain_dish = session.scalar(
                select(Dish.id).where(
                    Dish.restaurant_id == item["id"],
                    Dish.veg_type == "veg",
                    Dish.jain_friendly.is_(True),
                )
            )
            assert jain_dish is not None

    # Filter: max_price alone
    price_res = client.get("/api/restaurants?max_price=150&limit=100", headers=headers)
    assert price_res.status_code == 200
    assert price_res.json()["total"] > 0
    assert all(item["min_dish_price"] <= 150 for item in price_res.json()["items"])

    # Filter: max_eta_minutes alone
    eta_res = client.get("/api/restaurants?max_eta_minutes=40&limit=100", headers=headers)
    assert eta_res.status_code == 200
    assert all(item["eta_minutes"] <= 40 for item in eta_res.json()["items"])

    # Combined filters: city + veg_only + jain_only + max_price + min_rating + max_eta_minutes
    combo_res = client.get(
        "/api/restaurants?city=Bengaluru&veg_only=true&jain_only=true&max_price=350&min_rating=3.5&max_eta_minutes=80&limit=50",
        headers=headers,
    )
    assert combo_res.status_code == 200
    combo_items = combo_res.json()["items"]
    assert len(combo_items) > 0
    with session_factory() as session:
        for item in combo_items:
            assert item["city"] == "Bengaluru"
            assert item["is_open"] is True
            assert item["rating"] >= 3.5
            assert item["eta_minutes"] <= 80
            assert item["min_dish_price"] <= 350
            matching_dish = session.scalar(
                select(Dish.id).where(
                    Dish.restaurant_id == item["id"],
                    Dish.veg_type == "veg",
                    Dish.jain_friendly.is_(True),
                    Dish.price <= 350,
                )
            )
            assert matching_dish is not None


def test_jain_user_never_gets_non_jain_dish_flagged_safe(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(client, email="jainuser@example.com", diet="jain")

    with session_factory() as session:
        r_ids = session.scalars(select(Restaurant.id).order_by(Restaurant.id).limit(15)).all()

    seen_unsafe = 0
    seen_safe = 0
    for rid in r_ids:
        res = client.get(f"/api/restaurants/{rid}/menu", headers=headers)
        assert res.status_code == 200
        dishes = res.json()["dishes"]
        assert len(dishes) == 25
        for dish in dishes:
            if dish["safe_for_user"]:
                assert dish["jain_friendly"] is True
                assert dish["veg_type"] == "veg"
                seen_safe += 1
            else:
                seen_unsafe += 1
                assert len(dish["unsafe_reasons"]) > 0

    assert seen_safe > 0
    assert seen_unsafe > 0


def test_peanut_allergy_flags_all_peanut_dishes_unsafe(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(
        client,
        email="allergic@example.com",
        diet="nonveg",
        allergens=["Peanut"],
    )

    with session_factory() as session:
        peanut_dish = session.scalars(select(Dish)).all()
        target_rests = sorted(
            {d.restaurant_id for d in peanut_dish if "peanut" in (d.allergens or [])}
        )[:15]
    assert len(target_rests) > 0

    peanut_flagged_count = 0
    for rid in target_rests:
        res = client.get(f"/api/restaurants/{rid}/menu", headers=headers)
        assert res.status_code == 200
        for dish in res.json()["dishes"]:
            if "peanut" in [a.lower() for a in dish["allergens"]]:
                assert dish["safe_for_user"] is False
                assert any("peanut" in reason for reason in dish["unsafe_reasons"])
                peanut_flagged_count += 1
            else:
                # Nonveg user with only peanut allergy should have non-peanut dishes marked safe
                assert dish["safe_for_user"] is True

    assert peanut_flagged_count > 0


def test_get_menu_unknown_restaurant_returns_404(catalog_env) -> None:
    client, _, _ = catalog_env
    headers = _signup_and_headers(client, email="menu404@example.com")
    res = client.get("/api/restaurants/R999/menu", headers=headers)
    assert res.status_code == 404
