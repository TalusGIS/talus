"""The map filter's shared cases, run through the server's own filter in PostgreSQL.

The field app applies a map's attribute filter on the device, to rows it already holds
(`web/src/features/map/rowFilters.ts`). The same cases file runs against that module (node --test) and
here against `layer_query._parse_filters`, the compiler the feature and tile doors use, over a VALUES
table shaped like a layer (system columns plus `props`). If the two disagree, one of the suites fails.

Nothing is written: a single SELECT per case. Skips without a database; fails if the cases file is
missing (both trees carry it). Uses the suite's asyncio.run(case()) idiom.

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis .venv/bin/python -m pytest -q -rs \
        tests/test_row_filter_cases.py
"""
import asyncio
import json
import os
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.routers.layer_query import _parse_filters

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
_CASES = Path(__file__).resolve().parents[2] / "web" / "src" / "features" / "map" / "rowFilterCases.json"
_SYSTEM = {"id", "objectid", "created_at"}


def _load() -> dict:
    assert _CASES.exists(), f"the shared cases file is missing: {_CASES}"
    return json.loads(_CASES.read_text(encoding="utf-8"))


def test_cases_file_is_well_formed():
    data = _load()
    owner = data["ownerTypes"]
    ids = {r["id"] for r in data["rows"]}
    for case in data["cases"]:
        assert set(case["expect"]) <= ids, case["name"]
        for f in case["filters"]:
            assert f["field"] in owner or f["field"] in _SYSTEM, case["name"]


async def _run_all() -> list[str]:
    data = _load()
    # the declared-type map the doors read from platform.layer_fields: (data_type, numeric_subtype)
    props_fields = {k: (v, None) for k, v in data["ownerTypes"].items()}
    # the rows ride as bound parameters (a value such as "50% faded" must never be query text)
    row_params: dict = {}
    parts = []
    for i, r in enumerate(data["rows"]):
        row_params.update({f"r{i}id": r["id"], f"r{i}oid": r["objectid"], f"r{i}at": r["created_at"],
                           f"r{i}p": Jsonb(r["props"])})
        parts.append(sql.SQL("({a}, {b}::integer, {c}::timestamptz, {d}::jsonb)").format(
            a=sql.Placeholder(f"r{i}id"), b=sql.Placeholder(f"r{i}oid"), c=sql.Placeholder(f"r{i}at"),
            d=sql.Placeholder(f"r{i}p")))
    values = sql.SQL(", ").join(parts)
    failures: list[str] = []
    try:
        conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
    async with conn:
        for case in data["cases"]:
            raw = [f"{f['field']}:{f['op']}:{f['value']}" for f in case["filters"]]
            clauses, params = _parse_filters(raw, _SYSTEM, props_fields)
            where = sql.SQL(" AND ").join(clauses) if clauses else sql.SQL("TRUE")
            q = sql.SQL(
                "SELECT t.id FROM (VALUES {v}) AS t(id, objectid, created_at, props) WHERE {w} ORDER BY t.id"
            ).format(v=values, w=where)
            async with conn.cursor() as cur:
                await cur.execute(q, {**row_params, **params})
                got = [row[0] for row in await cur.fetchall()]
            if got != sorted(case["expect"]):
                failures.append(f"{case['name']}: server gave {got}, cases say {sorted(case['expect'])}")
    return failures


def test_server_filter_agrees_with_the_cases():
    failures = asyncio.run(_run_all())
    assert not failures, "\n".join(failures)
