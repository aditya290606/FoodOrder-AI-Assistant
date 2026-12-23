"""Background asyncio simulator that advances active orders one state per tick."""

from __future__ import annotations

import asyncio
import logging

from backend.config import get_settings
from backend.db import get_session_factory
from backend.services.orders import advance_active_orders

logger = logging.getLogger(__name__)


async def run_order_simulator(stop_event: asyncio.Event | None = None) -> None:
    """Periodically advance all active orders by one lifecycle state."""
    settings = get_settings()
    interval = max(1, int(settings.sim_step_seconds))
    logger.info("Order simulator started (SIM_STEP_SECONDS=%s).", interval)

    while True:
        if stop_event is not None and stop_event.is_set():
            break
        try:
            if stop_event is not None:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=interval)
                    break
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(interval)

            with get_session_factory()() as session:
                advanced = advance_active_orders(session)
                if advanced:
                    logger.info("Order simulator advanced %d order(s): %s", len(advanced), advanced)
        except asyncio.CancelledError:
            logger.info("Order simulator cancelled; shutting down.")
            raise
        except Exception:
            logger.exception("Order simulator tick failed; continuing.")
