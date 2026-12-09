"""An administrator may view every raster, and a raster id is passed on in one spelling.

Pure units against fakes, mutation-check style: undo one thing and a named test goes red.

  who may view (authz.raster_view_allowed)
  * stop admitting an administrator                       -> test_an_administrator_views_a_raster_without_the_service_being_asked
  * admit everyone                                        -> test_anyone_else_is_answered_by_the_authorization_service
  * ask about the wrong kind of item or the wrong right   -> test_anyone_else_is_answered_by_the_authorization_service
  * answer when the check cannot be made                  -> test_the_check_fails_closed_for_a_caller_who_is_not_an_administrator
  * let an access token carry the administrator override  -> test_an_access_token_never_carries_the_administrator_override

  the routes that read a raster
  * go back to asking the service directly in the detail  -> test_detail_is_served_to_an_administrator_and_refused_to_a_stranger
  * ... in the tile, info, export and thumbnail loader    -> test_the_serving_loader_admits_an_administrator_and_refuses_a_stranger
  * let "administrator" stand in for "public" when no one
    is signed in                                          -> test_a_caller_who_is_not_signed_in_is_asked_only_whether_the_raster_is_public
  * ... in the metadata read                              -> test_metadata_read_admits_an_administrator_on_a_raster
  * ... when adding a favourite                           -> test_a_favourite_may_be_added_by_an_administrator
  * let an administrator star an id that names no raster  -> test_a_star_must_name_a_raster_that_exists
  * store or remove a star under the id as typed          -> test_a_star_is_stored_and_removed_under_the_standard_spelling

  the catalog listing
  * leave an administrator's listing at owned + shared    -> test_listing_gives_an_administrator_every_other_raster_marked_not_shared
  * give everyone every raster                            -> test_listing_gives_anyone_else_only_owned_and_shared
  * list a raster that is not ready to an administrator   -> test_listing_leaves_out_a_raster_that_is_not_ready

  one spelling of an id
  * pass the id on as typed                               -> test_an_id_is_returned_in_its_standard_spelling,
                                                             test_the_service_is_asked_about_the_standard_spelling
  * ... in the detail, the serving loader or the manage
    check (whose answer names what is deleted and shared)  -> test_every_raster_route_passes_on_the_standard_spelling
  * accept an id that is not a UUID                       -> test_an_id_that_is_not_a_uuid_names_no_raster

asyncio.run(case()) idiom, as elsewhere in this suite (no pytest-asyncio).
"""
import asyncio
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException

from app import auth, authz, item_ids
from app.models.user import User
from app.routers import me, metadata, rasters
from door_call import through_door

_RASTER = "0a0a0a0a-0a0a-4a0a-8a0a-0a0a0a0a0a0a"
_OTHER = "0b0b0b0b-0b0b-4b0b-8b0b-0b0b0b0b0b0b"
_UPLOADING = "0d0d0d0d-0d0d-4d0d-8d0d-0d0d0d0d0d0d"
_SHARED = "0c0c0c0c-0c0c-4c0c-8c0c-0c0c0c0c0c0c"
_UID = "11111111-1111-1111-1111-111111111111"
_STRANGER = SimpleNamespace(id=_UID, is_admin=False)
_ADMIN = SimpleNamespace(id=_UID, is_admin=True)


def _service(monkeypatch, answer, calls=None):
    """Stand in for the authorization service, wherever it is asked from."""

    async def fake_check(user_id, relation, object_id, *, object_type="layer"):
        if calls is not None:
            calls.append((relation, object_type, object_id))
        if isinstance(answer, Exception):
            raise answer
        return answer

    for module in (authz, rasters, metadata, me):
        monkeypatch.setattr(module, "_openfga_check", fake_check)


