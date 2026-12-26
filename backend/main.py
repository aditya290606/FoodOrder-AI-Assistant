from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker
from starlette.routing import BaseRoute, Match
from starlette.types import Receive, Scope, Send

from backend.config import Settings, get_settings
from backend.routers import agent, auth, cart, groups, orders, profile, restaurants
from backend.routers import eval as eval_router
from backend.simulator import run_order_simulator
from mcp_server.context import configure_mcp_runtime
from mcp_server.server import build_mcp_asgi_app


class HealthResponse(BaseModel):
    status: str
    environment: str


class _ExactMCPRoute(BaseRoute):
    """Route `/mcp` and `/mcp/` directly to the auth-wrapped Streamable HTTP app.

    Avoids Starlette's Mount 307 redirect on `/mcp` without trailing slash.
    """

    def __init__(self, asgi_app: Any) -> None:
        self.asgi_app = asgi_app

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope["type"] == "http" and scope.get("path") in ("/mcp", "/mcp/"):
            return Match.FULL, {}
        return Match.NONE, {}

    def url_path_for(self, name: str, /, **path_params: Any):
        raise KeyError(name)

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        patched_scope = dict(scope)
        patched_scope["path"] = "/mcp"
        await self.asgi_app(patched_scope, receive, send)


def create_app(
    app_settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> FastAPI:
    settings = app_settings or get_settings()
    if app_settings is not None or session_factory is not None:
        configure_mcp_runtime(session_factory=session_factory, settings=app_settings)

    mcp_server, mcp_asgi_app = build_mcp_asgi_app()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop_event = asyncio.Event()
        sim_task: asyncio.Task[None] | None = None
        async with mcp_server.session_manager.run():
            if settings.enable_order_simulator:
                sim_task = asyncio.create_task(run_order_simulator(stop_event))
            try:
                yield
            finally:
                stop_event.set()
                if sim_task is not None:
                    sim_task.cancel()
                    try:
                        await sim_task
                    except asyncio.CancelledError:
                        pass

    app = FastAPI(
        title="Twiggy Genie Commerce API",
        version="0.1.0",
        lifespan=lifespan,
    )

    allowed_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok", environment=settings.environment)

    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(restaurants.router)
    app.include_router(cart.router)
    app.include_router(orders.router)
    app.include_router(groups.router)
    app.include_router(eval_router.router)
    app.include_router(agent.router)
    app.router.routes.append(_ExactMCPRoute(mcp_asgi_app))

    return app


app = create_app()
