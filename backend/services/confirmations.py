"""Order preview and confirmation service layer.

Shared between the FastAPI REST API and the MCP server.
Phase 4a implements `preview_order` fully; `place_order` confirmation
consumption is finalized in Phase 4b.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings, get_settings
from backend.models import Cart, CartItem, Confirmation, Restaurant, User
from backend.schemas import CartItemRead, PreviewOrderRead
from backend.services.cart import (
    RestaurantClosedError,
    UnsafeDishError,
    cart_hash as compute_orm_cart_hash,
)
from backend.services.catalog import (
    compute_eta_minutes,
    evaluate_dish_safety,
    haversine_km,
    resolve_user_coordinates,
)
from backend.services.orders import EmptyCartError


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def preview_order(
    session: Session,
    user: User,
    *,
    delivery_address: str | None = None,
    acknowledge_high_value: bool = False,
    user_lat: float | None = None,
    user_lng: float | None = None,
    settings: Settings | None = None,
) -> PreviewOrderRead:
    """Compute an authoritative order summary and (when permitted) issue a confirmation.

    Enforces:
    - Non-empty cart scoped to `user`
    - Open restaurant
    - Diet and allergen safety for every cart item
    - Deterministic `cart_hash`
    - High-value (> ₹2,000) acknowledgement: does NOT create a confirmation row
      until `acknowledge_high_value=True`.
    """
    cfg = settings or get_settings()
    cart = session.scalar(
        select(Cart)
        .options(
            selectinload(Cart.items).selectinload(CartItem.dish),
            selectinload(Cart.restaurant),
        )
        .where(Cart.user_id == user.id)
    )
    if cart is None or not cart.items or not cart.restaurant_id:
        raise EmptyCartError("Cannot preview an order with an empty cart.")

    restaurant: Restaurant | None = cart.restaurant or session.get(Restaurant, cart.restaurant_id)
    if restaurant is None or not restaurant.is_open:
        rest_label = f"{restaurant.name} ({restaurant.id})" if restaurant else cart.restaurant_id
        raise RestaurantClosedError(
            f"Restaurant '{rest_label}' is currently closed and cannot accept orders."
        )

    sorted_items = sorted(cart.items, key=lambda i: (i.dish_id, i.id))
    for item in sorted_items:
        is_safe, reasons = evaluate_dish_safety(item.dish, user.diet, user.allergens or [])
        if not is_safe:
            raise UnsafeDishError(item.dish, reasons)

    item_reads = [
        CartItemRead(
            item_id=item.id,
            dish_id=item.dish_id,
            name=item.dish.name,
            quantity=item.quantity,
            unit_price_paise=item.unit_price_paise,
            line_total_paise=item.quantity * item.unit_price_paise,
            veg_type=item.dish.veg_type,
            jain_friendly=item.dish.jain_friendly,
            allergens=list(item.dish.allergens or []),
            prep_minutes=item.dish.prep_minutes,
        )
        for item in sorted_items
    ]

    subtotal_paise = sum(i.line_total_paise for i in item_reads)
    tax_paise = int(round(subtotal_paise * cfg.tax_rate))
    delivery_fee_paise = int(cfg.delivery_fee_paise)
    total_paise = subtotal_paise + tax_paise + delivery_fee_paise

    c_hash = compute_orm_cart_hash(cart)
    assert c_hash is not None

    origin_lat, origin_lng = resolve_user_coordinates(
        user_lat=user_lat,
        user_lng=user_lng,
        restaurant_city=restaurant.city,
        user_city=user.city,
    )
    dist_km = haversine_km(origin_lat, origin_lng, restaurant.lat, restaurant.lng)
    max_prep = max(item.dish.prep_minutes for item in sorted_items)
    eta_minutes = compute_eta_minutes(max_prep, dist_km, settings=cfg)

    resolved_address = (delivery_address or cart.delivery_address or user.address or "").strip()
    if delivery_address and delivery_address.strip():
        cart.delivery_address = resolved_address

    requires_high_value_ack = total_paise > cfg.high_value_threshold_paise
    high_value_ack = bool(acknowledge_high_value)

    confirmation_id: str | None = None
    expires_at: datetime | None = None
    if requires_high_value_ack and not high_value_ack:
        message = (
            f"Order total is ₹{total_paise / 100:.2f}, which exceeds ₹"
            f"{cfg.high_value_threshold_paise / 100:.2f}. Please explicitly confirm by calling "
            "preview_order again with acknowledge_high_value=true."
        )
    else:
        expires_at = _utc_now() + timedelta(seconds=cfg.confirmation_ttl_seconds)
        conf = Confirmation(
            user_id=user.id,
            cart_hash=c_hash,
            total_paise=total_paise,
            high_value_ack=high_value_ack,
            expires_at=expires_at,
        )
        session.add(conf)
        session.commit()
        session.refresh(conf)
        confirmation_id = conf.id
        message = (
            f"Order preview ready (total ₹{total_paise / 100:.2f}, ETA {eta_minutes} min). "
            f"Use confirmation_id '{confirmation_id}' to place the order before expiry."
        )

    return PreviewOrderRead(
        confirmation_id=confirmation_id,
        cart_hash=c_hash,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        delivery_address=resolved_address,
        items=item_reads,
        subtotal_paise=subtotal_paise,
        tax_paise=tax_paise,
        delivery_fee_paise=delivery_fee_paise,
        total_paise=total_paise,
        eta_minutes=eta_minutes,
        requires_high_value_ack=requires_high_value_ack,
        high_value_ack=high_value_ack,
        expires_at=expires_at,
        message=message,
    )
