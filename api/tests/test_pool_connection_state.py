"""A connection goes back to the pool as the pool made it.

Every request and every background job borrows from the same pools (`app/db.py`) and assumes a
borrowed connection behaves as a new one does: nothing is saved until commit, and a setting made for
one transaction ends with it. These tests hold that from four sides:

- the function the pools run on every returned connection puts a changed one back, or refuses it;
- both pools are built with that function, and there is one place a pool is built;
- the one job that needs a connection that saves as it goes puts it back however the job ends;
- no other code changes a connection's autocommit without being added to the list below by hand.

The last group runs against a real database with the product's own pools and a real driver. It
reads only (`SELECT`), and skips when there is no database. Override the DSN with TEST_DATABASE_URL.

Run:   cd api && python -m pytest tests/test_pool_connection_state.py -q
"""
from __future__ import annotations

import ast
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

from app import db
from app.config import settings
from app.sqlsource import service
from app.sqlsource.dialects import SourceError

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
_REPO = Path(__file__).resolve().parents[2]


# ── stand-ins ────────────────────────────────────────────────────────────────────────────────────

class Conn:
    """The four properties the driver holds for a connection, and their setters."""

    def __init__(self, *, autocommit=False, isolation_level=None, read_only=None, deferrable=None,
                 closed=False, refuses: str | None = None):
        self.autocommit, self.isolation_level = autocommit, isolation_level
        self.read_only, self.deferrable = read_only, deferrable
        self.closed, self.refuses, self.calls = closed, refuses, []

    async def _set(self, name, value):
        self.calls.append((name, value))
        if self.refuses == name:
            raise psycopg.OperationalError("the connection cannot be changed")
        setattr(self, name, value)

    async def set_autocommit(self, value):
        await self._set("autocommit", value)

    async def set_isolation_level(self, value):
        await self._set("isolation_level", value)

    async def set_read_only(self, value):
        await self._set("read_only", value)

    async def set_deferrable(self, value):
        await self._set("deferrable", value)

    async def close(self):
        self.closed = True

    def as_made(self) -> bool:
        return (self.autocommit, self.isolation_level, self.read_only, self.deferrable) == (False, None, None, None)


class Log:
    def __init__(self):
        self.warnings: list[tuple[str, dict]] = []

    def warning(self, event, **kw):
        self.warnings.append((event, kw))


@pytest.fixture
def log(monkeypatch):
    rec = Log()
    monkeypatch.setattr(db, "log", rec, raising=False)
    return rec


# ── the function the pools run on a returned connection ──────────────────────────────────────────

def test_a_connection_returned_as_it_was_made_is_left_alone_and_nothing_is_logged(log):
    conn = Conn()
    asyncio.run(db.restore_connection(conn))
    assert conn.calls == [] and log.warnings == []


def test_a_connection_returned_in_autocommit_is_put_back_and_a_warning_says_so(log):
    conn = Conn(autocommit=True)
    asyncio.run(db.restore_connection(conn))
    assert conn.autocommit is False
    assert log.warnings == [("db_connection_returned_changed", {"changed": ["autocommit"]})]


@pytest.mark.parametrize("name,value", [
    ("isolation_level", psycopg.IsolationLevel.SERIALIZABLE), ("read_only", True), ("read_only", False),
    ("deferrable", True), ("deferrable", False),
])
def test_each_other_property_the_driver_holds_is_put_back_too(log, name, value):
    conn = Conn(**{name: value})
    asyncio.run(db.restore_connection(conn))
    assert conn.as_made()
    assert log.warnings == [("db_connection_returned_changed", {"changed": [name]})]


def test_all_four_changed_at_once_are_all_put_back(log):
    conn = Conn(autocommit=True, isolation_level=psycopg.IsolationLevel.REPEATABLE_READ, read_only=True, deferrable=True)
    asyncio.run(db.restore_connection(conn))
    assert conn.as_made()
    assert log.warnings[0][1]["changed"] == ["autocommit", "isolation_level", "read_only", "deferrable"]


@pytest.mark.parametrize("name", ["autocommit", "isolation_level", "read_only", "deferrable"])
def test_a_connection_that_cannot_be_put_back_is_refused_so_the_pool_closes_it(log, name):
    conn = Conn(autocommit=True, isolation_level=psycopg.IsolationLevel.SERIALIZABLE, read_only=True, deferrable=True,
                refuses=name)
    with pytest.raises(psycopg.OperationalError):
        asyncio.run(db.restore_connection(conn))
    assert [e for e, _ in log.warnings] == ["db_connection_not_restored_discarded"]


