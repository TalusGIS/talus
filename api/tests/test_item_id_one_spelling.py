"""An item's id has one spelling in the stores that are keyed by it as text.

(What the authorization service is asked is NOT changed here: each route is handed the id in its
standard spelling before anything else uses it. test_item_id_door.py holds every route to that.)

Pure units against fakes, mutation-check style: undo one thing and a named test goes red.

  the rule itself (item_ids)
  * return a UUID-keyed id as typed                       -> test_every_spelling_of_a_uuid_keyed_id_becomes_the_standard_one
  * leave out one of the kinds                            -> test_every_spelling_of_a_uuid_keyed_id_becomes_the_standard_one
  * apply the rule to a layer or a group                  -> test_a_layer_and_a_group_are_never_touched
  * refuse or mangle an id that is not a UUID             -> test_an_id_that_is_not_a_uuid_comes_back_as_typed
  * lose the relation after a "#", or touch "user:*"      -> test_a_reference_keeps_its_shape

  the stores keyed by the id as text
  * metadata, in each of its three routes                 -> test_each_metadata_route_uses_the_standard_spelling
  * a star added or removed                               -> test_a_star_is_added_and_removed_under_the_standard_spelling
  * the administrator audit log                           -> test_the_audit_log_records_the_standard_spelling
  * a field project's id, which names its stored file     -> test_a_field_projects_id_is_put_into_the_standard_spelling

asyncio.run(case()) idiom, as elsewhere in this suite (no pytest-asyncio).
"""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import admin_audit, item_ids
from app.item_ids import UUID_KEYED_KINDS, canonical_id, canonical_ref
from app.routers import me, metadata
from door_call import through_door

_ID = "0a0a0a0a-0a0a-4a0a-8a0a-0a0a0a0a0a0a"
_USER = "11111111-1111-4111-8111-11111111abcd"
_SPELLINGS = (_ID.upper(), "{" + _ID + "}", _ID.replace("-", ""), "urn:uuid:" + _ID, _ID)
_HEX_SLUG = "deadbeefdeadbeefdeadbeefdeadbeef"  # a group's slug that happens to read as a UUID


