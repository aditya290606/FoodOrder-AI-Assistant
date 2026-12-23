"""Order preview and confirmation-gated ordering service layer.

Shared between the FastAPI REST API and the MCP server so all confirmation
invariants run in one place, in strict order, inside a single transaction.
"""

from __future__ import annotations

import threading
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings, get_settings
from backend.models import Cart, CartItem, Confirmation, Order, Restaurant, User
from backend.schemas import CartItemRead, OrderRead, PreviewOrderRead
from backend.services.cart import cart_hash as compute_orm_cart_hash
from backend.services.catalog import (
    compute_eta_minutes,
    evaluate_dish_safety,
    haversine_km,
    resolve_user_coordinates,
)
from backend.services.order_events_bus import publish_order_status
from backend.services.orders import _serialize_order, create_order_from_confirmation

# Per-confirmation thread locks used on SQLite (which ignores SELECT ... FOR UPDATE)
# so concurrent calls in multi-threaded runs serialize cleanly.
_sqlite_locks_guard = threading.Lock()
_sqlite_conf_locks: dict[str, threading.Lock] = {}


def _get_sqlite_lock(confirmation_id: str) -> threading.Lock:
    with _sqlite_locks_guard:
        lock = _sqlite_conf_locks.get(confirmation_id)
        if lock is None:
            lock = threading.Lock()
            _sqlite_conf_locks[confirmation_id] = lock
        return lock


class ConfirmationError(Exception):
    """Domain error with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_summary(
    restaurant_name: str,
    items: list[CartItemRead],
    subtotal_paise: int,
    tax_paise: int,
    delivery_fee_paise: int,
    total_paise: int,
    eta_minutes: int,
) -> str:
    lines = [f"{item.quantity}x {item.name} (₹{item.line_total_paise / 100:.2f})" for item in items]
    items_text = ", ".join(lines)
    return (
        f"Order from {restaurant_name}: {items_text}. "
        f"Subtotal ₹{subtotal_paise / 100:.2f}, Tax ₹{tax_paise / 100:.2f}, "
        f"Delivery ₹{delivery_fee_paise / 100:.2f}, Total ₹{total_paise / 100:.2f}. "
        f"ETA {eta_minutes} min."
    )


def _compute_fees(subtotal_paise: int, settings: Settings) -> tuple[int, int, int]:
    tax_paise = int(round(subtotal_paise * settings.tax_rate))
    delivery_fee_paise = int(settings.delivery_fee_paise)
    total_paise = subtotal_paise + tax_paise + delivery_fee_paise
    return tax_paise, delivery_fee_paise, total_paise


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
    """Compute an authoritative order preview and create a confirmation row.

    Enforces:
    - Non-empty cart scoped to `user`
    - Open restaurant
    - Diet and allergen safety for every cart item (`SAFETY_VIOLATION`)
    - Deterministic `cart_hash`
    - High-value (> ₹2,000 / 200000 paise): raises `HIGH_VALUE_ACK_REQUIRED` and
      does NOT create a confirmation row when `acknowledge_high_value` is False.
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
        raise ConfirmationError("EMPTY_CART", "Cannot preview an order with an empty cart.")

    restaurant: Restaurant | None = cart.restaurant or session.get(Restaurant, cart.restaurant_id)
    if restaurant is None or not restaurant.is_open:
        rest_label = f"{restaurant.name} ({restaurant.id})" if restaurant else cart.restaurant_id
        raise ConfirmationError(
            "RESTAURANT_CLOSED",
            f"Restaurant '{rest_label}' is currently closed and cannot accept orders.",
        )

    sorted_items = sorted(cart.items, key=lambda i: (i.dish_id, i.id))
    for item in sorted_items:
        is_safe, reasons = evaluate_dish_safety(item.dish, user.diet, user.allergens or [])
        if not is_safe:
            human_reasons = [r.replace("contains allergen: ", "contains ") for r in reasons]
            raise ConfirmationError(
                "SAFETY_VIOLATION",
                f"Dish '{item.dish.name}' ({item.dish.id}) is unsafe for your profile: "
                f"{', '.join(human_reasons)}.",
            )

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
    tax_paise, delivery_fee_paise, total_paise = _compute_fees(subtotal_paise, cfg)

    requires_high_value_ack = total_paise > cfg.high_value_threshold_paise
    high_value_ack = bool(acknowledge_high_value)
    if requires_high_value_ack and not high_value_ack:
        raise ConfirmationError(
            "HIGH_VALUE_ACK_REQUIRED",
            f"Order total is ₹{total_paise / 100:.2f}, which exceeds ₹"
            f"{cfg.high_value_threshold_paise / 100:.2f}. Re-run preview_order with "
            "acknowledge_high_value=true to create a confirmation.",
        )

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

    expires_at = _utc_now() + timedelta(seconds=cfg.confirmation_ttl_seconds)
    conf = Confirmation(
        user_id=user.id,
        cart_hash=c_hash,
        total_paise=total_paise,
        high_value_ack=high_value_ack,
        expires_at=expires_at,
        used_at=None,
    )
    session.add(conf)
    session.commit()
    session.refresh(conf)

    summary = _format_summary(
        restaurant_name=restaurant.name,
        items=item_reads,
        subtotal_paise=subtotal_paise,
        tax_paise=tax_paise,
        delivery_fee_paise=delivery_fee_paise,
        total_paise=total_paise,
        eta_minutes=eta_minutes,
    )

    warnings: list[str] = []
    budget_limit_paise = (
        int(user.default_budget) * 100 if user.default_budget is not None else None
    )
    budget_exceeded = bool(
        budget_limit_paise is not None and total_paise > budget_limit_paise
    )
    if budget_exceeded and budget_limit_paise is not None:
        warnings.append(
            f"Order total ₹{total_paise / 100:.2f} exceeds your soft budget of "
            f"₹{budget_limit_paise / 100:.2f}."
        )

    message = (
        f"Confirmation '{conf.id}' created (expires at {expires_at.isoformat()}). "
        "Call place_order with this confirmation_id to place your order."
    )
    if warnings:
        message = f"{message} Warning: {' '.join(warnings)}"

    return PreviewOrderRead(
        confirmation_id=conf.id,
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
        budget_exceeded=budget_exceeded,
        budget_limit_paise=budget_limit_paise,
        warnings=warnings,
        expires_at=expires_at,
        summary=summary,
        message=message,
    )


