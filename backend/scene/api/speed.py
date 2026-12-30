"""The System section's Speed card (Task 45, Part 1): the slowest routes, the queue's times and the browser's times,
each beside its target (speed.TARGETS). Admin console only, and only for a role that reads System (staff.may: the
route's area is "system")."""

import asyncio
import time

from fastapi import APIRouter, Depends, Request

from .. import speed
from ..db import as_everyone, offload
from .deps import admin_user

admin_router = APIRouter(prefix="/api/admin", tags=["admin"])


@admin_router.get("/system/speed")
async def speed_card(request: Request, user: dict = Depends(admin_user)):
    """{"routes": the SHOWN slowest API routes (by the last day's 95th percentile), each with its last hour's and last
    day's count, median, 95th percentile and largest answer; "queue": the jobs' waits and runs by kind of work, last 24
    hours and 7 days, and how often a job waited behind more than five jobs of one other organization; "browser": the
    pages' own times by size group, last 7 days; "targets"}."""
    state = request.app.state
    book = getattr(state, "route_times", None)
    routes = book.summary()[:speed.SHOWN] if book is not None else []
    kept = await _queue_numbers(state)
    with as_everyone():
        vitals = await state.db.aall(
            "SELECT message, value FROM client_errors WHERE kind = 'vital' AND created >= ? AND ({})".format(
                " OR ".join("message LIKE ?" for _ in speed.TIMINGS)),
            (time.time() - speed.WEEK, *(name + "%" for name in speed.TIMINGS)))
    return {"routes": routes, "queue": kept[1], "browser": speed.browser_times(vitals), "targets": speed.TARGETS,
            "measured_at": kept[0]}


async def _queue_numbers(state):
    """(when, the queue's numbers), kept speed.KEPT seconds. One recount at a time: while one runs, an ask that has
    numbers kept gets those, and one with none waits for it."""
    kept = getattr(state, "speed_queue", None)
    if kept is not None and time.time() - kept[0] <= speed.KEPT:
        return kept
    lock = getattr(state, "speed_queue_lock", None)
    if lock is None:
        lock = state.speed_queue_lock = asyncio.Lock()
    if lock.locked() and kept is not None:
        return kept
    async with lock:
        kept = getattr(state, "speed_queue", None)
        if kept is None or time.time() - kept[0] > speed.KEPT:   # not counted again by the one before
            rows = await offload(speed.queue_rows, state.db, time.time() - speed.WEEK)
            kept = state.speed_queue = (time.time(), await offload(speed.queue_times, rows))
        return kept
