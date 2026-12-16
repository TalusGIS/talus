"""What a signed-out visitor is told about the layers of a public map (web_maps._anon_layers_meta).

The reply must carry the layer's display field, or a visitor's popup is titled with the feature's
id while a signed-in user sees the address. Pure units against a fake connection, mutation-check
style: undo one thing and a named test goes red.

  * drop displayField from the reply                    -> test_owner_chosen_display_field_is_returned
  * drop the read-time default for an unchosen layer    -> test_unchosen_layer_gets_the_worked_out_default
  * work out a default for a layer that has a choice    -> test_default_is_asked_only_for_unchosen_layers
  * read or return a layer that is not public           -> test_non_public_layer_is_never_read_or_returned
  * let a visitor edit or manage                        -> test_visitor_reply_stays_read_only
  * send a starred name without checking it still exists -> test_starred_field_that_no_longer_exists_gives_the_default
  * stop passing the withheld columns for a visitor      -> test_starred_editor_column_is_not_named_to_a_visitor
  * send a category style's list of people as stored     -> test_a_list_of_people_is_not_handed_to_a_visitor
  * compare sign-in names with regard to case            -> test_sign_in_names_are_found_whatever_their_case (live)

asyncio.run(case()) idiom, as elsewhere in this suite (no pytest-asyncio).
"""
import asyncio
import os
from datetime import datetime, timezone

import psycopg
import pytest

from app import display_field
from app.routers import web_maps

_WHEN = datetime(2026, 11, 25, tzinfo=timezone.utc)

# layer_id -> (display_name, display_color, renderer, geom_type, native_storage, working_srid,
#              updated_at, display_field) — the columns _anon_layers_meta selects, minus the id.
_LAYERS = {
    "tal_public_chosen":   ("Parcels", "#aa0000", None, "polygon", True, 3857, _WHEN, "fulladdress"),
    "tal_public_unchosen": ("Hydrants", "#0000aa", None, "point", True, 3857, _WHEN, None),
    "tal_public_editor":   ("Inspections", "#aa00aa", None, "point", True, 3857, _WHEN, "created_by"),
    "tal_private":         ("Staff notes", "#00aa00", None, "point", True, 3857, _WHEN, "secret_field"),
    "tal_public_tasks":    ("Tasks", "#0a0a0a", {
        "type": "uniqueValue", "field": "assigned_to", "default": {"color": "#cccccc", "label": "Other"},
        "stops": [{"value": "jsmith", "label": "Jane Smith", "color": "#aa0000"},
                  {"value": "night_crew", "label": "Night crew", "color": "#00aa00"}]},
        "point", True, 3857, _WHEN, "title"),
    "tal_public_zoning":   ("Zoning", "#0b0b0b", {
        "type": "uniqueValue", "field": "zone", "stops": [{"value": "R1", "color": "#aa0000"}]},
        "polygon", True, 3857, _WHEN, "zone"),
}
_PUBLIC = {"tal_public_chosen", "tal_public_unchosen", "tal_public_editor", "tal_public_tasks",
           "tal_public_zoning"}
# layer_id -> the fields the layer has today (what the database would say).
_LIVE = {
    "tal_public_chosen": {"id", "fulladdress", "notes", "created_by"},
    "tal_public_editor": {"id", "notes", "created_by"},
    "tal_private": {"id", "secret_field"},
    "tal_public_tasks": {"id", "title", "assigned_to"},
    "tal_public_zoning": {"id", "zone"},
}
# The sign-in names the fake database knows.
_SIGN_IN_NAMES = {"jsmith"}


async def _names(values):
    return {v for v in values if v in _SIGN_IN_NAMES}


class _AsyncCM:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeCursor(_AsyncCM):
    def __init__(self, conn):
        self._conn = conn
        self._ids = []

    async def execute(self, sql, params=None):
        self._ids = list(params[0])
        self._conn.asked_ids.append(self._ids)

    async def fetchall(self):
        # Like the real query: only the ids it was asked for come back.
        return [(lid, *_LAYERS[lid]) for lid in self._ids if lid in _LAYERS]


class _FakeConn:
    def __init__(self):
        self.asked_ids = []

    def cursor(self):
        return _FakeCursor(self)


