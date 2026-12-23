"""Shopping cart service layer.

Shared between the FastAPI REST API and the MCP server so single-restaurant,
diet/allergen safety, quantity bounds, user isolation, and deterministic cart
hashing are enforced in exactly one place.
"""

from __future__ import annotations

import hashlib
import json
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.models import Cart, CartItem, Dish, Restaurant, User
from backend.schemas import CartItemRead, CartRead
from backend.services.catalog import evaluate_dish_safety

MIN_ITEM_QUANTITY = 1
MAX_ITEM_QUANTITY = 10


class CartError(Exception):
    """Base domain error for cart operations."""


class DishNotFoundError(CartError):
    """Raised when a dish ID does not exist."""


class CartItemNotFoundError(CartError):
    """Raised when a cart item ID does not exist for the current user."""


class InvalidQuantityError(CartError):
    """Raised when quantity falls outside 1..10."""


class RestaurantMismatchError(CartError):
    """Raised when adding a dish from a different restaurant than the active cart."""


class RestaurantClosedError(CartError):
    """Raised when adding a dish from a closed restaurant."""


class UnsafeDishError(CartError):
    """Raised when a dish violates the user's diet or allergen profile."""

    def __init__(self, dish: Dish, reasons: list[str]) -> None:
        self.dish_id = dish.id
        self.reasons = reasons
        human_reasons = [r.replace("contains allergen: ", "contains ") for r in reasons]
        super().__init__(
            f"Dish '{dish.name}' ({dish.id}) is unsafe for your profile: "
            f"{', '.join(human_reasons)}."
        )


