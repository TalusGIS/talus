"""Admin -> Export everything: one archive of every layer, table and attachment, in files that open
without Talus.

  GET    /admin/export-jobs                      the current export, what one would need, and the room there is
  POST   /admin/export-jobs                      start one (202). 409 while one is pending or running;
                                                 507 when the volume would not keep its reserve
  POST   /admin/export-jobs/{job_id}/cancel      stop a pending or running one
  DELETE /admin/export-jobs/{job_id}             remove a finished one's archive now
  GET    /admin/export-jobs/{job_id}/download    the archive, to a signed-in administrator
  POST   /admin/export-jobs/{job_id}/download-link   a link that works once, for a minute
  GET    /export-download/{ticket}               the archive, to whoever holds that link

Who. Every /admin route here needs the administrator role, read from the sign-in token itself, so it
refuses even when the authorization service is down; and it needs a person. A service account is
refused whatever role it has been given: this is the one door that hands out everything, and it
should take a named person to open it.

Why there is a link at all. The portal signs its requests with a token in a header, which a plain
link cannot carry, so a signed-in download has to pass through the page's memory first. That is fine
for a few megabytes and impossible for an archive of many gigabytes. The link lets the browser save
the file the ordinary way. It is made only for a signed-in administrator, is 32 random bytes, works
once, stops working after a minute, and names no job, so it cannot be pointed at another archive.
Only its hash is stored. A wrong, used or expired link gets the same plain 404.

What is never taken from a request: a path. The file sent is the one in the folder named by the
job's own id.

Each act is written to the administrator audit log: started, cancel asked, deleted, and every
download, by which administrator and by which of the two ways.
"""
from __future__ import annotations

from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse
from psycopg import AsyncConnection
from pydantic import BaseModel

from .. import admin_audit
from ..config import settings
from ..db import get_db
from ..deps import _require_admin
from ..exportall import service as svc
from ..item_ids import path_id
from ..models.user import User

log = structlog.get_logger(__name__)
router = APIRouter(tags=["export"])

_NOT_FOUND = "export not found"
_ARCHIVE_GONE = "the archive is no longer on the server; start a new export"
# Declared last on each route, so a caller who is not an administrator is refused before anything
# is said about an id.
export_job_id = path_id("job_id", _NOT_FOUND)


async def _require_export_admin(user: User = Depends(_require_admin)) -> User:
    """An administrator, and a person."""
    if user.principal_type != "human":
        log.info("authz_rejected", capability="export", reason="not_a_person", user_id=str(user.id))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="not authorized: an export must be started by a person")
    return user


class StartExport(BaseModel):
    includeRasters: bool = False


def _job_out(job: dict[str, Any] | None) -> dict[str, Any] | None:
    if job is None:
        return None
    return {
        "id": job["id"], "status": job["status"], "includeRasters": job["include_rasters"],
        "cancelRequested": job["cancel_requested"], "estimateBytes": job["estimate_bytes"],
        "layersTotal": job["layers_total"], "layersDone": job["layers_done"],
        "rowsWritten": job["rows_written"], "filesWritten": job["files_written"],
        "archiveName": job["archive_name"], "archiveBytes": job["archive_bytes"],
        "archiveSha256": job["archive_sha256"], "warnings": job["warnings"], "error": job["error"],
        "createdBy": job["created_by"], "createdAt": job["created_at"], "startedAt": job["started_at"],
        "finishedAt": job["finished_at"], "expiresAt": job["expires_at"], "removedAt": job["removed_at"],
        "removedBecause": job["removed_because"], "downloadCount": job["download_count"],
        "lastDownloadedAt": job["last_downloaded_at"],
    }


@router.get("/admin/export-jobs", summary="The current export of everything, and what one would need (admin)")
async def get_export(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    _admin: User = Depends(_require_export_admin),
) -> dict[str, Any]:
    job = await svc.latest_job(conn)
    # When the newest export was canceled or failed and an older archive is still on the server,
    # `job` is the one with the archive and this says what became of the newer attempt.
    newest = await svc.newest_job(conn)
    last_attempt = newest if newest and job and newest["id"] != job["id"] else None
    estimate = await svc.estimate_bytes(conn, include_rasters=False)
    total, free = svc.volume_space()
    return {
        "job": _job_out(job),
        "lastAttempt": _job_out(last_attempt),
        "estimate": {
            "layersBytes": estimate["layers"], "layerCount": estimate["layer_count"],
            "attachmentsBytes": estimate["attachments"], "attachmentCount": estimate["attachment_count"],
            "rastersBytes": estimate["rasters"], "rasterCount": estimate["raster_count"],
        },
        "volume": {"totalBytes": total, "freeBytes": free, "reserveBytes": svc.reserve_bytes(total)},
        "retentionDays": settings.export_retention_days,
    }


