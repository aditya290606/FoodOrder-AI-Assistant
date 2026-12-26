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
from backend.models import Dish, Restaurant, User
from backend.services.catalog import compute_eta_minutes, haversine_km, search_restaurants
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
    assert body["total"] == 18
    assert all(item["city"] == "Bengaluru" for item in body["items"])
    assert all(item["is_open"] is True for item in body["items"])
    assert {item["id"] for item in body["items"]}.isdisjoint(closed_ids)

    # Check across all 6 seeded cities explicitly to confirm all 9 closed restaurants are excluded
    all_returned_ids: set[str] = set()
    for city_name in ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"):
        city_res = client.get(f"/api/restaurants?city={city_name}&limit=100", headers=headers)
        assert city_res.status_code == 200
        city_body = city_res.json()
        assert all(item["is_open"] is True for item in city_body["items"])
        all_returned_ids.update(item["id"] for item in city_body["items"])
    assert len(all_returned_ids) == 111
    assert all_returned_ids.isdisjoint(closed_ids)

    # Even explicitly targeting a closed restaurant's city/cuisine never includes it
    r013_res = client.get(
        "/api/restaurants?city=Bengaluru&cuisine=Street%20Food&limit=100",
        headers=headers,
    )
    assert r013_res.status_code == 200
    assert "R013" not in {item["id"] for item in r013_res.json()["items"]}


def test_search_defaults_to_user_city_hyderabad(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(client, email="hyduser@example.com", city="Hyderabad")

    # REST endpoint with no city argument defaults to the authenticated user's city (Hyderabad)
    res = client.get("/api/restaurants?limit=100", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 19
    assert len(body["items"]) == 19
    assert all(item["city"] == "Hyderabad" for item in body["items"])

    # Service layer directly with city omitted also defaults to user.city
    with session_factory() as session:
        hyd_user = session.scalar(select(User).where(User.email == "hyduser@example.com"))
        assert hyd_user is not None
        svc_res = search_restaurants(session, user=hyd_user, limit=100)
        assert svc_res.total == 19
        assert all(item.city == "Hyderabad" for item in svc_res.items)


def test_search_explicit_city_overrides_user_city(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(client, email="hydoverride@example.com", city="Hyderabad")

    # Explicit city argument overrides the user's default city (Hyderabad -> Mumbai)
    res = client.get("/api/restaurants?city=Mumbai&limit=100", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 18
    assert len(body["items"]) == 18
    assert all(item["city"] == "Mumbai" for item in body["items"])

    # Service layer directly
    with session_factory() as session:
        hyd_user = session.scalar(select(User).where(User.email == "hydoverride@example.com"))
        assert hyd_user is not None
        svc_res = search_restaurants(session, user=hyd_user, city="Mumbai", limit=100)
        assert svc_res.total == 18
        assert all(item.city == "Mumbai" for item in svc_res.items)


def test_search_filters_alone_and_combined_plus_pagination(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(client, email="filteruser@example.com", city="Bengaluru")

    # Default pagination: limit=20, offset=0; defaults to user's city (Bengaluru: 18 open)
    default_res = client.get("/api/restaurants", headers=headers)
    assert default_res.status_code == 200
    default_body = default_res.json()
    assert default_body["limit"] == 20
    assert default_body["offset"] == 0
    assert default_body["total"] == 18
    assert len(default_body["items"]) == 18
    assert all(item["city"] == "Bengaluru" for item in default_body["items"])

    # Second page has no overlap with first page
    page1_res = client.get("/api/restaurants?limit=5&offset=0", headers=headers)
    page2_res = client.get("/api/restaurants?limit=5&offset=5", headers=headers)
    assert page1_res.status_code == 200
    assert page2_res.status_code == 200
    ids_p1 = {x["id"] for x in page1_res.json()["items"]}
    ids_p2 = {x["id"] for x in page2_res.json()["items"]}
    assert len(ids_p1) == 5
    assert len(ids_p2) == 5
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


def test_search_normalizes_city_aliases_and_typos(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    # Signup with common typo "banglore" (exact user-reported case)
    headers = _signup_and_headers(client, email="banglore@example.com", city="banglore")

    # Profile city normalized to canonical Bengaluru
    prof = client.get("/api/me/profile", headers=headers)
    assert prof.status_code == 200
    assert prof.json()["city"] == "Bengaluru"

    # Default search returns all 18 open Bengaluru restaurants instead of 0
    res = client.get("/api/restaurants?limit=100", headers=headers)
    assert res.status_code == 200
    assert res.json()["total"] == 18
    assert all(item["city"] == "Bengaluru" for item in res.json()["items"])

    # Explicit alias override: "bombay" -> Mumbai (18 open)
    bombay_res = client.get("/api/restaurants?city=bombay&limit=100", headers=headers)
    assert bombay_res.status_code == 200
    assert bombay_res.json()["total"] == 18
    assert all(item["city"] == "Mumbai" for item in bombay_res.json()["items"])

    # Even if a legacy DB row still holds raw "banglore", service search normalizes it
    with session_factory() as session:
        legacy_user = session.scalar(select(User).where(User.email == "banglore@example.com"))
        assert legacy_user is not None
        legacy_user.city = "banglore"
        session.commit()
        svc_res = search_restaurants(session, user=legacy_user, limit=100)
        assert svc_res.total == 18
        assert all(item.city == "Bengaluru" for item in svc_res.items)


def test_search_query_matches_dish_and_restaurant_names(catalog_env) -> None:
    client, session_factory, _ = catalog_env
    headers = _signup_and_headers(client, email="queryuser@example.com", city="Bengaluru")

    dosa_res = client.get("/api/restaurants?query=dosa&limit=100", headers=headers)
    assert dosa_res.status_code == 200
    dosa_body = dosa_res.json()
    assert dosa_body["total"] > 0
    assert all(item["city"] == "Bengaluru" for item in dosa_body["items"])
    with session_factory() as session:
        for item in dosa_body["items"]:
            rest = session.get(Restaurant, item["id"])
            assert rest is not None
            assert (
                "dosa" in rest.name.lower()
                or "dosa" in rest.cuisine.lower()
                or any("dosa" in d.name.lower() for d in rest.dishes)
            )

    # Multi-word dish query combined with veg_only & max_price
    rice_res = client.get(
        "/api/restaurants?query=fried+rice&veg_only=true&max_price=400&limit=100",
        headers=headers,
    )
    assert rice_res.status_code == 200
    assert rice_res.json()["total"] > 0
    assert all(item["min_dish_price"] <= 400 for item in rice_res.json()["items"])

    # Unmatched item cleanly returns empty list
    none_res = client.get("/api/restaurants?query=unicornpizza", headers=headers)
    assert none_res.status_code == 200
    assert none_res.json()["total"] == 0
    assert none_res.json()["items"] == []
