from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db import get_db
from backend.deps import get_current_user
from backend.models import User
from backend.schemas import AdvanceOrderRequest, OrderRead
from backend.services.orders import (
    InvalidTransitionError,
    OrderNotCancellableError,
    OrderNotFoundError,
    _serialize_order,
    advance_order_status,
    cancel_order,
    get_order,
    list_orders,
)

router = APIRouter(tags=["orders"])


@router.get("/api/orders", response_model=list[OrderRead])
def read_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderRead]:
    return list_orders(db, current_user)


@router.get("/api/orders/{order_id}", response_model=OrderRead)
def read_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderRead:
    try:
        return get_order(db, current_user, order_id)
    except OrderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/orders/{order_id}/cancel", response_model=OrderRead)
def cancel_user_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderRead:
    try:
        return cancel_order(db, current_user, order_id)
    except OrderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except OrderNotCancellableError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/api/dev/orders/{order_id}/advance", response_model=OrderRead)
def dev_advance_order(
    order_id: str,
    payload: AdvanceOrderRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OrderRead:
    """Dev/admin-only endpoint to advance an order by exactly one state.

    Disabled (returns 404) unless DEV_ENDPOINTS=true.
    """
    if not settings.dev_endpoints:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not found.",
        )

    expected = payload.expected_status if payload is not None else None
    try:
        order = advance_order_status(db, order_id, expected_current_status=expected)
        return _serialize_order(order)
    except OrderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
