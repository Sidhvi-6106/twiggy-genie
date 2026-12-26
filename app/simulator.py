"""Moves orders along PLACED -> ... -> DELIVERED, one step every ORDER_STEP_SECONDS."""
import asyncio
import logging
import time

from sqlalchemy import select

from . import config
from .commerce import STATUSES
from .db import Order, Session


def tick(now: float | None = None) -> int:
    now = now or time.time()
    moved = 0
    with Session.begin() as db:
        live = db.scalars(select(Order).where(Order.status.in_(STATUSES[:-1])))
        for order in live:
            if now - order.updated_at >= config.ORDER_STEP_SECONDS:
                order.status = STATUSES[STATUSES.index(order.status) + 1]
                order.updated_at = now
                order.history = order.history + [{"status": order.status, "at": now}]
                moved += 1
    return moved


async def run() -> None:
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            logging.exception("order simulator failed")
        await asyncio.sleep(2)
