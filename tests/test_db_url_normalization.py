from __future__ import annotations

import pytest

from backend.config import Settings
from backend.db import (
    create_db_engine,
    describe_database_target,
    normalize_database_url,
)


def test_normalize_database_url_converts_postgres_schemes_and_quotes() -> None:
    assert (
        normalize_database_url("postgres://user:pass@host.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://user:pass@host.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql://user:pass@host.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://user:pass@host.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url('  "postgresql://user:pass@host/db"  ')
        == "postgresql+psycopg://user:pass@host/db"
    )
    assert (
        normalize_database_url("psql 'postgresql://user:pass@host.neon.tech/neondb?sslmode=require'")
        == "postgresql+psycopg://user:pass@host.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql+psycopg://user:pass@host/db")
        == "postgresql+psycopg://user:pass@host/db"
    )
    assert normalize_database_url("sqlite:///./twiggy.db") == "sqlite:///./twiggy.db"


def test_describe_database_target_hides_credentials() -> None:
    summary = describe_database_target("postgresql://alice:super-secret@ep-cool.neon.tech:5432/neondb?sslmode=require")
    assert "super-secret" not in summary
    assert "alice" not in summary
    assert "ep-cool.neon.tech" in summary
    assert "neondb" in summary


def test_production_fails_fast_when_database_url_is_default_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    prod_settings = Settings(environment="production")
    monkeypatch.setattr("backend.db.get_settings", lambda: prod_settings)
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        create_db_engine()


def test_render_env_fails_fast_even_without_environment_production(monkeypatch: pytest.MonkeyPatch) -> None:
    dev_settings = Settings(environment="development")
    monkeypatch.setattr("backend.db.get_settings", lambda: dev_settings)
    monkeypatch.setenv("RENDER", "true")
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        create_db_engine()
