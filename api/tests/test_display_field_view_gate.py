"""Reading a layer's starred field needs view access to the layer (layer_shares.get_layer_display_field).

The reply is the name of one of the layer's columns, so it is gated like /columns: a signed-in caller
who cannot view the layer gets 403. Pure units against a fake connection, mutation-check style: undo
one thing and a named test goes red.

  * drop the view check                              -> test_caller_who_cannot_view_gets_403
  * read the stored field before checking access     -> test_field_is_not_read_for_a_caller_who_cannot_view
  * check access before checking the layer exists    -> test_missing_layer_is_404_and_no_access_check_runs
  * report canManage from the view result            -> test_viewer_who_cannot_manage_reads_the_field

asyncio.run(case()) idiom, as elsewhere in this suite (no pytest-asyncio).
"""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.routers import layer_shares

_LAYERS = {"tal_0a0a0a0a": "street"}  # layer_id -> its stored starred field
_USER = SimpleNamespace(id="11111111-1111-1111-1111-111111111111", is_admin=False)


class _FakeCursor:
    def __init__(self, conn):
        self._conn = conn
        self._row = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, params=None):
        self._conn.sql.append(sql)
        layer_id = params[0]
        if "SELECT 1 FROM platform.layers" in sql:
            self._row = (1,) if layer_id in _LAYERS else None
        elif "SELECT display_field FROM platform.layers" in sql:
            self._row = (_LAYERS[layer_id],)
        else:  # pragma: no cover - a query this test does not know is a test bug
            raise AssertionError(f"unexpected query: {sql}")

    async def fetchone(self):
        return self._row


class _FakeConn:
    def __init__(self):
        self.sql = []

    def cursor(self):
        return _FakeCursor(self)


def _run(monkeypatch, layer_id, *, can_view, can_manage=False):
    """Call the route function. Returns (reply or the HTTPException, conn, the access checks made)."""
    conn = _FakeConn()
    checks = []

    async def fake_view(user, lid):
        checks.append(("view", lid))
        return can_view

    async def fake_manage(claims, user, lid):
        checks.append(("manage", lid))
        return can_manage

    monkeypatch.setattr(layer_shares, "view_allowed", fake_view)
    monkeypatch.setattr(layer_shares, "manage_allowed", fake_manage)
    try:
        reply = asyncio.run(layer_shares.get_layer_display_field(layer_id, conn=conn, claims={}, user=_USER))
    except HTTPException as exc:
        reply = exc
    return reply, conn, checks


def test_caller_who_cannot_view_gets_403(monkeypatch):
    reply, _, _ = _run(monkeypatch, "tal_0a0a0a0a", can_view=False)
    assert isinstance(reply, HTTPException) and reply.status_code == 403
    assert "street" not in str(reply.detail)


def test_field_is_not_read_for_a_caller_who_cannot_view(monkeypatch):
    _, conn, checks = _run(monkeypatch, "tal_0a0a0a0a", can_view=False, can_manage=True)
    assert not any("display_field" in q for q in conn.sql)
    assert checks == [("view", "tal_0a0a0a0a")]  # refused on view; manage is never consulted


def test_viewer_who_cannot_manage_reads_the_field(monkeypatch):
    reply, _, _ = _run(monkeypatch, "tal_0a0a0a0a", can_view=True, can_manage=False)
    assert reply.displayField == "street" and reply.canManage is False


def test_owner_reads_the_field_and_may_manage(monkeypatch):
    reply, _, _ = _run(monkeypatch, "tal_0a0a0a0a", can_view=True, can_manage=True)
    assert reply.displayField == "street" and reply.canManage is True


def test_missing_layer_is_404_and_no_access_check_runs(monkeypatch):
    reply, _, checks = _run(monkeypatch, "tal_ffffffff", can_view=True)
    assert isinstance(reply, HTTPException) and reply.status_code == 404
    assert checks == []
