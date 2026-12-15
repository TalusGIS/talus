"""V127 on a live database: a date plus days out of range, a long lookup key, a rule on a retired field.

Each case fails on V126 and passes on V127, but for the one on an index that is already there, which says that V127
leaves it alone. Everything happens inside ONE transaction that is always rolled back:
the source layer is a real table under `assets` (a lookup may only name one of those, and its index is made there),
the layer being written a temporary table carrying the validate trigger. Nothing is ever committed. Skips without a
database. V127_DRY_RUN_SQL=<path to V127> runs the migration's SQL inside the same rolled-back transaction first, so
the cases can be run before the migration is applied.

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis \\
        V127_DRY_RUN_SQL=../db/migrations/V127__calc_edges.sql \\
        .venv/bin/python -m pytest -q -rs tests/test_v127_calc_edges_live.py
"""
import asyncio
import hashlib
import os
import secrets
from pathlib import Path

import psycopg
import pytest
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
_DRY_RUN = os.environ.get("V127_DRY_RUN_SQL")


async def _open():
    try:
        conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
    return conn


async def _ready(conn) -> None:
    if _DRY_RUN:
        async with conn.cursor() as cur:
            await cur.execute(Path(_DRY_RUN).read_text(encoding="utf-8"))
    async with conn.cursor() as cur:
        await cur.execute("SELECT to_regclass('platform.layer_field_counters')")
        if (await cur.fetchone())[0] is None:
            pytest.skip("V125 is not applied")


async def _uid(conn):
    async with conn.cursor() as cur:
        await cur.execute("SELECT id FROM platform.users ORDER BY created_at LIMIT 1")
        row = await cur.fetchone()
    if row is None:
        pytest.skip("no user row to stamp the scratch fields with")
    return row[0]


async def _fields(conn, layer_id: str, fields: list[dict]) -> None:
    uid = await _uid(conn)
    async with conn.cursor() as cur:
        for i, f in enumerate(fields):
            await cur.execute(
                "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, sort_order, active, "
                "calc, calc_mode, calc_rank, created_by, updated_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (layer_id, f["key"], f["key"], f["type"], i, f.get("active", True),
                 Jsonb(f["calc"]) if "calc" in f else None,
                 f.get("mode", "always" if "calc" in f else None), f.get("rank", 1 if "calc" in f else None), uid, uid))


async def _target(conn, fields: list[dict], form: dict | None = None) -> str:
    """The layer being written: its platform rows and a temporary table with the validate trigger."""
    layer_id = "tal_v127" + secrets.token_hex(4)
    async with conn.cursor() as cur:
        await cur.execute("INSERT INTO platform.layers (layer_id, working_srid, form_config) VALUES (%s, 4326, %s)",
                          (layer_id, Jsonb(form) if form is not None else None))
        await cur.execute(f'CREATE TEMPORARY TABLE "{layer_id}" (id serial PRIMARY KEY, props jsonb)')
        await cur.execute(f'CREATE TRIGGER v BEFORE INSERT OR UPDATE ON pg_temp."{layer_id}" '
                          "FOR EACH ROW EXECUTE FUNCTION assets.fn_validate_layer_props()")
    await _fields(conn, layer_id, fields)
    return layer_id


async def _put(conn, table: str, props: dict) -> dict:
    async with conn.cursor() as cur:
        await cur.execute(f'INSERT INTO "{table}" (props) VALUES (%s) RETURNING props', (Jsonb(props),))
        return (await cur.fetchone())[0]


def _run(body):
    async def case():
        conn = await _open()
        try:
            async with conn.transaction(force_rollback=True):
                await _ready(conn)
                return await body(conn)
        finally:
            await conn.close()
    return asyncio.run(case())


# --- a date plus days (bug 22) --------------------------------------------------------------------------------------


def _plus(days: int) -> list[dict]:
    return [{"key": "d", "type": "date"},
            {"key": "due", "type": "date", "calc": {"op": "add_days", "field": "d", "days": days}}]


def test_a_date_plus_days_past_9999_saves_with_the_field_empty():
    async def body(conn):
        lid = await _target(conn, _plus(60))
        return await _put(conn, lid, {"d": "9999-12-01"})

    assert _run(body) == {"d": "9999-12-01"}


def test_a_date_minus_days_before_year_1_saves_with_the_field_empty():
    async def body(conn):
        lid = await _target(conn, _plus(-30))
        return await _put(conn, lid, {"d": "0001-01-10"})

    assert _run(body) == {"d": "0001-01-10"}


def test_a_date_plus_days_inside_the_range_still_adds():
    async def body(conn):
        lid = await _target(conn, _plus(60))
        edge = await _target(conn, _plus(30))
        return await _put(conn, lid, {"d": "2026-12-13"}), await _put(conn, edge, {"d": "9999-12-01"})

    ordinary, edge = _run(body)
    assert ordinary == {"d": "2026-12-13", "due": "2027-02-11"}
    assert edge == {"d": "9999-12-01", "due": "9999-12-31"}


# --- a long lookup key (bug 23) -------------------------------------------------------------------------------------


async def _zones(conn) -> str:
    """A real source layer under assets with a text key and a value, and the index a lookup on it is given."""
    layer_id = "tal_" + secrets.token_hex(4)
    async with conn.cursor() as cur:
        await cur.execute("INSERT INTO platform.layers (layer_id, working_srid) VALUES (%s, 4326)", (layer_id,))
        await cur.execute(f"CREATE TABLE assets.{layer_id} (objectid integer GENERATED BY DEFAULT AS IDENTITY, "
                          "props jsonb NOT NULL DEFAULT '{}')")
    await _fields(conn, layer_id, [{"key": "code", "type": "text"}, {"key": "pressure", "type": "number"}])
    async with conn.cursor() as cur:
        await cur.execute("SELECT platform.ensure_props_key_index(%s, 'code')", (layer_id,))
    return layer_id


