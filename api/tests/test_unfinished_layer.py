"""A layer that was made and could not be finished is taken away again, without holding anybody up.

An XLSForm import, the task template and a batch geocoding each make a layer, commit it, and fill it after. When
the filling fails the layer goes again. Dropping its table takes the table of people with it, for a moment; while a
backup or an export is reading the people, the drop waits for that, and every signed-in request waits behind the
drop. So the wait is short, and a layer that cannot be taken away stays, empty, with its owner, and is named.

The second half makes and drops real layers: it needs TEST_DATABASE_URL with TEST_DATABASE_DISPOSABLE=1, and skips
without. The permission service is stood in for throughout.
"""
from __future__ import annotations

import asyncio
import base64
import os
import time
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import HTTPException
from psycopg import errors as pg_errors

from app import geocode_batch_service as batch, unfinished_layer
from app.form_config import FormConfigError
from app.routers import form_import, publisher, task_layers
from tests.test_form_import_refusal import FORM

_DSN = os.environ.get("TEST_DATABASE_URL")
live = pytest.mark.skipif(not (_DSN and os.environ.get("TEST_DATABASE_DISPOSABLE") == "1"),
                          reason="needs a throwaway database: TEST_DATABASE_URL with TEST_DATABASE_DISPOSABLE=1")


async def _import(conn, me):
    payload = form_import.XlsformImport(file_base64=base64.b64encode(FORM).decode(), commit=True)
    return await form_import.import_xlsform(payload, conn=conn, user=SimpleNamespace(id=me))


async def _tasks(conn, me):
    payload = task_layers.TaskLayerCreate(display_name="Potholes")
    return await task_layers.create_task_layer(payload, conn=conn, user=SimpleNamespace(id=me))


async def _batch(conn, me):
    return await batch.create_batch_job(conn, me, "Geocoded", "own", 80.0, False, ["Address"],
                                        [{"Address": "1 Main St"}], ["Address"])


DOORS = {"an import": _import, "the task template": _tasks, "a batch": _batch}


class Permissions:
    """The permission service: who owns what."""

    def __init__(self, monkeypatch):
        self.owners: set[tuple[str, str, str]] = set()
        for module in (publisher, batch):
            monkeypatch.setattr(module, "_openfga_write", self.write)
        monkeypatch.setattr(unfinished_layer, "_openfga_delete", self.delete)

    async def write(self, tuples):
        self.owners |= set(tuples)

    async def delete(self, tuples):
        self.owners -= set(tuples)


def _fails_after_the_layer(monkeypatch, error):
    """Every door's last step, the one after its layer is committed."""
    async def fail(*a, **k):
        raise error

    def fail_now(*a, **k):
        raise error
    monkeypatch.setattr(form_import, "_finish_form", fail)
    monkeypatch.setattr(task_layers, "validate_form_config", fail_now)
    monkeypatch.setattr(batch, "_fill_and_enqueue", fail)


async def _a_person(conn):
    me = uuid.uuid4()
    await conn.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, 'm@example.org', 'M')",
                       (me, f"zz-unfinished-{me.hex[:8]}"))
    await conn.commit()
    return me


async def _layers(conn):
    rows = await (await conn.execute("SELECT layer_id FROM platform.layers")).fetchall()
    await conn.commit()
    return {r[0] for r in rows}


async def _refused(door, conn, me):
    try:
        await door(conn, me)
    except Exception as exc:  # noqa: BLE001 — the test looks at what was raised
        return exc
    raise AssertionError("it went through")


class Conn:
    """Writes down what it is asked; `busy` is raised at the first drop, and by the rollback if `lost`."""

    def __init__(self, said, busy=None, lost=False):
        self.said, self.busy, self.lost = said, busy, lost

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, q, params=None):
        text = q if isinstance(q, str) else q.as_string(None)
        self.said.append(text)
        if self.busy and text.startswith("DROP"):
            raise self.busy

    async def commit(self):
        self.said.append("COMMIT")

    async def rollback(self):
        self.said.append("ROLLBACK")
        if self.lost:
            raise pg_errors.OperationalError("gone")


def _take_away(monkeypatch, **conn):
    said: list = []

    async def delete(tuples):
        said.append(tuples)
        if conn.get("no_service"):
            raise HTTPException(503, "authorization service unavailable")
    monkeypatch.setattr(unfinished_layer, "_openfga_delete", delete)
    held = Conn(said, conn.get("busy"), conn.get("lost", False))
    return asyncio.run(unfinished_layer.take_away(held, ["tal_0000000a", "tal_0000000b"], "me", "portal-api")), said


