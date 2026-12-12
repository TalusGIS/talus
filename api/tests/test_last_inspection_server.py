"""Faults found by the last reading of the code before a release, on the server: each case fails on the code before.

A GeoJSON property that is not text in a text field; a form rule on a field being retired; a deleted layer that is
being read; and, on a live database in a transaction that is always rolled back, a running number set on a field
that already holds numbers, and a refresh that must not lose a value worked out when the record was made.
"""
import asyncio
import os
import secrets
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from psycopg import errors as pg_errors, sql
from psycopg.types.json import Jsonb

from app.form_config import required_by_the_form
from app.layer_props import FieldDef, as_text, validate_props
from app.routers import layer_fields, publisher
from app.websource import reader, service

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")


# --- a GeoJSON's text field ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "kept"), [
    (None, None), ("as it is", "as it is"), ("", ""), (12, "12"), (7.5, "7.5"), (True, "true"),
    ({"SAME": ["012"], "a": 1}, '{"SAME":["012"],"a":1}'), ([1, "é"], '[1,"é"]'),
])
def test_a_value_that_is_not_text_is_kept_as_text(value, kept):
    assert as_text(value) == kept


def test_a_geojson_with_a_nested_and_a_mixed_property_loads():
    def feature(height, code):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-82, 27]},
                "properties": {"height": height, "geocode": {"SAME": [code]}, "name": "x"}}

    doc = {"type": "FeatureCollection", "features": [feature(12, "012"), feature("n/a", "013"), feature(None, "014")]}
    plan = reader.describe_geojson(doc["features"], SimpleNamespace(
        url="https://example.org/a.geojson", host="example.org", port=443, path_qs="/a.geojson")).fields
    assert {p["name"]: p["dataType"] for p in plan} == {"height": "text", "geocode": "text", "name": "text"}
    defs = {p["name"]: FieldDef("text", None) for p in plan}
    rows = [reader.raw_feature(f, plan) for f in doc["features"]]
    for row in rows:
        assert row["error"] is None
        validate_props(defs, row["props"])  # refuses nothing
    assert [r["props"]["height"] for r in rows] == ["12", "n/a", None]
    assert rows[0]["props"]["geocode"] == '{"SAME":["012"]}'


def test_an_arcgis_text_field_is_not_rewritten():
    plan = [{"name": "PIN", "sourceType": "esriFieldTypeString", "dataType": "text"}]
    f = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]}, "properties": {"PIN": 7}}
    assert reader.raw_feature(f, plan)["props"] == {"PIN": 7}


# --- a rule on a field being retired -------------------------------------------------------------------------------


def test_the_field_a_form_requires_another_by():
    doc = {"fields": {"reason": {"requiredIf": {"field": "status", "eq": "declined"}},
                      "notes": {"visibleIf": {"field": "status", "eq": "declined"}}, "odd": None}}
    assert required_by_the_form(doc, "reason") == "status"
    for key in ("notes", "odd", "status", "nothing"):
        assert required_by_the_form(doc, key) is None
    for not_a_form in (None, [], {}, {"fields": []}, {"fields": {"reason": {"requiredIf": "x"}}}):
        assert required_by_the_form(not_a_form, "reason") is None


class _Cur:
    """A database that answers what it is told to, and raises what it is told to."""

    def __init__(self, row=None, refuse=None):
        self.row, self.refuse, self.said = row, refuse, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def execute(self, query, _params=None):
        text = query if isinstance(query, str) else query.as_string(None)
        self.said.append(text)
        if self.refuse and text.startswith("LOCK"):
            raise self.refuse

    async def fetchone(self):
        return self.row


class _Conn:
    def __init__(self, cur):
        self.cur, self.rolled_back = cur, False

    def cursor(self, **_kw):
        return self.cur

    async def rollback(self):
        self.rolled_back = True


