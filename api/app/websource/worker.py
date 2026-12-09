"""The web-source run worker: an asyncio loop under its own Postgres advisory lock, so exactly one
replica runs web sources and the whole server makes one fetch at a time. It is separate from the
database-pull worker, so a slow web server never holds up a database pull.

One tick: under the lock, fail any run a dead process left running, start a run for each source
whose scheduled time has come, then claim one waiting run and take it to its end. A failed tick is
logged and the loop carries on; it stops only when the app shuts down. If the lock cannot be released,
the connection is closed instead of going back to the pool holding it.
"""
from __future__ import annotations

import asyncio

import structlog

from ..config import settings
from ..db import get_pool
from . import service as svc

log = structlog.get_logger(__name__)

_ADVISORY_LOCK_KEY = 7_900_000_120


async def _run_due() -> None:
    async with get_pool().connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT pg_try_advisory_lock(%s)", (_ADVISORY_LOCK_KEY,))
            row = await cur.fetchone()
        if not (row and row[0]):
            return
        try:
            # Under the lock no run can be in flight: one found running was left by a dead process.
            await svc.fail_orphans(conn)
            try:
                await svc.enqueue_due(conn)
            except Exception:  # noqa: BLE001 — a schedule that cannot be read never stops runs asked for by hand
                await conn.rollback()
                log.warning("web_source_schedule_tick_failed", exc_info=True)
            run = await svc.claim_next_run(conn)
            if run is not None:
                await svc.process_run(conn, run)
        finally:
            try:
                async with conn.cursor() as cur:
                    await cur.execute("SELECT pg_advisory_unlock(%s)", (_ADVISORY_LOCK_KEY,))
                await conn.commit()
            except Exception:  # noqa: BLE001
                await conn.close()
                log.warning("web_source_worker_unlock_failed_conn_closed", exc_info=True)


async def run_web_source_worker_loop() -> None:
    tick = settings.web_source_worker_tick_seconds
    log.info("web_source_worker_started", tick_seconds=tick)
    try:
        while True:
            await asyncio.sleep(tick)
            try:
                await _run_due()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — a bad tick never ends the loop
                log.warning("web_source_worker_tick_failed", exc_info=True)
    except asyncio.CancelledError:
        log.info("web_source_worker_stopped")