def _run(monkeypatch, layer_ids, derived=None, live=None, name_checks=None):
    """Call _anon_layers_meta for a map naming `layer_ids`. Returns (reply, conn, ids the default was
    asked for). The real effective_display_fields runs; only its two database reads are faked:
    `live` (layer -> the fields it has today) and `derived` (layer -> its worked-out default)."""
    conn = _FakeConn()
    derive_calls = []
    fields_today = _LIVE if live is None else live

    async def fake_live(_conn, ids):
        conn.asked_ids.append(sorted(ids))
        return {lid: set(fields_today.get(lid, ())) for lid in ids}

    async def fake_public(_conn, object_id, object_type="layer"):
        return object_id in _PUBLIC

    async def fake_derive(_conn, ids):
        derive_calls.append(set(ids))
        return {lid: v for lid, v in (derived or {}).items() if lid in ids}

    async def fake_sign_in_names(_conn, values):
        if name_checks is not None:
            name_checks.append(list(values))
        return {v for v in values if v in _SIGN_IN_NAMES}

    monkeypatch.setattr(web_maps, "public_object_allowed", fake_public)
    monkeypatch.setattr(web_maps, "_sign_in_names", fake_sign_in_names)
    monkeypatch.setattr(display_field, "derive_display_fields", fake_derive)
    monkeypatch.setattr(display_field, "_live_field_names", fake_live)
    definition = {"operationalLayers": [{"kind": "layer", "layerId": lid} for lid in layer_ids]}
    reply = asyncio.run(web_maps._anon_layers_meta(conn, definition))
    return reply, conn, derive_calls


def _by_id(reply):
    return {m["id"]: m for m in reply}


def test_owner_chosen_display_field_is_returned(monkeypatch):
    reply, _, _ = _run(monkeypatch, ["tal_public_chosen"])
    assert _by_id(reply)["tal_public_chosen"]["displayField"] == "fulladdress"


def test_unchosen_layer_gets_the_worked_out_default(monkeypatch):
    reply, _, _ = _run(monkeypatch, ["tal_public_unchosen"], derived={"tal_public_unchosen": "hydrantid"})
    assert _by_id(reply)["tal_public_unchosen"]["displayField"] == "hydrantid"


def test_unchosen_layer_with_no_usable_field_is_null_not_missing(monkeypatch):
    reply, _, _ = _run(monkeypatch, ["tal_public_unchosen"], derived={})
    meta = _by_id(reply)["tal_public_unchosen"]
    assert "displayField" in meta and meta["displayField"] is None


def test_default_is_asked_only_for_unchosen_layers(monkeypatch):
    reply, _, derive_calls = _run(
        monkeypatch, ["tal_public_chosen", "tal_public_unchosen"],
        derived={"tal_public_chosen": "WRONG", "tal_public_unchosen": "hydrantid"},
    )
    assert derive_calls == [{"tal_public_unchosen"}]
    assert _by_id(reply)["tal_public_chosen"]["displayField"] == "fulladdress"  # the owner's choice wins


def test_non_public_layer_is_never_read_or_returned(monkeypatch):
    reply, conn, derive_calls = _run(
        monkeypatch, ["tal_public_chosen", "tal_private"], derived={"tal_private": "secret_field"},
    )
    assert set(_by_id(reply)) == {"tal_public_chosen"}
    assert all("tal_private" not in ids for ids in conn.asked_ids)      # never queried
    assert all("tal_private" not in ids for ids in derive_calls)         # no default worked out for it
    assert "secret_field" not in str(reply)


def test_map_with_only_non_public_layers_reads_nothing(monkeypatch):
    reply, conn, derive_calls = _run(monkeypatch, ["tal_private"])
    assert reply == [] and conn.asked_ids == [] and derive_calls == []


def test_visitor_reply_stays_read_only(monkeypatch):
    reply, _, _ = _run(monkeypatch, ["tal_public_chosen", "tal_public_unchosen"], derived={})
    for meta in reply:
        assert meta["canView"] is True
        assert meta["canEdit"] is False and meta["canManage"] is False and meta["editable"] is False


def test_starred_field_that_no_longer_exists_gives_the_default(monkeypatch):
    # The owner starred fulladdress, then the field was retired: the layer no longer has it.
    reply, _, derive_calls = _run(
        monkeypatch, ["tal_public_chosen"],
        live={"tal_public_chosen": {"id", "notes"}}, derived={"tal_public_chosen": "notes"},
    )
    assert _by_id(reply)["tal_public_chosen"]["displayField"] == "notes"
    assert derive_calls == [{"tal_public_chosen"}]
    assert "fulladdress" not in str(reply)