def _run(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


# ---- who may view ---------------------------------------------------------------------------------


def test_an_administrator_views_a_raster_without_the_service_being_asked(monkeypatch):
    calls = []
    _service(monkeypatch, False, calls)
    assert _run(authz.raster_view_allowed(_ADMIN, _RASTER)) is True
    assert calls == []


def test_anyone_else_is_answered_by_the_authorization_service(monkeypatch):
    for answer in (True, False):
        calls = []
        _service(monkeypatch, answer, calls)
        assert _run(authz.raster_view_allowed(_STRANGER, _RASTER)) is answer
        assert calls == [("can_view", "raster", _RASTER)]


def test_the_check_fails_closed_for_a_caller_who_is_not_an_administrator(monkeypatch):
    _service(monkeypatch, HTTPException(status_code=503, detail="authorization service unavailable"))
    reply = _run(authz.raster_view_allowed(_STRANGER, _RASTER))
    assert isinstance(reply, HTTPException) and reply.status_code == 503


class _TokenConn:
    """A database that knows one live access token, owned by _UID."""

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, params=None):
        self.sql = sql

    async def fetchone(self):
        if "personal_access_tokens WHERE secret_hash" in self.sql:
            return ("tok-1", UUID(_UID), False, False, "read")
        return None

    async def commit(self):
        return None

    async def rollback(self):
        return None


def test_an_access_token_never_carries_the_administrator_override(monkeypatch):
    # The account behind the token IS an administrator; signed in with the token, it is not one.
    import base64

    async def an_administrator(conn, user_id):
        return User(id=user_id, username="a", email="a@example.test", display_name="A", is_admin=True)

    async def no_layer_list(conn, token_id):
        return None

    monkeypatch.setattr(auth, "_user_from_db", an_administrator)
    monkeypatch.setattr(auth, "_pat_layer_ids", no_layer_list)
    monkeypatch.setattr(auth, "note_validated_pat", lambda secret_hash: None)
    token = "tpat_" + "a" * 24
    header = "Basic " + base64.b64encode(f"x:{token}".encode()).decode()
    request = SimpleNamespace(headers={"authorization": header}, state=SimpleNamespace())
    user = asyncio.run(auth._pat_user(request, _TokenConn()))
    assert user is not None and user.is_admin is False


# ---- the routes that read a raster ----------------------------------------------------------------


class _RasterConn:
    """A database holding the rasters named in `rows` (id -> title). Records every query."""

    def __init__(self, rows):
        self.rows = rows
        self.sql = []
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
        self.sql.append(sql)
        if "FROM platform.rasters r LEFT JOIN" in sql:  # the listing
            if "r.owner_id = %s" in sql:
                ids = [i for i, r in self.rows.items() if r["owner"] == str(params[0])]
            elif "NOT (r.id::text = ANY(%s))" in sql:
                ids = [i for i in self.rows if i not in params[0]]
            else:
                ids = [i for i in self.rows if i in params[0]]
            if "r.status = 'ready'" in sql:
                ids = [i for i in ids if self.rows[i].get("status", "ready") == "ready"]
            self._result = [self._summary(i) for i in ids]
        elif "SELECT item_id FROM platform.user_favorites" in sql:
            self._result = []
        elif "INTO platform.user_favorites" in sql or "DELETE FROM platform.user_favorites" in sql:
            self.stars.append((sql.split()[0], params[2]))
        elif "SELECT 1 FROM platform.rasters WHERE id = %s" in sql:
            self._result = [(1,)] if params[0] in self.rows else []
        elif "FROM platform.rasters WHERE id = %s" in sql:
            row = self.rows.get(params[0])
            if row is None:
                self._result = []
            elif sql.lstrip().startswith("SELECT object_key"):
                self._result = [("k", 1, {}, "ready", None, True, row["title"])]
            else:
                self._result = [(params[0], row["title"]) + (None,) * 17]
        else:  # pragma: no cover - a query this test does not know is a test bug
            raise AssertionError(f"unexpected query: {sql}")

    def _summary(self, rid):
        r = self.rows[rid]
        return (rid, r["title"], None, None, None, r["owner"], 4326, 1, None, "Owner", True, False)

    async def fetchone(self):
        return self._result[0] if self._result else None

    async def fetchall(self):
        return list(self._result)


