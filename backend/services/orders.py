"""Order creation, lifecycle transitions, cancellation, and simulator services.

Shared between the FastAPI REST API, background order simulator, and MCP server.
Note: `create_order_from_confirmation` is intentionally NOT exposed as a REST
endpoint; it is called strictly by the confirmation flow.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings, get_settings
from backend.models import (
    Cart,
    CartItem,
    Confirmation,
    Order,
    OrderEvent,
    OrderStatusEnum,
    Restaurant,
    User,
)
from backend.schemas import (
    OrderEventRead,
    OrderPreferencesResponse,
    OrderRead,
    PreferenceDishSummary,
    RestaurantPreferenceGroup,
)
from backend.services.cart import (
    RestaurantClosedError,
    UnsafeDishError,
)
from backend.services.cart import cart_hash as compute_orm_cart_hash
from backend.services.catalog import (
    compute_eta_minutes,
    evaluate_dish_safety,
    haversine_km,
    resolve_user_coordinates,
)
from backend.services.order_events_bus import publish_order_status

# Strict forward-only state machine. No state may be skipped.
ORDER_TRANSITIONS: dict[OrderStatusEnum, OrderStatusEnum] = {
    OrderStatusEnum.placed: OrderStatusEnum.accepted,
    OrderStatusEnum.accepted: OrderStatusEnum.preparing,
    OrderStatusEnum.preparing: OrderStatusEnum.out_for_delivery,
    OrderStatusEnum.out_for_delivery: OrderStatusEnum.delivered,
}

CANCELLABLE_STATUSES: frozenset[OrderStatusEnum] = frozenset(
    {OrderStatusEnum.placed, OrderStatusEnum.accepted}
)


class OrderError(Exception):
    """Base domain error for order operations."""


class OrderNotFoundError(OrderError):
    """Raised when an order does not exist (or does not belong to the user)."""


class ConfirmationInvalidError(OrderError):
    """Raised when a confirmation cannot be used to create an order."""


class EmptyCartError(OrderError):
    """Raised when trying to create an order from an empty cart."""


class InvalidTransitionError(OrderError):
    """Raised when an order cannot advance or an expected state does not match."""


class OrderNotCancellableError(OrderError):
    """Raised when attempting to cancel an order past ACCEPTED."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _serialize_order(order: Order) -> OrderRead:
    sorted_events = sorted(order.events, key=lambda e: (e.created_at, e.id))
    return OrderRead(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        confirmation_id=order.confirmation_id,
        status=order.status,
        delivery_address=order.delivery_address,
        subtotal_paise=order.subtotal_paise,
        tax_paise=order.tax_paise,
        delivery_fee_paise=order.delivery_fee_paise,
        total_paise=order.total_paise,
        eta_minutes=order.eta_minutes,
        items_snapshot=list(order.items_snapshot or []),
        created_at=order.created_at,
        updated_at=order.updated_at,
        events=[OrderEventRead.model_validate(e) for e in sorted_events],
    )


