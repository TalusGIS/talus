"""A one-item restore puts a record back with its calculated values as the backup holds them (live database).

`scripts/restore-item.sh` inserts the backup's rows through the layer's own checks, which give every row a new
running number and a new completion stamp; the script then puts those back. This runs that part of the script
itself, read out of the file, against a layer made for the test. Everything happens inside ONE transaction that is
always rolled back: nothing is ever committed. Skips without a database, or before V125.

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis \\
        .venv/bin/python -m pytest -q -rs tests/test_restore_item_calculated_live.py
"""
import asyncio
import os
import secrets
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "restore-item.sh"


def _restore_block(layer_id: str) -> str:
    """The script's own DO block, as the shell would hand it to the database for this layer."""
    text = _SCRIPT.read_text(encoding="utf-8")
    start = text.index("DO \\$\\$", text.index("CREATE TEMP TABLE _ctr_before"))
    end = text.index("END \\$\\$;", start) + len("END \\$\\$;")
    block = text[start:end]
    for name, value in (("${ITEM}", layer_id), ("$ITEM", layer_id), ("$FEAT_TABLE", f"assets.{layer_id}")):
        block = block.replace(name, value)
    return block.replace("\\$", "$")


_FIELDS = [
    ("name", "text", None, None, None),
    ("status", "text", None, None, None),
    ("ref", "text", {"op": "number", "prefix": "HYD-", "width": 5, "start": 1}, "always", 1),
    ("done_at", "datetime", {"op": "stamp", "field": "status", "value": "done"}, "always", 1),
    ("label", "text", {"op": "join", "fields": ["ref", "name"], "sep": " "}, "always", 2),
    ("label_copy", "text", {"op": "copy", "field": "label"}, "always", 3),
    ("done_text", "text", {"op": "copy", "field": "done_at"}, "always", 2),
    ("shout", "text", {"op": "join", "fields": ["name", "status"], "sep": "!"}, "always", 1),
]


async def _run():
    try:
        conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB: {exc.__class__.__name__}")
    try:
        async with conn.cursor() as cur:
            await cur.execute("SELECT to_regclass('platform.layer_field_counters'), "
                              "(SELECT id FROM platform.users ORDER BY created_at LIMIT 1)")
            counters, uid = await cur.fetchone()
            if counters is None or uid is None:
                pytest.skip("V125 is not applied, or there is no user row")
            layer_id = "tal_" + secrets.token_hex(4)
            await cur.execute("SELECT platform.provision_hosted_table(%s)", (layer_id,))
            await cur.execute("INSERT INTO platform.layers (layer_id, status) VALUES (%s, 'ready') "
                              "ON CONFLICT (layer_id) DO UPDATE SET status = 'ready'", (layer_id,))
            for i, (key, dtype, calc, mode, rank) in enumerate(_FIELDS):
                await cur.execute(
                    "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, sort_order, calc, "
                    "calc_mode, calc_rank, created_by, updated_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (layer_id, key, key, dtype, i, Jsonb(calc) if calc else None, mode, rank, uid, uid))
            for name in ("Oak", "Elm", "Ash"):
                await cur.execute(f"INSERT INTO assets.{layer_id} (props, created_by, updated_by) VALUES (%s, %s, %s)",
                                  (Jsonb({"name": name, "status": "done"}), uid, uid))
            # what a backup taken long ago would hold: the numbers with a gap, and a stamp from back then
            await cur.execute(f"ALTER TABLE assets.{layer_id} DISABLE TRIGGER USER")
            await cur.execute(
                f"UPDATE assets.{layer_id} SET props = props || jsonb_build_object('ref', 'HYD-00041', 'label', "
                "'HYD-00041 Ash', 'label_copy', 'HYD-00041 Ash', 'done_at', '2024-03-01T12:00:00Z', 'done_text', "
                "'2024-03-01T12:00:00Z') WHERE props ->> 'name' = 'Ash'")
            await cur.execute(f"ALTER TABLE assets.{layer_id} ENABLE TRIGGER USER")
            await cur.execute(f"CREATE TEMP TABLE _feat ON COMMIT DROP AS SELECT * FROM assets.{layer_id}")
            await cur.execute("CREATE TEMP TABLE _ctr (field_key text, next_value bigint) ON COMMIT DROP")
            await cur.execute("INSERT INTO _ctr VALUES ('ref', 42)")
            await cur.execute("CREATE TEMP TABLE _ctr_before ON COMMIT DROP AS SELECT field_key, next_value "
                              "FROM platform.layer_field_counters WHERE layer_id = %s", (layer_id,))
            await cur.execute(f"DELETE FROM assets.{layer_id} WHERE props ->> 'name' = 'Ash'")
            await cur.execute(_restore_block(layer_id))
            await cur.execute(f"SELECT props FROM assets.{layer_id} WHERE props ->> 'name' = 'Ash'")
            (ash,) = await cur.fetchone()
            await cur.execute(f"SELECT props ->> 'label' FROM assets.{layer_id} WHERE props ->> 'name' = 'Oak'")
            (oak,) = await cur.fetchone()
            await cur.execute("SELECT next_value FROM platform.layer_field_counters WHERE layer_id = %s", (layer_id,))
            (next_number,) = await cur.fetchone()
        return ash, oak, next_number
    finally:
        await conn.rollback()
        await conn.close()


def test_a_restored_row_keeps_its_number_and_everything_worked_out_from_it():
    ash, oak, next_number = asyncio.run(_run())
    assert ash["ref"] == "HYD-00041"
    assert ash["done_at"] == "2024-03-01T12:00:00Z"
    assert ash["label"] == "HYD-00041 Ash"           # built from the number
    assert ash["label_copy"] == "HYD-00041 Ash"      # built from a value built from the number
    assert ash["done_text"] == "2024-03-01T12:00:00Z"  # built from the stamp
    assert ash["shout"] == "Ash!done"                # has nothing to do with either: worked out as usual
    assert oak == "HYD-00001 Oak"                    # a row that was never lost is not touched
    assert next_number == 42
