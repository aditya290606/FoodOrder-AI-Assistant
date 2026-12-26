"""Shareable group ordering service layer (Bonus feature).

Friends add items via a shared link with server-side diet/allergen safety
enforced per participant. Only the host can merge items into their cart, and
checkout still requires the standard preview_order -> Confirm flow.
"""

from __future__ import annotations

import secrets
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.models import (
    Cart,
    CartItem,
    DietEnum,
    Dish,
    GroupOrder,
    GroupOrderItem,
    Restaurant,
    User,
    VegTypeEnum,
)
from backend.schemas import CartRead
from backend.services.cart import _serialize_cart
from backend.services.catalog import evaluate_dish_safety


class GroupOrderError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class GroupDishOption(BaseModel):
    id: str
    name: str
    veg_type: VegTypeEnum
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    price_paise: int
    rating: float


class GroupOrderItemRead(BaseModel):
    id: str
    participant_name: str
    participant_diet: DietEnum
    dish_id: str
    dish_name: str
    veg_type: VegTypeEnum
    jain_friendly: bool
    quantity: int
    unit_price_paise: int
    line_total_paise: int


class GroupOrderRead(BaseModel):
    code: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    city: str
    rating: float
    status: str
    created_at: datetime
    items: list[GroupOrderItemRead] = Field(default_factory=list)
    subtotal_paise: int = 0
    is_host: bool = False
    dishes: list[GroupDishOption] = Field(default_factory=list)


def _generate_group_code() -> str:
    return f"GRP-{secrets.token_hex(3).upper()}"


def _serialize_group(group: GroupOrder, *, viewer_user_id: str | None = None) -> GroupOrderRead:
    rest = group.restaurant
    items_read = [
        GroupOrderItemRead(
            id=item.id,
            participant_name=item.participant_name,
            participant_diet=item.participant_diet,
            dish_id=item.dish_id,
            dish_name=item.dish.name,
            veg_type=item.dish.veg_type,
            jain_friendly=bool(item.dish.jain_friendly),
            quantity=int(item.quantity),
            unit_price_paise=int(item.unit_price_paise),
            line_total_paise=int(item.quantity) * int(item.unit_price_paise),
        )
        for item in sorted(group.items, key=lambda i: i.created_at)
    ]
    dishes_read = [
        GroupDishOption(
            id=d.id,
            name=d.name,
            veg_type=d.veg_type,
            jain_friendly=bool(d.jain_friendly),
            spice_level=d.spice_level,
            allergens=list(d.allergens or []),
            price=d.price,
            price_paise=d.price_paise,
            rating=d.rating,
        )
        for d in sorted(rest.dishes, key=lambda d: d.id)
    ]
    return GroupOrderRead(
        code=group.code,
        restaurant_id=group.restaurant_id,
        restaurant_name=rest.name,
        cuisine=rest.cuisine,
        city=rest.city,
        rating=rest.rating,
        status=group.status,
        created_at=group.created_at,
        items=items_read,
        subtotal_paise=sum(i.line_total_paise for i in items_read),
        is_host=bool(viewer_user_id is not None and group.host_user_id == viewer_user_id),
        dishes=dishes_read,
    )


def _load_group_by_code(session: Session, code: str) -> GroupOrder:
    clean_code = code.strip().upper()
    group = session.scalar(
        select(GroupOrder)
        .options(
            selectinload(GroupOrder.restaurant).selectinload(Restaurant.dishes),
            selectinload(GroupOrder.items).selectinload(GroupOrderItem.dish),
        )
        .execution_options(populate_existing=True)
        .where(GroupOrder.code == clean_code)
    )
    if group is None:
        raise GroupOrderError("GROUP_NOT_FOUND", f"Group order '{code}' not found.", status_code=404)
    return group


def create_group_order(session: Session, host_user: User, restaurant_id: str) -> GroupOrderRead:
    restaurant = session.scalar(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id)
    )
    if restaurant is None:
        raise GroupOrderError("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' not found.", status_code=404)
    if not restaurant.is_open:
        raise GroupOrderError(
            "RESTAURANT_CLOSED",
            f"Restaurant '{restaurant.name}' is currently closed.",
            status_code=409,
        )

    code = _generate_group_code()
    for _ in range(5):
        exists = session.scalar(select(GroupOrder.id).where(GroupOrder.code == code))
        if exists is None:
            break
        code = _generate_group_code()

    group = GroupOrder(
        code=code,
        host_user_id=host_user.id,
        restaurant_id=restaurant.id,
        status="open",
    )
    session.add(group)
    session.commit()
    reloaded = _load_group_by_code(session, code)
    return _serialize_group(reloaded, viewer_user_id=host_user.id)


def get_group_order(session: Session, code: str, *, viewer_user_id: str | None = None) -> GroupOrderRead:
    """Return group order view without exposing host email, user_id, or address."""
    group = _load_group_by_code(session, code)
    return _serialize_group(group, viewer_user_id=viewer_user_id)


