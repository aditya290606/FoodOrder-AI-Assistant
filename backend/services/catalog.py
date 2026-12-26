"""Catalog read services: ETA calculation, diet/allergen safety, search, and menus.

Shared between the FastAPI REST API and the MCP server so filtering, safety
flagging, and ETA calculations have a single source of truth.
"""

from __future__ import annotations

import math
from statistics import mean

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings, get_settings
from backend.models import DietEnum, Dish, Restaurant, User, VegTypeEnum
from backend.schemas import (
    DishMenuItem,
    RestaurantMenuResponse,
    RestaurantSearchItem,
    RestaurantSearchResponse,
)
from backend.services.guardrails import wrap_untrusted_text

SUPPORTED_CITIES: tuple[str, ...] = (
    "Bengaluru",
    "Chennai",
    "Delhi",
    "Hyderabad",
    "Mumbai",
    "Pune",
)

CITY_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "banglore": "Bengaluru",
    "bengalooru": "Bengaluru",
    "bengluru": "Bengaluru",
    "blr": "Bengaluru",
    "chennai": "Chennai",
    "madras": "Chennai",
    "maa": "Chennai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "ncr": "Delhi",
    "del": "Delhi",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
    "secunderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "bom": "Mumbai",
    "pune": "Pune",
    "poona": "Pune",
    "pnq": "Pune",
}


def normalize_city(city: str | None) -> str | None:
    """Normalize common city spellings/aliases to canonical seeded city names.

    Returns the canonical name when matched, otherwise returns the trimmed input
    (or None if blank).
    """
    if city is None:
        return None
    cleaned = " ".join(city.strip().split())
    if not cleaned:
        return None
    return CITY_ALIASES.get(cleaned.lower(), cleaned)


# Default city-center coordinates derived from the mean lat/lng of seeded
# restaurants in each city. Used when a user has no explicit lat/lng coordinates.
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.96801, 77.58710),
    "chennai": (13.06893, 80.27467),
    "delhi": (28.62248, 77.21457),
    "hyderabad": (17.38923, 78.48036),
    "mumbai": (19.05897, 72.87822),
    "pune": (18.51159, 73.87447),
}

EARTH_RADIUS_KM = 6371.0


class RestaurantNotFoundError(Exception):
    """Raised when a restaurant ID does not exist."""


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two lat/lng points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def compute_eta_minutes(
    prep_time_minutes: float,
    distance_km: float,
    *,
    minutes_per_km: float | None = None,
    settings: Settings | None = None,
) -> int:
    """Compute delivery ETA = prep_time_minutes + distance_km * MINUTES_PER_KM."""
    rate = (
        minutes_per_km
        if minutes_per_km is not None
        else (settings or get_settings()).minutes_per_km
    )
    travel_minutes = distance_km * rate
    return int(round(prep_time_minutes + travel_minutes))


def resolve_user_coordinates(
    user_lat: float | None,
    user_lng: float | None,
    restaurant_city: str,
    user_city: str | None = None,
) -> tuple[float, float]:
    """Resolve coordinates for ETA calculation.

    Uses explicit (user_lat, user_lng) when both are provided. Otherwise falls
    back to the default city-center coordinate for `restaurant_city` (or
    `user_city` when matching/available).
    """
    if user_lat is not None and user_lng is not None:
        return user_lat, user_lng

    rest_key = (normalize_city(restaurant_city) or restaurant_city.strip()).lower()
    if user_city:
        user_key = (normalize_city(user_city) or user_city.strip()).lower()
        if user_key == rest_key and user_key in CITY_CENTERS:
            return CITY_CENTERS[user_key]
    if rest_key in CITY_CENTERS:
        return CITY_CENTERS[rest_key]
    if user_city:
        user_fallback = (normalize_city(user_city) or user_city.strip()).lower()
        if user_fallback in CITY_CENTERS:
            return CITY_CENTERS[user_fallback]
    return CITY_CENTERS["bengaluru"]


def evaluate_dish_safety(dish: Dish, user_diet: DietEnum, user_allergens: list[str]) -> tuple[bool, list[str]]:
    """Determine whether a dish is safe for a user's diet and allergen profile.

    Returns (safe_for_user, unsafe_reasons). Never raises; callers decide whether
    to flag (get_menu) or reject (add_to_cart, preview_order, place_order).
    """
    reasons: list[str] = []

    if user_diet == DietEnum.jain:
        if dish.veg_type != VegTypeEnum.veg or not dish.jain_friendly:
            reasons.append("not jain-friendly")
    elif user_diet == DietEnum.veg:
        if dish.veg_type != VegTypeEnum.veg:
            reasons.append(f"conflicts with veg diet (dish is {dish.veg_type.value})")
    elif user_diet == DietEnum.eggetarian:
        if dish.veg_type == VegTypeEnum.nonveg:
            reasons.append("conflicts with eggetarian diet (dish is nonveg)")

    user_allergen_set = {a.strip().lower() for a in user_allergens if a and a.strip()}
    dish_allergen_set = {a.strip().lower() for a in (dish.allergens or []) if a and a.strip()}
    conflicts = sorted(user_allergen_set & dish_allergen_set)
    for allergen in conflicts:
        reasons.append(f"contains allergen: {allergen}")

    return len(reasons) == 0, reasons


def _dish_matches_search_filters(
    dish: Dish,
    *,
    veg_only: bool,
    jain_only: bool,
    max_price: int | None,
) -> bool:
    if veg_only and dish.veg_type != VegTypeEnum.veg:
        return False
    if jain_only and (dish.veg_type != VegTypeEnum.veg or not dish.jain_friendly):
        return False
    if max_price is not None and dish.price > max_price:
        return False
    return True