def test_a_connection_the_pool_has_already_closed_is_not_touched(log):
    conn = Conn(autocommit=True, closed=True)
    asyncio.run(db.restore_connection(conn))
    assert conn.calls == [] and log.warnings == []


# ── both pools are built with it, in one place ───────────────────────────────────────────────────

def test_both_pools_are_built_with_the_restore_function(monkeypatch):
    built: list[dict] = []

    class Pool:
        def __init__(self, **kw):
            built.append(kw)

        async def open(self):
            pass

        async def wait(self):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(db, "AsyncConnectionPool", Pool)
    monkeypatch.setattr(db, "pool", None)
    monkeypatch.setattr(db, "owner_pool", None)
    monkeypatch.setattr(settings, "database_url", "postgresql://runtime@db/x")
    monkeypatch.setattr(settings, "owner_database_url", "postgresql://owner@db/x")

    async def case():
        await db.open_pool()
        await db.close_pool()

    asyncio.run(case())
    assert [b["conninfo"] for b in built] == ["postgresql://runtime@db/x", "postgresql://owner@db/x"]
    assert all(b["reset"] is db.restore_connection for b in built)


def _python_sources():
    for top in ("api/app", "paid/api"):
        root = _REPO / top
        if not root.is_dir():        # the paid modules are not in every checkout
            continue
        for path in sorted(root.rglob("*.py")):
            if "tests" in path.relative_to(root).parts:
                continue
            yield path.relative_to(_REPO).as_posix(), path.read_text(encoding="utf-8")


def test_a_pool_is_built_in_one_place_only():
    """A second place that builds a pool would be a pool without the restore function."""
    uses_the_library = sorted(name for name, text in _python_sources() if "psycopg_pool" in text)
    assert uses_the_library == ["api/app/db.py"]
    assert (_REPO / "api/app/db.py").read_text(encoding="utf-8").count("ConnectionPool(") == 1


# ── no other code changes autocommit unseen ──────────────────────────────────────────────────────

# Every file that may change a connection's autocommit: how many times it turns it on, turns it off,
# and names it as text (a dictionary key or a `setattr`). A pooled connection that is turned on is
# turned off again in the same function. Adding a file here is the moment to check that it does.
_AUTOCOMMIT_ALLOWED = {
    "api/app/db.py": (0, 1, 1),                 # the restore function itself, and the name it logs
    "api/app/sqlsource/service.py": (1, 1, 0),  # a pull run's progress connection, put back in `finally`
    "api/app/websource/service.py": (1, 1, 0),  # a web source run's progress connection, put back in `finally`
    "api/app/sqlsource/dialects.py": (2, 1, 0),  # source databases' own connections, never a pooled one
}
# The other three properties are set nowhere but in the restore function.
_OTHER_SETTERS_ALLOWED = {"api/app/db.py": 3}
_OTHER = ("isolation_level", "read_only", "deferrable")


def _is_false(node) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _autocommit_sites(text: str) -> tuple[int, int, int]:
    """(turned on, turned off, named as text). Anything that is not plainly `False` counts as on."""
    on = off = named = 0
    for node in ast.walk(ast.parse(text)):
        values = []
        if isinstance(node, ast.Call):
            func = node.func
            if (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")) == "set_autocommit":
                values.append(node.args[0] if node.args else (node.keywords[0].value if node.keywords else None))
            values += [k.value for k in node.keywords if k.arg == "autocommit"]
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Attribute) and t.attr in ("autocommit", "_autocommit") for t in targets):
                values.append(node.value)
        elif isinstance(node, ast.Constant) and node.value in ("autocommit", "_autocommit"):
            named += 1
        for value in values:
            if _is_false(value):
                off += 1
            else:
                on += 1
    return on, off, named


def _other_setter_sites(text: str) -> int:
    count = 0
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            count += name in tuple(f"set_{o}" for o in _OTHER)
            count += sum(k.arg in _OTHER for k in node.keywords)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            count += any(isinstance(t, ast.Attribute) and t.attr in _OTHER for t in targets)
    return count


