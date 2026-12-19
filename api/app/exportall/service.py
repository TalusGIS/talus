"""Export jobs: where their files are, whether there is room, and the job's row.

Where the files are. Each job has one folder, named by the job's own id and nothing else. The id is
a UUID the database made; it is put into its one standard spelling before it names a folder, and
text that is not a UUID names no folder at all. No path is stored in the database and none is taken
from a request, so nothing a person typed can decide which file is read or removed.

Room. An export is refused before it starts unless the volume would keep a reserve free once the
archive is written. The estimate is deliberately on the high side: the layers' size in the database
(their rows, without their indexes) plus the attachments, plus imagery when it is asked for. What an
export really needs at its peak is the archive so far, which is compressed, plus the one layer being
written; the rows' size in the database is more than both together.

One at a time. A unique index in the database lets only one export of everything be pending or
running; a second request finds the first and is told so.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from psycopg import AsyncConnection, errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..config import settings
from ..item_ids import standard_uuid

log = structlog.get_logger(__name__)

ARCHIVE_FILE = "archive.zip"   # the archive's name on disk; the name it downloads under is on the job's row
WORK_DIR = "work"              # loose files on their way into the archive
_MAX_WARNINGS = 200
INTERRUPTED = "The export was interrupted when the server restarted. Start it again."

_JOB_COLUMNS = (
    "id, scope, status, include_rasters, cancel_requested, estimate_bytes, layers_total, layers_done, "
    "rows_written, files_written, archive_name, archive_bytes, archive_sha256, warnings, error, created_by, "
    "created_at, started_at, finished_at, updated_at, expires_at, removed_at, removed_because, "
    "download_count, last_downloaded_at, "
    "(status = 'completed' AND expires_at <= now()) AS past_its_time"
)


class ExportAlreadyRunning(Exception):
    """An export of everything is already pending or running."""


@dataclass
class NotEnoughSpace(Exception):
    """The volume would not keep its reserve free."""
    needed: int   # the estimate plus the reserve
    free: int

    def __str__(self) -> str:
        return f"needs {self.needed} bytes free, {self.free} are free"


# -- where the files are ---------------------------------------------------------------------------

_BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


def exports_root() -> Path:
    """The folder every export lives under. Its name is a setting, and the tidying below removes
    whatever in it no job is owed, so the name is checked every time it is used: it must be one
    plain folder name, and never the folder of the media, the imagery or the backups. A setting
    that pointed this at one of those would otherwise have the sweep remove what is kept there."""
    name = settings.export_bucket
    others = {settings.media_bucket, settings.raster_bucket, settings.backup_bucket}
    if not isinstance(name, str) or not _BUCKET_NAME.fullmatch(name) or name in others:
        raise RuntimeError(
            "EXPORT_BUCKET must be one plain folder name of its own (lower-case letters, digits and "
            "dashes), not the media, imagery or backup folder"
        )
    return Path(settings.storage_root) / name


def job_dir(job_id: object) -> Path:
    """The folder of one job. Raises ValueError for anything that is not a UUID."""
    standard = standard_uuid(job_id)
    if standard is None:
        raise ValueError("not an export job id")
    return exports_root() / standard


def archive_path(job_id: object) -> Path:
    return job_dir(job_id) / ARCHIVE_FILE


def work_dir(job_id: object) -> Path:
    return job_dir(job_id) / WORK_DIR


def make_job_dirs(job_id: object) -> Path:
    """Make a job's folder and its work folder, open to the api's own account and no other, and
    return the work folder. The exports root is closed the same way: what sits under it is a copy
    of everything."""
    root, folder, work = exports_root(), job_dir(job_id), work_dir(job_id)
    for path in (root, folder, work):
        path.mkdir(mode=0o700, exist_ok=True)
        path.chmod(0o700)
    return work


def remove_job_files(job_id: object) -> bool:
    """Remove a job's folder and everything in it. True when there was one."""
    folder = job_dir(job_id)
    if not folder.exists():
        return False
    shutil.rmtree(folder, ignore_errors=True)
    return True


# -- room ------------------------------------------------------------------------------------------

def volume_space() -> tuple[int, int]:
    """(total, free) bytes of the volume the exports are written to."""
    root = exports_root()
    probe = root if root.exists() else Path(settings.storage_root)
    usage = shutil.disk_usage(probe)
    return usage.total, usage.free


def reserve_bytes(total: int) -> int:
    return max(int(total * settings.export_reserve_fraction), settings.export_reserve_min_bytes)


