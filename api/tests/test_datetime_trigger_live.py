"""The validation trigger, restated by V123, on a live database.

V123 restates assets.fn_validate_layer_props whole, so every write passes the new text. These cases prove
that each older rule still refuses what it refused, and that the date-and-time branch accepts only the one
stored spelling of a real instant.

Everything happens inside ONE transaction that is always rolled back: a scratch layer row, a scratch
pick-list, and a TEMPORARY table carrying the trigger (the trigger reads the layer's fields by the table's
own name). Nothing is ever committed. Skips without a database. Uses the suite's asyncio.run(case()) idiom (no pytest-asyncio).

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis .venv/bin/python -m pytest -q -rs \
        tests/test_datetime_trigger_live.py

The date-and-time cases skip until V123 is applied. DT1_DRY_RUN_SQL=<path to V123> runs the migration's
SQL inside the same rolled-back transaction first, so the new text can be tested before it is applied.
"""
import asyncio
import os
import secrets
from pathlib import Path

import psycopg
import pytest
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
_DRY_RUN = os.environ.get("DT1_DRY_RUN_SQL")


class _Scratch:
    """The scratch layer inside the open transaction."""

    def __init__(self, conn: psycopg.AsyncConnection, layer_id: str):
        self.conn, self.layer_id = conn, layer_id

    async def insert(self, props: dict) -> dict:
        """Insert one row in a savepoint; return the props the trigger stored. Raises CheckViolation."""
        async with self.conn.transaction():
            async with self.conn.cursor() as cur:
                await cur.execute(f'INSERT INTO pg_temp."{self.layer_id}" (props) VALUES (%s) RETURNING props',
                                  (Jsonb(props),))
                return (await cur.fetchone())[0]

    async def refuses(self, props: dict, words: str) -> None:
        with pytest.raises(pg_errors.CheckViolation) as e:
            await self.insert(props)
        assert words in str(e.value), str(e.value)


async def _setup(conn: psycopg.AsyncConnection, with_datetime: bool) -> _Scratch:
    layer_id = "tal_dt1t" + secrets.token_hex(4)
    async with conn.cursor() as cur:
        await cur.execute("SELECT id FROM platform.users ORDER BY created_at LIMIT 1")
        row = await cur.fetchone()
        if row is None:
            pytest.skip("no user row to stamp the scratch fields with")
        uid = row[0]
        await cur.execute("INSERT INTO platform.layers (layer_id) VALUES (%s)", (layer_id,))
        await cur.execute(
            "INSERT INTO platform.domains (owner_id, name, created_by, updated_by) "
            "VALUES (%s, %s, %s, %s) RETURNING id", (uid, layer_id, uid, uid))
        dom = (await cur.fetchone())[0]
        for code in ("a", "b", "x", "y"):
            await cur.execute(
                "INSERT INTO platform.domain_values (domain_id, code, label, created_by, updated_by) "
                "VALUES (%s, %s, %s, %s, %s)", (dom, code, code.upper(), uid, uid))
        fields = [
            # key, type, constraints, subtype, domain, default_kind, default_value, required
            ("t", "text", {"maxLength": 3, "pattern": "^(?:[a-z]+)$"}, None, None, "constant", None, False),
            ("n", "number", {"min": 0, "max": 100}, "short_integer", None, "constant", None, False),
            ("d", "date", {"min": "2000-01-01", "max": "2030-12-31"}, None, None, "constant", None, False),
            ("b", "boolean", None, None, None, "constant", None, False),
            ("c", "coded", None, None, dom, "constant", None, False),
            ("k", "coded", None, None, dom, "constant", None, False),
            ("today_d", "date", None, None, None, "today", None, False),
            ("now_t", "text", None, None, None, "now", None, False),
            ("dflt", "text", None, None, None, "constant", "hello", False),
            ("req", "text", None, None, None, "constant", "r", True),
        ]
        if with_datetime:
            fields += [
                ("dt", "datetime", {"min": "1899-01-01T00:00:00Z", "max": "2030-12-31T23:59:59Z"},
                 None, None, "constant", None, False),
                ("now_dt", "datetime", None, None, None, "now", None, False),
                ("fixed_dt", "datetime", None, None, None, "constant", "2026-12-05T14:30:00Z", False),
            ]
        for i, (key, dtype, cons, sub, domain, kind, dflt, req) in enumerate(fields):
            await cur.execute(
                "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, constraints, "
                "numeric_subtype, domain_id, default_kind, default_value, required, sort_order, created_by, updated_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (layer_id, key, key, dtype, Jsonb(cons) if cons else None, sub, domain, kind,
                 Jsonb(dflt) if dflt is not None else None, req, i, uid, uid))
        # Contingency: k's value must be x when c is a (V077).
        await cur.execute(
            "UPDATE platform.layer_fields SET parent_field_key = 'c', contingent_values = %s "
            "WHERE layer_id = %s AND field_key = 'k'", (Jsonb({"a": ["x"]}), layer_id))
        # requiredIf: t is required when b is true (V104).
        await cur.execute(
            "UPDATE platform.layers SET form_config = %s WHERE layer_id = %s",
            (Jsonb({"fields": {"t": {"requiredIf": {"field": "b", "eq": "true"}}}}), layer_id))
        await cur.execute(f'CREATE TEMPORARY TABLE "{layer_id}" (id serial PRIMARY KEY, props jsonb)')
        await cur.execute(
            f'CREATE TRIGGER v BEFORE INSERT OR UPDATE ON pg_temp."{layer_id}" '
            "FOR EACH ROW EXECUTE FUNCTION assets.fn_validate_layer_props()")
    return _Scratch(conn, layer_id)


