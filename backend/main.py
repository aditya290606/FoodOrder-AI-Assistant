from fastapi import FastAPI
from pydantic import BaseModel

from backend.config import get_settings
from backend.routers import auth, cart, profile, restaurants


class HealthResponse(BaseModel):
    status: str
    environment: str


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Twiggy Genie Commerce API",
        version="0.1.0",
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok", environment=settings.environment)

    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(restaurants.router)
    app.include_router(cart.router)

    return app


app = create_app()
