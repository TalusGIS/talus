"""One record past a limit of the database's own costs that record, on a real database.

A layer keeps a search index over its records' words, and the database refuses a record with more than
about a megabyte of different ones. The three jobs that write many rows (a file import, a database pull,
a web source) must each count such a record as refused and keep the rest. The web source's own cases are
in test_web_source_run.py; here the real refusal is raised and the other two jobs are run whole.

Everything happens inside one transaction that is rolled back. Skips with no database.

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis python -m pytest tests/test_row_refusals_live.py -rs
"""
import asyncio
import json
import os
import secrets
import uuid
from types import SimpleNamespace

import psycopg
import pytest

from app import import_jobs_service
from app.config import settings
from app.layer_props import ROW_REFUSALS, PropsError, active_field_defs, validate_props
from app.sqlsource import service as pulls

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
# 1.4 MB of words that are all different, which the search index cannot hold.
_TOO_MUCH = " ".join(f"w{i:07d}" for i in range(155_000))


class _Uncommitted:
    """One real connection on which commit and rollback move a savepoint instead, so a job that saves as
    it goes behaves as it does in the product and the outer transaction is never saved."""

    def __init__(self, conn):
        self._c = conn

    def cursor(self, *a, **k):
        return self._c.cursor(*a, **k)

    def transaction(self, *a, **k):
        return self._c.transaction(*a, **k)

    async def execute(self, *a, **k):
        return await self._c.execute(*a, **k)

    async def commit(self):
        await self._c.execute("RELEASE SAVEPOINT t; SAVEPOINT t")

    async def rollback(self):
        await self._c.execute("ROLLBACK TO SAVEPOINT t")


def _with_layer(case, *, table=False):
    async def go():
        try:
            real = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except Exception as exc:  # noqa: BLE001 - any connect failure skips
            pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
        try:
            person, layer = str(uuid.uuid4()), "tal_" + secrets.token_hex(4)
            # The table first: making one locks the table of people, and a run beside this one that had added
            # a person before asking for that lock would wait for this one while this one waited for it.
            await real.execute("INSERT INTO platform.layers (layer_id, status, geom_type, working_srid) "
                               "VALUES (%s, 'ready', %s, 4326)", (layer, "none" if table else "point"))
            if table:
                await real.execute("SELECT platform.provision_hosted_table(%s)", (layer,))
            else:
                await real.execute("SELECT platform.provision_spatial_layer(%s, 'point', 4326)", (layer,))
            name = "limit-" + person[:8]
            await real.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, %s, %s)",
                               (person, name, name + "@example.org", name))
            for key in ("name", "words"):
                await real.execute(
                    "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, sort_order, active, "
                    "created_by, updated_by) VALUES (%s, %s, %s, 'text', 0, true, %s, %s)", (layer, key, key, person, person))
            await real.execute("SAVEPOINT t")
            await case(_Uncommitted(real), layer, person)
        finally:
            await real.rollback()
            await real.close()
    asyncio.run(go())


async def _names(conn, layer):
    cur = await conn.execute(f"SELECT props ->> 'name' FROM assets.{layer} ORDER BY 1")
    return [r[0] for r in await cur.fetchall()]


def test_the_database_refuses_such_a_record_and_the_list_knows_it():
    async def case(conn, layer, person):
        with pytest.raises(ROW_REFUSALS) as refused:
            await conn.execute(f"INSERT INTO assets.{layer} (props, created_by, updated_by) VALUES (%s, %s, %s)",
                               (json.dumps({"words": _TOO_MUCH}), person, person))
        assert isinstance(refused.value, psycopg.errors.ProgramLimitExceeded)
        assert not issubclass(psycopg.errors.DiskFull, ROW_REFUSALS)
        await conn.rollback()
    _with_layer(case, table=True)


def test_a_file_import_counts_it_and_brings_in_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "import_staging_dir", str(tmp_path))

    async def case(conn, layer, person):
        job_id = str(uuid.uuid4())
        os.makedirs(import_jobs_service.job_dir(job_id))
        features = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [i, 0]},
                     "properties": {"name": n, "words": w}}
                    for i, (n, w) in enumerate((("a", "x"), ("b", _TOO_MUCH), ("c", "y")))]
        with open(os.path.join(import_jobs_service.job_dir(job_id), "upload" + import_jobs_service.STAGED_EXT["geojson"]),
                  "w", encoding="utf-8") as f:
            json.dump({"type": "FeatureCollection", "features": features}, f)
        await conn.execute(
            "INSERT INTO platform.import_jobs (id, status, format, original_name, staged_bytes, target_layer_id, created_new, "
            "source_srid, created_by) VALUES (%s, 'running', 'geojson', 'a.geojson', 1, %s, false, 4326, %s)",
            (job_id, layer, person))
        await conn.commit()
        await import_jobs_service.process_job(conn, {
            "id": job_id, "target_layer_id": layer, "format": "geojson", "source_srid": 4326, "created_by": person,
            "processed_rows": 0, "inserted_rows": 0, "failed_rows": 0, "error_sample": []})
        cur = await conn.execute("SELECT status, inserted_rows, failed_rows, error FROM platform.import_jobs WHERE id = %s", (job_id,))
        assert await cur.fetchone() == ("completed", 2, 1, None)
        assert await _names(conn, layer) == ["a", "c"]
    _with_layer(case)



