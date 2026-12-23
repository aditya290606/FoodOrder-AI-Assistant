"""Request-scoped auth context and shared runtime bindings for the MCP server."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Iterator

from sqlalchemy.orm import Session, sessionmaker

from backend.config import Settings, get_settings
from backend.db import get_session_factory

_current_user_id: ContextVar[str | None] = ContextVar("mcp_current_user_id", default=None)

_session_factory_override: sessionmaker[Session] | None = None
_settings_override: Settings | None = None


def configure_mcp_runtime(
    *,
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
) -> None:
    """Bind DB session factory and settings used by MCP auth middleware and tools."""
    global _session_factory_override, _settings_override
    _session_factory_override = session_factory
    _settings_override = settings


def get_mcp_session_factory() -> sessionmaker[Session]:
    if _session_factory_override is not None:
        return _session_factory_override
    return get_session_factory()


def get_mcp_settings() -> Settings:
    if _settings_override is not None:
        return _settings_override
    return get_settings()


@contextmanager
def bind_user_id(user_id: str) -> Iterator[None]:
    """Bind the verified bearer token's user_id for the duration of an MCP request."""
    token = _current_user_id.set(user_id)
    try:
        yield
    finally:
        _current_user_id.reset(token)


def get_bound_user_id() -> str:
    """Return the authenticated user_id bound by the bearer auth middleware."""
    user_id = _current_user_id.get()
    if not user_id:
        raise RuntimeError("No authenticated user context is bound for this MCP call.")
    return user_id
