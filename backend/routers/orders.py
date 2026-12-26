from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db import get_db
from backend.deps import get_current_user
from backend.models import User
from backend.schemas import (
    AdvanceOrderRequest,
    OrderPreferencesResponse,
    OrderRead,
    PlaceOrderRequest,
    PreviewOrderRead,
    PreviewOrderRequest,
)
from backend.services.confirmations import ConfirmationError, place_order, preview_order
from backend.services.order_events_bus import order_event_bus
from backend.services.orders import (
    InvalidTransitionError,
    OrderNotCancellableError,
    OrderNotFoundError,
    _serialize_order,
    advance_order_status,
    cancel_order,
    get_order,
    get_order_preferences,
    list_orders,
)

router = APIRouter(tags=["orders"])

_CONFIRMATION_STATUS_MAP: dict[str, int] = {
    "NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "EXPIRED": status.HTTP_409_CONFLICT,
    "ALREADY_USED": status.HTTP_409_CONFLICT,
    "CART_CHANGED": status.HTTP_409_CONFLICT,
    "RESTAURANT_CLOSED": status.HTTP_409_CONFLICT,
    "SAFETY_VIOLATION": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "HIGH_VALUE_ACK_REQUIRED": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "EMPTY_CART": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


@router.post("/api/orders/preview", response_model=PreviewOrderRead)
def preview_user_order(
    payload: PreviewOrderRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PreviewOrderRead:
    req = payload or PreviewOrderRequest()
    try:
        return preview_order(
            db,
            current_user,
            delivery_address=req.delivery_address,
            acknowledge_high_value=req.acknowledge_high_value,
            user_lat=req.user_lat,
            user_lng=req.user_lng,
            settings=settings,
        )
    except ConfirmationError as exc:
        raise HTTPException(
            status_code=_CONFIRMATION_STATUS_MAP.get(exc.code, status.HTTP_400_BAD_REQUEST),
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/api/orders/place", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def place_user_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OrderRead:
    try:
        return place_order(
            db,
            current_user,
            payload.confirmation_id,
            settings=settings,
        )
    except ConfirmationError as exc:
        raise HTTPException(
            status_code=_CONFIRMATION_STATUS_MAP.get(exc.code, status.HTTP_400_BAD_REQUEST),
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/api/orders", response_model=list[OrderRead])
def read_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderRead]:
    return list_orders(db, current_user)


@router.get("/api/orders/preferences", response_model=OrderPreferencesResponse)
def read_order_preferences(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreferencesResponse:
    """Return the authenticated user's last 5 orders grouped by restaurant (G2)."""
    return get_order_preferences(db, current_user, limit=5)


@router.get("/api/orders/stream")
async def stream_order_updates(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Per-user SSE channel pushing live order lifecycle transitions.

    Strictly scoped by the authenticated user's JWT `user_id`.
    """
    user_id = current_user.id
    loop = asyncio.get_running_loop()
    queue = order_event_bus.subscribe(user_id, loop=loop)

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: order_status\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                except TimeoutError:
                    # SSE comment keepalive
                    yield ": keepalive\n\n"
        finally:
            order_event_bus.unsubscribe(user_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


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
