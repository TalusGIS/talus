"""Reading whether a layer or a raster is public needs view access to it.

layer_shares.get_layer_public_share and rasters.get_raster_public_share answer a signed-in caller who
can see the item, and refuse one who cannot with 403, as every other read of the item does. Pure units
against a fake connection, mutation-check style: undo one thing and a named test goes red.

  the layer read
  * drop the view check                              -> test_layer_caller_who_cannot_view_gets_403
  * read the sharing state before checking access    -> test_layer_sharing_is_not_read_for_a_caller_who_cannot_view
  * check access before checking the layer exists    -> test_missing_layer_is_404_and_no_access_check_runs
  * report canManage from the view result            -> test_layer_viewer_who_cannot_manage_reads_the_state
  * answer when the access check cannot be made      -> test_layer_read_fails_closed_when_the_check_cannot_be_made
  * stop letting an administrator view every layer   -> test_an_administrator_may_view_a_layer_not_shared_with_them

  the raster read
  * drop the view check                              -> test_raster_caller_who_cannot_view_gets_403
  * read the sharing state before checking access    -> test_raster_sharing_is_not_read_for_a_caller_who_cannot_view
  * check access before checking the raster exists   -> test_missing_raster_is_404_and_no_access_check_runs
  * report canManage from the view result            -> test_raster_viewer_who_cannot_manage_reads_the_state
  * refuse an administrator the raster is not shared
    with (who may still change the setting)          -> test_administrator_reads_a_raster_not_shared_with_them
  (that an administrator may view every raster, and a token may not, is in test_raster_admin_view.py)
  * answer when the access check cannot be made      -> test_raster_read_fails_closed_when_the_check_cannot_be_made

asyncio.run(case()) idiom, as elsewhere in this suite (no pytest-asyncio).
"""
import asyncio
from types import SimpleNamespace

from fastapi import HTTPException

from app import authz
from app.routers import layer_shares, rasters
from door_call import through_door

_LAYER = "tal_0a0a0a0a"
_RASTER = "0a0a0a0a-0a0a-4a0a-8a0a-0a0a0a0a0a0a"
_NO_RASTER = "ffffffff-ffff-4fff-8fff-ffffffffffff"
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
        if "SELECT 1 FROM platform.layers" in sql:
            self._row = (1,) if params[0] == _LAYER else None
        elif "SELECT 1 FROM platform.rasters" in sql:
            self._row = (1,) if params[0] == _RASTER else None
        else:  # pragma: no cover - a query this test does not know is a test bug
            raise AssertionError(f"unexpected query: {sql}")

    async def fetchone(self):
        return self._row


class _FakeConn:
    def __init__(self):
        self.sql = []

    def cursor(self):
        return _FakeCursor(self)


def _shares(monkeypatch, module, calls, *, public):
    """Stand in for the sharing-state read, and record that it was asked."""

    async def fake_shares(ref):
        calls.append(("shares", ref))
        return {"publicAccess": public, "orgShared": False, "groups": []}

    monkeypatch.setattr(module, "get_object_shares", fake_shares)


# ---- the layer read ---------------------------------------------------------------------------


def _layer(monkeypatch, layer_id, *, can_view, can_manage=False, public=True):
    """Call the route function. Returns (reply or the HTTPException, the checks and reads made)."""
    calls = []

    async def fake_view(user, lid):
        calls.append(("view", lid))
        return can_view

    async def fake_manage(claims, user, lid):
        calls.append(("manage", lid))
        return can_manage

    monkeypatch.setattr(layer_shares, "view_allowed", fake_view)
    monkeypatch.setattr(layer_shares, "manage_allowed", fake_manage)
    _shares(monkeypatch, layer_shares, calls, public=public)
    try:
        reply = asyncio.run(
            layer_shares.get_layer_public_share(layer_id, conn=_FakeConn(), claims={}, user=_USER)
        )
    except HTTPException as exc:
        reply = exc
    return reply, calls


def test_layer_caller_who_cannot_view_gets_403(monkeypatch):
    reply, _ = _layer(monkeypatch, _LAYER, can_view=False)
    assert isinstance(reply, HTTPException) and reply.status_code == 403


def test_layer_sharing_is_not_read_for_a_caller_who_cannot_view(monkeypatch):
    _, calls = _layer(monkeypatch, _LAYER, can_view=False, can_manage=True)
    assert calls == [("view", _LAYER)]  # refused on view; nothing else is consulted or read


def test_layer_viewer_who_cannot_manage_reads_the_state(monkeypatch):
    reply, _ = _layer(monkeypatch, _LAYER, can_view=True, can_manage=False, public=True)
    assert reply.publicAccess is True and reply.canManage is False


def test_layer_owner_reads_the_state_and_may_manage(monkeypatch):
    reply, _ = _layer(monkeypatch, _LAYER, can_view=True, can_manage=True, public=False)
    assert reply.publicAccess is False and reply.canManage is True


def test_missing_layer_is_404_and_no_access_check_runs(monkeypatch):
    reply, calls = _layer(monkeypatch, "tal_ffffffff", can_view=True)
    assert isinstance(reply, HTTPException) and reply.status_code == 404
    assert calls == []