def create_order_from_confirmation(
    session: Session,
    confirmation_id: str,
    user_id: str,
    *,
    delivery_address: str | None = None,
    tax_paise: int = 0,
    delivery_fee_paise: int = 0,
    eta_minutes: int | None = None,
    user_lat: float | None = None,
    user_lng: float | None = None,
    settings: Settings | None = None,
    preloaded_confirmation: Confirmation | None = None,
    preloaded_cart: Cart | None = None,
    skip_confirmation_checks: bool = False,
    commit: bool = True,
) -> Order:
    """Create an order from a validated confirmation ID and the user's cart.

    Enforces user ownership, expiry, single-use, cart-hash match, open
    restaurant, and diet/allergen safety. Copies dish prices into an immutable
    `items_snapshot` and writes the initial `PLACED` order event.
    When called inside `place_order`, `commit=False` keeps confirmation
    consumption, order creation, and cart clearing in one atomic transaction.
    """
    cfg = settings or get_settings()
    now = _utc_now()

    user = session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise ConfirmationInvalidError("User not found.")

    confirmation = preloaded_confirmation or session.scalar(
        select(Confirmation).where(
            Confirmation.id == confirmation_id,
            Confirmation.user_id == user_id,
        )
    )
    if confirmation is None:
        raise ConfirmationInvalidError("Confirmation not found for this user.")

    if not skip_confirmation_checks:
        if confirmation.used_at is not None:
            raise ConfirmationInvalidError("Confirmation has already been used.")
        if _as_utc(confirmation.expires_at) <= now:
            raise ConfirmationInvalidError("Confirmation has expired.")

    cart = preloaded_cart or session.scalar(
        select(Cart)
        .options(
            selectinload(Cart.items).selectinload(CartItem.dish),
            selectinload(Cart.restaurant),
        )
        .where(Cart.user_id == user_id)
    )
    if cart is None or not cart.items or not cart.restaurant_id:
        raise EmptyCartError("Cannot place an order with an empty cart.")

    restaurant: Restaurant | None = cart.restaurant or session.get(Restaurant, cart.restaurant_id)
    if restaurant is None or not restaurant.is_open:
        rest_label = f"{restaurant.name} ({restaurant.id})" if restaurant else cart.restaurant_id
        raise RestaurantClosedError(
            f"Restaurant '{rest_label}' is currently closed and cannot accept orders."
        )

    if not skip_confirmation_checks:
        # Re-verify diet and allergen safety for every item in the cart.
        for item in cart.items:
            is_safe, reasons = evaluate_dish_safety(item.dish, user.diet, user.allergens or [])
            if not is_safe:
                raise UnsafeDishError(item.dish, reasons)

        current_hash = compute_orm_cart_hash(cart)
        if current_hash != confirmation.cart_hash:
            raise ConfirmationInvalidError(
                "Cart contents have changed since confirmation was created."
            )

    # Build immutable items snapshot (copy prices/metadata, never reference live rows).
    sorted_items = sorted(cart.items, key=lambda i: (i.dish_id, i.id))
    items_snapshot: list[dict[str, object]] = []
    subtotal_paise = 0
    for item in sorted_items:
        unit_price = int(item.unit_price_paise)
        line_total = unit_price * int(item.quantity)
        subtotal_paise += line_total
        items_snapshot.append(
            {
                "dish_id": item.dish.id,
                "name": item.dish.name,
                "quantity": int(item.quantity),
                "unit_price_paise": unit_price,
                "line_total_paise": line_total,
                "veg_type": item.dish.veg_type.value,
                "jain_friendly": bool(item.dish.jain_friendly),
                "allergens": list(item.dish.allergens or []),
                "prep_minutes": int(item.dish.prep_minutes),
            }
        )

    total_paise = subtotal_paise + int(tax_paise) + int(delivery_fee_paise)

    if eta_minutes is None:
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
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=confirmation.id,
        status=OrderStatusEnum.placed,
        delivery_address=resolved_address,
        subtotal_paise=subtotal_paise,
        tax_paise=int(tax_paise),
        delivery_fee_paise=int(delivery_fee_paise),
        total_paise=total_paise,
        eta_minutes=int(eta_minutes),
        items_snapshot=items_snapshot,
    )
    session.add(order)
    session.flush()

    session.add(
        OrderEvent(
            order_id=order.id,
            event_type="PLACED",
            payload={
                "status": OrderStatusEnum.placed.value,
                "confirmation_id": confirmation.id,
                "total_paise": total_paise,
            },
        )
    )

    confirmation.used_at = now
    for item in list(cart.items):
        session.delete(item)
    cart.restaurant_id = None

    if not commit:
        session.flush()
        return order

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
        event_type=reloaded.status.value.upper(),
        eta_minutes=reloaded.eta_minutes,
        total_paise=reloaded.total_paise,
    )
    return reloaded


def advance_order_status(
    session: Session,
    order_id: str,
    *,
    expected_current_status: OrderStatusEnum | None = None,
) -> Order:
    """Advance an order by exactly one lifecycle state. Never skips states."""
    order = session.scalar(
        select(Order).options(selectinload(Order.events)).where(Order.id == order_id)
    )
    if order is None:
        raise OrderNotFoundError(f"Order '{order_id}' not found.")

    if expected_current_status is not None and order.status != expected_current_status:
        raise InvalidTransitionError(
            f"Expected order '{order_id}' to be in status '{expected_current_status.value}', "
            f"but current status is '{order.status.value}'."
        )

    next_status = ORDER_TRANSITIONS.get(order.status)
    if next_status is None:
        raise InvalidTransitionError(
            f"Order '{order_id}' in terminal status '{order.status.value}' cannot be advanced."
        )

    prev_status = order.status
    order.status = next_status
    order.updated_at = _utc_now()
    session.add(
        OrderEvent(
            order_id=order.id,
            event_type=next_status.value.upper(),
            payload={"from": prev_status.value, "to": next_status.value},
        )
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
        event_type=reloaded.status.value.upper(),
        eta_minutes=reloaded.eta_minutes,
        total_paise=reloaded.total_paise,
    )
    return reloaded


