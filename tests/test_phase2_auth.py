from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import User
from backend.security import create_access_token, decode_access_token

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_JWT_SECRET = "test-only-jwt-secret-key-with-sufficient-entropy-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def auth_client(tmp_path: Path):
    db_file = tmp_path / "test_auth.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    _alembic_upgrade(db_url)
    engine = create_db_engine(db_url)
    session_factory = get_session_factory(engine)
    test_settings = Settings(
        database_url=db_url,
        environment="test",
        jwt_secret=TEST_JWT_SECRET,
        jwt_algorithm="HS256",
        jwt_expire_minutes=30,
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


def _signup(
    client: TestClient,
    *,
    email: str,
    password: str = "StrongPass!123",
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    address: str = "100 Feet Road, Indiranagar",
    default_budget: int | None = 400,
):
    return client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": password,
            "diet": diet,
            "allergens": allergens if allergens is not None else ["Peanut", "dairy", "peanut"],
            "city": city,
            "address": address,
            "default_budget": default_budget,
        },
    )


def test_signup_login_and_wrong_password_rejection(auth_client) -> None:
    client, session_factory, test_settings = auth_client

    signup_res = _signup(client, email="  Alice@Example.com  ")
    assert signup_res.status_code == 201
    signup_body = signup_res.json()
    assert signup_body["user"]["email"] == "alice@example.com"
    assert signup_body["user"]["allergens"] == ["peanut", "dairy"]
    assert "password" not in signup_body["user"]
    assert "password_hash" not in signup_body["user"]
    assert signup_body["access_token"]

    # Password must be stored as an Argon2 hash, never plaintext
    with session_factory() as session:
        stored = session.scalar(select(User).where(User.email == "alice@example.com"))
        assert stored is not None
        assert stored.password_hash.startswith("$argon2")
        assert "StrongPass!123" not in stored.password_hash

    # Duplicate email rejected (case-insensitive)
    dup_res = _signup(client, email="alice@example.com")
    assert dup_res.status_code == 409

    # Valid login returns JWT containing user_id and expiry
    login_res = client.post(
        "/api/auth/login",
        json={"email": "ALICE@example.com", "password": "StrongPass!123"},
    )
    assert login_res.status_code == 200
    token_body = login_res.json()
    assert token_body["token_type"] == "bearer"
    assert token_body["user_id"] == signup_body["user"]["id"]
    decoded_claims = jwt.decode(
        token_body["access_token"],
        TEST_JWT_SECRET,
        algorithms=["HS256"],
    )
    assert decoded_claims["user_id"] == signup_body["user"]["id"]
    assert decoded_claims["sub"] == signup_body["user"]["id"]
    assert "exp" in decoded_claims
    assert decode_access_token(token_body["access_token"], settings=test_settings) == signup_body["user"]["id"]

    # Wrong password rejected with 401
    bad_pw = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "WrongPassword!"},
    )
    assert bad_pw.status_code == 401

    # Unknown email rejected with 401
    bad_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "StrongPass!123"},
    )
    assert bad_email.status_code == 401