def _run(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


# ---- the rule itself -----------------------------------------------------------------------------


def test_every_spelling_of_a_uuid_keyed_id_becomes_the_standard_one():
    assert UUID_KEYED_KINDS == {"web_map", "raster", "field_project", "story_map", "dashboard", "report", "user"}
    for kind in UUID_KEYED_KINDS:
        for typed in _SPELLINGS:
            assert canonical_id(kind, typed) == _ID, (kind, typed)
            assert canonical_ref(f"{kind}:{typed}") == f"{kind}:{_ID}", (kind, typed)


def test_a_layer_and_a_group_are_never_touched():
    for kind in ("layer", "group", "org", None):
        for typed in ("tal_1A2B3C4D", "xref_0a0b0c0d", _HEX_SLUG, _ID.upper()):
            assert canonical_id(kind, typed) == typed, (kind, typed)
    assert canonical_ref(f"group:{_HEX_SLUG}#member") == f"group:{_HEX_SLUG}#member"
    assert canonical_ref("layer:tal_1A2B3C4D") == "layer:tal_1A2B3C4D"


def test_an_id_that_is_not_a_uuid_comes_back_as_typed():
    for typed in ("", "not-an-id", "0a0a0a0a", "*"):
        assert canonical_id("raster", typed) == typed
    assert canonical_id("user", 42) == "42"


def test_a_reference_keeps_its_shape():
    assert canonical_ref("user:*") == "user:*"
    assert canonical_ref("web_map:") == "web_map:"
    assert canonical_ref("no-colon") == "no-colon"
    assert canonical_ref(f"user:{_USER.upper()}") == f"user:{_USER}"
    assert canonical_ref(f"raster:{_ID.upper()}#owner") == f"raster:{_ID}#owner"


# ---- the stores keyed by the id as text ----------------------------------------------------------


def test_each_metadata_route_uses_the_standard_spelling(monkeypatch):
    seen = []

    class _Stop(Exception):
        pass

    async def exists(conn, item_type, item_id):
        seen.append((item_type, item_id))
        raise _Stop()

    monkeypatch.setattr(metadata, "_require_item_exists", exists)
    user = SimpleNamespace(id=_USER, is_admin=True)
    calls = (
        lambda: through_door(metadata.get_metadata, item_type="web_map", item_id=_ID.upper(),
                             conn=None, claims={}, user=user),
        lambda: through_door(metadata.put_metadata, item_type="raster", item_id="{" + _ID + "}",
                             payload=None, conn=None, claims={}, user=user),
        lambda: through_door(metadata.download_metadata, item_type="web_map", item_id=_ID.replace("-", ""),
                             format="qmd", conn=None, claims={}, principal=user),
        lambda: through_door(metadata.get_metadata, item_type="layer", item_id="tal_1A2B3C4D",
                             conn=None, claims={}, user=user),
    )
    for call in calls:
        with pytest.raises(_Stop):
            asyncio.run(call())
    assert seen == [("web_map", _ID), ("raster", _ID), ("web_map", _ID), ("layer", "tal_1A2B3C4D")]


class _StarConn:
    def __init__(self):
        self.stars = []
        self._result = [(1,)]

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        return None

    async def execute(self, sql, params=None):
        if "INTO platform.user_favorites" in sql or "DELETE FROM platform.user_favorites" in sql:
            self.stars.append((sql.split()[0], params[1], params[2]))

    async def fetchone(self):
        return self._result[0]


def test_a_star_is_added_and_removed_under_the_standard_spelling(monkeypatch):
    asked = []

    async def service(user_id, relation, object_id, *, object_type="layer"):
        asked.append((object_type, object_id))
        return True

    async def may_view(user, layer_id):
        return True

    monkeypatch.setattr(me, "_openfga_check", service)
    monkeypatch.setattr(me, "view_allowed", may_view)
    user = SimpleNamespace(id=_USER, is_admin=False)
    conn = _StarConn()
    for kind in ("web_map", "field_project"):
        assert _run(through_door(me.add_favorite, item_type=kind, item_id=_ID.upper(), conn=conn, user=user)) is None
        assert _run(through_door(me.remove_favorite, item_type=kind, item_id="{" + _ID + "}", conn=conn, user=user)) is None
    assert _run(through_door(me.add_favorite, item_type="layer", item_id="tal_1A2B3C4D", conn=conn, user=user)) is None
    assert _run(through_door(me.remove_favorite, item_type="layer", item_id="tal_1A2B3C4D", conn=conn, user=user)) is None
    assert conn.stars == [
        ("INSERT", "web_map", _ID), ("DELETE", "web_map", _ID),
        ("INSERT", "field_project", _ID), ("DELETE", "field_project", _ID),
        ("INSERT", "layer", "tal_1A2B3C4D"), ("DELETE", "layer", "tal_1A2B3C4D"),
    ]
    assert asked == [("web_map", _ID), ("field_project", _ID)]  # the service is asked about the same spelling


def test_the_audit_log_records_the_standard_spelling():
    rows = []

    class _Conn:
        def cursor(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, sql, params=None):
            rows.append((params[3], params[4]))

        async def commit(self):
            return None

    for target_type, target_id in (("web_map", _ID.upper()), ("user", "{" + _USER + "}"), ("layer", "tal_1A2B3C4D"),
                                   ("group", _HEX_SLUG), ("org_settings", None)):
        asyncio.run(admin_audit.record(_Conn(), actor_id=_USER, action="test", target_type=target_type,
                                       target_id=target_id))
    assert rows == [("web_map", _ID), ("user", _USER), ("layer", "tal_1A2B3C4D"), ("group", _HEX_SLUG),
                    ("org_settings", None)]


def test_a_field_projects_id_is_put_into_the_standard_spelling():
    for typed in _SPELLINGS:
        assert asyncio.run(item_ids.field_project_path_id(project_id=typed)) == _ID
    with pytest.raises(HTTPException) as refused:
        asyncio.run(item_ids.field_project_path_id(project_id="not-a-project"))
    assert (refused.value.status_code, refused.value.detail) == (404, "field project not found")
