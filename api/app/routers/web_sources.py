"""Scheduled web sources — a layer the server keeps up to date by fetching a public web address.

A publisher's doors (each person sees and uses only their own sources; another person's is "not found"):

  /web-sources/check              describe an address before making anything: the server fetches it
  /web-sources                    list (own) · create: a new layer, its source, and the first run
  /web-sources/{id}               read · detach (the layer stays, as an ordinary editable layer)
  /web-sources/{id}/schedule      when it refreshes: by hand, nightly at an hour, or every N minutes (60 at least)
  /web-sources/{id}/run           refresh now
  /web-source-runs/{id}           a run's progress · cancel

An administrator's doors:

  /admin/web-sources              every source in the organization, with its owner
  /admin/web-sources/settings     read · switch the whole feature on or off
  /admin/web-source-hosts         list · approve an inside host and port · remove an approval

A publisher may aim the server at a public address. Two things are an administrator's alone, and
the last two doors are the only way to change them: whether the feature runs at all, and which
hosts inside the organization's network may be fetched. An administrator may also detach any
source. Changes are written to the admin audit log.

A source's owner is the owner of its layer. When the layer changes hands the source goes with it,
paused, and the previous owner's doors answer "not found" from then on.

A refusal carries a stable `reason` and a sentence: 422 when the address can never be a source,
502 when the other server is at fault now, 409 for a conflict, 429 when asked too often, 403 or 503
when a schedule is asked for by someone whose role no longer allows it or cannot be confirmed. It
never repeats the other server's answer.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from psycopg import AsyncConnection
from pydantic import BaseModel, ConfigDict, ValidationError

from ..auth import _validated_claims, get_current_user
from ..authz import _has_admin_role, _has_publish_role
from ..db import get_db, get_owner_db
from ..deps import _require_admin
from ..models.user import User
from ..websource import access
from ..websource import service as svc

log = structlog.get_logger(__name__)
router = APIRouter(tags=["web-sources"])


async def _require_publisher(
    claims: dict[str, Any] | None = Depends(_validated_claims),
    user: User = Depends(get_current_user),
) -> User:
    """403 unless the caller is a publisher or an administrator: a web source makes a layer, the
    same class of act as creating one or importing into one."""
    if not _has_publish_role(claims):
        log.info("authz_rejected", capability="web_sources", reason="missing_publish_role", user_id=str(user.id))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not authorized to use web sources")
    return user


async def _is_admin(claims: dict[str, Any] | None = Depends(_validated_claims)) -> bool:
    return _has_admin_role(claims)


def _uuid_or_404(v: str, what: str) -> UUID:
    try:
        return UUID(v)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found") from None


def _refusal(exc: svc.WebSourceError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"reason": exc.reason, "message": str(exc)})


async def _own_source(conn: AsyncConnection, sid: str, user: User, *, or_admin: bool = False) -> dict[str, Any]:
    """The caller's own source, or 404. Another person's source is not disclosed."""
    source = await svc.get_source(conn, _uuid_or_404(sid, "web source"))
    if source is None or (source["ownerId"] != str(user.id) and not or_admin):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="web source not found")
    return source


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str


class WebSourceSettingsWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _http(exc: access.AccessError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"reason": exc.reason, "message": str(exc)})


@router.get("/admin/web-sources/settings", summary="Scheduled web sources: whether the feature is on (admin-only)")
async def get_web_source_settings(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    _admin: User = Depends(_require_admin),
) -> dict[str, Any]:
    return await access.read_settings(conn)


@router.put("/admin/web-sources/settings", summary="Switch scheduled web sources on or off (admin-only)")
async def put_web_source_settings(
    payload: WebSourceSettingsWrite,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_admin),
) -> dict[str, Any]:
    try:
        return await access.set_enabled(conn, payload.enabled, admin.id)
    except access.AccessError as exc:
        raise _http(exc) from None


@router.get("/admin/web-source-hosts", summary="Inside hosts approved as web sources (admin-only)")
async def list_web_source_hosts(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    _admin: User = Depends(_require_admin),
) -> list[dict[str, Any]]:
    return await access.list_hosts(conn)


@router.post("/admin/web-source-hosts", status_code=status.HTTP_201_CREATED,
             summary="Approve an inside host and port as a web source (admin-only)")
async def approve_web_source_host(
    payload: dict[str, Any] = Body(..., description="host, port, allowHttp, caPem, note"),
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_admin),
) -> dict[str, Any]:
    # Checked here, not by the framework: its refusal would send the whole body back, pasted
    # certificate included. This one names the field and the reason only.
    try:
        approval = access.HostApprovalWrite.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=[{"field": ".".join(str(part) for part in err["loc"]) or None,
                     "message": err["msg"].removeprefix("Value error, ")} for err in exc.errors(include_input=False)],
        ) from None
    try:
        return await access.approve_host(conn, approval, admin.id)
    except access.AccessError as exc:
        raise _http(exc) from None


@router.delete("/admin/web-source-hosts/{host_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Remove an approval; sources that need it are refused at their next run (admin-only)")
async def remove_web_source_host(
    host_id: str,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_admin),
) -> Response:
    try:
        hid = UUID(host_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval not found") from None
    if not await access.remove_host(conn, hid, admin.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------------------------
# A publisher's doors
# ---------------------------------------------------------------------------------------------
@router.post("/web-sources/check", summary="Describe a web address before making a source from it (publisher)")
async def check_web_source(
    payload: CheckRequest,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    try:
        return await svc.check(conn, payload.url, user.id)
    except svc.WebSourceError as exc:
        raise _refusal(exc) from None


@router.get("/web-sources", summary="Your web sources, and whether the feature is on (publisher)")
async def list_web_sources(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    return {"enabled": await access.is_enabled(conn), "sources": await svc.list_sources(conn, user.id)}


@router.post("/web-sources", status_code=status.HTTP_201_CREATED,
             summary="Make a layer from a web address and start its first refresh (publisher)")
async def create_web_source(
    payload: svc.SourceCreate,
    conn: AsyncConnection = Depends(get_owner_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    try:
        return await svc.create_source(conn, payload, user)
    except svc.WebSourceError as exc:
        raise _refusal(exc) from None


@router.get("/web-sources/{source_id}", summary="One of your web sources (publisher)")
async def get_web_source(
    source_id: str,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    return await _own_source(conn, source_id, user)


@router.delete("/web-sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Detach a web source; the layer stays as an ordinary editable layer (owner, or an administrator)")
async def delete_web_source(
    source_id: str,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
    is_admin: bool = Depends(_is_admin),
) -> Response:
    source = await _own_source(conn, source_id, user, or_admin=is_admin)
    try:
        gone = await svc.delete_source(conn, UUID(source["id"]), user.id, as_admin=is_admin)
    except svc.WebSourceError as exc:
        raise _refusal(exc) from None
    if not gone:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="web source not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/web-sources/{source_id}/schedule",
            summary="Set when one of your web sources refreshes: by hand, nightly at an hour, or every N minutes, 60 at least (publisher)")
async def set_web_source_schedule(
    source_id: str,
    payload: svc.SourceSchedule,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    source = await _own_source(conn, source_id, user)
    try:
        out = await svc.set_schedule(conn, UUID(source["id"]), payload, user.id)
    except svc.WebSourceError as exc:
        raise _refusal(exc) from None
    if out is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="web source not found")
    return out


@router.post("/web-sources/{source_id}/run", status_code=status.HTTP_202_ACCEPTED,
             summary="Refresh one of your web sources now (publisher)")
async def run_web_source(
    source_id: str,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    source = await _own_source(conn, source_id, user)
    try:
        return await svc.enqueue_run(conn, UUID(source["id"]), user.id)
    except svc.RunConflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail={"reason": "already_running", "message": "this source is already being refreshed"}) from None
    except svc.WebSourceError as exc:
        raise _refusal(exc) from None


async def _own_run(conn: AsyncConnection, run_id: str, user: User) -> UUID:
    rid = _uuid_or_404(run_id, "run")
    if await svc.run_owner(conn, rid) != str(user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
    return rid


@router.get("/web-source-runs/{run_id}", summary="A refresh's progress (publisher, own sources)")
async def get_web_source_run(
    run_id: str,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    run = await svc.get_run(conn, await _own_run(conn, run_id, user))
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
    return run


@router.post("/web-source-runs/{run_id}/cancel", summary="Stop a refresh; nothing it did is kept (publisher, own sources)")
async def cancel_web_source_run(
    run_id: str,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    run = await svc.cancel_run(conn, await _own_run(conn, run_id, user), user.id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail={"reason": "not_running", "message": "that refresh has already ended"})
    return run


@router.get("/admin/web-sources", summary="Every web source in the organization, with its owner (admin-only)")
async def list_all_web_sources(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    _admin: User = Depends(_require_admin),
) -> list[dict[str, Any]]:
    return await svc.list_sources(conn, None)
