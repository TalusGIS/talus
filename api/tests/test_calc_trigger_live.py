"""Calculated fields (V124) on a live database: the shared cases, the point location, and what must refuse.

The cases file (`web/src/features/map/calcCases.json`) also runs against the form's preview, so the server and
the preview cannot drift apart unnoticed. Everything happens inside ONE transaction that is always rolled back:
a scratch layer row, its fields and a TEMPORARY table carrying the trigger. Nothing is ever committed. Skips
without a database, and until V124 is applied; FT2_DRY_RUN_SQL=<path to V124> runs the migration's SQL inside
the same rolled-back transaction first, so it can be tried before it is applied. Uses the suite's
asyncio.run(case()) idiom.

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis FT2_DRY_RUN_SQL=../db/migrations/V124__calculated_fields.sql \\
        .venv/bin/python -m pytest -q -rs tests/test_calc_trigger_live.py
"""
import asyncio
import json
import os
import secrets
from pathlib import Path

import psycopg
import pytest
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
_DRY_RUN = os.environ.get("FT2_DRY_RUN_SQL")
_CASES = Path(__file__).resolve().parents[2] / "web" / "src" / "features" / "map" / "calcCases.json"


def _load() -> dict:
    assert _CASES.exists(), f"the shared cases file is missing: {_CASES}"
    return json.loads(_CASES.read_text(encoding="utf-8"))


async def _open():
    try:
        conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
    return conn


async def _has_calc(conn) -> bool:
    async with conn.cursor() as cur:
        await cur.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = 'platform' "
                          "AND table_name = 'layer_fields' AND column_name = 'calc'")
        return await cur.fetchone() is not None


async def _layer(conn, fields: list[dict], domains: dict, *, geom_srid: int | None = None,
                 working_srid: int = 4326) -> str:
    """A scratch layer: its platform rows and a temporary table with the validate trigger. Returns its id."""
    layer_id = "tal_ft2t" + secrets.token_hex(4)
    async with conn.cursor() as cur:
        await cur.execute("SELECT id FROM platform.users ORDER BY created_at LIMIT 1")
        row = await cur.fetchone()
        if row is None:
            pytest.skip("no user row to stamp the scratch fields with")
        uid = row[0]
        await cur.execute("INSERT INTO platform.layers (layer_id, working_srid) VALUES (%s, %s)", (layer_id, working_srid))
        dom_ids = {}
        for name, codes in domains.items():
            await cur.execute("INSERT INTO platform.domains (owner_id, name, created_by, updated_by) "
                              "VALUES (%s, %s, %s, %s) RETURNING id", (uid, f"{layer_id}-{name}", uid, uid))
            dom_ids[name] = (await cur.fetchone())[0]
            for code in codes:
                await cur.execute("INSERT INTO platform.domain_values (domain_id, code, label, created_by, updated_by) "
                                  "VALUES (%s, %s, %s, %s, %s)", (dom_ids[name], code, code.title(), uid, uid))
        for i, f in enumerate(fields):
            await cur.execute(
                "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, domain_id, sort_order, "
                "calc, calc_mode, calc_rank, created_by, updated_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (layer_id, f["key"], f["key"], f["type"], dom_ids.get(f.get("domain")), i,
                 Jsonb(f["calc"]) if "calc" in f else None, f.get("mode"), f.get("rank"), uid, uid))
        geom = f", geom geometry(Point, {geom_srid})" if geom_srid else ""
        await cur.execute(f'CREATE TEMPORARY TABLE "{layer_id}" (id serial PRIMARY KEY, props jsonb{geom})')
        await cur.execute(f'CREATE TRIGGER v BEFORE INSERT OR UPDATE ON pg_temp."{layer_id}" '
                          "FOR EACH ROW EXECUTE FUNCTION assets.fn_validate_layer_props()")
    return layer_id


async def _insert(conn, layer_id: str, props: dict) -> tuple[int, dict]:
    async with conn.transaction():
        async with conn.cursor() as cur:
            await cur.execute(f'INSERT INTO pg_temp."{layer_id}" (props) VALUES (%s) RETURNING id, props', (Jsonb(props),))
            return await cur.fetchone()


async def _run(body):
    conn = await _open()
    try:
        assert not conn.autocommit
        if _DRY_RUN:
            async with conn.cursor() as cur:
                await cur.execute(Path(_DRY_RUN).read_text())
        if not await _has_calc(conn):
            pytest.skip("V124 is not applied (set FT2_DRY_RUN_SQL to try its SQL in a rolled-back transaction)")
        return await body(conn)
    finally:
        await conn.rollback()


def test_cases_file_is_well_formed():
    data = _load()
    keys = {f["key"] for f in data["fields"]}
    for case in data["cases"]:
        assert set(case["props"]) <= keys and set(case["expect"]) <= keys, case["name"]