def test_starred_editor_column_is_not_named_to_a_visitor(monkeypatch):
    # created_by is a real column and may be starred, but a visitor is never sent it.
    reply, _, _ = _run(monkeypatch, ["tal_public_editor"], derived={"tal_public_editor": "notes"})
    assert _by_id(reply)["tal_public_editor"]["displayField"] == "notes"
    assert "created_by" not in str(reply)


def test_a_list_of_people_is_not_handed_to_a_visitor(monkeypatch):
    """A task layer coloured by "assigned to" has one category per person in the organization. A
    visitor gets the categories that are not someone's sign-in name, and no name or label of a person."""
    reply, _, _ = _run(monkeypatch, ["tal_public_tasks"])
    style = _by_id(reply)["tal_public_tasks"]["renderer"]
    assert [stop["value"] for stop in style["stops"]] == ["night_crew"]
    assert style["field"] == "assigned_to" and style["default"] == {"color": "#cccccc", "label": "Other"}
    assert "jsmith" not in str(reply) and "Jane Smith" not in str(reply)
    # The stored style itself is not changed for the next reader.
    assert [stop["value"] for stop in _LAYERS["tal_public_tasks"][2]["stops"]] == ["jsmith", "night_crew"]


def test_a_style_of_people_only_becomes_one_colour_for_a_visitor(monkeypatch):
    style = {"type": "uniqueValue", "field": "assigned_to", "pointSize": 12,
             "stops": [{"value": "jsmith", "label": "Jane Smith", "color": "#aa0000"}],
             "default": {"color": "#cccccc", "label": "«No value»"}}
    monkeypatch.setattr(web_maps, "_sign_in_names", lambda _c, values: _names(values))
    out = asyncio.run(web_maps._visitor_styles(None, {"tal_t": style}))["tal_t"]
    assert out == {"type": "simple", "symbol": {"color": "#cccccc"}, "pointSize": 12}
    no_default = asyncio.run(web_maps._visitor_styles(None, {"tal_t": {**style, "default": None}}))["tal_t"]
    assert no_default == {"type": "simple", "pointSize": 12}  # the portal then uses the layer's colour


def test_the_last_row_stops_saying_no_value_when_people_were_left_out(monkeypatch):
    monkeypatch.setattr(web_maps, "_sign_in_names", lambda _c, values: _names(values))
    style = {"type": "uniqueValue", "field": "assigned_to", "default": {"color": "#cccccc", "label": "«No value»"},
             "stops": [{"value": "jsmith", "color": "#aa0000"}, {"value": "night_crew", "color": "#00aa00"}]}
    out = asyncio.run(web_maps._visitor_styles(None, {"tal_t": style}))["tal_t"]
    assert out["default"] == {"color": "#cccccc", "label": "«Other or no value»"}
    typed = {**style, "default": {"color": "#cccccc", "label": "Unassigned"}}
    assert asyncio.run(web_maps._visitor_styles(None, {"tal_t": typed}))["tal_t"]["default"]["label"] == "Unassigned"


def test_other_styles_are_sent_as_stored(monkeypatch):
    checks = []
    reply, _, _ = _run(monkeypatch, ["tal_public_zoning", "tal_public_chosen"], name_checks=checks)
    assert _by_id(reply)["tal_public_zoning"]["renderer"] == _LAYERS["tal_public_zoning"][2]
    assert _by_id(reply)["tal_public_chosen"]["renderer"] is None
    assert checks == [["R1"]]  # one question for every category value on the map


def test_a_map_with_no_category_style_asks_nothing_about_people(monkeypatch):
    checks = []
    _run(monkeypatch, ["tal_public_chosen", "tal_public_unchosen"], derived={}, name_checks=checks)
    assert checks == []


_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")


def test_sign_in_names_are_found_whatever_their_case():
    """Live, read-only: the database's own sign-in names are found by the real query in any case,
    and a value that is nobody's is not. Skips without a database or a user."""
    async def case():
        try:
            conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
            pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
        try:
            async with conn.cursor() as cur:
                await cur.execute("SELECT username FROM platform.users WHERE username ~ '[a-z]' "
                                  "ORDER BY username LIMIT 1")
                row = await cur.fetchone()
            if row is None:
                pytest.skip("no user with a sign-in name in lower-case letters in this database")
            name = row[0]
            nobody = "no-such-person-" + name
            found = await web_maps._sign_in_names(conn, [name.upper(), nobody])
            assert found == {name.upper()}
        finally:
            await conn.rollback()
            await conn.close()

    asyncio.run(case())
