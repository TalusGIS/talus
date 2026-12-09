"""An administrator may star any web map; a field project stays view-gated for everyone.

Pure units against fakes, mutation-check style: undo one thing and a named test goes red.

  * stop admitting an administrator on a web map          -> test_an_administrator_stars_a_web_map_without_the_service_being_asked
  * admit everyone on a web map                           -> test_anyone_else_is_answered_by_the_authorization_service
  * ask about the wrong kind of item or the wrong right   -> test_anyone_else_is_answered_by_the_authorization_service
  * answer when the check cannot be made                  -> test_the_check_fails_closed_for_a_caller_who_is_not_an_administrator
  * admit an administrator on a field project             -> test_a_field_project_is_view_gated_for_an_administrator_too
  * let a star name a map that does not exist             -> test_a_star_must_name_a_web_map_that_exists
  * store a star under the id as typed                    -> test_a_star_is_stored_under_the_standard_spelling
  * skip the existence check for a caller with view       -> test_a_star_is_stored_for_a_map_that_exists

That an access token never carries the administrator override is pinned in test_raster_admin_view.py.

asyncio.run(case()) idiom, as elsewhere in this suite (no pytest-asyncio).
"""
import asyncio
from types import SimpleNamespace

from fastapi import HTTPException

from app.routers import me
from door_call import through_door

_MAP = "0a0a0a0a-0a0a-4a0a-8a0a-0a0a0a0a0a0a"
_PROJECT = "0b0b0b0b-0b0b-4b0b-8b0b-0b0b0b0b0b0b"
_UID = "11111111-1111-1111-1111-111111111111"
_STRANGER = SimpleNamespace(id=_UID, is_admin=False)
_ADMIN = SimpleNamespace(id=_UID, is_admin=True)


def _service(monkeypatch, answer, calls=None):
    """Stand in for the authorization service."""

    async def fake_check(user_id, relation, object_id, *, object_type="layer"):
        if calls is not None:
            calls.append((relation, object_type, object_id))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(me, "_openfga_check", fake_check)


def _run(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


class _Conn:
    """A database holding the web maps named in `maps`. Records every star written."""

    def __init__(self, maps):
        self.maps = maps
        self.stars = []
        self._result = []

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        return None

    async def execute(self, sql, params=None):
        if "SELECT 1 FROM platform.web_maps WHERE id::text = %s" in sql:
            self._result = [(1,)] if params[0] in self.maps else []  # text: only the stored spelling matches
        elif "INTO platform.user_favorites" in sql:
            self.stars.append((params[1], params[2]))
        else:  # pragma: no cover - a query this test does not know is a test bug
            raise AssertionError(f"unexpected query: {sql}")

    async def fetchone(self):
        return self._result[0] if self._result else None


def test_an_administrator_stars_a_web_map_without_the_service_being_asked(monkeypatch):
    calls = []
    _service(monkeypatch, False, calls)  # the service would say no; it must not be asked
    conn = _Conn({_MAP})
    assert _run(through_door(me.add_favorite, item_type="web_map", item_id=_MAP, conn=conn, user=_ADMIN)) is None
    assert conn.stars == [("web_map", _MAP)]
    assert calls == []


def test_anyone_else_is_answered_by_the_authorization_service(monkeypatch):
    calls = []
    _service(monkeypatch, False, calls)
    conn = _Conn({_MAP})
    refused = _run(through_door(me.add_favorite, item_type="web_map", item_id=_MAP, conn=conn, user=_STRANGER))
    assert isinstance(refused, HTTPException) and refused.status_code == 403
    assert conn.stars == []
    assert calls == [("can_view", "web_map", _MAP)]


def test_the_check_fails_closed_for_a_caller_who_is_not_an_administrator(monkeypatch):
    _service(monkeypatch, HTTPException(status_code=503, detail="authorization service unavailable"))
    conn = _Conn({_MAP})
    reply = _run(through_door(me.add_favorite, item_type="web_map", item_id=_MAP, conn=conn, user=_STRANGER))
    assert isinstance(reply, HTTPException) and reply.status_code == 503
    assert conn.stars == []


def test_a_field_project_is_view_gated_for_an_administrator_too(monkeypatch):
    calls = []
    _service(monkeypatch, False, calls)
    conn = _Conn(set())
    refused = _run(through_door(me.add_favorite, item_type="field_project", item_id=_PROJECT, conn=conn, user=_ADMIN))
    assert isinstance(refused, HTTPException) and refused.status_code == 403
    assert conn.stars == []
    assert calls == [("can_view", "field_project", _PROJECT)]


def test_a_star_must_name_a_web_map_that_exists(monkeypatch):
    # An administrator passes the view check for any id, so the star is checked against the table.
    _service(monkeypatch, False)
    for no_map in ("0e0e0e0e-0e0e-4e0e-8e0e-0e0e0e0e0e0e", "not-a-map"):
        conn = _Conn({_MAP})
        reply = _run(through_door(me.add_favorite, item_type="web_map", item_id=no_map, conn=conn, user=_ADMIN))
        assert isinstance(reply, HTTPException) and reply.status_code == 403
        assert conn.stars == []


def test_a_star_is_stored_under_the_standard_spelling(monkeypatch):
    # However the id is typed, the star is the one the catalog will find.
    _service(monkeypatch, False)
    for typed in (_MAP.upper(), "{" + _MAP + "}", _MAP.replace("-", ""), "urn:uuid:" + _MAP):
        conn = _Conn({_MAP})
        assert _run(through_door(me.add_favorite, item_type="web_map", item_id=typed, conn=conn, user=_ADMIN)) is None
        assert conn.stars == [("web_map", _MAP)]


def test_a_star_is_stored_for_a_map_that_exists(monkeypatch):
    _service(monkeypatch, True)  # a caller the service says may view the map
    conn = _Conn({_MAP})
    assert _run(through_door(me.add_favorite, item_type="web_map", item_id=_MAP, conn=conn, user=_STRANGER)) is None
    assert conn.stars == [("web_map", _MAP)]
    # the same caller, told yes by the service about an id that names no map, stores nothing
    gone = _Conn(set())
    reply = _run(through_door(me.add_favorite, item_type="web_map", item_id=_MAP, conn=gone, user=_STRANGER))
    assert isinstance(reply, HTTPException) and reply.status_code == 403
    assert gone.stars == []
