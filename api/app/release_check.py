"""The release check: tell administrators when a newer Talus release exists.

Off until an administrator turns it on (platform.release_check, V119). While on, the server asks GitHub
once a day for the latest Talus release. Security fixes go to the latest release only, so an install
on an old release needs some way to learn that a fix is waiting; this is that way, for administrators
who want it.

What it may and may not do, and why each rule is here:

- **Where it asks is fixed in this file.** Not a setting, not taken from a response, and redirects are not
  followed, so nobody can point this client at another host. An operator's standard proxy settings
  (HTTPS_PROXY, a custom certificate bundle) are honoured, so a server behind a proxy can still check;
  the host asked is the same either way.
- **It sends nothing about the installation.** No version, no name, no identifier, no cookie, no token:
  one GET with fixed headers. GitHub requires a User-Agent, so it says "Talus" and nothing more.
- **The answer is untrusted.** A size cap, a timeout on each read and a deadline on the whole check,
  JSON only, a tag that must match vMAJOR.MINOR.PATCH,
  and the notes are only searched for one exact heading. Nothing from the answer is shown as markup, and
  the links an administrator sees are built here from fixed addresses and the checked tag.
- **A failure changes nothing.** The last good answer is kept with its time, one log line is written,
  and nothing else in Talus depends on this.
- **While off, nothing is built.** The scheduler adds the job only when the switch is on, and the HTTP
  client exists only inside a running check.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime

import httpx
import structlog
from psycopg import AsyncConnection

from .config import settings

log = structlog.get_logger(__name__)

# The one address this client ever contacts.
RELEASES_LATEST_URL = "https://api.github.com/repos/TalusGIS/talus/releases/latest"

# The links an administrator is shown are these fixed addresses plus a tag that passed _TAG_RE.
_RELEASE_PAGE_BASE = "https://github.com/TalusGIS/talus/releases/tag/"
_REPO_BLOB_BASE = "https://github.com/TalusGIS/talus/blob/"
_UPGRADE_RUNBOOK_PATH = "/docs/upgrade-runbook.md"

_REQUEST_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "Talus",
}
_TIMEOUT_SECONDS = 10.0
# The whole check, start to finish. The per-read timeout above does not bound an answer that trickles in
# a few bytes at a time, and the check runs while the scheduler holds its lock (backups wait behind it).
_DEADLINE_SECONDS = 30.0
_MAX_RESPONSE_BYTES = 1_000_000

# Release notes carry this heading, alone on its line, when the release fixes a security issue.
SECURITY_HEADING = "### Security"

# A release (and an installed version we are willing to compare) is vMAJOR.MINOR.PATCH and nothing else:
# a development build ("dev") and a pre-release never take part.
# Matched with fullmatch: "$" alone would accept a trailing newline. ASCII digits only.
_TAG_RE = re.compile(r"v([0-9]{1,4})\.([0-9]{1,4})\.([0-9]{1,4})")

JOB_NAME = "release_check"
CHECK_INTERVAL_SECONDS = 86_400
# Switching the check on runs one check at once; switching it off and on again faster than this does not.
IMMEDIATE_CHECK_MIN_GAP_SECONDS = 60


class ReleaseCheckError(Exception):
    """GitHub was not reached, or its answer was not one we accept. The message is a short reason, safe
    to log; it never carries the response body."""


@dataclass(frozen=True)
class LatestRelease:
    tag: str
    published_at: datetime | None
    security: bool


def parse_version(value: str | None) -> tuple[int, int, int] | None:
    """(major, minor, patch) for a vMAJOR.MINOR.PATCH string; None for anything else."""
    if not isinstance(value, str):
        return None
    m = _TAG_RE.fullmatch(value)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def installed_version() -> str:
    return settings.service_version


def can_check() -> bool:
    """Only a release build takes part: a development build or a pre-release has nothing to compare."""
    return parse_version(installed_version()) is not None


def is_newer(latest_tag: str | None, installed: str | None) -> bool:
    latest, mine = parse_version(latest_tag), parse_version(installed)
    return latest is not None and mine is not None and latest > mine


def release_notes_url(tag: str) -> str | None:
    return _RELEASE_PAGE_BASE + tag if parse_version(tag) else None


def upgrade_runbook_url(tag: str) -> str | None:
    return _REPO_BLOB_BASE + tag + _UPGRADE_RUNBOOK_PATH if parse_version(tag) else None


def _has_security_heading(body: object) -> bool:
    if not isinstance(body, str):
        return False
    return any(line.strip() == SECURITY_HEADING for line in body.splitlines())


def parse_release(raw: bytes) -> LatestRelease:
    """Read GitHub's answer. Accepts only what the notice needs, and only in the expected shape."""
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:  # RecursionError: absurdly deep nesting
        raise ReleaseCheckError("answer is not JSON") from exc
    if not isinstance(data, dict):
        raise ReleaseCheckError("answer is not an object")
    if data.get("draft") is True or data.get("prerelease") is True:
        raise ReleaseCheckError("answer is a draft or pre-release")
    tag = data.get("tag_name")
    if parse_version(tag) is None:
        raise ReleaseCheckError("tag is not vMAJOR.MINOR.PATCH")
    published: datetime | None = None
    raw_published = data.get("published_at")
    if isinstance(raw_published, str):
        try:
            published = datetime.fromisoformat(raw_published.replace("Z", "+00:00"))
        except ValueError:
            published = None
        if published is not None and published.tzinfo is None:
            published = None
    return LatestRelease(tag=tag, published_at=published, security=_has_security_heading(data.get("body")))


