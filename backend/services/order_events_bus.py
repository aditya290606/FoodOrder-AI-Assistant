"""In-process per-user order event pub/sub bus for SSE live order tracking.

Strictly scoped by `user_id`: a subscriber registered for User A can never
receive events published for User B. Safe to publish from sync worker threads
(e.g. FastAPI sync endpoints) or async tasks (e.g. background order simulator).
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class _Subscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[dict[str, Any]]


class OrderEventBus:
    """Thread-safe per-user pub/sub broker for order lifecycle events."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[_Subscriber]] = {}

    def subscribe(self, user_id: str, loop: asyncio.AbstractEventLoop | None = None) -> asyncio.Queue[dict[str, Any]]:
        active_loop = loop or asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        sub = _Subscriber(loop=active_loop, queue=queue)
        with self._lock:
            self._subscribers.setdefault(user_id, []).append(sub)
        return queue

    def unsubscribe(self, user_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            subs = self._subscribers.get(user_id)
            if not subs:
                return
            remaining = [s for s in subs if s.queue is not queue]
            if remaining:
                self._subscribers[user_id] = remaining
            else:
                self._subscribers.pop(user_id, None)

    def publish(self, user_id: str, event: dict[str, Any]) -> int:
        """Deliver `event` strictly to subscribers bound to `user_id`."""
        with self._lock:
            targets = list(self._subscribers.get(user_id, []))
        delivered = 0
        for sub in targets:
            try:
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, dict(event))
                delivered += 1
            except RuntimeError:
                # Subscriber loop already closed; ignore cleanly.
                continue
        return delivered

    def clear(self) -> None:
        """Remove all subscribers (useful in test isolation)."""
        with self._lock:
            self._subscribers.clear()


order_event_bus = OrderEventBus()


def build_order_status_event(
    *,
    order_id: str,
    user_id: str,
    restaurant_id: str,
    status: str,
    event_type: str,
    eta_minutes: int,
    total_paise: int,
    timestamp: datetime | None = None,
) -> dict[str, Any]:
    ts = (timestamp or datetime.now(timezone.utc)).isoformat()
    return {
        "order_id": order_id,
        "restaurant_id": restaurant_id,
        "status": status,
        "event_type": event_type,
        "eta_minutes": eta_minutes,
        "total_paise": total_paise,
        "timestamp": ts,
    }


def publish_order_status(
    *,
    order_id: str,
    user_id: str,
    restaurant_id: str,
    status: str,
    event_type: str,
    eta_minutes: int,
    total_paise: int,
    timestamp: datetime | None = None,
) -> int:
    payload = build_order_status_event(
        order_id=order_id,
        user_id=user_id,
        restaurant_id=restaurant_id,
        status=status,
        event_type=event_type,
        eta_minutes=eta_minutes,
        total_paise=total_paise,
        timestamp=timestamp,
    )
    return order_event_bus.publish(user_id, payload)