async def estimate_bytes(conn: AsyncConnection, *, include_rasters: bool) -> dict[str, int]:
    """What an export would need, by part."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT coalesce(sum(pg_table_size(c.oid)), 0)::bigint, count(*) "
            "FROM platform.layers l "
            "JOIN pg_class c ON c.relname = l.layer_id AND c.relkind = 'r' "
            "JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'assets' "
            "WHERE l.status = 'ready'"
        )
        layers, layer_count = await cur.fetchone()
        await cur.execute("SELECT coalesce(sum(byte_size), 0)::bigint, count(*) FROM media.attachments")
        attachments, attachment_count = await cur.fetchone()
        await cur.execute(
            "SELECT coalesce(sum(size_bytes), 0)::bigint, count(*) FROM platform.rasters WHERE status = 'ready'"
        )
        rasters, raster_count = await cur.fetchone()
    total = int(layers) + int(attachments) + (int(rasters) if include_rasters else 0)
    return {
        "layers": int(layers), "layer_count": int(layer_count),
        "attachments": int(attachments), "attachment_count": int(attachment_count),
        "rasters": int(rasters), "raster_count": int(raster_count),
        "total": total,
    }


def check_space(estimate_total: int) -> tuple[int, int]:
    """(needed, free). Raises NotEnoughSpace when free is less than needed."""
    total, free = volume_space()
    needed = estimate_total + reserve_bytes(total)
    if free < needed:
        raise NotEnoughSpace(needed=needed, free=free)
    return needed, free


# -- the job's row ---------------------------------------------------------------------------------

def _job(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """A job as every caller sees it. An archive past its time reads as removed from that moment, so
    that nothing offers it or hands it over, even if its file has not been cleared yet."""
    if row is None:
        return None
    if row.pop("past_its_time"):
        row["status"], row["removed_because"] = "removed", "expired"
    row["id"] = str(row["id"])
    row["created_by"] = str(row["created_by"])
    return row


async def create_job(conn: AsyncConnection, *, actor: UUID | str, include_rasters: bool) -> dict[str, Any]:
    """Queue an export of everything. Raises ExportAlreadyRunning or NotEnoughSpace; commits."""
    estimate = await estimate_bytes(conn, include_rasters=include_rasters)
    check_space(estimate["total"])
    try:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "INSERT INTO platform.export_jobs (scope, include_rasters, estimate_bytes, created_by) "
                f"VALUES ('everything', %s, %s, %s) RETURNING {_JOB_COLUMNS}",
                (include_rasters, estimate["total"], str(actor)),
            )
            row = await cur.fetchone()
        await conn.commit()
    except errors.UniqueViolation:
        await conn.rollback()
        raise ExportAlreadyRunning() from None
    return _job(row)


async def get_job(conn: AsyncConnection, job_id: str) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_JOB_COLUMNS} FROM platform.export_jobs WHERE id = %s AND scope = 'everything'", (job_id,)
        )
        return _job(await cur.fetchone())


async def latest_job(conn: AsyncConnection) -> dict[str, Any] | None:
    """The export the page is about: one that is waiting or running; failing that, the one whose
    archive is on the server; failing that, the newest. An export that was canceled or failed must
    not stand in front of an older archive that is still there, or that archive could be neither
    downloaded nor deleted from the page."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_JOB_COLUMNS} FROM platform.export_jobs WHERE scope = 'everything' "
            "ORDER BY (status IN ('pending', 'running')) DESC, (status = 'completed' AND expires_at > now()) DESC, "
            "created_at DESC LIMIT 1"
        )
        return _job(await cur.fetchone())


async def newest_job(conn: AsyncConnection) -> dict[str, Any] | None:
    """The export started most recently, whatever became of it."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_JOB_COLUMNS} FROM platform.export_jobs WHERE scope = 'everything' "
            "ORDER BY created_at DESC LIMIT 1"
        )
        return _job(await cur.fetchone())


async def claim_next_job(conn: AsyncConnection) -> dict[str, Any] | None:
    """Take the pending job, if there is one, and mark it running. Commits."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "UPDATE platform.export_jobs SET status = 'running', started_at = now(), updated_at = now() "
            "WHERE id = (SELECT id FROM platform.export_jobs WHERE scope = 'everything' AND status = 'pending' "
            "            ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED) "
            f"RETURNING {_JOB_COLUMNS}"
        )
        row = await cur.fetchone()
    await conn.commit()
    return _job(row)


