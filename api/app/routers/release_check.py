"""Admin → the release check: read what it found, and switch it on or off. Administrators only.

The check itself is in app/release_check.py. These two doors are the only way to see or change it.
Turning it on or off is a governance act and goes to the admin audit log; "Not now" only postpones a
question and is not audited.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import structlog
from fastapi import APIRouter, Depends
from psycopg import AsyncConnection
from pydantic import BaseModel, ConfigDict, model_validator

from .. import admin_audit, release_check
from ..db import get_db
from ..deps import _require_admin
from ..maintenance import run_job_once_locked
from ..models.user import User

log = structlog.get_logger(__name__)

router = APIRouter(tags=["admin"])


class ReleaseCheckStatus(BaseModel):
    enabled: bool
    installed: str                   # the release this server is ("dev" for a development build)
    checkable: bool                  # false for a development build or a pre-release: nothing to compare
    askToEnable: bool                # show administrators the one-time "Turn on release notices?" card
    attemptedAt: str | None
    succeededAt: str | None
    latest: str | None
    latestPublishedAt: str | None
    updateAvailable: bool
    security: bool                   # the newer release's notes say it fixes a security issue
    releaseNotesUrl: str | None      # built from a fixed address and the checked tag, never from the answer
    upgradeUrl: str | None


class ReleaseCheckUpdate(BaseModel):
    """Exactly one of: switch it on or off, or answer the question with "Not now"."""
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    notNow: bool | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "ReleaseCheckUpdate":
        if (self.enabled is None) == (self.notNow is None) or self.notNow is False:
            raise ValueError('send either {"enabled": true|false} or {"notNow": true}')
        return self


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


async def _status(conn: AsyncConnection) -> ReleaseCheckStatus:
    s = await release_check.read_state(conn)
    installed = release_check.installed_version()
    checkable = release_check.can_check()
    newer = s.enabled and release_check.is_newer(s.latest_tag, installed)
    return ReleaseCheckStatus(
        enabled=s.enabled,
        installed=installed,
        checkable=checkable,
        askToEnable=checkable and not s.enabled and s.decided_at is None and s.not_now_version != installed,
        attemptedAt=_iso(s.attempted_at),
        succeededAt=_iso(s.succeeded_at),
        latest=s.latest_tag if s.enabled else None,
        latestPublishedAt=_iso(s.latest_published_at) if s.enabled else None,
        updateAvailable=newer,
        security=newer and s.latest_security,
        releaseNotesUrl=release_check.release_notes_url(s.latest_tag) if newer else None,
        upgradeUrl=release_check.upgrade_runbook_url(s.latest_tag) if newer else None,
    )


@router.get(
    "/admin/release-check",
    response_model=ReleaseCheckStatus,
    summary="The release check: whether a newer Talus release exists (admin-only)",
)
async def get_release_check(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_admin),
) -> ReleaseCheckStatus:
    return await _status(conn)


@router.put(
    "/admin/release-check",
    response_model=ReleaseCheckStatus,
    summary="Switch the release check on or off, or answer its question with Not now (admin-only)",
)
async def update_release_check(
    payload: ReleaseCheckUpdate,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    admin: User = Depends(_require_admin),
) -> ReleaseCheckStatus:
    if payload.notNow:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE platform.release_check SET not_now_version = %s, updated_by = %s, updated_at = now() "
                "WHERE id = true",
                (release_check.installed_version()[:64], admin.id),
            )
        await conn.commit()
        log.info("release_check_not_now", actor=str(admin.id))
        return await _status(conn)

    before = await release_check.read_state(conn)
    turn_on = bool(payload.enabled)
    async with conn.cursor() as cur:
        if turn_on:
            await cur.execute(
                "UPDATE platform.release_check SET enabled = true, decided_at = now(), "
                "updated_by = %s, updated_at = now() WHERE id = true",
                (admin.id,),
            )
        else:
            # Off forgets what was found, so a stale "newer release" can never show later.
            await cur.execute(
                "UPDATE platform.release_check SET enabled = false, decided_at = now(), "
                "latest_tag = NULL, latest_published_at = NULL, latest_security = false, "
                "updated_by = %s, updated_at = now() WHERE id = true",
                (admin.id,),
            )
    await conn.commit()

    if before.enabled != turn_on:
        action = "release_check_enabled" if turn_on else "release_check_disabled"
        log.info(action, actor=str(admin.id))
        await admin_audit.record(conn, actor_id=admin.id, action=action, target_type="release_check",
                                 detail={"enabled": turn_on})

    # Switching on runs one check at once, so the administrator sees straight away whether the server can
    # reach GitHub. Only on the change from off to on, and not again within a minute of the last attempt.
    recent = before.attempted_at is not None and (
        datetime.now(timezone.utc) - before.attempted_at
        < timedelta(seconds=release_check.IMMEDIATE_CHECK_MIN_GAP_SECONDS))
    if turn_on and not before.enabled and release_check.can_check() and not recent:
        await run_job_once_locked(release_check.job())

    return await _status(conn)