def test_the_scan_sees_each_way_of_changing_autocommit():
    """The scan itself: every spelling counts, and only a plain `False` counts as turning it off."""
    assert _autocommit_sites("await c.set_autocommit(True)") == (1, 0, 0)
    assert _autocommit_sites("await c.set_autocommit(False)") == (0, 1, 0)
    assert _autocommit_sites("await c.set_autocommit(flag)") == (1, 0, 0)
    assert _autocommit_sites("c.autocommit = True") == (1, 0, 0)
    assert _autocommit_sites("c._autocommit = x") == (1, 0, 0)
    assert _autocommit_sites("connect(dsn, autocommit=True)") == (1, 0, 0)
    assert _autocommit_sites("Pool(kwargs={'autocommit': True})") == (0, 0, 1)
    assert _autocommit_sites("setattr(c, 'autocommit', True)") == (0, 0, 1)
    assert _autocommit_sites("if c.autocommit:\n    pass  # autocommit") == (0, 0, 0)
    assert _other_setter_sites("await c.set_read_only(True)\nc.isolation_level = 4\nconnect(d, deferrable=True)") == 3


def test_autocommit_is_changed_only_where_this_list_says():
    found = {name: sites for name, text in _python_sources() if any(sites := _autocommit_sites(text))}
    unexpected = {n: c for n, c in found.items() if _AUTOCOMMIT_ALLOWED.get(n) != c}
    assert not unexpected, f"autocommit changed somewhere this test does not know about: {unexpected}"
    assert "api/app/db.py" in found and "api/app/sqlsource/service.py" in found


def test_the_other_three_properties_are_set_nowhere_but_in_the_restore_function():
    found = {name: n for name, text in _python_sources() if (n := _other_setter_sites(text))}
    assert found == _OTHER_SETTERS_ALLOWED


# ── a pull run puts its progress connection back, however the run ends ───────────────────────────

class _RunConn:
    """The worker's own connection: it answers the one lookup a run starts with."""

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, *a, **k):
        pass

    async def fetchone(self):
        # connection, layer, schema, table, columns, key, owner, geometry type, geometry, native, srid
        return ("c1", "l1", "public", "t", [], None, "u1", "none", None, False, None)

    async def commit(self):
        pass

    async def rollback(self):
        pass


def _run_a_pull(monkeypatch, ending, *, conn_class: type[Conn] = Conn) -> tuple[Conn, list[str], bool]:
    """Run `process_run` with everything around the copy stood in, and the copy itself ending as told."""
    pconn = conn_class()
    seen_inside: list[bool] = []
    failed: list[str] = []

    class Pool:
        @asynccontextmanager
        async def connection(self):
            yield pconn

    class Session:
        async def catalog_columns(self, schema, table):
            return []

        async def counts(self, schema, table, names, located):
            return SimpleNamespace(total=0)

        async def close(self):
            pass

    async def true(*a, **k):
        return True

    async def actor(*a, **k):
        return SimpleNamespace(id="u1")

    async def connection_row(*a, **k):
        return SimpleNamespace(timezone="UTC")

    async def fields(*a, **k):
        return {}

    async def open_session(row):
        return None, Session()

    async def mark_failed(conn, run_id, reason):
        failed.append(reason)

    async def replace_copy(conn, progress, *a, **k):
        seen_inside.append(progress.autocommit)
        if ending is not None:
            raise ending

    monkeypatch.setattr("app.db.get_pool", lambda: Pool())
    monkeypatch.setattr("app.import_jobs_service._load_actor", actor)
    monkeypatch.setattr("app.layer_props.active_field_defs", fields)
    monkeypatch.setattr(service, "owner_is_active", true)
    monkeypatch.setattr(service, "get_connection_row", connection_row)
    monkeypatch.setattr(service, "open_session", open_session)
    monkeypatch.setattr(service, "_mark_failed", mark_failed)
    monkeypatch.setattr(service, "_replace_copy", replace_copy)

    async def case() -> bool:
        try:
            await service.process_run(_RunConn(), {"id": "r1", "pullId": "p1"})
        except asyncio.CancelledError:
            return True
        return False

    cancelled = asyncio.run(case())
    assert seen_inside == [True], "the copy did not run on a connection that saves as it goes"
    return pconn, failed, cancelled


@pytest.mark.parametrize("ending", [
    None,                                               # the run completes
    service._RunAbort("canceled"),                      # the run is refused or cancelled
    SourceError("unreachable", "the source did not answer"),
    RuntimeError("the copy crashed"),
    asyncio.CancelledError(),                           # the server is shutting down
], ids=["completed", "refused-or-cancelled", "source-failed", "crashed", "shutdown"])
def test_a_pull_run_puts_its_progress_connection_back_however_it_ends(monkeypatch, ending):
    pconn, failed, cancelled = _run_a_pull(monkeypatch, ending)
    assert pconn.autocommit is False and pconn.closed is False
    assert pconn.calls == [("autocommit", True), ("autocommit", False)]
    assert bool(failed) == isinstance(ending, Exception)        # a failed run is marked failed, a good one is not
    assert cancelled == isinstance(ending, asyncio.CancelledError)  # a shutdown is passed on, never swallowed