@router.post("/admin/export-jobs", status_code=status.HTTP_202_ACCEPTED,
             summary="Start an export of everything (admin)")
async def start_export(
    body: StartExport,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_export_admin),
) -> dict[str, Any]:
    try:
        job = await svc.create_job(conn, actor=admin.id, include_rasters=body.includeRasters)
    except svc.ExportAlreadyRunning:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="an export is already waiting or running") from None
    except svc.NotEnoughSpace as short:
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=(f"not enough free space on the server: this export needs {short.needed} bytes free "
                    f"and {short.free} are free"),
        ) from None
    await admin_audit.record(
        conn, actor_id=admin.id, action="export.started", target_type="export", target_id=job["id"],
        detail={"include_rasters": job["include_rasters"], "estimate_bytes": job["estimate_bytes"]},
    )
    log.info("export_requested", job_id=job["id"], user_id=str(admin.id), include_rasters=job["include_rasters"])
    return {"job": _job_out(job)}


@router.post("/admin/export-jobs/{job_id}/cancel", summary="Stop a waiting or running export (admin)")
async def cancel_export(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_export_admin),
    job_id: str = Depends(export_job_id),
) -> dict[str, Any]:
    job = await svc.request_cancel(conn, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    await admin_audit.record(conn, actor_id=admin.id, action="export.cancel_requested",
                             target_type="export", target_id=job_id, detail={"status": job["status"]})
    return {"job": _job_out(job)}


@router.delete("/admin/export-jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Remove a finished export's archive now (admin)")
async def delete_export(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_export_admin),
    job_id: str = Depends(export_job_id),
) -> Response:
    if not await svc.remove_archive(conn, job_id, "deleted"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    await admin_audit.record(conn, actor_id=admin.id, action="export.deleted",
                             target_type="export", target_id=job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _archive_response(job_id: str, archive_name: str | None) -> FileResponse:
    """The archive of `job_id`, from the folder its id names. no-store: nothing between the server
    and the person should keep a copy of everything."""
    path = svc.archive_path(job_id)
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    return FileResponse(
        path, media_type="application/zip", filename=archive_name or "talus-export.zip",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/admin/export-jobs/{job_id}/download", summary="Download an export's archive (admin)")
async def download_export(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_export_admin),
    job_id: str = Depends(export_job_id),
) -> FileResponse:
    job = await svc.get_job(conn, job_id)
    if job is None or job["status"] != "completed":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    response = _archive_response(job_id, job["archive_name"])
    await svc.note_download(conn, job_id)
    await admin_audit.record(conn, actor_id=admin.id, action="export.downloaded", target_type="export",
                             target_id=job_id, detail={"by": "signed-in request", "bytes": job["archive_bytes"]})
    return response


@router.post("/admin/export-jobs/{job_id}/download-link",
             summary="A link to an export's archive that works once, for a minute (admin)")
async def export_download_link(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_export_admin),
    job_id: str = Depends(export_job_id),
) -> dict[str, Any]:
    ticket = await svc.mint_ticket(conn, job_id, actor=admin.id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    # Said here, where the page can show it. The link is opened by the browser itself, and a refusal
    # there would replace the page. A server restored from a backup has the job and not its archive.
    if not svc.archive_path(job_id).is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_ARCHIVE_GONE)
    return {"path": f"/export-download/{ticket}", "expiresInSeconds": svc.TICKET_SECONDS}


@router.get("/export-download/{ticket}", summary="Download an export's archive with a one-use link")
async def download_export_by_link(ticket: str, conn: AsyncConnection = Depends(get_db, scope="function")) -> FileResponse:
    """No sign-in on this request: the link is the proof, and it was handed only to a signed-in
    administrator a minute ago at most. Anything else gets the same 404."""
    found = await svc.redeem_ticket(conn, ticket)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    response = _archive_response(found["id"], found["archive_name"])
    await svc.note_download(conn, found["id"])
    await admin_audit.record(conn, actor_id=found["minted_by"], action="export.downloaded", target_type="export",
                             target_id=found["id"], detail={"by": "one-use link", "bytes": found["archive_bytes"]})
    return response