def test_the_shared_cases():
    data = _load()

    async def body(conn):
        layer_id = await _layer(conn, data["fields"], data["domains"])
        failures = []
        for case in data["cases"]:
            if "old" in case:
                rid, _ = await _insert(conn, layer_id, case["old"])
                async with conn.transaction():
                    async with conn.cursor() as cur:
                        await cur.execute(f'UPDATE pg_temp."{layer_id}" SET props = props || %s WHERE id = %s RETURNING props',
                                          (Jsonb(case["props"]), rid))
                        stored = (await cur.fetchone())[0]
            else:
                _, stored = await _insert(conn, layer_id, case["props"])
            for key, want in case["expect"].items():
                got = stored.get(key)
                if got != want:
                    failures.append(f"{case['name']}: {key} = {got!r}, cases say {want!r}")
        return failures

    failures = asyncio.run(_run(body))
    assert not failures, "\n".join(failures)


def test_point_x_and_y_in_degrees_and_in_the_layers_own_crs():
    fields = [
        {"key": "lon", "type": "number", "mode": "always", "rank": 1, "calc": {"op": "point_x", "crs": "wgs84"}},
        {"key": "lat", "type": "number", "mode": "always", "rank": 1, "calc": {"op": "point_y", "crs": "wgs84"}},
        {"key": "east", "type": "number", "mode": "always", "rank": 1, "calc": {"op": "point_x", "crs": "layer"}},
    ]

    async def body(conn):
        out = {}
        # a layer stored natively in Web Mercator: degrees are transformed, the layer's own CRS is as stored
        lid = await _layer(conn, fields, {}, geom_srid=3857, working_srid=3857)
        async with conn.cursor() as cur:
            await cur.execute(f'INSERT INTO pg_temp."{lid}" (props, geom) VALUES (%s, '
                              "ST_Transform(ST_SetSRID(ST_MakePoint(-82.53, 27.34), 4326), 3857)) RETURNING props",
                              (Jsonb({}),))
            out["native"] = (await cur.fetchone())[0]
            await cur.execute("SELECT ST_X(ST_Transform(ST_SetSRID(ST_MakePoint(-82.53, 27.34), 4326), 3857))")
            out["east_expected"] = float((await cur.fetchone())[0])
        # a record with no location: every location calculation is empty
        async with conn.cursor() as cur:
            await cur.execute(f'INSERT INTO pg_temp."{lid}" (props) VALUES (%s) RETURNING props', (Jsonb({}),))
            out["nowhere"] = (await cur.fetchone())[0]
        # a table (no geom column at all): the same, and the write is not refused
        tid = await _layer(conn, fields, {})
        _, out["table"] = await _insert(conn, tid, {})
        return out

    out = asyncio.run(_run(body))
    assert abs(out["native"]["lon"] - (-82.53)) < 1e-9 and abs(out["native"]["lat"] - 27.34) < 1e-9
    assert abs(out["native"]["east"] - out["east_expected"]) < 1e-6
    assert "lon" not in out["nowhere"] and "east" not in out["nowhere"]
    assert out["table"] == {}


def test_the_checks_see_the_computed_value():
    """A calculation runs before the checks: a constraint on a calculated field refuses a computed value that
    breaks it, and a pick-list check refuses a value map result that is not a code."""
    fields = [
        {"key": "a", "type": "number"},
        {"key": "capped", "type": "number", "mode": "always", "rank": 1, "calc": {"op": "times", "field": "a", "by": 10}},
    ]

    async def body(conn):
        lid = await _layer(conn, fields, {})
        async with conn.cursor() as cur:
            await cur.execute("UPDATE platform.layer_fields SET constraints = %s WHERE layer_id = %s AND field_key = 'capped'",
                              (Jsonb({"max": 100}), lid))
        await _insert(conn, lid, {"a": 9})
        with pytest.raises(pg_errors.CheckViolation) as e:
            await _insert(conn, lid, {"a": 11})
        return str(e.value)

    msg = asyncio.run(_run(body))
    assert 'field "capped" must be at most 100' in msg


def test_a_bad_input_is_refused_by_its_own_check_not_by_the_calculation():
    fields = [
        {"key": "d", "type": "date"},
        {"key": "due", "type": "date", "mode": "always", "rank": 1, "calc": {"op": "add_days", "field": "d", "days": 30}},
    ]

    async def body(conn):
        lid = await _layer(conn, fields, {})
        with pytest.raises(pg_errors.CheckViolation) as e:
            await _insert(conn, lid, {"d": "2026-02-30"})
        return str(e.value)

    msg = asyncio.run(_run(body))
    assert 'field "d" must be a valid date' in msg


def test_a_layer_without_calculations_is_untouched():
    async def body(conn):
        lid = await _layer(conn, [{"key": "t", "type": "text"}], {})
        _, stored = await _insert(conn, lid, {"t": "x"})
        return stored

    assert asyncio.run(_run(body)) == {"t": "x"}