def _dish_matches_query(dish: Dish, restaurant: Restaurant, query_tokens: list[str]) -> bool:
    if not query_tokens:
        return True
    haystack = f"{restaurant.name} {restaurant.cuisine} {dish.name}".lower()
    return all(token in haystack for token in query_tokens)


def search_restaurants(
    session: Session,
    *,
    user: User | None = None,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    city: str | None = None,
    user_lat: float | None = None,
    user_lng: float | None = None,
    limit: int = 20,
    offset: int = 0,
    settings: Settings | None = None,
) -> RestaurantSearchResponse:
    """Search open restaurants matching all requested filters with computed ETA."""
    cfg = settings or get_settings()

    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.is_open.is_(True))
    )
    if cuisine and cuisine.strip():
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    effective_city = normalize_city(city) or (
        normalize_city(user.city) if user is not None else None
    )
    if effective_city:
        stmt = stmt.where(func.lower(Restaurant.city) == effective_city.lower())
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    query_tokens = [tok.lower() for tok in (query or "").split() if tok.strip()]

    restaurants = session.scalars(stmt).all()
    user_city = user.city if user is not None else None

    matches: list[RestaurantSearchItem] = []
    for rest in restaurants:
        if not rest.is_open:
            continue

        all_dishes = rest.dishes
        if not all_dishes:
            continue

        matching_dishes = [
            d
            for d in all_dishes
            if _dish_matches_search_filters(
                d,
                veg_only=veg_only,
                jain_only=jain_only,
                max_price=max_price,
            )
            and _dish_matches_query(d, rest, query_tokens)
        ]
        if not matching_dishes:
            continue

        origin_lat, origin_lng = resolve_user_coordinates(
            user_lat=user_lat,
            user_lng=user_lng,
            restaurant_city=rest.city,
            user_city=user_city,
        )
        dist_km = haversine_km(origin_lat, origin_lng, rest.lat, rest.lng)
        prep_minutes = int(round(mean(d.prep_minutes for d in all_dishes)))
        eta = compute_eta_minutes(prep_minutes, dist_km, settings=cfg)

        if max_eta_minutes is not None and eta > max_eta_minutes:
            continue

        matches.append(
            RestaurantSearchItem(
                id=rest.id,
                name=rest.name,
                city=rest.city,
                cuisine=rest.cuisine,
                text_data=wrap_untrusted_text(rest.description),
                lat=rest.lat,
                lng=rest.lng,
                rating=rest.rating,
                open_hours=rest.open_hours,
                is_open=rest.is_open,
                price_band=rest.price_band,
                distance_km=round(dist_km, 2),
                prep_time_minutes=prep_minutes,
                eta_minutes=eta,
                min_dish_price=min(d.price for d in matching_dishes),
            )
        )

    matches.sort(key=lambda r: (-r.rating, r.eta_minutes, r.id))
    total = len(matches)
    page = matches[offset : offset + limit]
    return RestaurantSearchResponse(
        items=page,
        total=total,
        limit=limit,
        offset=offset,
    )


def get_menu(
    session: Session,
    restaurant_id: str,
    *,
    user: User,
    user_lat: float | None = None,
    user_lng: float | None = None,
    settings: Settings | None = None,
) -> RestaurantMenuResponse:
    """Return a restaurant's menu with per-dish `safe_for_user` safety flags."""
    cfg = settings or get_settings()
    restaurant = session.scalar(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id)
    )
    if restaurant is None:
        raise RestaurantNotFoundError(f"Restaurant '{restaurant_id}' not found.")

    origin_lat, origin_lng = resolve_user_coordinates(
        user_lat=user_lat,
        user_lng=user_lng,
        restaurant_city=restaurant.city,
        user_city=user.city,
    )
    dist_km = haversine_km(origin_lat, origin_lng, restaurant.lat, restaurant.lng)
    prep_minutes = (
        int(round(mean(d.prep_minutes for d in restaurant.dishes)))
        if restaurant.dishes
        else 0
    )
    eta = compute_eta_minutes(prep_minutes, dist_km, settings=cfg)

    sorted_dishes = sorted(restaurant.dishes, key=lambda d: d.id)
    dish_items: list[DishMenuItem] = []
    for dish in sorted_dishes:
        is_safe, reasons = evaluate_dish_safety(dish, user.diet, user.allergens or [])
        dish_items.append(
            DishMenuItem(
                id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                text_data=wrap_untrusted_text(""),
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens or []),
                price=dish.price,
                price_paise=dish.price_paise,
                prep_minutes=dish.prep_minutes,
                rating=dish.rating,
                safe_for_user=is_safe,
                unsafe_reasons=reasons,
            )
        )

    return RestaurantMenuResponse(
        restaurant=RestaurantSearchItem(
            id=restaurant.id,
            name=restaurant.name,
            city=restaurant.city,
            cuisine=restaurant.cuisine,
            text_data=wrap_untrusted_text(restaurant.description),
            lat=restaurant.lat,
            lng=restaurant.lng,
            rating=restaurant.rating,
            open_hours=restaurant.open_hours,
            is_open=restaurant.is_open,
            price_band=restaurant.price_band,
            distance_km=round(dist_km, 2),
            prep_time_minutes=prep_minutes,
            eta_minutes=eta,
            min_dish_price=min((d.price for d in restaurant.dishes), default=0),
        ),
        dishes=dish_items,
    )
