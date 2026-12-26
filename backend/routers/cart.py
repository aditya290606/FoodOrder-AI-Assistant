from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.deps import get_current_user
from backend.models import User
from backend.schemas import AddToCartRequest, CartRead, UpdateCartItemRequest
from backend.services.cart import (
    CartItemNotFoundError,
    DishNotFoundError,
    InvalidQuantityError,
    RestaurantClosedError,
    RestaurantMismatchError,
    UnsafeDishError,
    add_to_cart,
    clear_cart,
    remove_item,
    update_quantity,
    view_cart,
)

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartRead)
def get_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartRead:
    return view_cart(db, current_user)


@router.delete("", response_model=CartRead)
def empty_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartRead:
    return clear_cart(db, current_user)


@router.post("/items", response_model=CartRead, status_code=status.HTTP_201_CREATED)
def add_item(
    payload: AddToCartRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartRead:
    try:
        return add_to_cart(db, current_user, payload.dish_id, payload.quantity)
    except DishNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (RestaurantMismatchError, RestaurantClosedError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (UnsafeDishError, InvalidQuantityError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.put("/items/{item_id}", response_model=CartRead)
def update_item(
    item_id: str,
    payload: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartRead:
    try:
        return update_quantity(db, current_user, item_id, payload.quantity)
    except CartItemNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (UnsafeDishError, InvalidQuantityError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.delete("/items/{item_id}", response_model=CartRead)
def delete_item(
    item_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartRead:
    try:
        return remove_item(db, current_user, item_id)
    except CartItemNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