def test_a_file_imports_bad_formats_are_known_before_the_batch_is_written(tmp_path, monkeypatch):
    """Known in one question. Left to the insert, one bad value had its whole batch written again row by row."""
    monkeypatch.setattr(settings, "import_staging_dir", str(tmp_path))

    async def case(conn, layer, person):
        await conn.execute("UPDATE platform.layer_fields SET constraints = %s WHERE layer_id = %s AND field_key = 'words'",
                           (json.dumps({"pattern": "^[a-z]+$"}), layer))
        job_id = str(uuid.uuid4())
        os.makedirs(import_jobs_service.job_dir(job_id))
        features = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [i, 0]}, "properties": {"name": n, "words": w}}
                    for i, (n, w) in enumerate((("a", "x"), ("b", "UPPER"), ("c", "y"), ("d", "\ud83d")))]
        with open(os.path.join(import_jobs_service.job_dir(job_id), "upload" + import_jobs_service.STAGED_EXT["geojson"]),
                  "w", encoding="utf-8") as f:
            json.dump({"type": "FeatureCollection", "features": features}, f)
        await conn.execute(
            "INSERT INTO platform.import_jobs (id, status, format, original_name, staged_bytes, target_layer_id, created_new, "
            "source_srid, created_by) VALUES (%s, 'running', 'geojson', 'a.geojson', 1, %s, false, 4326, %s)",
            (job_id, layer, person))
        await conn.commit()
        rolled_back = []
        monkeypatch.setattr(type(conn), "rollback", lambda self: rolled_back.append(1), raising=False)
        await import_jobs_service.process_job(conn, {
            "id": job_id, "target_layer_id": layer, "format": "geojson", "source_srid": 4326, "created_by": person,
            "processed_rows": 0, "inserted_rows": 0, "failed_rows": 0, "error_sample": []})
        row = await (await conn.execute("SELECT status, inserted_rows, failed_rows, error_sample FROM platform.import_jobs WHERE id = %s",
                                        (job_id,))).fetchone()
        assert row[:3] == ("completed", 2, 2) and rolled_back == []
        assert [e["reason"] for e in row[3]] == ["field 'words' does not match the required format"] * 2
        assert await _names(conn, layer) == ["a", "c"]
    _with_layer(case)


class _Source:
    """A database table as a pull reads it."""

    def __init__(self, rows):
        self.rows = rows

    async def stream(self, _schema, _table, _names):
        for r in self.rows:
            yield r


def test_a_database_pull_counts_it_as_a_new_row_and_as_a_changed_one():
    async def case(conn, layer, person):
        cid, pid = str(uuid.uuid4()), str(uuid.uuid4())
        await conn.execute("INSERT INTO platform.sql_connections (id, name, dialect, host, port, database, username, "
                           "password_ciphertext, tls_mode, timezone, created_by) VALUES (%s, %s, 'postgresql', 'db.example.org', 5432, 'd', "
                           "'u', %s, 'verify-full', 'UTC', %s)", (cid, "limit-" + cid[:8], b"x", person))
        plan = [{"name": n, "fieldKey": n, "dataType": "text", "numericSubtype": None, "temporal": False, "utc": False,
                 "sourceType": "text"} for n in ("name", "words")]
        await conn.execute("INSERT INTO platform.sql_pulls (id, connection_id, target_layer_id, source_schema, source_table, columns, "
                           "key_column, created_by) VALUES (%s, %s, %s, 's', 't', %s, 'name', %s)",
                           (pid, cid, layer, json.dumps(plan), person))
        defs = await active_field_defs(conn, layer)

        async def pull(rows):
            rid = str(uuid.uuid4())
            await conn.execute("INSERT INTO platform.sql_pull_runs (id, pull_id, status, trigger, created_by) "
                               "VALUES (%s, %s, 'running', 'manual', %s)", (rid, pid, person))
            await conn.commit()
            counts = SimpleNamespace(total=len(rows), non_null={"name": len(rows), "words": len(rows)})
            await pulls._replace_copy(
                conn, conn, _Source(rows), rid, layer, "s", "t", plan, ["name", "words"], defs, SimpleNamespace(id=person, principal_type="human"),
                None, counts, validate_props, PropsError, pull_id=pid, key_column="name")
            cur = await conn.execute("SELECT status, inserted_rows, updated_rows, deleted_rows, failed_rows FROM "
                                     "platform.sql_pull_runs WHERE id = %s", (rid,))
            return await cur.fetchone()

        assert await pull([("a", "x"), ("b", _TOO_MUCH), ("c", "y")]) == ("completed", 2, 0, 0, 1)
        assert await _names(conn, layer) == ["a", "c"]
        # A row already copied becomes too much: the copy is the source less what it refused.
        assert await pull([("a", _TOO_MUCH), ("c", "y")]) == ("completed", 0, 0, 1, 1)
        assert await _names(conn, layer) == ["c"]
    _with_layer(case, table=True)