async def request_cancel(conn: AsyncConnection, job_id: str) -> dict[str, Any] | None:
    """Ask a pending or running job to stop. A pending one is canceled here and now; a running one
    stops at the worker's next check. None when the job is not pending or running. Commits."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "UPDATE platform.export_jobs SET cancel_requested = true, updated_at = now(), "
            "  status = CASE WHEN status = 'pending' THEN 'canceled' ELSE status END, "
            "  finished_at = CASE WHEN status = 'pending' THEN now() ELSE finished_at END "
            "WHERE id = %s AND scope = 'everything' AND status IN ('pending', 'running') "
            f"RETURNING {_JOB_COLUMNS}",
            (job_id,),
        )
        row = await cur.fetchone()
    await conn.commit()
    return _job(row)


async def cancel_requested(conn: AsyncConnection, job_id: str) -> bool:
    async with conn.cursor() as cur:
        await cur.execute("SELECT cancel_requested FROM platform.export_jobs WHERE id = %s", (job_id,))
        row = await cur.fetchone()
    await conn.rollback()
    return bool(row and row[0])


async def update_progress(conn: AsyncConnection, job_id: str, **fields: Any) -> None:
    """Set counters on a running job and bump its heartbeat. Only the named counters; commits."""
    allowed = {"layers_total", "layers_done", "rows_written", "files_written"}
    names = [k for k in fields if k in allowed]
    sets = ", ".join(f"{k} = %s" for k in names)
    async with conn.cursor() as cur:
        await cur.execute(
            f"UPDATE platform.export_jobs SET {sets + ', ' if sets else ''}updated_at = now() WHERE id = %s",  # noqa: S608 - names come from the fixed set above
            (*[fields[k] for k in names], job_id),
        )
    await conn.commit()


async def finish_job(
    conn: AsyncConnection, job_id: str, *, status: str, error: str | None = None,
    archive_name: str | None = None, archive_bytes: int | None = None, archive_sha256: str | None = None,
    warnings: list[str] | None = None,
) -> bool:
    """Record how a job ended. A completed job gets the time its archive will be removed. A job that
    was asked to stop is never recorded as completed: the answer is then False and the row is
    unchanged. One statement does both, so no request to stop can fall between a look at the request
    and the record. Commits."""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE platform.export_jobs SET status = %s, error = %s, archive_name = %s, archive_bytes = %s, "
            "  archive_sha256 = %s, warnings = %s, finished_at = now(), updated_at = now(), "
            "  expires_at = CASE WHEN %s = 'completed' THEN now() + make_interval(days => %s) END "
            "WHERE id = %s AND NOT (%s = 'completed' AND cancel_requested)",
            (status, (error or None) and error[:500], archive_name, archive_bytes, archive_sha256,
             Jsonb((warnings or [])[:_MAX_WARNINGS]), status, settings.export_retention_days, job_id, status),
        )
        recorded = cur.rowcount == 1
    await conn.commit()
    return recorded


async def mark_removed(conn: AsyncConnection, job_id: str, because: str) -> bool:
    """Record that a finished job's archive is gone. True when the row changed. Commits."""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE platform.export_jobs SET status = 'removed', removed_at = now(), removed_because = %s, "
            "  updated_at = now() WHERE id = %s AND status = 'completed'",
            (because, job_id),
        )
        changed = cur.rowcount == 1
    await conn.commit()
    return changed


async def remove_archive(conn: AsyncConnection, job_id: str, because: str) -> bool:
    """Remove a finished job's files and say so on its row. The row is changed first: if the files
    then cannot be removed, the sweep finds a folder with no archive owed and removes it later."""
    changed = await mark_removed(conn, job_id, because)
    if changed:
        remove_job_files(job_id)
        log.info("export_archive_removed", job_id=job_id, because=because)
    return changed


# -- tidying ---------------------------------------------------------------------------------------

async def fail_interrupted(conn: AsyncConnection) -> list[str]:
    """Mark as failed every job that says it is running. Called by the one worker that holds the
    export lock, before it takes any job: a job that is 'running' then is one a stopped or crashed
    api left behind. Its partial files are removed. Commits."""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE platform.export_jobs SET status = 'failed', finished_at = now(), updated_at = now(), "
            "  error = %s WHERE status = 'running' RETURNING id::text",
            (INTERRUPTED,),
        )
        ids = [r[0] for r in await cur.fetchall()]
    await conn.commit()
    for job_id in ids:
        remove_job_files(job_id)
        log.warning("export_job_interrupted", job_id=job_id)
    return ids