async def _open():
    try:
        conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
    return conn


async def _has_datetime(conn) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'layer_fields_data_type_check'")
        row = await cur.fetchone()
    return row is not None and "datetime" in row[0]


async def _run(check, need_datetime: bool):
    conn = await _open()
    try:
        # Never autocommit: the whole case is one transaction, rolled back in `finally`.
        assert not conn.autocommit
        if _DRY_RUN:
            async with conn.cursor() as cur:
                await cur.execute(Path(_DRY_RUN).read_text())
        has_dt = await _has_datetime(conn)
        if need_datetime and not has_dt:
            pytest.skip("V123 is not applied (set DT1_DRY_RUN_SQL to try its SQL in a rolled-back transaction)")
        scratch = await _setup(conn, with_datetime=has_dt)
        await check(scratch)
    finally:
        await conn.rollback()
        await conn.close()


# --- every older rule still refuses what it refused -------------------------------------------


def test_older_rules_hold():
    async def check(s: _Scratch):
        stored = await s.insert({"t": "ab"})
        assert stored["dflt"] == "hello" and stored["req"] == "r"          # constant defaults
        assert len(stored["today_d"]) == 10                                 # today
        assert stored["now_t"].endswith("Z") and len(stored["now_t"]) == 20  # now on a text field
        await s.refuses({"t": 5}, 'field "t" must be text')
        await s.refuses({"t": "abcd"}, 'field "t" must be at most 3 characters')
        await s.refuses({"t": "AB"}, 'field "t" does not match the required format')
        await s.refuses({"n": "5"}, 'field "n" must be a number')
        await s.refuses({"n": 1.5}, 'field "n" must be a whole number')
        await s.refuses({"n": 40000}, 'field "n" is out of range for a short integer')
        await s.refuses({"n": -1}, 'field "n" must be at least 0')
        await s.refuses({"n": 101}, 'field "n" must be at most 100')
        await s.refuses({"b": "yes"}, 'field "b" must be true or false')
        await s.refuses({"d": "2026-12-05T14:30:00Z"}, 'field "d" must be a date (YYYY-MM-DD)')
        await s.refuses({"d": "2026-02-30"}, 'field "d" must be a valid date (YYYY-MM-DD)')
        await s.refuses({"d": "1999-12-31"}, 'field "d" must be on or after 2000-01-01')
        await s.refuses({"d": "2031-01-01"}, 'field "d" must be on or before 2030-12-31')
        await s.refuses({"c": 1}, 'field "c" must be a code (text)')
        await s.refuses({"c": "zz"}, 'field "c" has no value "zz" in its domain')
        await s.refuses({"c": "a", "k": "y"}, 'field "k" value "y" is not allowed when "c" is "a"')
        await s.refuses({"req": None}, 'field "req" is required')
        await s.refuses({"b": True}, 'field "t" is required when "b" is "true"')
        await s.refuses({"nope": 1}, 'unknown field "nope"')
        await s.insert({"t": "ok", "n": 7, "d": "2026-12-05", "b": True, "c": "a", "k": "x"})

    asyncio.run(_run(check, need_datetime=False))


