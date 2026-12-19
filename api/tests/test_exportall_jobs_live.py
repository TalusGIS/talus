"""An export job's row, against a real PostgreSQL.

THESE TESTS WRITE AND COMMIT. They run only when EXPORT_TEST_DATABASE_URL names a database, and
only if that database is a throwaway: one that holds a Flyway history, as every real Talus database
does, is refused. Without the variable every case is skipped.

    docker run --rm -d --name export-test-pg -e POSTGRES_PASSWORD=x -p 55432:5432 postgis/postgis:16-3.5
    EXPORT_TEST_DATABASE_URL=postgresql://postgres:x@localhost:55432/postgres \
        python -m pytest tests/test_exportall_jobs_live.py

The two tables are made from the migration file itself, so what is tested is what ships.

Held here: one export of everything at a time, by the database's own rule; a pending job canceled at
once and a running one asked to stop; a finished job given its removal time; one archive kept, the
newest; an archive past its time removed; a job left running by a stopped api marked failed and its
files removed; and a folder no job is owed swept away while an owed one is kept.
"""
import asyncio
import os
import pathlib
import uuid

import psycopg
import pytest

from app.config import settings
from app.exportall import service as svc

_DSN = os.environ.get("EXPORT_TEST_DATABASE_URL")
_MIGRATION = pathlib.Path(__file__).resolve().parents[2] / "db" / "migrations" / "V122__export_jobs.sql"
_ACTOR = "11111111-1111-1111-1111-111111111111"

pytestmark = pytest.mark.skipif(not _DSN, reason="EXPORT_TEST_DATABASE_URL is not set (these tests write)")


async def _connect() -> psycopg.AsyncConnection:
    conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=5)
    async with conn.cursor() as cur:
        await cur.execute("SELECT to_regclass('public.flyway_schema_history') IS NOT NULL")
        if (await cur.fetchone())[0]:
            await conn.close()
            pytest.fail("EXPORT_TEST_DATABASE_URL names a real Talus database; these tests write and must not run there")
        await cur.execute("SELECT to_regclass('platform.export_jobs') IS NOT NULL")
        if not (await cur.fetchone())[0]:
            await cur.execute("CREATE SCHEMA IF NOT EXISTS platform")
            await cur.execute("CREATE TABLE IF NOT EXISTS platform.users (id uuid PRIMARY KEY)")
            await cur.execute("CREATE TABLE IF NOT EXISTS platform.layers (layer_id text PRIMARY KEY)")
            await cur.execute(_MIGRATION.read_text())
        await cur.execute("INSERT INTO platform.users (id) VALUES (%s) ON CONFLICT DO NOTHING", (_ACTOR,))
        await cur.execute("TRUNCATE platform.export_jobs CASCADE")
    await conn.commit()
    return conn