def test_the_owner_records_go_once_the_drop_is_committed_and_not_before(monkeypatch):
    gone, said = _take_away(monkeypatch)
    assert gone and said.count("COMMIT") == 1
    assert said.index("SET LOCAL lock_timeout = '1s'") < next(i for i, s in enumerate(said) if "DROP" in s)
    assert said[-2:] == ["COMMIT", [("user:me", "owner", "layer:tal_0000000a"), ("user:me", "owner", "layer:tal_0000000b")]]


@pytest.mark.parametrize("lost", [False, True])
def test_layers_that_cannot_be_dropped_keep_their_owner_and_nothing_else_is_raised(monkeypatch, lost):
    gone, said = _take_away(monkeypatch, busy=pg_errors.LockNotAvailable("held"), lost=lost)
    assert not gone and said[-1] == "ROLLBACK"


def test_a_permission_service_that_is_away_does_not_hide_the_first_failure(monkeypatch):
    assert _take_away(monkeypatch, no_service=True)[0]


def test_the_task_template_names_the_layer_that_stayed(monkeypatch):
    async def made(*a, **k):
        return {"layer_id": "tal_0000000a", "display_name": "Potholes"}

    async def stays(*a, **k):
        return False

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(task_layers, "_create_spatial_layer", made)
    monkeypatch.setattr(task_layers, "take_away", stays)
    monkeypatch.setattr(task_layers, "_people", nothing)
    for error, status in ((FormConfigError(["x"]), 500), (HTTPException(409, "taken"), 409)):
        async def fail(*a, _e=error, **k):
            raise _e
        monkeypatch.setattr(task_layers, "_domain", fail)
        refused = asyncio.run(_refused(_tasks, Conn([]), uuid.uuid4()))
        assert refused.status_code == status and 'An empty layer named "Potholes"' in refused.detail
        assert "othing was made" not in refused.detail


@live
@pytest.mark.parametrize("which", DOORS)
def test_nobody_who_signs_in_waits_for_a_backup_behind_a_failed_making(monkeypatch, which):
    door = DOORS[which]
    who = Permissions(monkeypatch)
    _fails_after_the_layer(monkeypatch, RuntimeError("the last step failed"))

    async def case():
        conn, backup, other = [await psycopg.AsyncConnection.connect(_DSN) for _ in range(3)]
        try:
            me, before = await _a_person(conn), await _layers(conn)
            await backup.execute("SELECT count(*) FROM platform.users")     # and its transaction goes on, as a dump's does
            making = asyncio.create_task(_refused(door, conn, me))

            async def finish():
                await asyncio.sleep(3)
                await backup.rollback()
            finishing = asyncio.create_task(finish())
            worst = 0.0
            while not finishing.done():
                began = time.perf_counter()
                await other.execute("SELECT 1 FROM platform.users WHERE id = %s", (me,))
                await other.commit()
                worst = max(worst, time.perf_counter() - began)
                await asyncio.sleep(0.02)
            error = await making
            assert str(error) == "the last step failed"
            stayed = await _layers(conn) - before
            owned = {o[len("layer:"):] for (u, _r, o) in who.owners if u == f"user:{me}"}
            assert await unfinished_layer.take_away(conn, list(stayed), me, "test")     # now nobody is reading
            return worst, stayed, owned
        finally:
            for c in (conn, backup, other):
                await c.close()
    worst, stayed, owned = asyncio.run(case())
    assert worst < 1.5, f"a sign-in waited {worst:.1f} s"
    assert stayed and stayed == owned, "a layer that stays keeps its owner"


@live
@pytest.mark.parametrize("which", DOORS)
def test_a_failed_making_leaves_no_layer_and_no_owner_of_one(monkeypatch, which):
    """An owner record for a layer that is gone counts as one they still own: the person could not be deleted."""
    door = DOORS[which]
    who = Permissions(monkeypatch)
    _fails_after_the_layer(monkeypatch, RuntimeError("the last step failed"))

    async def case():
        conn = await psycopg.AsyncConnection.connect(_DSN)
        try:
            me, before = await _a_person(conn), await _layers(conn)
            assert str(await _refused(door, conn, me)) == "the last step failed"
            tables = await (await conn.execute(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname IN ('assets', 'audit') AND c.relkind = 'r' AND c.relname LIKE 'tal\\_%%' "
                "AND replace(c.relname, '_audit', '') <> ALL(%s)", (list(before),))).fetchone()
            return await _layers(conn) - before, tables[0]
        finally:
            await conn.close()
    assert asyncio.run(case()) == (set(), 0)
    assert who.owners == set()
