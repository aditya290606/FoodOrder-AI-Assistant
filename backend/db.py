import os
from collections.abc import Generator
from functools import lru_cache
from urllib.parse import urlsplit

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all SQLAlchemy 2.x models."""


_DEFAULT_LOCAL_PG = "localhost:5432/twiggy_genie"


def normalize_database_url(database_url: str) -> str:
    """Normalize PostgreSQL URLs for SQLAlchemy + psycopg v3.

    Handles `postgres://`, `postgresql://`, surrounding quotes, whitespace,
    and an accidental leading `psql ` prefix copied from the Neon dashboard.
    """
    cleaned = database_url.strip()
    if cleaned.lower().startswith("psql "):
        cleaned = cleaned[5:].strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def describe_database_target(database_url: str) -> str:
    """Return a secret-free host/port/db summary for logs and error messages."""
    try:
        parsed = urlsplit(normalize_database_url(database_url))
        if parsed.scheme.startswith("sqlite"):
            return f"sqlite ({parsed.path})"
        host = parsed.hostname or "<unknown-host>"
        port = parsed.port or 5432
        db_name = (parsed.path or "/").lstrip("/") or "<default>"
        return f"host={host} port={port} db={db_name}"
    except Exception:
        return "<unparseable DATABASE_URL>"


def _is_cloud_or_prod(environment: str) -> bool:
    return (
        environment.strip().lower() == "production"
        or bool(os.environ.get("RENDER"))
        or bool(os.environ.get("RAILWAY_ENVIRONMENT"))
        or bool(os.environ.get("RAILWAY_PROJECT_ID"))
        or bool(os.environ.get("FLY_APP_NAME"))
    )


def ensure_database_url_configured(url: str, *, environment: str) -> str:
    normalized = normalize_database_url(url)
    if _is_cloud_or_prod(environment) and _DEFAULT_LOCAL_PG in normalized:
        raise RuntimeError(
            "DATABASE_URL is not set on this deployment (still pointing to "
            f"{describe_database_target(normalized)}). Add your Neon/PostgreSQL "
            "connection string as DATABASE_URL in Render/Railway Environment Variables."
        )
    return normalized


def create_db_engine(database_url: str | None = None) -> Engine:
    settings = get_settings()
    raw_url = database_url if database_url is not None else settings.database_url
    url = (
        normalize_database_url(raw_url)
        if database_url is not None
        else ensure_database_url_configured(raw_url, environment=settings.environment)
    )
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    elif url.startswith("postgresql"):
        # Allow Neon serverless cold starts time to wake up.
        connect_args["connect_timeout"] = 15
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


@lru_cache
def get_engine() -> Engine:
    return create_db_engine()


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine or get_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