def _run(case, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    monkeypatch.setattr(svc, "volume_space", lambda: (10**12, 10**12))

    async def estimate(_conn, *, include_rasters):
        return {"total": 1000 + (500 if include_rasters else 0)}
    monkeypatch.setattr(svc, "estimate_bytes", estimate)

    async def wrapped():
        conn = await _connect()
        try:
            await case(conn)
        finally:
            await conn.close()
    asyncio.run(wrapped())


def _make_files(job_id: str) -> None:
    svc.work_dir(job_id).mkdir(parents=True)
    svc.archive_path(job_id).write_bytes(b"zip")


async def _status(conn, job_id) -> tuple:
    async with conn.cursor() as cur:
        await cur.execute("SELECT status, removed_because, error FROM platform.export_jobs WHERE id = %s", (job_id,))
        row = await cur.fetchone()
    await conn.rollback()
    return row


def test_one_export_at_a_time_by_the_databases_own_rule(tmp_path, monkeypatch):
    async def case(conn):
        first = await svc.create_job(conn, actor=_ACTOR, include_rasters=True)
        assert (first["status"], first["estimate_bytes"], first["include_rasters"]) == ("pending", 1500, True)
        with pytest.raises(svc.ExportAlreadyRunning):
            await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        claimed = await svc.claim_next_job(conn)
        assert (claimed["id"], claimed["status"]) == (first["id"], "running")
        assert await svc.claim_next_job(conn) is None
        with pytest.raises(svc.ExportAlreadyRunning):  # running counts as well as pending
            await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        # The rule is the database's: a second row written past the code is refused too.
        with pytest.raises(psycopg.errors.UniqueViolation):
            await conn.execute("INSERT INTO platform.export_jobs (created_by) VALUES (%s)", (_ACTOR,))
        await conn.rollback()
        await svc.finish_job(conn, first["id"], status="failed", error="x")
        assert (await svc.create_job(conn, actor=_ACTOR, include_rasters=False))["status"] == "pending"
    _run(case, tmp_path, monkeypatch)


def test_an_export_that_would_not_fit_is_refused_and_no_job_is_made(tmp_path, monkeypatch):
    async def case(conn):
        monkeypatch.setattr(svc, "volume_space", lambda: (10**9, 10**3))
        with pytest.raises(svc.NotEnoughSpace):
            await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        assert await svc.latest_job(conn) is None
    _run(case, tmp_path, monkeypatch)


def test_a_pending_job_is_canceled_at_once_and_a_running_one_is_asked_to_stop(tmp_path, monkeypatch):
    async def case(conn):
        pending = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        assert (await svc.request_cancel(conn, pending["id"]))["status"] == "canceled"
        assert await svc.request_cancel(conn, pending["id"]) is None  # already ended

        running = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        assert await svc.cancel_requested(conn, running["id"]) is False
        asked = await svc.request_cancel(conn, running["id"])
        assert (asked["status"], asked["cancel_requested"]) == ("running", True)
        assert await svc.cancel_requested(conn, running["id"]) is True
        assert await svc.request_cancel(conn, str(uuid.uuid4())) is None  # an id that names no job
    _run(case, tmp_path, monkeypatch)


def test_a_finished_job_gets_its_removal_time_and_one_archive_is_kept(tmp_path, monkeypatch):
    async def case(conn):
        monkeypatch.setattr(settings, "export_retention_days", 7)
        old = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(old["id"])
        await svc.update_progress(conn, old["id"], layers_done=3, rows_written=99, files_written=2, nonsense=1)
        await svc.finish_job(conn, old["id"], status="completed", archive_name="talus-export-x.zip",
                             archive_bytes=3, archive_sha256="ab" * 32, warnings=["w"] * 500)
        done = await svc.get_job(conn, old["id"])
        assert (done["status"], done["layers_done"], done["rows_written"], done["archive_bytes"]) == ("completed", 3, 99, 3)
        assert 6.9 < (done["expires_at"] - done["finished_at"]).total_seconds() / 86400 < 7.1
        assert len(done["warnings"]) == 200  # the list on the row is bounded

        new = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(new["id"])
        await svc.finish_job(conn, new["id"], status="completed", archive_name="n.zip", archive_bytes=3,
                             archive_sha256="cd" * 32)
        assert await svc.superseded_by(conn, new["id"]) == [old["id"]]
        assert (await _status(conn, old["id"]))[:2] == ("removed", "replaced")
        assert not svc.job_dir(old["id"]).exists() and svc.archive_path(new["id"]).exists()
        assert (await _status(conn, new["id"]))[0] == "completed"
    _run(case, tmp_path, monkeypatch)


def test_a_canceled_or_failed_export_does_not_hide_an_older_archive(tmp_path, monkeypatch):
    async def case(conn):
        assert await svc.latest_job(conn) is None and await svc.newest_job(conn) is None
        first = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(first["id"])
        await svc.finish_job(conn, first["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                             archive_sha256="ab" * 32)
        assert (await svc.latest_job(conn))["id"] == first["id"]

        # a second export while it waits and runs is the one the page is about
        second = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        assert (await svc.latest_job(conn))["id"] == second["id"]
        await svc.claim_next_job(conn)
        assert (await svc.latest_job(conn))["id"] == second["id"]

        # once it has failed, the page is about the archive that is still on the server
        await svc.finish_job(conn, second["id"], status="failed", error="x")
        assert (await svc.latest_job(conn))["id"] == first["id"]
        assert (await svc.newest_job(conn))["id"] == second["id"]

        # the same after a cancel
        third = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.request_cancel(conn, third["id"])
        assert (await svc.latest_job(conn))["id"] == first["id"]
        assert (await svc.newest_job(conn))["id"] == third["id"]

        # with no archive anywhere, the newest attempt is what there is to show
        await svc.remove_archive(conn, first["id"], because="deleted")
        assert (await svc.latest_job(conn))["id"] == third["id"]
    _run(case, tmp_path, monkeypatch)


def test_an_archive_past_its_time_is_removed_and_one_within_it_is_kept(tmp_path, monkeypatch):
    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(job["id"])
        await svc.finish_job(conn, job["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                             archive_sha256="ab" * 32)
        assert await svc.expire_due(conn) == [] and svc.archive_path(job["id"]).exists()
        await conn.execute("UPDATE platform.export_jobs SET expires_at = now() - interval '1 minute'")
        await conn.commit()
        assert await svc.expire_due(conn) == [(job["id"], _ACTOR)]
        assert (await _status(conn, job["id"]))[:2] == ("removed", "expired")
        assert not svc.job_dir(job["id"]).exists()
        assert await svc.expire_due(conn) == []                      # nothing left to remove
        assert await svc.remove_archive(conn, job["id"], "deleted") is False  # only a completed job has one
    _run(case, tmp_path, monkeypatch)


def test_an_archive_past_its_time_is_not_offered_and_not_handed_over_before_its_file_is_cleared(tmp_path, monkeypatch):
    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(job["id"])
        assert await svc.finish_job(conn, job["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                                    archive_sha256="ab" * 32) is True
        held = await svc.mint_ticket(conn, job["id"], actor=_ACTOR)
        assert (await svc.get_job(conn, job["id"]))["status"] == "completed"
        await conn.execute("UPDATE platform.export_jobs SET expires_at = now() - interval '1 minute'")
        await conn.commit()

        for seen in (await svc.get_job(conn, job["id"]), await svc.latest_job(conn), await svc.newest_job(conn)):
            assert (seen["status"], seen["removed_because"]) == ("removed", "expired")
            assert "past_its_time" not in seen
        assert await svc.redeem_ticket(conn, held) is None               # a link made just before
        assert await svc.mint_ticket(conn, job["id"], actor=_ACTOR) is None
        assert svc.archive_path(job["id"]).exists()                      # its file was still there throughout
        # An administrator can still remove it, and it does not stand in the way of a new export.
        newer = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.request_cancel(conn, newer["id"])
        assert (await svc.latest_job(conn))["id"] == newer["id"]         # nor does it stand before a newer one
        assert await svc.remove_archive(conn, job["id"], "deleted") is True
    _run(case, tmp_path, monkeypatch)


def test_the_export_worker_clears_an_archive_past_its_time_with_housekeeping_switched_off(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager
    from app import admin_audit
    from app.exportall import worker
    audited = []

    async def record(_conn, **k):
        audited.append((k["action"], k["target_id"], k["actor_id"]))
    monkeypatch.setattr(admin_audit, "record", record)
    monkeypatch.setattr(settings, "maintenance_enabled", False)

    class _Pool:
        @asynccontextmanager
        async def connection(self):
            c = await psycopg.AsyncConnection.connect(_DSN)
            try:
                yield c
            finally:
                await c.close()
    monkeypatch.setattr(worker, "get_pool", _Pool)

    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(job["id"])
        await svc.finish_job(conn, job["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                             archive_sha256="ab" * 32)
        await worker._run_due()
        assert svc.archive_path(job["id"]).exists() and audited == []    # within its time it is left alone
        await conn.execute("UPDATE platform.export_jobs SET expires_at = now() - interval '1 second'")
        await conn.commit()
        await worker._run_due()
        assert (await _status(conn, job["id"]))[:2] == ("removed", "expired")
        assert not svc.job_dir(job["id"]).exists()
        await worker._run_due()
        assert audited == [("export.expired", job["id"], _ACTOR)]        # once, against whoever started it
    _run(case, tmp_path, monkeypatch)


def test_an_export_asked_to_stop_is_never_recorded_as_finished(tmp_path, monkeypatch):
    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        assert (await svc.request_cancel(conn, job["id"]))["status"] == "running"
        assert await svc.finish_job(conn, job["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                                    archive_sha256="ab" * 32) is False
        seen = await svc.get_job(conn, job["id"])
        assert (seen["status"], seen["archive_name"], seen["expires_at"]) == ("running", None, None)
        assert await svc.finish_job(conn, job["id"], status="canceled") is True  # any other end is recorded
        assert (await svc.get_job(conn, job["id"]))["status"] == "canceled"
    _run(case, tmp_path, monkeypatch)


def test_a_job_left_running_by_a_stopped_api_is_failed_and_its_files_removed(tmp_path, monkeypatch):
    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(job["id"])
        assert await svc.fail_interrupted(conn) == [job["id"]]
        status, _because, error = await _status(conn, job["id"])
        assert status == "failed" and "interrupted" in error
        assert not svc.job_dir(job["id"]).exists()
        assert await svc.fail_interrupted(conn) == []
    _run(case, tmp_path, monkeypatch)


def test_a_folder_no_job_is_owed_is_swept_and_an_owed_one_is_kept(tmp_path, monkeypatch):
    async def case(conn):
        kept = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(kept["id"])
        await svc.finish_job(conn, kept["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                             archive_sha256="ab" * 32)
        stray_job = str(uuid.uuid4())
        _make_files(stray_job)                                  # a folder whose job the database never heard of
        (svc.exports_root() / "stray.tmp").write_bytes(b"x")    # and a loose file
        assert await svc.sweep_files(conn) == 2
        assert svc.archive_path(kept["id"]).exists()
        assert not svc.job_dir(stray_job).exists() and not (svc.exports_root() / "stray.tmp").exists()
        assert await svc.sweep_files(conn) == 0
    _run(case, tmp_path, monkeypatch)


def test_a_link_opens_its_archive_once_and_only_while_it_is_good(tmp_path, monkeypatch):
    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        assert await svc.mint_ticket(conn, job["id"], actor=_ACTOR) is None  # no archive yet, so no link
        await svc.claim_next_job(conn)
        _make_files(job["id"])
        await svc.finish_job(conn, job["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                             archive_sha256="ab" * 32)

        ticket = await svc.mint_ticket(conn, job["id"], actor=_ACTOR)
        assert len(ticket) == 43
        async with conn.cursor() as cur:  # what is stored is the hash; the ticket is nowhere in the table
            await cur.execute("SELECT ticket_hash, expires_at - minted_at FROM platform.export_download_tickets")
            stored, life = await cur.fetchone()
        await conn.rollback()
        assert bytes(stored) != ticket.encode() and ticket.encode() not in bytes(stored)
        assert 59 <= life.total_seconds() <= 61

        opened = await svc.redeem_ticket(conn, ticket)
        assert (opened["id"], opened["archive_name"], opened["minted_by"]) == (job["id"], "a.zip", _ACTOR)
        assert await svc.redeem_ticket(conn, ticket) is None             # once
        assert await svc.redeem_ticket(conn, "A" * 43) is None           # a well-shaped guess
        assert await svc.redeem_ticket(conn, ticket + "x") is None       # not even looked up
        assert await svc.redeem_ticket(conn, None) is None

        late = await svc.mint_ticket(conn, job["id"], actor=_ACTOR)
        await conn.execute("UPDATE platform.export_download_tickets SET expires_at = now() - interval '1 second' "
                           "WHERE used_at IS NULL")
        await conn.commit()
        assert await svc.redeem_ticket(conn, late) is None               # past its minute

        orphan = await svc.mint_ticket(conn, job["id"], actor=_ACTOR)
        assert await svc.remove_archive(conn, job["id"], "deleted")
        assert await svc.redeem_ticket(conn, orphan) is None             # the archive is gone
        assert await svc.mint_ticket(conn, job["id"], actor=_ACTOR) is None
        assert await svc.mint_ticket(conn, str(uuid.uuid4()), actor=_ACTOR) is None
    _run(case, tmp_path, monkeypatch)


def test_two_requests_with_one_link_cannot_both_win(tmp_path, monkeypatch):
    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        _make_files(job["id"])
        await svc.finish_job(conn, job["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                             archive_sha256="ab" * 32)
        for _ in range(5):
            ticket = await svc.mint_ticket(conn, job["id"], actor=_ACTOR)
            others = [await psycopg.AsyncConnection.connect(_DSN) for _ in range(6)]
            try:
                answers = await asyncio.gather(*(svc.redeem_ticket(c, ticket) for c in others))
            finally:
                for c in others:
                    await c.close()
            assert sum(a is not None for a in answers) == 1
    _run(case, tmp_path, monkeypatch)


def test_downloads_are_counted_and_old_links_forgotten(tmp_path, monkeypatch):
    async def case(conn):
        job = await svc.create_job(conn, actor=_ACTOR, include_rasters=False)
        await svc.claim_next_job(conn)
        await svc.finish_job(conn, job["id"], status="completed", archive_name="a.zip", archive_bytes=3,
                             archive_sha256="ab" * 32)
        await svc.note_download(conn, job["id"])
        await svc.note_download(conn, job["id"])
        seen = await svc.get_job(conn, job["id"])
        assert seen["download_count"] == 2 and seen["last_downloaded_at"] is not None
        await svc.mint_ticket(conn, job["id"], actor=_ACTOR)
        await svc.mint_ticket(conn, job["id"], actor=_ACTOR)
        await conn.execute("UPDATE platform.export_download_tickets SET expires_at = now() - interval '2 days' "
                           "WHERE ticket_hash = (SELECT ticket_hash FROM platform.export_download_tickets LIMIT 1)")
        await conn.commit()
        assert await svc.purge_tickets(conn) == 1
    _run(case, tmp_path, monkeypatch)
