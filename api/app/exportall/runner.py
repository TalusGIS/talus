"""Run one export of everything from start to finish.

The order: every ready layer and table, each followed by its attachments; then the lists of items,
people, groups and sharing; then imagery, when it was asked for; then the README and the manifest,
which is written last so that it can name every other file with its size and checksum.

Two connections are used on purpose. One reads the data, and while a layer is being read it sits
inside a snapshot, where it can neither see a change made since nor write anything. The job's own
row (progress, and the administrator's request to stop) is read and written through short-lived
connections from the pool.

However a job ends, nothing is left half-done on disk: a failed or canceled job's folder is removed
whole, and a completed job leaves exactly one file, the archive.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi.concurrency import run_in_threadpool
from psycopg import AsyncConnection, errors as pg_errors, sql
from psycopg.rows import dict_row

from .. import admin_audit
from ..config import settings
from ..media import iter_object
from ..storage import MediaObjectMissing, get_raster_storage
from . import lists, service as svc
from .archive import ArchiveWriter, file_sha256
from .layer_export import BATCH_ROWS, LayerNotExportable, export_layer
from .names import attachment_path, layer_file_name, safe_name

log = structlog.get_logger(__name__)

_PROGRESS_EVERY_SECONDS = 2.0
_HOSTED_ID_PATTERN = "^tal_[0-9a-f]{8}$"


class _Stopped(Exception):
    """The administrator asked the job to stop."""


class _OutOfSpace(Exception):
    """The volume fell below its reserve while the export was running."""


class _Job:
    """The running job's counters and its two questions to the database: 'should I stop?' and
    'here is how far I am'. Both are throttled so that a layer of millions of rows does not turn
    into thousands of small transactions."""

    def __init__(self, job_id: str, pool: Any):
        self.id = job_id
        self.pool = pool
        self.layers_done = 0
        self.rows_written = 0
        self.files_written = 0
        self.warnings: list[str] = []
        self._last = 0.0

    def warn(self, message: str) -> None:
        log.warning("export_warning", job_id=self.id, message=message)
        self.warnings.append(message)

    async def checkpoint(self, *, force: bool = False, **extra: Any) -> None:
        """Record progress, then stop if asked to or if the disk is running out."""
        now = time.monotonic()
        if not force and now - self._last < _PROGRESS_EVERY_SECONDS:
            return
        self._last = now
        async with self.pool.connection() as conn:
            await svc.update_progress(
                conn, self.id, layers_done=self.layers_done, rows_written=self.rows_written,
                files_written=self.files_written, **extra,
            )
            if await svc.cancel_requested(conn, self.id):
                raise _Stopped()
        total, free = svc.volume_space()
        if free < svc.reserve_bytes(total):
            raise _OutOfSpace()


async def _ready_layers(conn: AsyncConnection) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(hosted layers and tables that are ready, hosted ones that are not). Views are neither: a
    view's rows are its source's rows."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT layer_id, display_name, status, geom_type FROM platform.layers "
            "WHERE layer_id ~ %s ORDER BY lower(coalesce(display_name, layer_id)), layer_id",
            (_HOSTED_ID_PATTERN,),
        )
        rows = await cur.fetchall()
    await conn.rollback()
    return [r for r in rows if r["status"] == "ready"], [r for r in rows if r["status"] != "ready"]


async def _still_ready(conn: AsyncConnection, layer_id: str) -> bool:
    """Whether the layer is still there and ready, read afresh."""
    await conn.rollback()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT 1 FROM platform.layers l JOIN information_schema.tables t "
                "  ON t.table_schema = 'assets' AND t.table_name = l.layer_id "
                "WHERE l.layer_id = %s AND l.status = 'ready'",
                (layer_id,),
            )
            return await cur.fetchone() is not None
    finally:
        await conn.rollback()


def _remove_unfinished(work: str, layer: dict[str, Any]) -> None:
    """Delete what was written of a layer that is being left out."""
    file_name = layer_file_name(layer["display_name"] or layer["layer_id"], layer["layer_id"])
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            os.remove(os.path.join(work, file_name + suffix))
        except FileNotFoundError:
            pass


async def _export_layer(conn: AsyncConnection, job: _Job, archive: ArchiveWriter, work: str,
                        layer: dict[str, Any]) -> dict[str, Any]:
    layer_id = layer["layer_id"]
    title = layer["display_name"] or layer_id
    file_name = layer_file_name(title, layer_id)
    dest = os.path.join(work, file_name)
    to_copy: list[tuple[str, str, int]] = []   # (path in the archive, key in the store, size on record)
    orphaned = 0
    rows_before = job.rows_written

    async def progress(rows_so_far: int) -> None:
        job.rows_written = rows_before + rows_so_far
        await job.checkpoint()

    async def attachments(c: AsyncConnection, writer, columns: list[str]) -> None:
        nonlocal orphaned
        table = sql.Identifier("assets", layer_id)
        fid = sql.SQL("t.objectid") if "objectid" in columns else sql.SQL("NULL::integer")
        async with c.cursor(name="talus_export_attachments", row_factory=dict_row) as cur:
            await cur.execute(
                sql.SQL(
                    "SELECT a.feature_id::text AS feature_id, {fid} AS feature_fid, a.object_key, a.filename, "
                    "  a.content_type, a.byte_size, a.created_at, a.captured_at, "
                    "  COALESCE(u.display_name, u.username, u.email) AS added_by "
                    "FROM media.attachments a JOIN {t} AS t ON t.id = a.feature_id "
                    "LEFT JOIN platform.users u ON u.id = a.created_by "
                    "WHERE a.layer_id = %s ORDER BY a.feature_id, a.created_at, a.id"
                ).format(fid=fid, t=table),
                (layer_id,),
            )
            current, position = None, 0
            while True:
                batch = await cur.fetchmany(BATCH_ROWS)
                if not batch:
                    break
                listed = []
                for r in batch:
                    position = position + 1 if r["feature_id"] == current else 1
                    current = r["feature_id"]
                    path = attachment_path(title, layer_id, r["feature_id"], position, r["filename"])
                    to_copy.append((path, r["object_key"], int(r["byte_size"])))
                    listed.append({
                        "feature_fid": r["feature_fid"], "feature_id": r["feature_id"], "file_name": r["filename"],
                        "path": path, "content_type": r["content_type"], "size_bytes": r["byte_size"],
                        "added_at": r["created_at"], "added_by": r["added_by"], "captured_at": r["captured_at"],
                    })
                await run_in_threadpool(writer.write_attachments, listed)
        async with c.cursor() as cur:
            await cur.execute(
                sql.SQL("SELECT count(*) FROM media.attachments a WHERE a.layer_id = %s "
                        "AND NOT EXISTS (SELECT 1 FROM {t} AS t WHERE t.id = a.feature_id)").format(t=table),
                (layer_id,),
            )
            orphaned = int((await cur.fetchone())[0])

    async def should_stop() -> bool:
        return False  # the stop request is read in progress(), which raises

    out = await export_layer(conn, layer_id, dest, should_stop=should_stop, on_progress=progress,
                             in_snapshot=attachments)
    assert out is not None  # should_stop never says yes; a stop arrives as an exception from progress()
    result, writer = out
    try:
        stats = await run_in_threadpool(writer.close)
    except BaseException:
        writer.abort()
        raise
    job.rows_written = rows_before + result.rows
    await run_in_threadpool(archive.add_file, f"layers/{file_name}", dest, compress=True, delete=True)

    copied, missing = 0, []
    for path, key, size in to_copy:
        try:
            entry = await run_in_threadpool(lambda: archive.add_stream(path, iter_object(key), compress=False))
        except MediaObjectMissing:
            missing.append(path)
            continue
        copied += 1
        job.files_written += 1
        if entry.size != size:
            job.warn(f"{title}: the file {path} is {entry.size} bytes; its record says {size}.")
        await job.checkpoint()

    if missing:
        job.warn(f"{title}: {len(missing)} attached file(s) are listed in the layer but their files were not found "
                 "in the server's storage, so they are not in the archive. The layer's entry in manifest.json "
                 "names each one under 'attachments_missing_files'.")
    if orphaned:
        job.warn(f"{title}: {orphaned} attachment record(s) belong to rows that no longer exist and were left out.")
    for key, count in stats.not_as_typed.items():
        job.warn(f"{title}: {count} value(s) of the field {key} did not fit its type and are kept as text "
                 f"in the column {stats.text_columns[key]}.")
    if stats.other_values:
        job.warn(f"{title}: {stats.other_values} row(s) hold a value under a name that is no field of the "
                 f"layer; these are kept in the column {stats.other_values_column}.")

    job.layers_done += 1
    return {
        "layer_id": layer_id, "title": title, "file": f"layers/{file_name}", "table": result.table,
        "rows": result.rows, "geometry": result.spatial, "as_of": result.snapshot_at.isoformat(),
        "attachments": copied, "attachments_missing": len(missing), "attachments_missing_files": missing,
        "values_kept_as_text": dict(stats.not_as_typed), "rows_with_other_values": stats.other_values,
        "renamed_columns": dict(stats.renamed_columns),
    }


async def _export_rasters(conn: AsyncConnection, job: _Job, archive: ArchiveWriter) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT id::text AS id, title, object_key, size_bytes FROM platform.rasters "
            "WHERE status = 'ready' ORDER BY lower(title), id"
        )
        rasters = await cur.fetchall()
    await conn.rollback()
    store = get_raster_storage()
    written = []
    for r in rasters:
        ext = r["object_key"].rsplit(".", 1)[-1].lower() if "." in r["object_key"] else "tif"
        path = f"rasters/{safe_name(r['title'], fallback='raster')}__{r['id']}.{ext if ext in ('tif', 'tiff') else 'tif'}"
        try:
            entry = await run_in_threadpool(
                lambda: archive.add_stream(path, store.iter_chunks(r["object_key"]), compress=False))
        except MediaObjectMissing:
            job.warn(f"Imagery {r['title']}: its file was not found in the server's storage.")
            continue
        job.files_written += 1
        written.append({"id": r["id"], "title": r["title"], "file": path, "bytes": entry.size})
        await job.checkpoint()
    return written


def _readme(made_at: datetime, layers: list[dict[str, Any]], rasters_included: bool, warnings: list[str]) -> str:
    lines = [
        "TALUS EXPORT",
        "",
        f"Made {made_at.strftime('%Y-%m-%d %H:%M UTC')} by Talus {settings.service_version}.",
        "",
        "This is a copy of the data in a Talus server, in files you can open without Talus.",
        "It cannot be restored into Talus. To recover a Talus server, use a backup.",
        "",
        "WHAT IS HERE",
        "",
        "layers/        One GeoPackage (.gpkg) for each layer and table, with every row. QGIS, ArcGIS Pro",
        "               and GDAL open these directly. Each field is its own column. A pick-list field",
        "               holds its code; the list of codes and their words is inside the same file.",
        "               If a layer has attachments, the table 'talus_attachments' in its file lists each",
        "               one against its row (feature_fid) with its path in this archive.",
        "attachments/   The attached photos and documents, in a folder for each layer and each row.",
        "web-maps/      Each web map's definition, as JSON. A record; no other software reads it.",
        "story-maps/, dashboards/, reports/",
        "               The same for each story map, dashboard and report, where the server has them.",
        "metadata/      Each item's metadata as ISO 19139 XML.",
        "lists/         items.csv (every item, its owner and whether it is public; its description where it has",
        "               one, and a layer's is in metadata/),",
        "               people.csv, groups.csv, group-members.csv, sharing.csv, pick-lists.csv.",
        "rasters/       Imagery, as stored." if rasters_included else
        "rasters/       Not included. Imagery is left out unless it is asked for when the export is started.",
        "manifest.json  Every file with its size and SHA-256, and every layer with its row count.",
        "",
        "WEB ADDRESSES",
        "",
        "An address a map or another item points at is written without anything after a '?' or '#'. A",
        "link inside text someone wrote there, or in an item's description or metadata, is left as",
        "written, except that the value of a part named as a key (such as 'token=' or 'apikey=') and a",
        "user name or password in the address are removed. The rows of a layer are written as they are.",
        "",
        "EACH LAYER IS A SNAPSHOT OF ITSELF",
        "",
        "Every layer's file shows that layer at one moment, given in manifest.json. Different layers",
        "were read at different moments during the export.",
        "",
        "WHAT IS NOT HERE",
        "",
        "Anything not named above is not in the archive. In particular:",
        "",
        "How a layer looks and works in Talus: its colours and symbols, its form, the rules, defaults and",
        "calculations on its fields, its links to related tables, and what may be edited in it. A web",
        "map's definition names its layers, with the filters, labels and pop-ups set on that map, and not",
        "each layer's own colours and symbols.",
        "",
        "The full address behind a refreshed layer or an outside service (lists/items.csv gives the kind of",
        "source and its host), and the schedules of refreshed layers and of reports.",
        "",
        "Passwords, access tokens, keys and stored connection details; the server's settings; the history",
        "of edits and of administrators' acts; server logs; backups; the basemap; field project files",
        "(they carry a working access token); field packs; reports already produced; and a layer view's",
        "rows (a view shows another layer, whose rows are here; lists/items.csv gives the view's columns,",
        "its filter and any table joined to it).",
        "",
        "THIS ARCHIVE HOLDS PERSONAL AND PRIVATE DATA",
        "",
        "It holds every layer, shared or not; the names and email addresses of every account; the name",
        "of the person who made or last changed each row; and every attached photo, which may carry",
        "where and when it was taken. Keep it as carefully as you keep the server itself.",
        "",
        f"LAYERS ({len(layers)})",
        "",
    ]
    lines += [f"  {l['rows']:>10,} rows   {l['file']}   {l['title']}" for l in layers]
    if warnings:
        lines += ["", "THINGS TO KNOW ABOUT THIS EXPORT", ""] + [f"  - {w}" for w in warnings]
    return "\r\n".join(lines) + "\r\n"


async def run_job(conn: AsyncConnection, job_row: dict[str, Any], pool: Any) -> None:
    """Drive one claimed job to an end state. Never raises: whatever happens is recorded on the job.
    `pool` is the api's connection pool (from `db.get_pool()`), used for the job's own row."""
    job = _Job(job_row["id"], pool)
    work = str(svc.work_dir(job.id))
    archive: ArchiveWriter | None = None
    made_at = datetime.now(timezone.utc)
    try:
        svc.make_job_dirs(job.id)
        archive = ArchiveWriter(str(svc.archive_path(job.id)))
        os.chmod(archive.path, 0o600)  # the archive is for the api's own account to read, and no other
        ready, not_ready = await _ready_layers(conn)
        for layer in not_ready:
            job.warn(f"{layer['display_name'] or layer['layer_id']} is not ready ({layer['status']}) and was left out.")
        await job.checkpoint(force=True, layers_total=len(ready))

        layers = []
        for layer in ready:
            rows_before = job.rows_written
            try:
                layers.append(await _export_layer(conn, job, archive, work, layer))
            except (LayerNotExportable, pg_errors.UndefinedTable):
                # The list of layers was read when the export started. One that has been deleted
                # since is left out and named; anything else wrong with a layer still fails the export.
                if await _still_ready(conn, layer["layer_id"]):
                    raise
                _remove_unfinished(work, layer)
                job.rows_written = rows_before
                job.warn(f"{layer['display_name'] or layer['layer_id']} was deleted while the export was "
                         "running and was left out.")
            await job.checkpoint(force=True)

        await lists.write_lists(conn, archive, job.warn)
        await job.checkpoint(force=True)

        rasters = await _export_rasters(conn, job, archive) if job_row["include_rasters"] else []

        await run_in_threadpool(
            archive.add_text, "README.txt", _readme(made_at, layers, bool(job_row["include_rasters"]), job.warnings))
        manifest = {
            "made_at": made_at.isoformat(), "talus_version": settings.service_version,
            "layers": layers, "rasters": rasters, "warnings": job.warnings,
            "files": [{"path": e.path, "bytes": e.size, "sha256": e.sha256} for e in archive.entries],
        }
        await run_in_threadpool(archive.add_text, "manifest.json", json.dumps(manifest, indent=1, default=str))
        await run_in_threadpool(archive.close)
        os.rmdir(work)
        size, digest = await run_in_threadpool(file_sha256, archive.path)
        name = f"talus-export-{made_at.strftime('%Y%m%d-%H%M')}.zip"
        async with pool.connection() as c:
            await svc.update_progress(c, job.id, layers_done=job.layers_done, rows_written=job.rows_written,
                                      files_written=job.files_written)
            # A request to stop can arrive after the last look at it, while the archive is being closed
            # and checksummed. The statement that would record a finished export refuses one that was
            # asked to stop, so a stop that was accepted is kept, and the older archive with it.
            if not await svc.finish_job(c, job.id, status="completed", archive_name=name, archive_bytes=size,
                                        archive_sha256=digest, warnings=job.warnings):
                raise _Stopped()
            await svc.superseded_by(c, job.id)
            await admin_audit.record(
                c, actor_id=job_row["created_by"], action="export.completed", target_type="export", target_id=job.id,
                detail={"layers": job.layers_done, "rows": job.rows_written, "files": job.files_written,
                        "bytes": size, "warnings": len(job.warnings)},
            )
        log.info("export_job_completed", job_id=job.id, layers=job.layers_done, rows=job.rows_written,
                 files=job.files_written, archive_bytes=size, warnings=len(job.warnings))
    except BaseException as exc:  # noqa: BLE001 - every ending is recorded, cancellation of the task included
        if archive is not None:
            archive.abort()
        svc.remove_job_files(job.id)
        if isinstance(exc, _Stopped):
            status, error = "canceled", None
        elif isinstance(exc, _OutOfSpace):
            status, error = "failed", "The server ran short of disk space while the export was being written."
        elif not isinstance(exc, Exception):  # the api is shutting down under a running job
            status, error = "failed", svc.INTERRUPTED
        else:
            status, error = "failed", (str(exc).splitlines() or [exc.__class__.__name__])[0]
            log.warning("export_job_failed", job_id=job.id, exc_info=True)
        try:
            await conn.rollback()
            async with pool.connection() as c:
                await svc.finish_job(c, job.id, status=status, error=error, warnings=job.warnings)
                await admin_audit.record(
                    c, actor_id=job_row["created_by"], action=f"export.{status}", target_type="export",
                    target_id=job.id, detail={"layers_done": job.layers_done, "rows": job.rows_written},
                )
        except Exception:  # noqa: BLE001 - the worker marks a job left 'running' as interrupted on its next tick
            log.warning("export_job_end_not_recorded", job_id=job.id, exc_info=True)
        if not isinstance(exc, Exception):  # the task itself was cancelled (shutdown): let that through
            raise