def _long_key() -> str:
    """3,000 characters that do not repeat, so nothing could compress them below a B-tree's limit."""
    out, seed = "", b"v127"
    while len(out) < 3000:
        seed = hashlib.sha256(seed).digest()
        out += seed.hex()
    return out[:3000]


def test_a_long_lookup_key_saves_and_is_found():
    key = _long_key()

    async def body(conn):
        zones = await _zones(conn)
        async with conn.cursor() as cur:
            await cur.execute(f"INSERT INTO assets.{zones} (props) VALUES (%s), (%s)",
                              (Jsonb({"code": key, "pressure": 62}), Jsonb({"code": "short", "pressure": 40})))
        lid = await _target(conn, [
            {"key": "zone", "type": "text"},
            {"key": "psi", "type": "number",
             "calc": {"op": "lookup", "layer": zones, "key": "zone", "layerKey": "code", "take": "pressure"}},
        ])
        long_found = await _put(conn, lid, {"zone": key})
        short_found = await _put(conn, lid, {"zone": "short"})
        async with conn.cursor() as cur:
            await cur.execute("SELECT indexdef FROM pg_indexes WHERE schemaname = 'assets' AND tablename = %s "
                              "AND indexdef LIKE '%%calc_key%%'", (zones,))
            defs = [r[0] for r in await cur.fetchall()]
        return long_found["psi"], short_found["psi"], defs

    long_psi, short_psi, defs = _run(body)
    assert (long_psi, short_psi) == (62, 40)
    # one index, of a kind that takes a long key: V127's hash index, or from V128 a B-tree on the key's md5
    assert len(defs) == 1 and ("USING hash" in defs[0] or "md5(" in defs[0]), defs


def test_an_existing_btree_lookup_index_is_left_as_it_is():
    """A server that already has lookups: V127 builds nothing for them. The V126 index stays until V128, which runs
    straight after, drops it and builds its own (test_v128_lookup_index_live.py). A hash index built here in
    between took minutes where very many records held the same key."""
    if not _DRY_RUN:
        pytest.skip("needs V127_DRY_RUN_SQL: it makes a V126 index first, then runs the migration over it")

    async def body(conn):
        zones = "tal_" + secrets.token_hex(4)
        target = "tal_" + secrets.token_hex(4)
        name_q = zones + "_q_" + hashlib.md5(b"code").hexdigest()[:8]
        async with conn.cursor() as cur:
            await cur.execute("INSERT INTO platform.layers (layer_id, working_srid) VALUES (%s, 4326), (%s, 4326)",
                              (zones, target))
            for t in (zones, target):
                await cur.execute(f"CREATE TABLE assets.{t} (objectid integer GENERATED BY DEFAULT AS IDENTITY, "
                                  "props jsonb NOT NULL DEFAULT '{}')")
            await cur.execute(f'CREATE INDEX "{name_q}" ON assets.{zones} ((assets.calc_key(props -> \'code\')))')
        await _fields(conn, zones, [{"key": "code", "type": "text"}, {"key": "pressure", "type": "number"}])
        await _fields(conn, target, [
            {"key": "zone", "type": "text"},
            {"key": "psi", "type": "number",
             "calc": {"op": "lookup", "layer": zones, "key": "zone", "layerKey": "code", "take": "pressure"}},
        ])
        async with conn.cursor() as cur:
            await cur.execute(Path(_DRY_RUN).read_text(encoding="utf-8"))
            await cur.execute("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'assets' "
                              "AND tablename = %s AND indexdef LIKE '%%calc_key%%'", (zones,))
            return await cur.fetchall(), name_q

    rows, name_q = _run(body)
    assert len(rows) == 1, rows
    assert rows[0][0] == name_q and "USING hash" not in rows[0][1]


# --- a required-when rule on a retired field (bug 5's mending) ------------------------------------------------------


_FORM = {"fields": {"reason": {"requiredIf": {"field": "status", "eq": "declined"}}}}


def test_a_rule_on_a_retired_field_no_longer_refuses():
    async def body(conn):
        lid = await _target(conn, [{"key": "status", "type": "text"},
                                   {"key": "reason", "type": "text", "active": False}], _FORM)
        return await _put(conn, lid, {"status": "declined"})

    assert _run(body) == {"status": "declined"}


def test_a_rule_conditioned_on_a_retired_field_no_longer_refuses():
    form = {"fields": {"reason": {"requiredIf": {"field": "status", "isEmpty": True}}}}

    async def body(conn):
        lid = await _target(conn, [{"key": "status", "type": "text", "active": False},
                                   {"key": "reason", "type": "text"}], form)
        return await _put(conn, lid, {})

    assert _run(body) == {}


def test_a_rule_on_an_active_field_still_refuses():
    async def body(conn):
        lid = await _target(conn, [{"key": "status", "type": "text"}, {"key": "reason", "type": "text"}], _FORM)
        with pytest.raises(pg_errors.CheckViolation) as e:
            await _put(conn, lid, {"status": "declined"})
        return str(e.value)

    assert 'field "reason" is required when "status" is "declined"' in _run(body)