def place_order(
    session: Session,
    user: User,
    confirmation_id: str,
    *,
    user_lat: float | None = None,
    user_lng: float | None = None,
    settings: Settings | None = None,
) -> OrderRead:
    """Validate a confirmation ID in strict order and place the order atomically.

    Check order (any failure returns its specific code and creates no order):
      1. confirmation exists                -> NOT_FOUND
      2. confirmation.user_id == user.id    -> NOT_FOUND (never reveals existence)
      3. not expired                        -> EXPIRED
      4. used_at is null                    -> ALREADY_USED
      5. current cart_hash matches          -> CART_CHANGED
      6. re-run allergen & diet checks      -> SAFETY_VIOLATION
      7. total > ₹2,000 requires ack        -> HIGH_VALUE_ACK_REQUIRED
      8. restaurant is open                 -> RESTAURANT_CLOSED
    """
    cfg = settings or get_settings()
    dialect_name = session.get_bind().dialect.name
    lock_ctx = _get_sqlite_lock(confirmation_id) if dialect_name == "sqlite" else nullcontext()

    with lock_ctx:
        try:
            now = _utc_now()

            # Acquire row lock (Postgres: SELECT ... FOR UPDATE).
            stmt = (
                select(Confirmation)
                .where(Confirmation.id == confirmation_id)
                .execution_options(populate_existing=True)
            )
            if dialect_name != "sqlite":
                stmt = stmt.with_for_update()
            conf = session.scalar(stmt)

            # 1. confirmation exists
            if conf is None:
                raise ConfirmationError("NOT_FOUND", "Confirmation not found.")

            # 2. confirmation belongs to current user (do not reveal existence)
            if conf.user_id != user.id:
                raise ConfirmationError("NOT_FOUND", "Confirmation not found.")

            # 3. not expired
            if _as_utc(conf.expires_at) <= now:
                raise ConfirmationError("EXPIRED", "Confirmation has expired. Please preview the order again.")

            # 4. not already used
            if conf.used_at is not None:
                raise ConfirmationError("ALREADY_USED", "Confirmation has already been used.")

            # Load current user cart & profile fresh from DB inside the transaction.
            fresh_user = session.scalar(
                select(User).where(User.id == user.id).execution_options(populate_existing=True)
            )
            if fresh_user is None:
                raise ConfirmationError("NOT_FOUND", "User not found.")

            cart = session.scalar(
                select(Cart)
                .options(
                    selectinload(Cart.items).selectinload(CartItem.dish),
                    selectinload(Cart.restaurant),
                )
                .execution_options(populate_existing=True)
                .where(Cart.user_id == fresh_user.id)
            )

            # 5. current cart_hash == confirmation.cart_hash
            current_hash = compute_orm_cart_hash(cart) if cart is not None else None
            if cart is None or not cart.items or not cart.restaurant_id or current_hash != conf.cart_hash:
                raise ConfirmationError(
                    "CART_CHANGED",
                    "Your cart has changed since this confirmation was created. Please preview again.",
                )

            # 6. re-run allergen and diet checks on every cart item
            for item in cart.items:
                is_safe, reasons = evaluate_dish_safety(
                    item.dish, fresh_user.diet, fresh_user.allergens or []
                )
                if not is_safe:
                    human_reasons = [r.replace("contains allergen: ", "contains ") for r in reasons]
                    raise ConfirmationError(
                        "SAFETY_VIOLATION",
                        f"Dish '{item.dish.name}' ({item.dish.id}) violates your current profile: "
                        f"{', '.join(human_reasons)}.",
                    )

            # 7. if total > ₹2,000, high_value_ack must be True
            if conf.total_paise > cfg.high_value_threshold_paise and not conf.high_value_ack:
                raise ConfirmationError(
                    "HIGH_VALUE_ACK_REQUIRED",
                    f"Order total is ₹{conf.total_paise / 100:.2f}, which exceeds ₹"
                    f"{cfg.high_value_threshold_paise / 100:.2f}, and requires explicit acknowledgement.",
                )

            # 8. restaurant is open
            restaurant: Restaurant | None = cart.restaurant or session.get(Restaurant, cart.restaurant_id)
            if restaurant is None or not restaurant.is_open:
                rest_label = f"{restaurant.name} ({restaurant.id})" if restaurant else cart.restaurant_id
                raise ConfirmationError(
                    "RESTAURANT_CLOSED",
                    f"Restaurant '{rest_label}' is currently closed and cannot accept orders.",
                )

            # Compute authoritative fees matching preview_order.
            subtotal_paise = sum(int(i.quantity) * int(i.unit_price_paise) for i in cart.items)
            tax_paise, delivery_fee_paise, _ = _compute_fees(subtotal_paise, cfg)

            # Atomic conditional mark-as-used guard against any race condition.
            claim = cast(
                CursorResult[Any],
                session.execute(
                    update(Confirmation)
                    .where(Confirmation.id == conf.id, Confirmation.used_at.is_(None))
                    .values(used_at=now)
                ),
            )
            if claim.rowcount != 1:
                session.rollback()
                raise ConfirmationError("ALREADY_USED", "Confirmation has already been used.")
            conf.used_at = now

            order = create_order_from_confirmation(
                session,
                conf.id,
                fresh_user.id,
                delivery_address=cart.delivery_address or fresh_user.address,
                tax_paise=tax_paise,
                delivery_fee_paise=delivery_fee_paise,
                user_lat=user_lat,
                user_lng=user_lng,
                settings=cfg,
                preloaded_confirmation=conf,
                preloaded_cart=cart,
                skip_confirmation_checks=True,
                commit=False,
            )

            session.commit()
            session.expire(order, ["events"])
            reloaded = session.scalar(
                select(Order)
                .options(selectinload(Order.events))
                .execution_options(populate_existing=True)
                .where(Order.id == order.id)
            )
            assert reloaded is not None
            publish_order_status(
                order_id=reloaded.id,
                user_id=reloaded.user_id,
                restaurant_id=reloaded.restaurant_id,
                status=reloaded.status.value,
                event_type="PLACED",
                eta_minutes=reloaded.eta_minutes,
                total_paise=reloaded.total_paise,
            )
            return _serialize_order(reloaded)
        except ConfirmationError:
            session.rollback()
            raise
        except Exception:
            session.rollback()
            raise