def test_a_progress_connection_that_cannot_be_put_back_is_closed_not_reused(monkeypatch):
    class TurnsOnButNotOff(Conn):
        async def _set(self, name, value):
            self.calls.append((name, value))
            if value is False:
                raise psycopg.OperationalError("the connection cannot be changed")
            setattr(self, name, value)

    pconn, failed, cancelled = _run_a_pull(monkeypatch, None, conn_class=TurnsOnButNotOff)
    assert pconn.closed is True
    assert failed == [] and cancelled is False      # the run itself is not failed by it


# ── with a database: the product's pools and a real driver (reads only) ──────────────────────────

async def _open_or_skip() -> None:
    try:
        conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
    await conn.close()


async def _backend_pid(conn) -> int:
    pid = (await (await conn.execute("SELECT pg_backend_pid()")).fetchone())[0]
    await conn.rollback()
    return pid


async def _borrow_and_leave_changed(pool) -> int:
    """What a job that forgets does: hold one connection, take a second, change it, give it back."""
    async with pool.connection():
        async with pool.connection() as second:
            pid = await _backend_pid(second)
            await second.set_autocommit(True)
            await second.set_read_only(True)
            await second.set_isolation_level(psycopg.IsolationLevel.SERIALIZABLE)
            await second.set_deferrable(True)
    return pid


async def _state_of_every_connection(pool) -> dict[int, tuple]:
    """Borrow until every connection the pool has is held at once, and read each one's state."""
    held, states = [], {}
    try:
        while len(held) < pool.get_stats()["pool_size"]:
            conn = await pool.getconn()
            held.append(conn)
            state = (conn.autocommit, conn.isolation_level, conn.read_only, conn.deferrable)
            states[await _backend_pid(conn)] = state
    finally:
        for conn in held:
            if not conn.autocommit:
                await conn.rollback()
            await pool.putconn(conn)
    return states


def test_with_a_database_a_pool_without_the_restore_function_hands_on_a_changed_connection():
    """The control: this is what the other database tests would see if the pools lost their restore
    function. If this test stops failing to find the changed connection, the others prove nothing."""

    async def case():
        await _open_or_skip()
        pool = AsyncConnectionPool(conninfo=_DSN, min_size=1, max_size=10, open=False)
        await pool.open()
        await pool.wait()
        try:
            changed = await _borrow_and_leave_changed(pool)
            states = await _state_of_every_connection(pool)
        finally:
            await pool.close()
        assert states[changed] == (True, psycopg.IsolationLevel.SERIALIZABLE, True, True)

    asyncio.run(case())


@pytest.mark.parametrize("which", ["pool", "owner_pool"])
def test_with_a_database_no_connection_in_the_products_pools_stays_changed(monkeypatch, log, which):
    monkeypatch.setattr(settings, "database_url", _DSN)
    monkeypatch.setattr(settings, "owner_database_url", _DSN)
    monkeypatch.setattr(db, "pool", None)
    monkeypatch.setattr(db, "owner_pool", None)

    async def case():
        await _open_or_skip()
        await db.open_pool()
        try:
            pool = getattr(db, which)
            changed = await _borrow_and_leave_changed(pool)
            states = await _state_of_every_connection(pool)
        finally:
            await db.close_pool()
        assert changed in states, "the changed connection was not kept"
        assert set(states.values()) == {(False, None, None, None)}, states

    asyncio.run(case())
    assert log.warnings == [("db_connection_returned_changed",
                             {"changed": ["autocommit", "isolation_level", "read_only", "deferrable"]})]


def test_with_a_database_a_request_is_never_handed_a_connection_in_autocommit(monkeypatch, log):
    monkeypatch.setattr(settings, "database_url", _DSN)
    monkeypatch.setattr(settings, "owner_database_url", _DSN)
    monkeypatch.setattr(db, "pool", None)
    monkeypatch.setattr(db, "owner_pool", None)

    async def case():
        await _open_or_skip()
        await db.open_pool()
        try:
            async with db.get_pool().connection():
                async with db.get_pool().connection() as second:
                    await second.set_autocommit(True)
            seen, requests = [], []
            for _ in range(2):                      # two requests arriving together
                gen = db.get_db()
                conn = await gen.__anext__()
                requests.append(gen)
                seen.append(conn.autocommit)
            for gen in requests:
                with pytest.raises(StopAsyncIteration):
                    await gen.__anext__()
        finally:
            await db.close_pool()
        assert seen == [False, False]

    asyncio.run(case())
