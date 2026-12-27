from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from backend import models  # noqa: F401 - register all ORM tables on Base.metadata
from backend.config import get_settings
from backend.db import (
    Base,
    describe_database_target,
    ensure_database_url_configured,
    normalize_database_url,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def get_database_url() -> str:
    configured = config.get_main_option("sqlalchemy.url")
    if configured:
        return normalize_database_url(configured)
    settings = get_settings()
    return ensure_database_url_configured(
        settings.database_url,
        environment=settings.environment,
    )


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    db_url = get_database_url()
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = db_url
    connect_args: dict[str, object] = {}
    if db_url.startswith("postgresql"):
        connect_args["connect_timeout"] = 15
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    except Exception as exc:
        target = describe_database_target(db_url)
        raise RuntimeError(
            f"Database migration failed connecting to {target}. "
            "Verify DATABASE_URL points to your live PostgreSQL/Neon server (not localhost) "
            "and includes ?sslmode=require."
        ) from exc


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