async def fetch_latest(transport: httpx.AsyncBaseTransport | None = None) -> LatestRelease:
    """One GET to the fixed address, within the deadline. `transport` is for tests only."""
    try:
        async with asyncio.timeout(_DEADLINE_SECONDS):
            return await _fetch_latest(transport)
    except TimeoutError as exc:
        raise ReleaseCheckError("GitHub did not answer within the deadline") from exc


async def _fetch_latest(transport: httpx.AsyncBaseTransport | None) -> LatestRelease:
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(_TIMEOUT_SECONDS),
            follow_redirects=False,
            headers=_REQUEST_HEADERS,
            transport=transport,
        ) as client:
            async with client.stream("GET", RELEASES_LATEST_URL) as resp:
                if resp.status_code != 200:
                    raise ReleaseCheckError(f"GitHub answered {resp.status_code}")
                buf = bytearray()
                async for chunk in resp.aiter_bytes():
                    buf += chunk
                    if len(buf) > _MAX_RESPONSE_BYTES:
                        raise ReleaseCheckError("answer is larger than the cap")
    except httpx.HTTPError as exc:
        raise ReleaseCheckError(f"GitHub not reached ({type(exc).__name__})") from exc
    return parse_release(bytes(buf))


# ---- The stored state ---------------------------------------------------------------------------

_STATE_COLUMNS = (
    "enabled, decided_at, not_now_version, attempted_at, succeeded_at, "
    "latest_tag, latest_published_at, latest_security"
)


@dataclass(frozen=True)
class ReleaseCheckState:
    enabled: bool
    decided_at: datetime | None
    not_now_version: str | None
    attempted_at: datetime | None
    succeeded_at: datetime | None
    latest_tag: str | None
    latest_published_at: datetime | None
    latest_security: bool


async def read_state(conn: AsyncConnection) -> ReleaseCheckState:
    async with conn.cursor() as cur:
        await cur.execute(f"SELECT {_STATE_COLUMNS} FROM platform.release_check WHERE id = true")
        row = await cur.fetchone()
    if row is None:  # the migration seeds the row; treat its absence as "off, never asked"
        return ReleaseCheckState(False, None, None, None, None, None, None, False)
    return ReleaseCheckState(*row)


async def is_enabled(conn: AsyncConnection) -> bool:
    return (await read_state(conn)).enabled


async def _record_attempt(conn: AsyncConnection, latest: LatestRelease | None) -> None:
    async with conn.cursor() as cur:
        if latest is None:
            await cur.execute(
                "UPDATE platform.release_check SET attempted_at = now() WHERE id = true")
        else:
            # Only while still switched on: if an administrator switched it off during the check, the
            # off-write has already forgotten what was found, and this must not put it back.
            await cur.execute(
                "UPDATE platform.release_check SET attempted_at = now(), succeeded_at = now(), "
                "latest_tag = %s, latest_published_at = %s, latest_security = %s WHERE id = true AND enabled",
                (latest.tag, latest.published_at, latest.security),
            )
    await conn.commit()


async def run_check(conn: AsyncConnection, transport: httpx.AsyncBaseTransport | None = None):
    """The scheduler job. Never raises for GitHub's sake: a failure is recorded as an attempt and one log
    line, and the job still counts as run, so an unreachable GitHub is asked again tomorrow, not hourly."""
    from .maintenance import MaintenanceResult  # maintenance imports this module

    if not can_check() or not await is_enabled(conn):
        return MaintenanceResult(detail="not checked: switched off, or not a release build")
    try:
        latest = await fetch_latest(transport)
    except Exception as exc:  # noqa: BLE001 — any failure here waits for tomorrow, never the next hour
        reason = str(exc) if isinstance(exc, ReleaseCheckError) else f"unexpected {type(exc).__name__}"
        await _record_attempt(conn, None)
        log.warning("release_check_failed", reason=reason)
        return MaintenanceResult(detail=f"not reached: {reason}")
    await _record_attempt(conn, latest)
    newer = is_newer(latest.tag, installed_version())
    log.info("release_check_ok", latest=latest.tag, newer=newer, security=latest.security)
    return MaintenanceResult(items_affected=1 if newer else 0,
                             detail=f"latest {latest.tag}" + (" (newer)" if newer else ""))


def job():
    from .maintenance import MaintenanceJob

    return MaintenanceJob(JOB_NAME, CHECK_INTERVAL_SECONDS, run_check)