def test_retiring_a_field_the_form_requires_is_refused_and_says_what_to_do():
    doc = {"fields": {"reason": {"requiredIf": {"field": "status", "eq": "declined"}}}}
    ask = layer_fields._refuse_if_the_form_requires
    who = uuid4()
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask(_Conn(_Cur(row=(doc, "point"))), "tal_00000000", "reason", who))
    assert e.value.status_code == 409
    assert "'reason' by 'status'" in e.value.detail and "Form tab" in e.value.detail
    for row, key in (((doc, "point"), "status"), ((None, "point"), "reason"), (None, "reason")):
        cur = _Cur(row=row)
        asyncio.run(ask(_Conn(cur), "tal_00000000", key, who))
        assert len(cur.said) == 1                           # it looked, and that is all
    # a table has no Form tab: the rule goes with the field
    cur = _Cur(row=(doc, "none"))
    asyncio.run(ask(_Conn(cur), "tal_00000000", "reason", who))
    assert "form_config #- ARRAY['fields', %s, 'requiredIf']" in cur.said[-1]


# --- deleting a layer that is being read ---------------------------------------------------------------------------


def test_deleting_a_layer_that_is_being_read_waits_a_moment_then_says_so():
    busy = _Conn(_Cur(refuse=pg_errors.LockNotAvailable("canceling statement due to lock timeout")))
    with pytest.raises(HTTPException) as e:
        asyncio.run(publisher._take_for_delete(busy, "tal_00000000"))
    assert e.value.status_code == 409 and "Nothing was changed" in e.value.detail
    assert busy.rolled_back
    assert "lock_timeout" in busy.cur.said[0]               # the wait is bounded before it begins
    free = _Conn(_Cur())
    asyncio.run(publisher._take_for_delete(free, "tal_00000000"))
    assert free.rolled_back is False and free.cur.said[1].startswith('LOCK TABLE "assets"."tal_00000000"')


def test_deleting_one_layer_while_another_is_being_read_is_refused_before_anything_is_changed(monkeypatch):
    """Dropping a layer's table also takes the table of people, which its rows refer to, and an export or a
    refresh of ANY layer reads that one. The refusal has to come here, before the layer's owner and shares are
    removed, and not from the drop after."""
    monkeypatch.setattr(publisher, "_PEOPLE_WAIT", "200ms", raising=False)

    async def delete(reader_open: bool) -> int | None:
        conn, reader = await _open(), await _open()
        try:
            async with conn.cursor() as cur:
                layer_id, _fid, _uid = await _table(cur, [("name", None, None)])
            if reader_open:
                await reader.execute("SELECT 1 FROM platform.users LIMIT 1")  # its transaction is left open
            try:
                await publisher._take_for_delete(conn, layer_id)
            except HTTPException as e:
                return e.status_code
            async with conn.cursor() as cur:    # taken: the drop itself then waits for nothing
                await cur.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier("assets", layer_id)))
                await cur.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier("audit", f"{layer_id}_audit")))
            return None
        finally:
            for c in (conn, reader):
                await c.rollback()
                await c.close()
    assert asyncio.run(delete(reader_open=False)) is None
    assert asyncio.run(delete(reader_open=True)) == 409


# --- on a live database, rolled back -------------------------------------------------------------------------------


async def _open():
    try:
        return await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB: {exc.__class__.__name__}")


async def _table(cur, fields):
    await cur.execute("SELECT to_regclass('platform.layer_field_counters'), (SELECT id FROM platform.users LIMIT 1)")
    counters, uid = await cur.fetchone()
    if counters is None or uid is None:
        pytest.skip("V125 is not applied, or there is no user row")
    layer_id = "tal_" + secrets.token_hex(4)
    await cur.execute("SELECT platform.provision_hosted_table(%s)", (layer_id,))
    await cur.execute("INSERT INTO platform.layers (layer_id, status) VALUES (%s, 'ready') ON CONFLICT DO NOTHING", (layer_id,))
    for i, (key, calc, mode) in enumerate(fields):
        await cur.execute(
            "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, sort_order, calc, calc_mode, "
            "calc_rank, created_by, updated_by) VALUES (%s, %s, %s, 'text', %s, %s, %s, %s, %s, %s) RETURNING id",
            (layer_id, key, key, i, Jsonb(calc) if calc else None, mode, 1 if calc else None, uid, uid))
    await cur.execute("SELECT id FROM platform.layer_fields WHERE layer_id = %s AND field_key = %s", (layer_id, fields[0][0]))
    return layer_id, (await cur.fetchone())[0], uid


