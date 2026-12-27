from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all SQLAlchemy 2.x models."""


def normalize_database_url(database_url: str) -> str:
    """Normalize PostgreSQL URLs for SQLAlchemy + psycopg v3.

    Render, Railway, and Neon dashboards commonly provide `postgres://` or
    `postgresql://` URLs (sometimes wrapped in quotes). SQLAlchemy defaults
    those schemes to psycopg2, which is not installed in this project.
    """
    cleaned = database_url.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def create_db_engine(database_url: str | None = None) -> Engine:
    settings = get_settings()
    raw_url = database_url if database_url is not None else settings.database_url
    url = normalize_database_url(raw_url)
    if (
        settings.environment.strip().lower() == "production"
        and "localhost:5432/twiggy_genie" in url
        and database_url is None
    ):
        raise RuntimeError(
            "DATABASE_URL is not configured for production. Set DATABASE_URL in your "
            "platform environment variables to your Neon/PostgreSQL connection string."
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
