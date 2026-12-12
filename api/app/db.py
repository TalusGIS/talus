from collections.abc import AsyncIterator

import structlog
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from .config import settings

log = structlog.get_logger(__name__)


# Lifespan-managed singletons. Opened in main.py's lifespan; closed at shutdown.
#   pool       — the MAIN pool: least-privilege runtime role (talus_app). All request data traffic.
#   owner_pool — a SMALL pool on the OWNER role for the rare runtime DDL (layer provisioning, view
#                layers, geocoder index). A separate authenticated connection is the containment:
#                the main role literally cannot perform that DDL, so a SQL-injection on the data
#                path can't either (S-1a — decision-s1-least-privilege-db-role.md).
pool: AsyncConnectionPool | None = None
owner_pool: AsyncConnectionPool | None = None


async def restore_connection(conn: AsyncConnection) -> None:
    """Run by the pool each time a connection comes back, after it has ended any open transaction.

    A pooled connection is shared by every request and every background job, and each of them
    assumes it behaves as a new one does: nothing is saved until commit, and a setting made for one
    transaction ends with it. So a caller that changed how the connection handles transactions
    (autocommit, isolation level, read-only, deferrable) and did not put it back does not pass that
    on to the next caller: it is put back here, and a warning names what was changed. The warning
    cannot say which caller it was; the caller is expected to put the connection back itself, and
    the warning means one did not. These four are held by the driver, so the check asks the server
    nothing. It does not look at anything set on the server for the whole session; nothing in the
    product sets such a thing on a pooled connection. If the connection cannot be put back the
    error is raised, and the pool then closes it and opens another in its place.
    """
    if conn.closed:
        return
    changed: list[str] = []
    try:
        if conn.autocommit:
            changed.append("autocommit")
            await conn.set_autocommit(False)
        if conn.isolation_level is not None:
            changed.append("isolation_level")
            await conn.set_isolation_level(None)
        if conn.read_only is not None:
            changed.append("read_only")
            await conn.set_read_only(None)
        if conn.deferrable is not None:
            changed.append("deferrable")
            await conn.set_deferrable(None)
    except Exception:
        log.warning("db_connection_not_restored_discarded", changed=changed, exc_info=True)
        raise
    if changed:
        log.warning("db_connection_returned_changed", changed=changed)


def _new_pool(conninfo: str, max_size: int) -> AsyncConnectionPool:
    """Every pool is built here, so every pool restores a connection when it comes back."""
    # `open=False` then `await open()` is the psycopg3 3.2+ pattern; it avoids
    # the deprecated implicit open during __init__.
    return AsyncConnectionPool(
        conninfo=conninfo,
        min_size=1,
        max_size=max_size,
        open=False,
        reset=restore_connection,
    )


async def open_pool() -> None:
    global pool, owner_pool
    pool = _new_pool(settings.database_url, 10)
    await pool.open()
    await pool.wait()
    # Owner pool: small (DDL is rare). Falls back to database_url when no separate owner DSN is
    # configured (pre-cutover both are the owner role, so behaviour is unchanged).
    owner_pool = _new_pool(settings.owner_database_url or settings.database_url, 4)
    await owner_pool.open()
    await owner_pool.wait()


async def close_pool() -> None:
    global pool, owner_pool
    if pool is not None:
        await pool.close()
        pool = None
    if owner_pool is not None:
        await owner_pool.close()
        owner_pool = None


def get_pool() -> AsyncConnectionPool:
    """The live pool for non-request callers (e.g. the lifespan startup seed). Raises if not yet open.

    ★ NON-REQUEST callers ONLY — never call this from a request path. A bare
    `async with get_pool().connection()` inside a FastAPI dependency was tried (2026-08-25, the
    public-sharing slice) to avoid holding a slot across the tile proxy fetch, and under a 20-40-way
    anonymous burst it LEAKED the entire pool: psycopg_pool 3.3.1 logged 13 connections given and
    only 3 returned per burst — the other 10 stayed checked out with no holding task, no exception
    and no cancellation ever observed, freezing every later acquire into 30s PoolTimeouts. The same
    endpoints through `Depends(get_db, scope="function")` were clean at the same concurrency, repeatedly. Standalone
    reconstructions (plain asyncio, uvloop, anyio task groups) do NOT reproduce it — the trigger
    needs the live uvicorn/starlette middleware stack, so no unit test will save you. Request code
    takes `Depends(get_db, scope="function")`, full stop."""
    if pool is None:
        raise RuntimeError("DB pool not initialized — call open_pool() in app lifespan")
    return pool


def get_owner_pool() -> AsyncConnectionPool:
    """The OWNER pool for non-request callers. Raises if not yet open."""
    if owner_pool is None:
        raise RuntimeError("DB owner pool not initialized — call open_pool() in app lifespan")
    return owner_pool


# ★ Both of these are ALWAYS asked for as `Depends(get_db, scope="function")`. Without the scope the
# framework gives the connection back only when the whole answer has been sent, so a door that streams
# a file (a Talus Field pack, an imagery export, the export archive) holds one of the pool's ten for as
# long as the slowest phone takes to download it, and ten of those stop the server. With it, the
# connection goes back when the door's own code has finished. It is on every door and not on the
# streaming ones alone, because a request whose sign-in check and door ask in two different ways is
# given two connections. tests/test_db_released_before_sending.py holds every door to it.
async def get_db() -> AsyncIterator[AsyncConnection]:
    """FastAPI dependency. Yields a MAIN-pool (least-privilege) connection; returns it on exit."""
    if pool is None:
        raise RuntimeError("DB pool not initialized — call open_pool() in app lifespan")
    async with pool.connection() as conn:
        yield conn


async def get_owner_db() -> AsyncIterator[AsyncConnection]:
    """FastAPI dependency for the FEW endpoints that perform runtime DDL (layer provisioning, view
    layers, geocoder index). Yields an OWNER-pool connection so that DDL — and any writes that must
    be atomic with it — run with owner privilege. The main data path uses get_db instead."""
    if owner_pool is None:
        raise RuntimeError("DB owner pool not initialized — call open_pool() in app lifespan")
    async with owner_pool.connection() as conn:
        yield conn