# --- the date-and-time branch -----------------------------------------------------------------


def test_datetime_branch():
    async def check(s: _Scratch):
        stored = await s.insert({"dt": "2026-12-05T14:30:00Z"})
        assert stored["dt"] == "2026-12-05T14:30:00Z"                       # never rewritten
        assert stored["fixed_dt"] == "2026-12-05T14:30:00Z"                 # a fixed default
        now_dt = stored["now_dt"]                                            # now, in the one spelling
        assert len(now_dt) == 20 and now_dt[10] == "T" and now_dt.endswith("Z")
        assert (await s.insert({"dt": "1899-01-08T00:00:00Z"}))["dt"] == "1899-01-08T00:00:00Z"
        for other in ("2026-12-05T14:30:00.000Z", "2026-12-05T09:30:00-05:00", "2026-12-05 14:30:00Z",
                      "2026-12-05T14:30:00", "2026-12-05", "2026-12-05t14:30:00z"):
            await s.refuses({"dt": other}, 'field "dt" must be a date and time (YYYY-MM-DDTHH:MM:SSZ)')
        await s.refuses({"dt": 1733409000000}, 'field "dt" must be a date and time (YYYY-MM-DDTHH:MM:SSZ)')
        for unreal in ("2026-02-30T00:00:00Z", "2026-12-05T24:00:00Z", "2026-12-31T23:59:60Z",
                       "0000-01-01T00:00:00Z", "2026-13-01T00:00:00Z"):
            await s.refuses({"dt": unreal}, 'field "dt" must be a valid date and time (YYYY-MM-DDTHH:MM:SSZ)')
        await s.refuses({"dt": "1898-12-31T23:59:59Z"}, 'field "dt" must be at or after 1899-01-01T00:00:00Z')
        await s.refuses({"dt": "2031-01-01T00:00:00Z"}, 'field "dt" must be at or before 2030-12-31T23:59:59Z')
        await s.insert({"dt": None})                                         # null passes (not required)

    asyncio.run(_run(check, need_datetime=True))


def test_datetime_constraints_on_the_field_table():
    async def check(s: _Scratch):
        async with s.conn.cursor() as cur:
            await cur.execute("SELECT id FROM platform.users ORDER BY created_at LIMIT 1")
            uid = (await cur.fetchone())[0]
            ins = ("INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, default_kind, "
                   "created_by, updated_by) VALUES (%s, %s, 'x', %s, %s, %s, %s)")
            for key, dtype, kind in (("bad1", "datetime", "today"), ("bad2", "datetime", "current_user"),
                                     ("bad3", "date", "now"), ("bad4", "timestamp", "constant")):
                with pytest.raises(pg_errors.CheckViolation):
                    async with s.conn.transaction():
                        await cur.execute(ins, (s.layer_id, key, dtype, kind, uid, uid))

    asyncio.run(_run(check, need_datetime=True))