async def sweep_files(conn: AsyncConnection) -> int:
    """Remove every folder under the exports root that no job is owed: anything whose name is not
    the id of a job that is pending, running, or completed and not yet removed. This is what keeps a
    crash, or a removal that half-failed, from leaving a copy of everything on the volume."""
    root = exports_root()
    if not root.is_dir():
        return 0
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT id::text FROM platform.export_jobs WHERE status IN ('pending', 'running', 'completed')"
        )
        owed = {r[0] for r in await cur.fetchall()}
    await conn.rollback()
    removed = 0
    for child in root.iterdir():
        if child.name in owed:
            continue
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)
        removed += 1
        log.warning("export_leftover_removed", name=child.name)
    return removed


async def expire_due(conn: AsyncConnection) -> list[tuple[str, str]]:
    """Remove every archive past its time. Returns (job id, the id of whoever started it) for each
    one removed."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT id::text, created_by::text FROM platform.export_jobs "
            "WHERE status = 'completed' AND expires_at <= now()"
        )
        due = await cur.fetchall()
    await conn.rollback()
    return [(job_id, starter) for job_id, starter in due if await remove_archive(conn, job_id, "expired")]


async def superseded_by(conn: AsyncConnection, job_id: str) -> list[str]:
    """Remove the archive of every earlier completed job: one archive is kept, the newest."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT id::text FROM platform.export_jobs WHERE status = 'completed' AND id <> %s", (job_id,)
        )
        older = [r[0] for r in await cur.fetchall()]
    await conn.rollback()
    return [old for old in older if await remove_archive(conn, old, "replaced")]


# -- handing the archive over ----------------------------------------------------------------------

TICKET_SECONDS = 60
_TICKET_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")  # 32 random bytes, as URL-safe text


async def note_download(conn: AsyncConnection, job_id: str) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE platform.export_jobs SET download_count = download_count + 1, last_downloaded_at = now() "
            "WHERE id = %s",
            (job_id,),
        )
    await conn.commit()


async def mint_ticket(conn: AsyncConnection, job_id: str, *, actor: UUID | str) -> str | None:
    """A one-use link to a completed job's archive, good for TICKET_SECONDS. Returns the ticket, or
    None when the job has no archive or the archive is past its time. The ticket is 32 random bytes; only its SHA-256 is stored, so
    nothing in the database can be turned back into a working link. Commits."""
    ticket = secrets.token_urlsafe(32)
    async with conn.cursor() as cur:
        await cur.execute(
            "INSERT INTO platform.export_download_tickets (ticket_hash, job_id, minted_by, expires_at) "
            "SELECT %s, id, %s, now() + make_interval(secs => %s) FROM platform.export_jobs "
            "WHERE id = %s AND scope = 'everything' AND status = 'completed' AND expires_at > now()",
            (hashlib.sha256(ticket.encode()).digest(), str(actor), TICKET_SECONDS, job_id),
        )
        made = cur.rowcount == 1
    await conn.commit()
    return ticket if made else None


async def redeem_ticket(conn: AsyncConnection, ticket: str) -> dict[str, Any] | None:
    """The job a ticket opens, or None. A ticket opens its job once: the statement that finds it
    also marks it used, so of two requests carrying the same ticket only one gets an answer. A
    ticket that is unknown, used, past its time, or whose archive has since been removed or is past its
    own time, all give the same None. Commits."""
    if not isinstance(ticket, str) or not _TICKET_SHAPE.fullmatch(ticket):
        return None
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "UPDATE platform.export_download_tickets t SET used_at = now() "
            "FROM platform.export_jobs j "
            "WHERE t.ticket_hash = %s AND t.used_at IS NULL AND t.expires_at > now() "
            "  AND j.id = t.job_id AND j.status = 'completed' AND j.expires_at > now() "
            "RETURNING j.id::text AS id, j.archive_name, j.archive_bytes, t.minted_by::text AS minted_by",
            (hashlib.sha256(ticket.encode()).digest(),),
        )
        row = await cur.fetchone()
    await conn.commit()
    return row


async def purge_tickets(conn: AsyncConnection) -> int:
    """Forget tickets that stopped working more than a day ago. Commits."""
    async with conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM platform.export_download_tickets WHERE expires_at < now() - interval '1 day'"
        )
        gone = cur.rowcount
    await conn.commit()
    return gone