def _unavailable(*args, **kwargs):
    raise HTTPException(status_code=503, detail="authorization service unavailable")


def test_layer_read_fails_closed_when_the_check_cannot_be_made(monkeypatch):
    calls = []

    async def no_answer(user, lid):
        _unavailable()

    monkeypatch.setattr(layer_shares, "view_allowed", no_answer)
    _shares(monkeypatch, layer_shares, calls, public=True)
    try:
        reply = asyncio.run(
            layer_shares.get_layer_public_share(_LAYER, conn=_FakeConn(), claims={}, user=_USER)
        )
    except HTTPException as exc:
        reply = exc
    assert isinstance(reply, HTTPException) and reply.status_code == 503
    assert calls == []  # the sharing state is not read


def test_an_administrator_may_view_a_layer_not_shared_with_them(monkeypatch):
    # The layer read leans on this: an administrator passes the view check without the
    # authorization service being asked, so an administrator who may change the setting may read it.
    async def must_not_be_asked(*args, **kwargs):  # pragma: no cover - reaching it is the failure
        raise AssertionError("the authorization service was asked about an administrator")

    monkeypatch.setattr(authz, "_openfga_check", must_not_be_asked)
    admin = SimpleNamespace(id=_USER.id, is_admin=True)
    assert asyncio.run(authz.view_allowed(admin, _LAYER)) is True


# ---- the raster read --------------------------------------------------------------------------


def _raster(monkeypatch, raster_id, *, can_view, owner=False, admin=False, public=True):
    """Call the route function. Returns (reply or the HTTPException, the checks and reads made)."""
    calls = []
    answers = {"can_view": can_view, "owner": owner}

    async def fake_check(user_id, relation, object_id, *, object_type="layer"):
        assert object_type == "raster"
        calls.append((relation, object_id))
        return answers[relation]

    # The view check is made in authz (raster_view_allowed), the owner check in the router.
    monkeypatch.setattr(authz, "_openfga_check", fake_check)
    monkeypatch.setattr(rasters, "_openfga_check", fake_check)
    monkeypatch.setattr(rasters, "_has_admin_role", lambda claims: admin)
    _shares(monkeypatch, rasters, calls, public=public)
    user = SimpleNamespace(id=_USER.id, is_admin=admin)
    try:
        reply = asyncio.run(
            through_door(rasters.get_raster_public_share, raster_id=raster_id, conn=_FakeConn(), claims={}, user=user)
        )
    except HTTPException as exc:
        reply = exc
    return reply, calls


def test_raster_caller_who_cannot_view_gets_403(monkeypatch):
    reply, _ = _raster(monkeypatch, _RASTER, can_view=False)
    assert isinstance(reply, HTTPException) and reply.status_code == 403


def test_raster_sharing_is_not_read_for_a_caller_who_cannot_view(monkeypatch):
    _, calls = _raster(monkeypatch, _RASTER, can_view=False, owner=True)
    assert calls == [("can_view", _RASTER)]  # refused on view; nothing else is consulted or read


def test_raster_viewer_who_cannot_manage_reads_the_state(monkeypatch):
    reply, _ = _raster(monkeypatch, _RASTER, can_view=True, owner=False, public=True)
    assert reply.publicAccess is True and reply.canManage is False


def test_raster_owner_reads_the_state_and_may_manage(monkeypatch):
    reply, _ = _raster(monkeypatch, _RASTER, can_view=True, owner=True, public=False)
    assert reply.publicAccess is False and reply.canManage is True


def test_administrator_reads_a_raster_not_shared_with_them(monkeypatch):
    # An administrator may change the setting on any raster, so must be able to read it.
    reply, calls = _raster(monkeypatch, _RASTER, can_view=False, owner=False, admin=True, public=True)
    assert reply.publicAccess is True and reply.canManage is True
    assert ("shares", f"raster:{_RASTER}") in calls


def test_missing_raster_is_404_and_no_access_check_runs(monkeypatch):
    reply, calls = _raster(monkeypatch, _NO_RASTER, can_view=True)
    assert isinstance(reply, HTTPException) and reply.status_code == 404
    assert calls == []


def test_raster_read_fails_closed_when_the_check_cannot_be_made(monkeypatch):
    calls = []

    async def no_answer(user_id, relation, object_id, *, object_type="layer"):
        _unavailable()

    monkeypatch.setattr(authz, "_openfga_check", no_answer)
    monkeypatch.setattr(rasters, "_openfga_check", no_answer)
    monkeypatch.setattr(rasters, "_has_admin_role", lambda claims: False)
    _shares(monkeypatch, rasters, calls, public=True)
    try:
        reply = asyncio.run(
            through_door(rasters.get_raster_public_share, raster_id=_RASTER, conn=_FakeConn(), claims={}, user=_USER)
        )
    except HTTPException as exc:
        reply = exc
    assert isinstance(reply, HTTPException) and reply.status_code == 503
    assert calls == []  # the sharing state is not read


def test_an_id_that_is_not_a_uuid_is_404_and_no_access_check_runs(monkeypatch):
    reply, calls = _raster(monkeypatch, "not-a-raster", can_view=True)
    assert isinstance(reply, HTTPException) and reply.status_code == 404
    assert calls == []