def add_group_item(
    session: Session,
    code: str,
    *,
    participant_name: str,
    participant_diet: DietEnum,
    participant_allergens: list[str],
    dish_id: str,
    quantity: int,
) -> GroupOrderRead:
    clean_name = " ".join(participant_name.strip().split())
    if not clean_name:
        raise GroupOrderError("INVALID_NAME", "Please enter your name.", status_code=422)
    if quantity < 1 or quantity > 10:
        raise GroupOrderError("INVALID_QUANTITY", "Quantity must be between 1 and 10.", status_code=422)

    group = _load_group_by_code(session, code)
    if group.status != "open":
        raise GroupOrderError("GROUP_CLOSED", "This group order is no longer accepting items.", status_code=409)
    if not group.restaurant.is_open:
        raise GroupOrderError("RESTAURANT_CLOSED", "This restaurant is currently closed.", status_code=409)

    dish = session.get(Dish, dish_id)
    if dish is None or dish.restaurant_id != group.restaurant_id:
        raise GroupOrderError("DISH_NOT_FOUND", "Dish not found on this group's restaurant menu.", status_code=404)

    cleaned_allergens = sorted({a.strip().lower() for a in participant_allergens if a and a.strip()})
    is_safe, reasons = evaluate_dish_safety(dish, participant_diet, cleaned_allergens)
    if not is_safe:
        human_reasons = [r.replace("contains allergen: ", "contains ") for r in reasons]
        raise GroupOrderError(
            "UNSAFE_DISH",
            f"Cannot add '{dish.name}': {', '.join(human_reasons)}.",
            status_code=422,
        )

    session.add(
        GroupOrderItem(
            group_order_id=group.id,
            participant_name=clean_name,
            participant_diet=participant_diet,
            participant_allergens=cleaned_allergens,
            dish_id=dish.id,
            quantity=quantity,
            unit_price_paise=dish.price_paise,
        )
    )
    session.commit()
    reloaded = _load_group_by_code(session, group.code)
    return _serialize_group(reloaded)


def remove_group_item(session: Session, code: str, item_id: str) -> GroupOrderRead:
    group = _load_group_by_code(session, code)
    if group.status != "open":
        raise GroupOrderError("GROUP_CLOSED", "This group order is no longer editable.", status_code=409)
    target = next((i for i in group.items if i.id == item_id), None)
    if target is None:
        raise GroupOrderError("ITEM_NOT_FOUND", "Group item not found.", status_code=404)
    session.delete(target)
    session.commit()
    reloaded = _load_group_by_code(session, group.code)
    return _serialize_group(reloaded)


def merge_group_into_host_cart(session: Session, host_user: User, code: str) -> CartRead:
    """Merge all group order items into the host's cart for preview & confirmation.

    Enforces:
    - Host-only authorization (`GROUP_FORBIDDEN` -> 403 for any other user).
    - Restaurant is open.
    - Host does NOT bypass diet/allergen safety: every merged dish is verified
      against the host's profile (raises 422 if unsafe) so invariants stay intact.
    - Does NOT place any order; host must still call preview_order and Confirm.
    """
    group = _load_group_by_code(session, code)
    if group.host_user_id != host_user.id:
        raise GroupOrderError(
            "GROUP_FORBIDDEN",
            "Only the group order host can merge items into their cart.",
            status_code=403,
        )
    if group.status != "open":
        raise GroupOrderError("GROUP_CLOSED", "This group order has already been merged or closed.", status_code=409)
    if not group.items:
        raise GroupOrderError("GROUP_EMPTY", "No items in this group order yet.", status_code=422)
    if not group.restaurant.is_open:
        raise GroupOrderError("RESTAURANT_CLOSED", "Restaurant is currently closed.", status_code=409)

    aggregated: dict[str, tuple[Dish, int]] = {}
    for item in group.items:
        is_safe, reasons = evaluate_dish_safety(item.dish, host_user.diet, host_user.allergens or [])
        if not is_safe:
            human_reasons = [r.replace("contains allergen: ", "contains ") for r in reasons]
            raise GroupOrderError(
                "SAFETY_VIOLATION",
                f"Cannot merge '{item.dish.name}' into host cart: {', '.join(human_reasons)}.",
                status_code=422,
            )
        prev_qty = aggregated[item.dish_id][1] if item.dish_id in aggregated else 0
        aggregated[item.dish_id] = (item.dish, min(10, prev_qty + int(item.quantity)))

    cart = session.scalar(
        select(Cart)
        .options(selectinload(Cart.items))
        .where(Cart.user_id == host_user.id)
    )
    if cart is None:
        cart = Cart(user_id=host_user.id, delivery_address=host_user.address)
        session.add(cart)
        session.flush()
    else:
        for existing in list(cart.items):
            session.delete(existing)
        session.flush()

    cart.restaurant_id = group.restaurant_id
    for dish_id, (dish, qty) in aggregated.items():
        session.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish_id,
                quantity=qty,
                unit_price_paise=dish.price_paise,
            )
        )

    group.status = "merged"
    session.commit()

    reloaded_cart = session.scalar(
        select(Cart)
        .options(
            selectinload(Cart.items).selectinload(CartItem.dish),
            selectinload(Cart.restaurant),
        )
        .execution_options(populate_existing=True)
        .where(Cart.user_id == host_user.id)
    )
    assert reloaded_cart is not None
    return _serialize_cart(reloaded_cart)