@pytest.mark.parametrize(("held", "first_given"), [
    (["HYD-00001", "HYD-00500", "HYD-0600x", "OLD-00900", "hydrant"], "HYD-00501"),
    (["OLD-00900"], "HYD-00001"),
    ([], "HYD-00001"),
])
def test_a_running_number_set_on_a_field_that_holds_numbers_goes_on_from_them(monkeypatch, held, first_given):
    async def run():
        conn = await _open()
        try:
            async with conn.cursor() as cur:
                layer_id, field_id, uid = await _table(cur, [("ref", None, None), ("name", None, None)])
                for v in held:
                    await cur.execute(f"INSERT INTO assets.{layer_id} (props, created_by, updated_by) VALUES (%s, %s, %s)",
                                      (Jsonb({"ref": v}), uid, uid))

            async def nothing(*_a, **_k):
                return None
            monkeypatch.setattr(layer_fields, "_validate_slot", nothing)
            monkeypatch.setattr(layer_fields, "_assert_can_manage", nothing)
            monkeypatch.setattr(conn, "commit", nothing)        # the door commits; this transaction never does
            calc = {"op": "number", "prefix": "HYD-", "width": 5, "start": 1}
            await layer_fields.put_field_calc(layer_id, field_id, layer_fields.CalcPut(calc=calc), conn, None,
                                              SimpleNamespace(id=uid))
            async with conn.cursor() as cur:
                await cur.execute(f"INSERT INTO assets.{layer_id} (props, created_by, updated_by) VALUES ('{{}}', %s, %s) "
                                  "RETURNING props ->> 'ref'", (uid, uid))
                return (await cur.fetchone())[0]
        finally:
            await conn.rollback()
            await conn.close()
    assert asyncio.run(run()) == first_given


def test_a_refresh_replaces_the_sources_fields_and_keeps_the_owners():
    """The refresh's own UPDATE, taken as `_apply` builds it."""
    async def run():
        conn = await _open()
        seen = []
        try:
            async with conn.cursor() as cur:
                layer_id, _fid, uid = await _table(cur, [
                    ("zone", {"op": "copy", "field": "pin"}, "on_create"), ("pin", None, None), ("size", None, None)])
                await cur.execute(f"INSERT INTO assets.{layer_id} (props, created_by, updated_by) VALUES (%s, %s, %s) RETURNING id",
                                  (Jsonb({"pin": "P1", "size": "big"}), uid, uid))
                (rid,) = await cur.fetchone()

                # the statement itself, caught as the refresh hands it to the database
                class Stop(Exception):
                    pass

                class Catch:
                    def transaction(self):
                        raise Stop

                real = sql.SQL.format

                def catch(self, *a, **k):
                    out = real(self, *a, **k)
                    if "UPDATE {tbl} SET geom" in self.as_string(None):
                        seen.append((self, k))
                    return out
                sql.SQL.format = catch
                try:
                    with pytest.raises(Stop):
                        await service._apply(
                            Catch(), Catch(), None, run_id="r", source_id="s", layer_id=layer_id, geom_type="point",
                            storage_srid=4326, plan=[{"name": "PIN", "fieldKey": "pin"}, {"name": "SIZE", "fieldKey": "size"}],
                            key_kind="field", key_field="PIN", can_be_empty=False, total=1, pages=None, field_defs={},
                            actor=SimpleNamespace(id=uuid4()), arcgis=False, zone=None)
                finally:
                    sql.SQL.format = real
                ((statement, parts),) = seen
                # a table has no location; the rest of the statement is run as it is
                no_place = sql.SQL(statement.as_string(None).replace("geom = {g}, ", ""))
                parts = {k: v for k, v in parts.items() if k != "g"}
                await cur.execute(no_place.format(**parts), {"notes": None, "props": Jsonb({"pin": "P2"}), "actor": uid, "id": rid})
                await cur.execute(f"SELECT props FROM assets.{layer_id} WHERE id = %s", (rid,))
                return (await cur.fetchone())[0]
        finally:
            await conn.rollback()
            await conn.close()
    # pin is the source's and changed; size is the source's and has gone; zone is the owner's, worked out once
    assert asyncio.run(run()) == {"pin": "P2", "zone": "P1"}
