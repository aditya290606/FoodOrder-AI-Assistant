from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from backend.config import Settings, get_settings
from backend.routers import auth, cart, eval as eval_router, orders, profile, restaurants
from backend.simulator import run_order_simulator


class HealthResponse(BaseModel):
    status: str
    environment: str


def create_app(app_settings: Settings | None = None) -> FastAPI:
    settings = app_settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop_event = asyncio.Event()
        task: asyncio.Task[None] | None = None
        if settings.enable_order_simulator:
            task = asyncio.create_task(run_order_simulator(stop_event))
        try:
            yield
        finally:
            stop_event.set()
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="Twiggy Genie Commerce API",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok", environment=settings.environment)

    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(restaurants.router)
    app.include_router(cart.router)
    app.include_router(orders.router)
    app.include_router(eval_router.router)

    return app


app = create_app()