_ROWS = {
    _RASTER: {"title": "Mine", "owner": _UID},
    _SHARED: {"title": "Shared with me", "owner": "22222222-2222-2222-2222-222222222222"},
    _OTHER: {"title": "Someone else's", "owner": "22222222-2222-2222-2222-222222222222"},
    _UPLOADING: {"title": "Not ready", "owner": "22222222-2222-2222-2222-222222222222", "status": "uploading"},
}


def test_detail_is_served_to_an_administrator_and_refused_to_a_stranger(monkeypatch):
    _service(monkeypatch, False)
    served = _run(through_door(rasters.get_raster, raster_id=_OTHER, conn=_RasterConn(_ROWS), user=_ADMIN))
    assert served["title"] == "Someone else's"
    refused = _run(through_door(rasters.get_raster, raster_id=_OTHER, conn=_RasterConn(_ROWS), user=_STRANGER))
    assert isinstance(refused, HTTPException) and refused.status_code == 403


def test_the_serving_loader_admits_an_administrator_and_refuses_a_stranger(monkeypatch):
    # Tiles, TileJSON, info, the point value, export and the thumbnail all load through these two.
    _service(monkeypatch, False)
    for loader in (rasters._load_viewable, rasters._load_viewable_public):
        served = _run(loader(_RasterConn(_ROWS), _ADMIN, _OTHER))
        assert served["title"] == "Someone else's"
        refused = _run(loader(_RasterConn(_ROWS), _STRANGER, _OTHER))
        assert isinstance(refused, HTTPException) and refused.status_code == 403


def test_a_caller_who_is_not_signed_in_is_asked_only_whether_the_raster_is_public(monkeypatch):
    calls = []
    _service(monkeypatch, True, calls)  # the service would say yes; it must not be asked

    async def not_public(conn, object_id, *, object_type="layer"):
        calls.append(("public?", object_type, object_id))
        return False

    monkeypatch.setattr(rasters, "public_object_allowed", not_public)
    reply = _run(rasters._load_viewable_public(_RasterConn(_ROWS), None, _OTHER))
    assert isinstance(reply, HTTPException) and reply.status_code == 404
    assert calls == [("public?", "raster", _OTHER)]


def test_metadata_read_admits_an_administrator_on_a_raster(monkeypatch):
    _service(monkeypatch, False)
    assert _run(metadata._authorize_view({}, _ADMIN, "raster", _OTHER)) is True
    assert _run(metadata._authorize_view({}, _STRANGER, "raster", _OTHER)) is False


def test_a_favourite_may_be_added_by_an_administrator(monkeypatch):
    _service(monkeypatch, False)
    assert _run(me._assert_can_view_item(_ADMIN, "raster", _OTHER, "add")) is None
    refused = _run(me._assert_can_view_item(_STRANGER, "raster", _OTHER, "add"))
    assert isinstance(refused, HTTPException) and refused.status_code == 403


def test_a_star_must_name_a_raster_that_exists(monkeypatch):
    # An administrator passes the view check for any raster id, so the star is checked against the table.
    _service(monkeypatch, False)
    for no_raster in ("0e0e0e0e-0e0e-4e0e-8e0e-0e0e0e0e0e0e", "not-a-raster"):
        conn = _RasterConn(_ROWS)
        reply = _run(through_door(me.add_favorite, item_type="raster", item_id=no_raster, conn=conn, user=_ADMIN))
        assert isinstance(reply, HTTPException) and reply.status_code == 403
        assert conn.stars == []


def test_a_star_is_stored_and_removed_under_the_standard_spelling(monkeypatch):
    _service(monkeypatch, False)
    conn = _RasterConn(_ROWS)
    assert _run(through_door(me.add_favorite, item_type="raster", item_id=_OTHER.upper(), conn=conn, user=_ADMIN)) is None
    assert _run(through_door(me.remove_favorite, item_type="raster", item_id="{" + _OTHER + "}", conn=conn, user=_ADMIN)) is None
    assert conn.stars == [("INSERT", _OTHER), ("DELETE", _OTHER)]


# ---- the catalog listing --------------------------------------------------------------------------