def test_profile_update_persists(auth_client) -> None:
    client, _, _ = auth_client
    signup_res = _signup(client, email="bob@example.com", diet="veg", allergens=["peanut"])
    token = signup_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    update_res = client.put(
        "/api/me/profile",
        headers=headers,
        json={
            "address": "Bandra West, Mumbai",
            "diet": "jain",
            "allergens": ["Gluten", "DAIRY", "gluten"],
            "city": "Mumbai",
            "default_budget": 650,
        },
    )
    assert update_res.status_code == 200
    updated = update_res.json()
    assert updated["address"] == "Bandra West, Mumbai"
    assert updated["diet"] == "jain"
    assert updated["allergens"] == ["gluten", "dairy"]
    assert updated["city"] == "Mumbai"
    assert updated["default_budget"] == 650

    # Verify persistence across a subsequent GET
    get_res = client.get("/api/me/profile", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json() == updated


def test_protected_routes_return_401_without_valid_token(auth_client) -> None:
    client, _, test_settings = auth_client
    signup_res = _signup(client, email="carol@example.com")
    user_id = signup_res.json()["user"]["id"]

    # Missing header -> 401
    assert client.get("/api/me/profile").status_code == 401
    assert client.put("/api/me/profile", json={"city": "Delhi"}).status_code == 401

    # Malformed / non-Bearer header -> 401
    assert client.get("/api/me/profile", headers={"Authorization": "Basic abc123"}).status_code == 401
    assert client.get("/api/me/profile", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401

    # Expired token -> 401
    expired_token, _ = create_access_token(
        user_id, settings=test_settings, expires_delta=timedelta(seconds=-5)
    )
    assert client.get(
        "/api/me/profile", headers={"Authorization": f"Bearer {expired_token}"}
    ).status_code == 401

    # Wrong secret -> 401
    other_settings = Settings(
        database_url=test_settings.database_url,
        environment="test",
        jwt_secret="different-wrong-secret-key-99999",
    )
    forged_token, _ = create_access_token(user_id, settings=other_settings)
    assert client.get(
        "/api/me/profile", headers={"Authorization": f"Bearer {forged_token}"}
    ).status_code == 401

    # Valid signature for deleted/nonexistent user -> 401
    ghost_token, _ = create_access_token("nonexistent-user-id", settings=test_settings)
    assert client.get(
        "/api/me/profile", headers={"Authorization": f"Bearer {ghost_token}"}
    ).status_code == 401


def test_user_a_cannot_read_or_modify_user_b_profile(auth_client) -> None:
    client, _, _ = auth_client
    a_res = _signup(client, email="usera@example.com", city="Bengaluru", diet="veg", allergens=["peanut"])
    b_res = _signup(client, email="userb@example.com", city="Chennai", diet="nonveg", allergens=["shellfish"])

    a_id = a_res.json()["user"]["id"]
    a_token = a_res.json()["access_token"]
    b_id = b_res.json()["user"]["id"]
    b_token = b_res.json()["access_token"]
    a_headers = {"Authorization": f"Bearer {a_token}"}
    b_headers = {"Authorization": f"Bearer {b_token}"}

    # Query param attempting to target User B is ignored; endpoint stays scoped to User A
    get_res = client.get(f"/api/me/profile?user_id={b_id}", headers=a_headers)
    assert get_res.status_code == 200
    assert get_res.json()["id"] == a_id
    assert get_res.json()["email"] == "usera@example.com"

    # Attempt to pass User B's id in PUT body is rejected (extra="forbid" -> 422)
    put_res = client.put(
        "/api/me/profile",
        headers=a_headers,
        json={"id": b_id, "city": "HackedCity"},
    )
    assert put_res.status_code == 422

    put_user_id_res = client.put(
        "/api/me/profile",
        headers=a_headers,
        json={"user_id": b_id, "city": "HackedCity"},
    )
    assert put_user_id_res.status_code == 422

    # Path-based targeting of another user's profile does not exist
    assert client.get(f"/api/users/{b_id}/profile", headers=a_headers).status_code == 404
    assert client.put(
        f"/api/users/{b_id}/profile", headers=a_headers, json={"city": "HackedCity"}
    ).status_code == 404

    # Confirm User B's profile is completely unchanged
    b_check = client.get("/api/me/profile", headers=b_headers)
    assert b_check.status_code == 200
    assert b_check.json()["id"] == b_id
    assert b_check.json()["city"] == "Chennai"
    assert b_check.json()["diet"] == "nonveg"
    assert b_check.json()["allergens"] == ["shellfish"]


@pytest.mark.parametrize("bad_diet", ["vegan", "keto", "vegetarian", "omnivore", "", "VEG"])
def test_invalid_diet_returns_422_on_signup_and_update(auth_client, bad_diet: str) -> None:
    client, _, _ = auth_client

    signup_res = _signup(client, email="dietcheck@example.com", diet=bad_diet)
    assert signup_res.status_code == 422

    ok_res = _signup(client, email="dietok@example.com", diet="veg")
    assert ok_res.status_code == 201
    token = ok_res.json()["access_token"]

    update_res = client.put(
        "/api/me/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={"diet": bad_diet},
    )
    assert update_res.status_code == 422


@pytest.mark.parametrize("allowed_diet", ["veg", "nonveg", "jain", "eggetarian"])
def test_all_four_allowed_diets_succeed(auth_client, allowed_diet: str) -> None:
    client, _, _ = auth_client
    res = _signup(client, email=f"{allowed_diet}@example.com", diet=allowed_diet)
    assert res.status_code == 201
    assert res.json()["user"]["diet"] == allowed_diet