def compute_cart_hash(
    restaurant_id: str | None,
    items: Iterable[tuple[str, int, int]],
) -> str | None:
    """Compute a deterministic SHA-256 hex digest for a cart snapshot.

    Hashes canonical JSON of `restaurant_id` and the sorted list of
    `(dish_id, quantity, unit_price_paise)` tuples. Returns None for an empty cart.
    """
    normalized_items = sorted(
        (str(dish_id), int(quantity), int(unit_price_paise))
        for dish_id, quantity, unit_price_paise in items
    )
    if not normalized_items or restaurant_id is None:
        return None
    payload = {
        "restaurant_id": restaurant_id,
        "items": [
            {
                "dish_id": dish_id,
                "quantity": quantity,
                "unit_price_paise": unit_price_paise,
            }
            for dish_id, quantity, unit_price_paise in normalized_items
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def cart_hash(cart: Cart) -> str | None:
    """Compute the deterministic SHA-256 hash for an ORM Cart instance."""
    return compute_cart_hash(
        cart.restaurant_id,
        ((item.dish_id, item.quantity, item.unit_price_paise) for item in cart.items),
    )


def _validate_quantity(quantity: int) -> None:
    if not (MIN_ITEM_QUANTITY <= quantity <= MAX_ITEM_QUANTITY):
        raise InvalidQuantityError(
            f"Quantity must be between {MIN_ITEM_QUANTITY} and {MAX_ITEM_QUANTITY}."
        )


def _load_cart(session: Session, user_id: str) -> Cart | None:
    return session.scalar(
        select(Cart)
        .options(
            selectinload(Cart.items).selectinload(CartItem.dish),
            selectinload(Cart.restaurant),
        )
        .where(Cart.user_id == user_id)
    )


def _get_or_create_cart(session: Session, user: User) -> Cart:
    cart = _load_cart(session, user.id)
    if cart is None:
        cart = Cart(
            user_id=user.id,
            restaurant_id=None,
            delivery_address=user.address or None,
        )
        session.add(cart)
        session.flush()
        # Reload with relationships cleanly attached
        cart = _load_cart(session, user.id)
        assert cart is not None
    return cart


def _assert_dish_safe(dish: Dish, user: User) -> None:
    is_safe, reasons = evaluate_dish_safety(dish, user.diet, user.allergens or [])
    if not is_safe:
        raise UnsafeDishError(dish, reasons)


def _serialize_cart(cart: Cart) -> CartRead:
    sorted_items = sorted(cart.items, key=lambda i: (i.dish_id, i.id))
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
    subtotal = sum(i.line_total_paise for i in item_reads)
    item_count = sum(i.quantity for i in item_reads)
    restaurant_name = cart.restaurant.name if cart.restaurant is not None else None
    return CartRead(
        id=cart.id,
        user_id=cart.user_id,
        restaurant_id=cart.restaurant_id if item_reads else None,
        restaurant_name=restaurant_name if item_reads else None,
        delivery_address=cart.delivery_address,
        items=item_reads,
        item_count=item_count,
        subtotal_paise=subtotal,
        cart_hash=cart_hash(cart),
    )


def view_cart(session: Session, user: User) -> CartRead:
    """Return the current user's active cart (creating an empty one if needed)."""
    cart = _get_or_create_cart(session, user)
    session.commit()
    return _serialize_cart(cart)


def clear_cart(session: Session, user: User) -> CartRead:
    """Remove all items from the current user's cart and reset restaurant_id."""
    cart = _get_or_create_cart(session, user)
    for item in list(cart.items):
        session.delete(item)
    cart.restaurant_id = None
    session.flush()
    session.commit()
    refreshed = _load_cart(session, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)


def add_to_cart(session: Session, user: User, dish_id: str, quantity: int) -> CartRead:
    """Add a dish to the current user's cart with server-side invariant checks."""
    _validate_quantity(quantity)

    dish = session.scalar(
        select(Dish)
        .options(selectinload(Dish.restaurant))
        .where(Dish.id == dish_id)
    )
    if dish is None:
        raise DishNotFoundError(f"Dish '{dish_id}' not found.")

    restaurant: Restaurant = dish.restaurant
    if not restaurant.is_open:
        raise RestaurantClosedError(
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed."
        )

    _assert_dish_safe(dish, user)

    cart = _get_or_create_cart(session, user)

    # Single-restaurant invariant
    if cart.items and cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        current_name = cart.restaurant.name if cart.restaurant is not None else cart.restaurant_id
        raise RestaurantMismatchError(
            f"Your cart already contains items from '{current_name}' ({cart.restaurant_id}). "
            f"Please clear your cart before adding items from '{restaurant.name}' ({restaurant.id})."
        )

    existing_item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing_item is not None:
        new_qty = existing_item.quantity + quantity
        if new_qty > MAX_ITEM_QUANTITY:
            raise InvalidQuantityError(
                f"Total quantity for '{dish.name}' ({dish.id}) cannot exceed {MAX_ITEM_QUANTITY} "
                f"(current: {existing_item.quantity}, requested add: {quantity})."
            )
        existing_item.quantity = new_qty
        existing_item.unit_price_paise = dish.price_paise
    else:
        cart.restaurant_id = dish.restaurant_id
        cart.items.append(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=quantity,
                unit_price_paise=dish.price_paise,
            )
        )

    if not cart.delivery_address and user.address:
        cart.delivery_address = user.address

    session.commit()
    refreshed = _load_cart(session, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)


def update_quantity(session: Session, user: User, item_id: str, quantity: int) -> CartRead:
    """Update the quantity of a cart item owned strictly by `user`."""
    _validate_quantity(quantity)

    item = session.scalar(
        select(CartItem)
        .join(Cart, CartItem.cart_id == Cart.id)
        .options(selectinload(CartItem.dish), selectinload(CartItem.cart))
        .where(CartItem.id == item_id, Cart.user_id == user.id)
    )
    if item is None:
        raise CartItemNotFoundError(f"Cart item '{item_id}' not found.")

    _assert_dish_safe(item.dish, user)
    item.quantity = quantity
    item.unit_price_paise = item.dish.price_paise
    session.commit()

    refreshed = _load_cart(session, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)


def remove_item(session: Session, user: User, item_id: str) -> CartRead:
    """Remove a cart item owned strictly by `user`. Resets restaurant when empty."""
    item = session.scalar(
        select(CartItem)
        .join(Cart, CartItem.cart_id == Cart.id)
        .options(selectinload(CartItem.cart))
        .where(CartItem.id == item_id, Cart.user_id == user.id)
    )
    if item is None:
        raise CartItemNotFoundError(f"Cart item '{item_id}' not found.")

    cart = item.cart
    session.delete(item)
    session.flush()

    remaining = session.scalar(
        select(CartItem.id).where(CartItem.cart_id == cart.id).limit(1)
    )
    if remaining is None:
        cart.restaurant_id = None

    session.commit()
    refreshed = _load_cart(session, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)