def _listing(monkeypatch, user):
    async def shared_with_me(user_id, relation, object_type):
        return [_SHARED]

    async def no_shares(ref):
        return {"publicAccess": False, "organizationOnly": False, "groups": []}

    monkeypatch.setattr(rasters, "_openfga_list_objects", shared_with_me)
    monkeypatch.setattr(rasters, "get_object_shares", no_shares)
    conn = _RasterConn(_ROWS)
    return _run(rasters.my_rasters(conn=conn, user=user)), conn


def test_listing_gives_an_administrator_every_other_raster_marked_not_shared(monkeypatch):
    reply, _ = _listing(monkeypatch, _ADMIN)
    assert [r.id for r in reply["owned"]] == [_RASTER]
    assert {r.id: r.sharedWithMe for r in reply["shared"]} == {_SHARED: True, _OTHER: False}


def test_listing_gives_anyone_else_only_owned_and_shared(monkeypatch):
    reply, conn = _listing(monkeypatch, _STRANGER)
    assert [r.id for r in reply["owned"]] == [_RASTER]
    assert {r.id: r.sharedWithMe for r in reply["shared"]} == {_SHARED: True}
    assert not any("NOT (r.id::text = ANY(%s))" in q for q in conn.sql)  # the "every raster" query never ran


def test_listing_leaves_out_a_raster_that_is_not_ready(monkeypatch):
    reply, _ = _listing(monkeypatch, _ADMIN)
    assert _UPLOADING not in [r.id for r in reply["owned"] + reply["shared"]]


# ---- one spelling of an id ------------------------------------------------------------------------

_OTHER_SPELLINGS = (
    _RASTER.upper(),
    "{" + _RASTER + "}",
    _RASTER.replace("-", ""),
    "urn:uuid:" + _RASTER,
)


@pytest.mark.parametrize("typed", _OTHER_SPELLINGS)
def test_an_id_is_returned_in_its_standard_spelling(typed):
    assert asyncio.run(item_ids.raster_path_id(raster_id=typed)) == _RASTER


@pytest.mark.parametrize("typed", _OTHER_SPELLINGS)
def test_the_service_is_asked_about_the_standard_spelling(monkeypatch, typed):
    calls = []
    _service(monkeypatch, True, calls)

    async def shares(ref):
        calls.append(("shares", ref))
        return {"publicAccess": True, "organizationOnly": False, "groups": []}

    monkeypatch.setattr(rasters, "get_object_shares", shares)
    monkeypatch.setattr(rasters, "_has_admin_role", lambda claims: False)
    reply = _run(through_door(rasters.get_raster_public_share, raster_id=typed, conn=_RasterConn(_ROWS), claims={}, user=_STRANGER))
    assert reply.publicAccess is True
    assert calls == [
        ("can_view", "raster", _RASTER), ("shares", f"raster:{_RASTER}"), ("owner", "raster", _RASTER),
    ]


def test_every_raster_route_passes_on_the_standard_spelling(monkeypatch):
    typed = "{" + _OTHER.upper() + "}"
    calls = []
    _service(monkeypatch, True, calls)
    monkeypatch.setattr(rasters, "_has_admin_role", lambda claims: False)
    conn = _RasterConn(_ROWS)
    assert _run(through_door(rasters.get_raster, raster_id=typed, conn=conn, user=_STRANGER))["id"] == _OTHER
    # the serving loader and the manage check are handed the id by their routes, already standard
    assert _run(rasters._load_viewable_public(_RasterConn(_ROWS), _STRANGER, _OTHER))["id"] == _OTHER
    assert _run(rasters._load_for_manage(_RasterConn(_ROWS), {}, _STRANGER, _OTHER)) == _OTHER
    assert {object_id for _, _, object_id in calls} == {_OTHER}  # the service never saw the typed form


@pytest.mark.parametrize("typed", ("not-a-raster", "", "tal_0a0a0a0a", _RASTER + "0"))
def test_an_id_that_is_not_a_uuid_names_no_raster(typed):
    with pytest.raises(HTTPException) as refused:
        asyncio.run(item_ids.raster_path_id(raster_id=typed))
    assert refused.value.status_code == 404
