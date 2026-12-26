from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db import get_db
from backend.deps import get_current_user
from backend.models import User
from backend.schemas import RestaurantMenuResponse, RestaurantSearchResponse
from backend.services.catalog import (
    RestaurantNotFoundError,
    get_menu,
    search_restaurants,
)

router = APIRouter(prefix="/api/restaurants", tags=["catalog"])


@router.get("", response_model=RestaurantSearchResponse)
def list_restaurants(
    query: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    max_price: int | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    city: str | None = Query(default=None),
    user_lat: float | None = Query(default=None, ge=-90, le=90),
    user_lng: float | None = Query(default=None, ge=-180, le=180),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RestaurantSearchResponse:
    return search_restaurants(
        db,
        user=current_user,
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        jain_only=jain_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        city=city,
        user_lat=user_lat,
        user_lng=user_lng,
        limit=limit,
        offset=offset,
        settings=settings,
    )


@router.get("/{restaurant_id}/menu", response_model=RestaurantMenuResponse)
def read_menu(
    restaurant_id: str,
    user_lat: float | None = Query(default=None, ge=-90, le=90),
    user_lng: float | None = Query(default=None, ge=-180, le=180),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RestaurantMenuResponse:
    try:
        return get_menu(
            db,
            restaurant_id,
            user=current_user,
            user_lat=user_lat,
            user_lng=user_lng,
            settings=settings,
        )
    except RestaurantNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
