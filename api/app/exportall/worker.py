"""The export worker's loop.

One loop per copy of the api, and a database lock of its own, so that however many copies run only
one of them writes an export, and only one export is written at a time. Each tick, under the lock:

  1. any job still marked running is one a stopped or crashed api left behind; it is marked failed
     and its partial files are removed. (While this worker holds the lock and is between jobs,
     nothing can truly be running.)
  2. any archive past its time is removed. Housekeeping does this too, once a day and only while it is
     switched on; here it happens at the time the page gave, whatever that switch says, because how
     long a copy of everything stays on the server is a promise and not tidying.
  3. any folder no job is owed is removed.
  4. the pending job, if there is one, is run to its end.

A bad tick is logged and the loop carries on; it ends only when the api shuts down.
"""
from __future__ import annotations

import asyncio

import structlog

from ..config import settings
from ..db import get_pool
from ..maintenance import expire_export_archives
from . import service as svc
from .runner import run_job

log = structlog.get_logger(__name__)

# A lock key of this worker's own (maintenance 3_900_000_039, imports 9_100_000_089, and the rest
# are each their own), named here so that nothing else takes it.
_ADVISORY_LOCK_KEY = 9_400_000_122


async def _run_due() -> None:
    pool = get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT pg_try_advisory_lock(%s)", (_ADVISORY_LOCK_KEY,))
            locked = bool((await cur.fetchone())[0])
        await conn.commit()
        if not locked:
            return
        try:
            await svc.fail_interrupted(conn)
            await expire_export_archives(conn)
            await svc.sweep_files(conn)
            job = await svc.claim_next_job(conn)
            if job is not None:
                log.info("export_job_started", job_id=job["id"], include_rasters=job["include_rasters"])
                await run_job(conn, job, pool)
        finally:
            try:
                await conn.rollback()
                async with conn.cursor() as cur:
                    await cur.execute("SELECT pg_advisory_unlock(%s)", (_ADVISORY_LOCK_KEY,))
                await conn.commit()
            except Exception:  # noqa: BLE001 - never hand back a connection that still holds the lock
                await conn.close()
                log.warning("export_worker_unlock_failed_conn_closed", exc_info=True)


async def run_export_worker_loop() -> None:
    tick = settings.export_worker_tick_seconds
    log.info("export_worker_started", tick_seconds=tick)
    try:
        while True:
            await asyncio.sleep(tick)
            try:
                await _run_due()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a bad tick must not end the loop
                log.warning("export_worker_tick_failed", exc_info=True)
    except asyncio.CancelledError:
        log.info("export_worker_stopped")
        raise
