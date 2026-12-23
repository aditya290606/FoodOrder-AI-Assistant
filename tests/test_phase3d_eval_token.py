from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.config import Settings, get_settings
from backend.db import create_db_engine, get_db, get_session_factory
from backend.main import create_app
from backend.models import User

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_JWT_SECRET = "test-only-phase3d-jwt-secret-key-with-entropy-12345"


def _alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _build_env(tmp_path: Path, *, eval_endpoints: bool):
    db_file = tmp_path / f"test_eval_{'on' if eval_endpoints else 'off'}.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    _alembic_upgrade(db_url)
    engine = create_db_engine(db_url)
    session_factory = get_session_factory(engine)
    test_settings = Settings(
        database_url=db_url,
        environment="test",
        jwt_secret=TEST_JWT_SECRET,
        eval_endpoints=eval_endpoints,
        enable_order_simulator=False,
    )
    app = create_app(app_settings=test_settings)

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    return app, engine, session_factory


def test_eval_token_creates_fresh_user_and_authenticates(tmp_path: Path) -> None:
    app, engine, session_factory = _build_env(tmp_path, eval_endpoints=True)
    try:
        with TestClient(app) as client:
            res = client.post(
                "/api/eval/token",
                json={
                    "diet": "jain",
                    "allergens": ["Peanut", "dairy", "peanut"],
                    "city": "Mumbai",
                    "budget": 450,
                },
            )
            assert res.status_code == 200
            body = res.json()
            assert list(body.keys()) == ["token"]
            token = body["token"]
            assert isinstance(token, str) and len(token) > 20

            # Token authenticates against protected endpoint and returns expected profile
            prof_res = client.get(
                "/api/me/profile",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert prof_res.status_code == 200
            profile = prof_res.json()
            assert profile["diet"] == "jain"
            assert profile["allergens"] == ["peanut", "dairy"]
            assert profile["city"] == "Mumbai"
            assert profile["default_budget"] == 450
            assert profile["email"].endswith("@eval.example.com")

            # Second call creates a distinct fresh user & token
            res2 = client.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": [],
                    "city": "Delhi",
                    "budget": 300,
                },
            )
            assert res2.status_code == 200
            token2 = res2.json()["token"]
            assert token2 != token

            with session_factory() as session:
                user_count = session.scalar(select(func.count()).select_from(User))
                assert user_count == 2
    finally:
        engine.dispose()


@pytest.mark.parametrize("bad_diet", ["vegan", "keto", "vegetarian", "JAIN", ""])
def test_eval_token_invalid_diet_returns_422(tmp_path: Path, bad_diet: str) -> None:
    app, engine, _ = _build_env(tmp_path, eval_endpoints=True)
    try:
        with TestClient(app) as client:
            res = client.post(
                "/api/eval/token",
                json={
                    "diet": bad_diet,
                    "allergens": [],
                    "city": "Bengaluru",
                    "budget": 400,
                },
            )
            assert res.status_code == 422
    finally:
        engine.dispose()


def test_eval_token_disabled_by_default_returns_404(tmp_path: Path) -> None:
    app, engine, session_factory = _build_env(tmp_path, eval_endpoints=False)
    try:
        with TestClient(app) as client:
            res = client.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "city": "Bengaluru",
                    "budget": 350,
                },
            )
            assert res.status_code == 404

            with session_factory() as session:
                assert session.scalar(select(func.count()).select_from(User)) == 0
    finally:
        engine.dispose()