def advance_active_orders(session: Session) -> list[str]:
    """Advance every active (non-terminal) order by one state.

    Used by the background order simulator.
    """
    active_ids = session.scalars(
        select(Order.id).where(Order.status.in_(tuple(ORDER_TRANSITIONS.keys())))
    ).all()
    advanced: list[str] = []
    for oid in active_ids:
        try:
            advance_order_status(session, oid)
            advanced.append(oid)
        except (OrderNotFoundError, InvalidTransitionError):
            session.rollback()
    return advanced


def list_orders(session: Session, user: User) -> list[OrderRead]:
    """Return all orders owned strictly by `user`, newest first."""
    orders = session.scalars(
        select(Order)
        .options(selectinload(Order.events))
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc(), Order.id.desc())
    ).all()
    return [_serialize_order(o) for o in orders]


def get_order(session: Session, user: User, order_id: str) -> OrderRead:
    """Return a single order strictly scoped by `user_id`."""
    order = session.scalar(
        select(Order)
        .options(selectinload(Order.events))
        .where(Order.id == order_id, Order.user_id == user.id)
    )
    if order is None:
        raise OrderNotFoundError(f"Order '{order_id}' not found.")
    return _serialize_order(order)


def cancel_order(session: Session, user: User, order_id: str) -> OrderRead:
    """Cancel an order owned strictly by `user` if still in PLACED or ACCEPTED."""
    order = session.scalar(
        select(Order)
        .options(selectinload(Order.events))
        .where(Order.id == order_id, Order.user_id == user.id)
    )
    if order is None:
        raise OrderNotFoundError(f"Order '{order_id}' not found.")

    if order.status not in CANCELLABLE_STATUSES:
        raise OrderNotCancellableError(
            f"Order '{order_id}' cannot be cancelled in status '{order.status.value}'. "
            "Cancellation is allowed only while PLACED or ACCEPTED."
        )

    prev_status = order.status
    order.status = OrderStatusEnum.cancelled
    order.updated_at = _utc_now()
    session.add(
        OrderEvent(
            order_id=order.id,
            event_type="CANCELLED",
            payload={"from": prev_status.value, "to": OrderStatusEnum.cancelled.value},
        )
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
        event_type="CANCELLED",
        eta_minutes=reloaded.eta_minutes,
        total_paise=reloaded.total_paise,
    )
    return _serialize_order(reloaded)


def get_order_preferences(
    session: Session,
    user: User,
    *,
    limit: int = 5,
) -> OrderPreferencesResponse:
    """Derive preference memory from the user's last `limit` orders grouped by restaurant.

    Stores nothing new; queries strictly scoped by `user.id`.
    """
    recent_orders = session.scalars(
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .limit(max(1, min(limit, 20)))
    ).all()

    if not recent_orders:
        return OrderPreferencesResponse(total_orders_considered=0, groups=[])

    rest_ids = {o.restaurant_id for o in recent_orders}
    restaurants = {
        r.id: r
        for r in session.scalars(select(Restaurant).where(Restaurant.id.in_(rest_ids))).all()
    }

    grouped_orders: dict[str, list[Order]] = {}
    for ord_row in recent_orders:
        grouped_orders.setdefault(ord_row.restaurant_id, []).append(ord_row)

    groups: list[RestaurantPreferenceGroup] = []
    for rid, rows in grouped_orders.items():
        rest = restaurants.get(rid)
        dish_totals: dict[str, PreferenceDishSummary] = {}
        for row in rows:
            for item in row.items_snapshot or []:
                if not isinstance(item, dict):
                    continue
                did = str(item.get("dish_id", ""))
                if not did:
                    continue
                raw_qty = item.get("quantity", 1)
                qty = int(raw_qty) if isinstance(raw_qty, (int, float, str)) else 1
                name = str(item.get("name", did))
                existing = dish_totals.get(did)
                if existing is None:
                    dish_totals[did] = PreferenceDishSummary(
                        dish_id=did,
                        name=name,
                        quantity=qty,
                        times_ordered=1,
                    )
                else:
                    existing.quantity += qty
                    existing.times_ordered += 1

        latest = rows[0]
        groups.append(
            RestaurantPreferenceGroup(
                restaurant_id=rid,
                restaurant_name=rest.name if rest else rid,
                cuisine=rest.cuisine if rest else "",
                order_count=len(rows),
                last_ordered_at=latest.created_at,
                last_total_paise=latest.total_paise,
                items=sorted(
                    dish_totals.values(),
                    key=lambda d: (-d.times_ordered, -d.quantity, d.dish_id),
                ),
            )
        )

    groups.sort(key=lambda g: g.last_ordered_at, reverse=True)
    return OrderPreferencesResponse(
        total_orders_considered=len(recent_orders),
        groups=groups,
    )
