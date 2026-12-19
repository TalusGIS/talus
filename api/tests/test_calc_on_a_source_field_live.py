"""A calculation may not be put on a field that a refresh fills; on one the owner added beside it, it may.

A refresh writes a record again only when the record changed at its source, so values a calculation put
over the source's would stay after the calculation was removed. Run on a real database inside one
transaction that is rolled back; skips with none.

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis python -m pytest tests/test_calc_on_a_source_field_live.py -rs
"""
import asyncio
import json
import os
import secrets
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import HTTPException

from app.routers import layer_fields

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
_PLAN = json.dumps([{"name": "PIN", "fieldKey": "pin", "dataType": "text"},
                    {"name": "REMARKS", "fieldKey": "notes", "isNotes": True}])


async def _web_source(conn, layer, person):
    await conn.execute("UPDATE platform.layers SET editing_enabled = false, edit_add = false, edit_attributes = false, "
                       "edit_geometry = false, edit_delete = false WHERE layer_id = %s", (layer,))
    await conn.execute(
        "INSERT INTO platform.web_sources (target_layer_id, kind, url, host, port, fields, key_kind, owner_id, created_by, timezone) "
        "VALUES (%s, 'geojson', 'https://x.example.org/a', 'x.example.org', 443, %s, 'content', %s, %s, 'UTC')",
        (layer, _PLAN, person, person))


async def _pull(conn, layer, person):
    cid = str(uuid.uuid4())
    await conn.execute("INSERT INTO platform.sql_connections (id, name, dialect, host, port, database, username, password_ciphertext, "
                       "tls_mode, timezone, created_by) VALUES (%s, %s, 'postgresql', 'db.example.org', 5432, 'd', 'u', %s, "
                       "'verify-full', 'UTC', %s)", (cid, "calc-" + cid[:8], b"x", person))
    await conn.execute("INSERT INTO platform.sql_pulls (connection_id, target_layer_id, source_schema, source_table, columns, created_by) "
                       "VALUES (%s, %s, 's', 't', %s, %s)", (cid, layer, _PLAN, person))


async def _no_source(_conn, _layer, _person):
    return None


@pytest.mark.parametrize("attach, on_the_sources_field", [(_web_source, 409), (_pull, 409), (_no_source, 200)])
def test_a_field_a_refresh_fills_takes_no_calculation(monkeypatch, attach, on_the_sources_field):
    async def nothing(*_a, **_k):
        return None
    monkeypatch.setattr(layer_fields, "_validate_slot", nothing)
    monkeypatch.setattr(layer_fields, "_assert_can_manage", nothing)

    async def run():
        try:
            conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except Exception as exc:  # noqa: BLE001 - any connect failure skips
            pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
        try:
            person, layer = str(uuid.uuid4()), "tal_" + secrets.token_hex(4)
            # The table first: making one locks the table of people, and a run beside this one that had added
            # a person before asking for that lock would wait for this one while this one waited for it.
            await conn.execute("INSERT INTO platform.layers (layer_id, status, geom_type) VALUES (%s, 'ready', 'none')", (layer,))
            await conn.execute("SELECT platform.provision_hosted_table(%s)", (layer,))
            await conn.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, %s, 'Pat')",
                               (person, "calc-" + person[:8], "calc-" + person[:8] + "@example.org"))
            ids = {}
            for i, key in enumerate(("pin", "label", "other")):
                cur = await conn.execute(
                    "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, sort_order, created_by, updated_by) "
                    "VALUES (%s, %s, %s, 'text', %s, %s, %s) RETURNING id", (layer, key, key, i, person, person))
                (ids[key],) = await cur.fetchone()
            await attach(conn, layer, person)
            monkeypatch.setattr(conn, "commit", nothing)

            async def put(key, calc):
                try:
                    await layer_fields.put_field_calc(layer, ids[key], layer_fields.CalcPut(calc=calc), conn, None,
                                                      SimpleNamespace(id=person))
                    return 200, ""
                except HTTPException as exc:
                    return exc.status_code, exc.detail
            status, said = await put("pin", {"op": "copy", "field": "other"})
            assert status == on_the_sources_field
            if status == 409:
                assert "'pin' is filled from the layer's source" in said
            assert (await put("label", {"op": "copy", "field": "pin"}))[0] == 200   # reading the source's field is fine
            assert (await put("pin", None))[0] == 200                              # taking one off is never refused
        finally:
            await conn.rollback()
            await conn.close()
    asyncio.run(run())
