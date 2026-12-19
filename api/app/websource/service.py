"""Web sources: check an address, make a layer from it, and refresh that layer.

A source belongs to the person who set it (a publisher). Its layer is an ordinary layer, private to
that person until they share it, and read-only in Talus while the source is attached: a refresh
writes it directly, and the database refuses to turn editing on (see the migration).

A refresh is one transaction. It reads the whole source, compares each feature with what it copied
last time by a key and a content hash, and writes only what changed, was added or went away. If
anything goes wrong (the address is refused, the source is unreachable or too large, it answers
with nothing, a field changed) the transaction is rolled back, the layer keeps its last good copy
and the source is marked stale with one plain line saying why. It never half-applies.

The identity a refresh writes under is the source's owner. A run is never started for an owner who
is disabled or removed, and never while the feature is switched off.

A source refreshes by hand, nightly at an hour, or every so many minutes (60 at least; the database
holds that floor too). The owner's standing is the source's standing: when the owner is disabled or
loses the publisher role the source is paused, and when the layer changes hands the source stays on
the layer, paused, and belongs to the new owner. Paused means by hand only, with the reason shown;
nothing resumes by itself.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import re
import time
import zoneinfo
from collections import deque
from typing import Any, AsyncIterator, Literal
from uuid import UUID, uuid4

import structlog
from psycopg import AsyncConnection, sql
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import admin_audit, netfetch
from ..config import settings
from ..sqlsource.service import PullSchedule, lifecycle_reason, next_run_at, owner_is_active
from . import access, reader
from .reader import SourceInfo, SourceProblem

log = structlog.get_logger(__name__)

ERROR_SAMPLE_MAX = 50
_GEOJSON_CHUNK = 2000
_NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")

# Why a fetch did not happen or failed. The first set is about the address itself and will not
# change by trying again; everything else is the other server, now.
_ADDRESS_REASONS = frozenset({
    "bad_url", "bad_scheme", "bad_port", "bad_host", "address_denied", "inside_not_approved", "scheme_not_https",
    "redirect_inside", "redirect_downgrade", "too_many_redirects", "bad_redirect", "bad_certificate",
})


class WebSourceError(Exception):
    """A refusal or failure with a stable `reason`, a sentence safe to show the person, and the
    HTTP status a door answers with."""

    def __init__(self, status: int, reason: str, message: str):
        super().__init__(message)
        self.status = status
        self.reason = reason


class RunConflict(Exception):
    """A run is already waiting or running for this source."""


def as_error(exc: Exception) -> WebSourceError:
    """A fetch refusal or a reading problem, as the door's answer: 422 when the address can never
    be a source, 502 when the other server is at fault now."""
    if isinstance(exc, netfetch.FetchError):
        return WebSourceError(422 if exc.reason in _ADDRESS_REASONS else 502, exc.reason, str(exc))
    if isinstance(exc, SourceProblem):
        return WebSourceError(502 if exc.upstream else 422, exc.reason, str(exc))
    raise exc


def limits() -> netfetch.Limits:
    return netfetch.Limits(connect_timeout_s=settings.web_source_connect_timeout_seconds,
                           total_timeout_s=settings.web_source_request_timeout_seconds,
                           max_redirects=settings.web_source_max_redirects)


def _document_bytes() -> int:
    return settings.web_source_max_document_mb * 1024 * 1024


def _page_bytes() -> int:
    return settings.web_source_max_page_mb * 1024 * 1024


# ---------------------------------------------------------------------------------------------
# Check an address
# ---------------------------------------------------------------------------------------------
_checks: dict[str, deque[float]] = {}
# A check, and the description a create starts with, are fetches made while a person waits and
# while their request holds a database connection. Only a few run at once; the rest are told to
# try again, so slow addresses cannot use up the connections every other request needs.
DOOR_FETCHES_AT_ONCE = 2
_door_fetches = 0


class _DoorFetch:
    """One of the few door fetches allowed at a time. Refuses, without waiting, when all are in use."""

    async def __aenter__(self) -> None:
        global _door_fetches
        if _door_fetches >= DOOR_FETCHES_AT_ONCE:
            raise WebSourceError(429, "busy", "other addresses are being checked right now; try again in a moment")
        _door_fetches += 1

    async def __aexit__(self, *exc: object) -> bool:
        global _door_fetches
        _door_fetches -= 1
        return False


def _allow_check(user_id: str, now: float | None = None) -> bool:
    """A person may check a handful of addresses a minute. Each check is a fetch by the server."""
    now = time.monotonic() if now is None else now
    recent = _checks.setdefault(user_id, deque())
    while recent and now - recent[0] > 60.0:
        recent.popleft()
    if len(recent) >= settings.web_source_checks_per_minute:
        return False
    recent.append(now)
    if len(_checks) > 10_000:           # people who checked once, long ago
        for key in [k for k, v in _checks.items() if not v or now - v[-1] > 60.0]:
            _checks.pop(key, None)
    return True


async def describe(fetcher: reader.Fetcher, url: str) -> tuple[SourceInfo, list[Any] | None]:
    """Fetch and describe the address. For GeoJSON the features come back too (the document has
    been read whole). Raises `FetchError` or `SourceProblem`."""
    target = netfetch.parse_url(url)
    named = netfetch.credential_param(target)
    if named is not None:
        raise SourceProblem("credential_in_address",
                            f"the address carries what looks like a key or a token ('{named}'); a source is public and holds no credential")
    if reader.kind_of(target) == "arcgis-feature":
        return await reader.arcgis_info(fetcher, target), None
    features = reader.geojson_features(await fetcher.json(target.url, _document_bytes()), target.host)
    return reader.describe_geojson(features, target), features


def _info_dict(info: SourceInfo) -> dict[str, Any]:
    return {
        "kind": info.kind, "url": info.url, "host": info.host, "title": info.title, "geometryType": info.family,
        "featureCount": info.total,
        "overLimit": info.total is not None and info.total > settings.web_source_max_features,
        "maxFeatures": settings.web_source_max_features,
        "fields": [{"name": p["name"], "dataType": p["dataType"], "numericSubtype": p["numericSubtype"]} for p in info.fields],
        "skippedFields": info.skipped, "keyKind": info.key_kind, "keyField": info.key_field,
    }


async def check(conn: AsyncConnection, url: str, actor: UUID, *, transport: Any = None) -> dict[str, Any]:
    if not await access.is_enabled(conn):
        raise WebSourceError(409, "switched_off", "scheduled web sources are switched off")
    if not _allow_check(str(actor)):
        raise WebSourceError(429, "too_many_checks", "too many addresses checked in the last minute; wait a moment")
    fetcher = reader.Fetcher(access.policy(conn), limits(), transport)
    try:
        async with _DoorFetch():
            info, _features = await describe(fetcher, url)
    except (netfetch.FetchError, SourceProblem) as exc:
        log.info("web_source_check_refused", reason=exc.reason, actor=str(actor))
        raise as_error(exc) from None
    log.info("web_source_checked", host=info.host, kind=info.kind, features=info.total, actor=str(actor))
    return _info_dict(info)


# ---------------------------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------------------------
_SOURCE_COLS = (
    "s.id, s.target_layer_id, l.display_name, s.kind, s.url, s.host, s.port, s.fields, s.key_kind, s.key_field, "
    "s.can_be_empty, s.timezone, s.schedule_kind, s.schedule_hour, s.schedule_minutes, s.next_run_at, s.stale_since, "
    "s.last_success_at, s.last_error, s.owner_id, u.display_name, s.created_at")
_SOURCE_FROM = ("FROM platform.web_sources s JOIN platform.layers l ON l.layer_id = s.target_layer_id "
                "JOIN platform.users u ON u.id = s.owner_id ")
_RUN_COLS = ("id, source_id, status, trigger, total_rows, processed_rows, inserted_rows, updated_rows, deleted_rows, "
             "unchanged_rows, failed_rows, error_sample, error, bytes_fetched, pages_fetched, created_by, created_at, "
             "started_at, finished_at")


def _iso(v: Any) -> str | None:
    return v.isoformat() if v else None


def _run_dict(r: tuple) -> dict[str, Any]:
    return {
        "id": str(r[0]), "sourceId": str(r[1]), "status": r[2], "trigger": r[3], "totalRows": r[4], "processedRows": r[5],
        "insertedRows": r[6], "updatedRows": r[7], "deletedRows": r[8], "unchangedRows": r[9], "failedRows": r[10],
        "errorSample": r[11] or [], "error": r[12], "bytesFetched": int(r[13] or 0), "pagesFetched": int(r[14] or 0),
        "createdBy": str(r[15]), "createdAt": _iso(r[16]), "startedAt": _iso(r[17]), "finishedAt": _iso(r[18]),
    }


def _source_dict(r: tuple, last_run: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "id": str(r[0]), "targetLayerId": r[1], "targetLayerName": r[2], "kind": r[3], "url": r[4], "host": r[5],
        "port": r[6], "fieldCount": len(r[7] or []), "keyKind": r[8], "keyField": r[9], "canBeEmpty": bool(r[10]),
        "schedule": {"kind": r[12], "hour": r[13], "minutes": r[14], "timezone": r[11]}, "nextRunAt": _iso(r[15]),
        # Whether the source's zone is more than the clock its hour is on: a GeoJSON time with no zone of
        # its own is read in it, so changing it changes values. An ArcGIS time is a count from a fixed moment.
        "timesReadInZone": r[3] == "geojson" and any(f.get("dataType") == "datetime" for f in r[7] or []),
        "staleSince": _iso(r[16]), "lastSuccessAt": _iso(r[17]), "lastError": r[18],
        "paused": bool(r[18] and r[18].startswith(PAUSED)),
        "ownerId": str(r[19]), "ownerName": r[20], "createdAt": _iso(r[21]), "lastRun": last_run,
    }


async def _last_run(conn: AsyncConnection, source_id: str) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(f"SELECT {_RUN_COLS} FROM platform.web_source_runs WHERE source_id = %s "
                          "ORDER BY created_at DESC LIMIT 1", (source_id,))
        r = await cur.fetchone()
    return _run_dict(r) if r else None


async def list_sources(conn: AsyncConnection, owner: UUID | str | None) -> list[dict[str, Any]]:
    """The caller's own sources, or every source (owner=None, the administrator's overview)."""
    async with conn.cursor() as cur:
        if owner is None:
            await cur.execute(f"SELECT {_SOURCE_COLS} {_SOURCE_FROM} ORDER BY l.display_name, s.created_at")
        else:
            await cur.execute(f"SELECT {_SOURCE_COLS} {_SOURCE_FROM} WHERE s.owner_id = %s ORDER BY l.display_name, s.created_at",
                              (str(owner),))
        rows = await cur.fetchall()
    return [_source_dict(r, await _last_run(conn, str(r[0]))) for r in rows]


async def get_source(conn: AsyncConnection, sid: UUID) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(f"SELECT {_SOURCE_COLS} {_SOURCE_FROM} WHERE s.id = %s", (str(sid),))
        r = await cur.fetchone()
    return _source_dict(r, await _last_run(conn, str(r[0]))) if r else None


async def get_run(conn: AsyncConnection, rid: UUID) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(f"SELECT {_RUN_COLS} FROM platform.web_source_runs WHERE id = %s", (str(rid),))
        r = await cur.fetchone()
    return _run_dict(r) if r else None


async def run_owner(conn: AsyncConnection, rid: UUID) -> str | None:
    """Whose source a run belongs to, or None when there is no such run."""
    async with conn.cursor() as cur:
        await cur.execute("SELECT s.owner_id FROM platform.web_source_runs r JOIN platform.web_sources s ON s.id = r.source_id "
                          "WHERE r.id = %s", (str(rid),))
        r = await cur.fetchone()
    return str(r[0]) if r else None


# ---------------------------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------------------------
# A source paused by something that happened to its owner or its layer carries a reason that starts
# with this. A failed refresh never does, so the two can be told apart and shown differently.
PAUSED = "paused: "
_ZONE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}$")


class SourceSchedule(BaseModel):
    """When a source refreshes by itself: never (`manual`, by hand only), `nightly` at an hour of the
    day in a named time zone, or every `minutes`, 60 at least. The time zone is kept with the source
    and is only asked for when it changes."""
    model_config = ConfigDict(extra="forbid")

    kind: Literal["manual", "nightly", "interval"] = "manual"
    hour: int | None = Field(default=None, ge=0, le=23)
    minutes: int | None = Field(default=None, ge=60, le=60 * 24 * 31)
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if len(v) > 64 or not _ZONE_RE.fullmatch(v):
            raise ValueError("a time zone name such as America/Chicago is required")
        try:
            zoneinfo.ZoneInfo(v)
        except Exception:  # noqa: BLE001 — any way of not being a zone is the same refusal
            raise ValueError("unknown time zone") from None
        return v

    def normalised(self) -> "SourceSchedule":
        if self.kind == "nightly":
            return SourceSchedule(kind="nightly", hour=2 if self.hour is None else self.hour, timezone=self.timezone)
        if self.kind == "interval":
            return SourceSchedule(kind="interval", minutes=self.minutes or 60, timezone=self.timezone)
        return SourceSchedule(kind="manual", timezone=self.timezone)


def next_fire(kind: str, hour: int | None, minutes: int | None, zone_name: str,
              now: _dt.datetime | None = None) -> _dt.datetime | None:
    """When a schedule next fires after `now`; None for by hand only. A zone name the server no
    longer knows is read as UTC, so a schedule never stops firing over it."""
    try:
        zone: _dt.tzinfo = zoneinfo.ZoneInfo(zone_name)
    except Exception:  # noqa: BLE001
        zone = _dt.timezone.utc
    return next_run_at(PullSchedule(kind=kind, hour=hour, minutes=minutes), zone, now)


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str                       # the new layer's name
    url: str
    fields: list[str] | None = None        # source field names to copy; None = every field that can be
    keyField: str | None = None            # GeoJSON only: a property that identifies a feature
    canBeEmpty: bool = False
    schedule: SourceSchedule | None = None  # left out = by hand only: nothing is fetched on a clock nobody chose

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = (v or "").strip()
        if not _NAME_RE.match(v):
            raise ValueError("a name of 1 to 80 characters is required")
        return v

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = (v or "").strip()
        if not v or len(v) > netfetch.MAX_URL_LEN:
            raise ValueError("an address is required")
        return v

    @field_validator("fields")
    @classmethod
    def _fields(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and (not v or len(v) > reader.MAX_FIELDS or any(not isinstance(n, str) or not n or len(n) > 128 for n in v)):
            raise ValueError(f"name between 1 and {reader.MAX_FIELDS} fields, or leave fields out to copy them all")
        return v


def plan_fields(info: SourceInfo, chosen: list[str] | None, key_field: str | None,
                features: list[Any] | None) -> tuple[list[dict[str, Any]], str, str | None]:
    """The fields to copy and how a row is recognised between runs -> (plan, key kind, key field).
    An ArcGIS layer's key is its own id field, which is always copied. A GeoJSON key is one the
    person names, and it must be present and different on every feature of the document as read."""
    available = {p["name"]: p for p in info.fields}
    if chosen is not None:
        unknown = [n for n in chosen if n not in available]
        if unknown:
            raise SourceProblem("field_missing", f"the source has no field named {', '.join(unknown[:10])}")
    keep = set(available) if chosen is None else set(chosen)
    key_kind, key = info.key_kind, info.key_field
    if info.kind == "arcgis-feature":
        if key_field is not None:
            raise SourceProblem("key_not_allowed", "an ArcGIS layer is matched by its own id field; do not name a key")
        keep.add(key)                       # type: ignore[arg-type]
    elif key_field is not None:
        if key_field not in available:
            raise SourceProblem("field_missing", f"the source has no field named {key_field}")
        seen: set[str] = set()
        for f in features or []:
            props = f.get("properties") if isinstance(f, dict) and isinstance(f.get("properties"), dict) else {}
            value = props.get(key_field)
            if value is None or isinstance(value, (dict, list)) or str(value) in seen:
                raise SourceProblem("key_not_unique", f"'{key_field}' is missing or repeated in the source, so it cannot identify a feature")
            seen.add(str(value))
        keep.add(key_field)
        key_kind, key = "field", key_field
    plan: list[dict[str, Any]] = []
    has_notes = False
    for p in info.fields:
        if p["name"] not in keep:
            continue
        if p["name"].lower() == "notes":
            # One field named notes fills the row's own notes; a second spelling of it has nowhere to go.
            if has_notes:
                if p["name"] == key:
                    raise SourceProblem("key_not_allowed", f"'{p['name']}' cannot identify a feature")
                continue
            has_notes = True
            plan.append(dict(p, isNotes=True))
        else:
            plan.append(dict(p))
    if not plan:
        raise SourceProblem("no_fields", "choose at least one field to copy")
    return plan, key_kind, key


async def create_source(conn: AsyncConnection, body: SourceCreate, actor_user: Any, *, transport: Any = None) -> dict[str, Any]:
    """Describe the address first (nothing is made for an address that cannot be a source), then:
    a new layer owned by the person, its fields, every edit flag off, the source row, and the
    first run. `conn` is an owner-pool connection (making a layer is runtime DDL)."""
    from ..import_jobs_service import _draft
    from ..routers.layer_fields import _run_field_import
    from ..routers.publisher import _create_spatial_layer

    actor = actor_user.id
    if not await access.is_enabled(conn):
        raise WebSourceError(409, "switched_off", "scheduled web sources are switched off")
    if body.schedule is not None and body.schedule.kind != "manual":
        # A clock asked for at creation is the same standing permission as one set later.
        try:
            allowed = await _may_keep_a_source(actor)
        except Exception:  # noqa: BLE001
            raise WebSourceError(503, "role_unconfirmed", "your role could not be confirmed; try again in a moment") from None
        if not allowed:
            raise WebSourceError(403, "not_a_publisher", "your account may no longer keep a web source")
    if not _allow_check(str(actor)):
        raise WebSourceError(429, "too_many_checks", "too many addresses checked in the last minute; wait a moment")
    async with conn.cursor() as cur:
        await cur.execute("SELECT count(*) FROM platform.web_sources")
        (n,) = await cur.fetchone()
    if int(n) >= settings.web_source_max_sources:
        raise WebSourceError(409, "too_many_sources",
                             f"this organization already has {settings.web_source_max_sources} web sources, the limit")
    fetcher = reader.Fetcher(access.policy(conn), limits(), transport)
    try:
        async with _DoorFetch():
            info, features = await describe(fetcher, body.url)
        if info.total is not None and info.total > settings.web_source_max_features:
            raise SourceProblem("too_many_features",
                                f"the source has {info.total} features, above the limit of {settings.web_source_max_features}")
        plan, key_kind, key_field = plan_fields(info, body.fields, body.keyField, features)
    except (netfetch.FetchError, SourceProblem) as exc:
        raise as_error(exc) from None
    del features                        # a large document is not kept while the layer is made

    # Try every field before anything is made. A field the layer cannot hold (a name it reserves,
    # two names that become the same key) is left out when the person asked for "every field", and
    # fails the request when they named it or when it is the key.
    fields = [p for p in plan if not p.get("isNotes")]
    drafts = [_draft(p["name"], p["dataType"], set(), p["numericSubtype"]) for p in fields]
    probe = (await _run_field_import(conn, "__web_source_probe__", drafts, False, str(actor)))["rows"]
    if len(probe) != len(drafts):
        raise WebSourceError(422, "fields_not_created", "the source's fields could not be checked")
    left_out: list[str] = []
    for p, draft, verdict in zip(fields, drafts, probe):
        if verdict.get("status") in ("ok", "renamed"):
            p["fieldKey"] = draft["field_key"]
            continue
        if body.fields is not None or p["name"] == key_field:
            raise WebSourceError(422, "fields_not_created",
                                 f"the field '{p['name']}' cannot be created ({verdict.get('reason') or verdict.get('status')})")
        left_out.append(p["name"])
    plan = [p for p in plan if p.get("isNotes") or "fieldKey" in p]
    drafts = [d for p, d in zip(fields, drafts) if "fieldKey" in p]
    if not plan:
        raise WebSourceError(422, "fields_not_created", "none of the source's fields can be created")

    created = await _create_spatial_layer(conn, label=body.name, color=None, working_srid=4326, native=False,
                                          geom_type=info.family, actor=actor)
    layer_id = str(created["layer_id"])
    try:
        if drafts:
            await _run_field_import(conn, layer_id, drafts, True, str(actor))
        async with conn.cursor() as cur:
            await cur.execute("SELECT field_key FROM platform.layer_fields WHERE layer_id = %s", (layer_id,))
            have = {r[0] for r in await cur.fetchall()}
        missing = [p["name"] for p in plan if not p.get("isNotes") and p["fieldKey"] not in have]
        if missing:
            raise WebSourceError(422, "fields_not_created", f"these fields could not be created: {', '.join(missing[:10])}")
        async with conn.cursor() as cur:
            # Every edit flag off and the source attached, in one transaction: the database refuses a
            # source on an editable layer, and refuses editing on a layer with a source.
            await cur.execute("UPDATE platform.layers SET editing_enabled = false, edit_add = false, edit_attributes = false, "
                              "edit_geometry = false, edit_delete = false WHERE layer_id = %s", (layer_id,))
            sch = (body.schedule or SourceSchedule()).normalised()
            zone_name = sch.timezone or "UTC"
            await cur.execute(
                "INSERT INTO platform.web_sources (target_layer_id, kind, url, host, port, fields, key_kind, key_field, "
                "can_be_empty, owner_id, created_by, timezone, schedule_kind, schedule_hour, schedule_minutes, next_run_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (layer_id, info.kind, info.url, info.host, info.port, Jsonb(plan), key_kind, key_field, body.canBeEmpty, actor, actor,
                 zone_name, sch.kind, sch.hour, sch.minutes, next_fire(sch.kind, sch.hour, sch.minutes, zone_name)))
            (source_id,) = await cur.fetchone()
        await conn.commit()
    except Exception as exc:
        # The layer exists and its source does not. It is the person's own, empty, ordinary layer:
        # say so by name, so it is not a mystery in their catalog.
        try:
            await conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        log.warning("web_source_create_left_layer", layer_id=layer_id, error=type(exc).__name__)
        detail = str(exc) if isinstance(exc, WebSourceError) else "the source could not be attached"
        raise WebSourceError(422 if isinstance(exc, WebSourceError) else 500, "source_not_attached",
                             f"{detail}. A layer named '{body.name}' was made and is empty; delete it from the catalog") from None
    await admin_audit.record(conn, actor_id=actor, action="web_source.created", target_type="web_source",
                             target_id=str(source_id), detail={"host": info.host, "kind": info.kind, "layer": layer_id,
                                                               "fields": len(plan), "key": key_kind, "schedule": sch.kind})
    log.info("web_source_created", source_id=str(source_id), layer_id=layer_id, host=info.host, kind=info.kind,
             fields=len(plan), left_out=len(left_out), actor=str(actor))
    # The layer and its source exist from here on, whatever happens to the first refresh. If it
    # cannot be started (the feature was switched off in this instant), the answer still says the
    # source was made, with no run; the owner starts one by hand.
    try:
        run: dict[str, Any] | None = await enqueue_run(conn, source_id, actor, first=True)
    except (WebSourceError, RunConflict):
        run = None
    source = await get_source(conn, source_id)
    assert source is not None
    source["lastRun"] = run
    source["fieldsLeftOut"] = left_out
    return source


async def delete_source(conn: AsyncConnection, sid: UUID, actor: UUID | str, *, as_admin: bool = False) -> bool:
    """Detach: a run in flight is stopped, the source row goes (the database then allows editing
    again), and the layer becomes an ordinary editable layer holding its last good copy. A run that
    is still letting go of the layer makes this answer "try again", not wait. Each statement names
    the owner again (unless an administrator is detaching), so a request from someone the source
    stopped belonging to while it was on its way does nothing. Returns False when there is no such
    source for this person."""
    source = await get_source(conn, sid)
    if source is None:
        return False
    mine = "(owner_id = %s OR %s)"
    async with conn.cursor() as cur:
        await cur.execute(_STOP_RUNS + f"(SELECT id FROM platform.web_sources WHERE id = %s AND {mine})",
                          (str(sid), str(actor), as_admin))
    await conn.commit()
    try:
        async with conn.cursor() as cur:
            await cur.execute("SET LOCAL lock_timeout = '5s'")
            await cur.execute(f"DELETE FROM platform.web_sources WHERE id = %s AND {mine} RETURNING target_layer_id",
                              (str(sid), str(actor), as_admin))
            gone = await cur.fetchone()
            if gone is None:
                await conn.rollback()
                return False
            await cur.execute("UPDATE platform.layers SET editing_enabled = true, edit_add = true, edit_attributes = true, "
                              "edit_geometry = true, edit_delete = true WHERE layer_id = %s", (gone[0],))
        await conn.commit()
    except pg_errors.LockNotAvailable:
        await conn.rollback()
        raise WebSourceError(409, "busy", "a refresh of this source is still stopping; try again in a moment") from None
    await admin_audit.record(conn, actor_id=actor, action="web_source.detached", target_type="web_source", target_id=str(sid),
                             detail={"layer": source["targetLayerId"], "host": source["host"], "owner": source["ownerId"]})
    log.info("web_source_detached", source_id=str(sid), layer_id=source["targetLayerId"], actor=str(actor))
    return True


async def _may_keep_a_source(user_id: UUID | str) -> bool:
    """Whether this person holds, at this moment, a role that may keep a web source. Read from the
    identity provider and not from a token, which goes on saying what was true when it was issued."""
    from .. import keycloak_admin
    from ..sqlsource.service import role_may_run_pulls

    return any(role_may_run_pulls(r) for r in await keycloak_admin.user_realm_roles(str(user_id)))


async def set_schedule(conn: AsyncConnection, sid: UUID, schedule: SourceSchedule, actor: UUID | str) -> dict[str, Any] | None:
    """The owner sets when the source refreshes. Going back to by hand is always allowed. A clock is
    a standing permission to fetch as that person, so it is refused while the feature is off, for a
    person who does not hold the role at this moment, and for a source that was paused or changed
    hands while the request was on its way: everything is read again with the source's row held.
    Setting a clock is also how a paused source is resumed; the pause note is cleared, and if the
    source was failing before it was paused, that is what it says again. Returns None when the
    source is not this person's."""
    sch = schedule.normalised()
    clock = sch.kind != "manual"
    changed_before: Any = None
    if clock:
        if not await access.is_enabled(conn):
            await conn.rollback()
            raise WebSourceError(409, "switched_off", "scheduled web sources are switched off")
        async with conn.cursor() as cur:
            await cur.execute("SELECT updated_at FROM platform.web_sources WHERE id = %s", (str(sid),))
            seen = await cur.fetchone()
        await conn.rollback()           # nothing is held while the identity provider is asked
        if seen is None:
            return None
        changed_before = seen[0]
        try:
            allowed = await _may_keep_a_source(actor)
        except Exception:  # noqa: BLE001 — not knowing is a reason not to start a clock
            raise WebSourceError(503, "role_unconfirmed", "your role could not be confirmed; try again in a moment") from None
        if not allowed:
            raise WebSourceError(403, "not_a_publisher", "your account may no longer keep a web source")
    try:
        async with conn.cursor() as cur:
            await cur.execute("SET LOCAL lock_timeout = '5s'")
            # The lock a change of schedule needs, and no stronger: a refresh under way holds the
            # row against deletion only, and must not make this wait for it.
            await cur.execute("SELECT timezone, owner_id, last_error, now(), updated_at FROM platform.web_sources WHERE id = %s "
                              "FOR NO KEY UPDATE", (str(sid),))
            row = await cur.fetchone()
            if row is None or str(row[1]) != str(actor):
                await conn.rollback()
                return None
            zone_name, note, db_now = sch.timezone or row[0], row[2], row[3]
            paused = bool(note and note.startswith(PAUSED))
            stale_sql, new_note = "stale_since", note
            if clock:
                # Every pause marks the row as changed, so two pauses that read the same are still two.
                if paused and row[4] != changed_before:
                    await conn.rollback()
                    raise WebSourceError(409, "paused_meanwhile", "this source was paused a moment ago; look at why before setting a schedule")
                if not await owner_is_active(conn, actor):
                    await conn.rollback()
                    return None
                if paused:
                    # What the source said before the pause note replaced it: its last refresh that
                    # ran to an end either worked or failed.
                    await cur.execute("SELECT status, error FROM platform.web_source_runs WHERE source_id = %s "
                                      "AND status IN ('completed', 'failed') ORDER BY created_at DESC LIMIT 1", (str(sid),))
                    last = await cur.fetchone()
                    if last is not None and last[0] == "failed":
                        new_note = (last[1] or "the last refresh failed")[:300]
                    else:
                        stale_sql, new_note = "NULL", None
            nxt = next_fire(sch.kind, sch.hour, sch.minutes, zone_name, db_now)
            await cur.execute(
                "UPDATE platform.web_sources SET timezone = %s, schedule_kind = %s, schedule_hour = %s, schedule_minutes = %s, "
                f"next_run_at = %s, stale_since = {stale_sql}, last_error = %s, updated_at = now() WHERE id = %s AND owner_id = %s",
                (zone_name, sch.kind, sch.hour, sch.minutes, nxt, new_note, str(sid), str(actor)))
        await conn.commit()
    except pg_errors.LockNotAvailable:
        await conn.rollback()
        raise WebSourceError(409, "busy", "this source is being changed; try again in a moment") from None
    await admin_audit.record(conn, actor_id=actor, action="web_source.schedule_set", target_type="web_source", target_id=str(sid),
                             detail={"kind": sch.kind, "hour": sch.hour, "minutes": sch.minutes, "timezone": zone_name,
                                     "nextRunAt": _iso(nxt), "resumed": bool(clock and paused)})
    log.info("web_source_schedule_set", source_id=str(sid), kind=sch.kind, actor=str(actor))
    return await get_source(conn, sid)


# ---------------------------------------------------------------------------------------------
# Runs: ask for one, claim one, cancel one
# ---------------------------------------------------------------------------------------------
async def enqueue_run(conn: AsyncConnection, sid: UUID, actor: UUID, *, first: bool = False) -> dict[str, Any]:
    """A run a person asked for. Refused while the feature is off, while a run is already live,
    and for a short while after the last run ended, so "refresh now" cannot become a stream of
    requests at someone else's server."""
    if not await access.is_enabled(conn):
        raise WebSourceError(409, "switched_off", "scheduled web sources are switched off")
    async with conn.cursor() as cur:
        if not first:
            await cur.execute("SELECT EXTRACT(EPOCH FROM (now() - max(finished_at))) FROM platform.web_source_runs "
                              "WHERE source_id = %s AND finished_at IS NOT NULL", (str(sid),))
            (since,) = await cur.fetchone()
            wait = settings.web_source_run_cooldown_seconds - float(since) if since is not None else 0.0
            if wait > 0:
                await conn.rollback()
                raise WebSourceError(429, "too_soon", f"this source was refreshed a moment ago; try again in {int(wait // 60) + 1} minutes")
        try:
            await cur.execute(f"INSERT INTO platform.web_source_runs (source_id, created_by) VALUES (%s, %s) RETURNING {_RUN_COLS}",
                              (str(sid), actor))
        except pg_errors.UniqueViolation:
            await conn.rollback()
            raise RunConflict() from None
        r = await cur.fetchone()
    await conn.commit()
    run = _run_dict(r)
    await admin_audit.record(conn, actor_id=actor, action="web_source.run_requested", target_type="web_source",
                             target_id=str(sid), detail={"run": run["id"]})
    return run


DUE_AT_ONCE = 50
SCHEDULED_RUNS_APART_MINUTES = 59


async def enqueue_due(conn: AsyncConnection) -> int:
    """The scheduler's half of a tick: each source whose time has come gets one run under its owner,
    and its next time is set. Nothing is started while the feature is off, or for an owner who is
    disabled or removed (read from the accounts table, so it holds even if a door forgot to pause
    the source). A source that is already being refreshed is not given a second run to follow it,
    and neither is one whose last scheduled run began less than an hour ago, however its schedule
    was changed since: the turn is spent, so the other server is never asked by the clock more
    often than once an hour. Times are the database's, the same clock that says a source is due.
    Returns how many runs were started."""
    if not await access.is_enabled(conn):
        await conn.rollback()
        return 0
    started = 0
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT s.id, s.owner_id, s.schedule_kind, s.schedule_hour, s.schedule_minutes, s.timezone, now(), "
            "  EXISTS (SELECT 1 FROM platform.web_source_runs r WHERE r.source_id = s.id AND r.status IN ('pending', 'running')), "
            "  EXISTS (SELECT 1 FROM platform.web_source_runs r WHERE r.source_id = s.id AND r.trigger = 'schedule' "
            "          AND r.created_at > now() - make_interval(mins => %s)) "
            "FROM platform.web_sources s JOIN platform.users u ON u.id = s.owner_id "
            "WHERE s.schedule_kind <> 'manual' AND s.next_run_at IS NOT NULL AND s.next_run_at <= now() "
            "  AND u.disabled_at IS NULL AND u.removed_at IS NULL "
            "ORDER BY s.next_run_at LIMIT %s FOR NO KEY UPDATE OF s SKIP LOCKED", (SCHEDULED_RUNS_APART_MINUTES, DUE_AT_ONCE))
        due = await cur.fetchall()
        for sid, owner, kind, hour, minutes, zone_name, db_now, live, recent in due:
            if not live and not recent:
                # One live run for a source is the database's rule; a run that slipped in since the
                # read above makes this insert do nothing.
                await cur.execute("INSERT INTO platform.web_source_runs (source_id, created_by, trigger) VALUES (%s, %s, 'schedule') "
                                  "ON CONFLICT DO NOTHING", (sid, owner))
                started += cur.rowcount or 0
            await cur.execute("UPDATE platform.web_sources SET next_run_at = %s WHERE id = %s",
                              (next_fire(kind, hour, minutes, zone_name, db_now), sid))
    await conn.commit()
    if started:
        log.info("web_source_scheduled_runs_started", count=started)
    return started


async def cancel_run(conn: AsyncConnection, rid: UUID, actor: UUID | str) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(f"UPDATE platform.web_source_runs SET status = 'canceled', finished_at = now(), updated_at = now() "
                          f"WHERE id = %s AND status IN ('pending', 'running') "
                          f"AND source_id IN (SELECT id FROM platform.web_sources WHERE owner_id = %s) RETURNING {_RUN_COLS}",
                          (str(rid), str(actor)))
        r = await cur.fetchone()
    await conn.commit()
    return _run_dict(r) if r else None


async def fail_orphans(conn: AsyncConnection) -> int:
    """A run found 'running' before anything is claimed was left by a process that died (one worker
    holds the lock). Its transaction died with it, so the layer is as it was. It is failed, not
    started again: a run that brought the server down must not do so on every restart."""
    line = "the server stopped during this run; the layer was not changed"
    async with conn.cursor() as cur:
        await cur.execute("UPDATE platform.web_source_runs SET status = 'failed', error = %s, finished_at = now(), updated_at = now() "
                          "WHERE status = 'running' RETURNING source_id", (line,))
        sources = [r[0] for r in await cur.fetchall()]
        if sources:
            await cur.execute("UPDATE platform.web_sources SET stale_since = COALESCE(stale_since, now()), last_error = %s, "
                              "updated_at = now() WHERE id = ANY(%s)", (line, sources))
    await conn.commit()
    if sources:
        log.warning("web_source_orphan_runs_failed", count=len(sources))
    return len(sources)


async def claim_next_run(conn: AsyncConnection) -> dict[str, Any] | None:
    """The oldest waiting run, now running."""
    async with conn.cursor() as cur:
        await cur.execute(
            f"UPDATE platform.web_source_runs SET status = 'running', started_at = now(), updated_at = now() "
            f"WHERE id = (SELECT id FROM platform.web_source_runs WHERE status = 'pending' ORDER BY created_at LIMIT 1) "
            # Asked again of the row itself: a run stopped in the instant it was picked stays stopped.
            f"AND status = 'pending' RETURNING {_RUN_COLS}")
        r = await cur.fetchone()
    await conn.commit()
    return _run_dict(r) if r else None


async def _mark_failed(conn: AsyncConnection, run_id: str, reason: str, fetcher: reader.Fetcher | None = None) -> None:
    """The run fails, the layer is untouched, and the source turns stale: the first failure sets
    when, every failure sets why. Only a run that is still running is failed: one a person stopped,
    or one that completed, is left as it is, and the source with it."""
    line = (reason.splitlines() or ["failed"])[0][:300]
    async with conn.cursor() as cur:
        await cur.execute("UPDATE platform.web_source_runs SET status = 'failed', error = %s, bytes_fetched = %s, pages_fetched = %s, "
                          "finished_at = now(), updated_at = now() WHERE id = %s AND status = 'running' RETURNING source_id",
                          (line, fetcher.wire_bytes if fetcher else 0, fetcher.requests if fetcher else 0, run_id))
        row = await cur.fetchone()
        if row is not None:
            await cur.execute("UPDATE platform.web_sources SET stale_since = COALESCE(stale_since, now()), last_error = %s, "
                              "updated_at = now() WHERE id = %s", (line, row[0]))
    await conn.commit()


# ---------------------------------------------------------------------------------------------
# What happens to a source when something happens to its owner or its layer. The doors that disable
# a person, change a role or move a layer call these; each writes on the caller's connection,
# commits, then audits. A paused source keeps its layer and its last good copy.
# ---------------------------------------------------------------------------------------------
LIFECYCLE_AUDIT_ACTION = "web_source.paused_by_lifecycle"
_PAUSE = ("schedule_kind = 'manual', schedule_hour = NULL, schedule_minutes = NULL, next_run_at = NULL, "
          "stale_since = COALESCE(stale_since, now()), last_error = %s, updated_at = now()")


_STOP_RUNS = ("UPDATE platform.web_source_runs SET status = 'canceled', finished_at = now(), updated_at = now() "
              "WHERE status IN ('pending', 'running') AND source_id IN ")


async def _stop_again(conn: AsyncConnection, source_ids: list[str]) -> int:
    """A run that was started in the instant between stopping the runs and pausing the source. The
    pause is already saved; if this cannot be done the pause stands, and a run that slipped through
    is turned away when it starts (it was asked for by someone who is no longer the owner, or its
    owner is no longer allowed one)."""
    try:
        async with conn.cursor() as cur:
            await cur.execute(_STOP_RUNS + "(SELECT unnest(%s::uuid[]))", (source_ids,))
            n = cur.rowcount or 0
        await conn.commit()
        return n
    except Exception:  # noqa: BLE001
        await conn.rollback()
        log.warning("web_source_second_stop_failed", exc_info=True)
        return 0


async def pause_owner_sources(conn: AsyncConnection, owner_id: UUID | str, *, event: str, actor: UUID | str,
                              role: str | None = None, at_run_start: bool = False) -> list[str]:
    """The owner was disabled, or lost the role that lets a person keep a source: every source of
    theirs goes to by hand only with the reason, and a refresh under way is stopped. Being enabled
    or promoted again resumes nothing; the owner sets the schedule again. Runs are stopped before
    the sources are paused, the order every other writer takes the two in. Returns the source ids."""
    reason = PAUSED + lifecycle_reason(event, role=role)
    try:
        async with conn.cursor() as cur:
            await cur.execute(_STOP_RUNS + "(SELECT id FROM platform.web_sources WHERE owner_id = %s)", (str(owner_id),))
            stopped = cur.rowcount or 0
            await cur.execute(f"UPDATE platform.web_sources SET {_PAUSE} WHERE owner_id = %s RETURNING id::text, target_layer_id, host",
                              (reason, str(owner_id)))
            rows = await cur.fetchall()
        await conn.commit()
    except Exception:
        await conn.rollback()           # the caller's connection is left usable whatever went wrong
        raise
    if rows:
        stopped += await _stop_again(conn, [r[0] for r in rows])
    for sid, layer_id, host in rows:
        await admin_audit.record(conn, actor_id=actor, action=LIFECYCLE_AUDIT_ACTION, target_type="web_source", target_id=sid,
                                 detail={"event": event, "owner": str(owner_id), "layer": layer_id, "host": host, "role": role,
                                         "foundAtRunStart": at_run_start})
    if rows:
        log.info("web_sources_paused_by_lifecycle", lifecycle_event=event, owner=str(owner_id), sources=len(rows),
                 stopped_runs=stopped, actor=str(actor))
    return [r[0] for r in rows]


async def follow_layer_owner(conn: AsyncConnection, layer_id: str, *, actor: UUID | str, previous_owner: str | None,
                             new_owner: str, at_run_start: bool = False) -> str | None:
    """The layer changed hands. Its source stays attached and now belongs to the new owner, paused:
    by hand only, with the reason, and a refresh under way is stopped, since it was running as the
    previous owner. The new owner sets a schedule or refreshes it, and runs go under them from then
    on. Returns the source id, or None when the layer has no source or already belongs to them."""
    day = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    reason = f"{PAUSED}the layer changed owner on {day}"
    try:
        async with conn.cursor() as cur:
            await cur.execute(_STOP_RUNS + "(SELECT id FROM platform.web_sources WHERE target_layer_id = %s AND owner_id <> %s)",
                              (layer_id, str(new_owner)))
            stopped = cur.rowcount or 0
            await cur.execute(f"UPDATE platform.web_sources SET owner_id = %s, {_PAUSE} WHERE target_layer_id = %s AND owner_id <> %s "
                              "RETURNING id::text, host", (str(new_owner), reason, layer_id, str(new_owner)))
            row = await cur.fetchone()
        await conn.commit()
    except Exception:
        await conn.rollback()
        raise
    if row is None:
        return None
    stopped += await _stop_again(conn, [row[0]])
    sid, host = row
    await admin_audit.record(conn, actor_id=actor, action=LIFECYCLE_AUDIT_ACTION, target_type="web_source", target_id=sid,
                             detail={"event": "transferred", "layer": layer_id, "host": host, "previousOwner": previous_owner,
                                     "newOwner": str(new_owner), "foundAtRunStart": at_run_start})
    log.info("web_source_followed_layer_owner", source_id=sid, layer_id=layer_id, new_owner=str(new_owner),
             stopped_runs=stopped, actor=str(actor))
    return sid


async def _layer_owner(layer_id: str) -> str | None:
    """Who owns the layer now, read from the authorization service."""
    from ..authz import get_object_shares_and_owner

    _shares, owner = await get_object_shares_and_owner(f"layer:{layer_id}")
    return str(UUID(owner)) if owner else None      # one spelling, so two ids are compared as ids


# ---------------------------------------------------------------------------------------------
# The refresh
# ---------------------------------------------------------------------------------------------
class _RunAbort(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _drift(plan: list[dict[str, Any]], live: SourceInfo) -> str | None:
    """A copied field that is gone from the source, or has changed type there, fails the run. A
    source never changes the layer's design by itself."""
    now = {p["name"]: p["sourceType"] for p in live.fields}
    for p in plan:
        if p["name"] not in now:
            return f"the source no longer has the field '{p['name']}'"
        if now[p["name"]] != p["sourceType"]:
            return f"the source field '{p['name']}' changed type"
    return None


async def _chunks(features: list[Any]) -> AsyncIterator[list[Any]]:
    for i in range(0, len(features), _GEOJSON_CHUNK):
        yield features[i:i + _GEOJSON_CHUNK]


async def process_run(conn: AsyncConnection, run: dict[str, Any], *, transport: Any = None) -> None:
    """One run, start to finish. Never raises: a run that cannot complete is marked failed with one
    honest line and the layer keeps its last good copy."""
    from ..db import get_pool
    from ..import_jobs_service import _load_actor
    from ..layer_props import active_field_defs

    run_id = run["id"]
    fetcher: reader.Fetcher | None = None
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT s.id, s.target_layer_id, s.kind, s.url, s.fields, s.key_kind, s.key_field, s.can_be_empty, s.owner_id, "
                "l.geom_type, l.native_storage, l.working_srid, s.timezone "
                "FROM platform.web_sources s JOIN platform.layers l ON l.layer_id = s.target_layer_id WHERE s.id = %s",
                (run["sourceId"],))
            row = await cur.fetchone()
        if row is None:
            await _mark_failed(conn, run_id, "the source or its layer no longer exists")
            return
        source_id, layer_id, kind, url, plan, key_kind, key_field, can_be_empty, owner_id, geom_type, native, working_srid, \
            zone_name = row
        if not await access.is_enabled(conn):
            await _mark_failed(conn, run_id, "scheduled web sources are switched off")
            return
        if str(run.get("createdBy")) != str(owner_id):
            # Asked for by someone the source has stopped belonging to since. It is dropped, and the
            # source is left exactly as it is: its pause note is the new owner's to clear.
            async with conn.cursor() as cur:
                await cur.execute("UPDATE platform.web_source_runs SET status = 'canceled', finished_at = now(), updated_at = now() "
                                  "WHERE id = %s AND status = 'running'", (run_id,))
            await conn.commit()
            log.info("web_source_run_dropped_not_the_owners", run_id=run_id)
            return
        # A refresh writes as the source's owner, so the source's owner must be the layer's owner at
        # this moment. The doors that move a layer move its source with it; if one did not, the move
        # is finished here and this run does not happen.
        try:
            holder = await _layer_owner(layer_id)
        except Exception:  # noqa: BLE001 — not knowing is a reason not to write
            await conn.rollback()
            await _mark_failed(conn, run_id, "could not confirm who owns the layer; last good copy kept")
            return
        if holder != str(owner_id):
            await conn.rollback()
            if holder is None:
                await _mark_failed(conn, run_id, "the layer has no owner; last good copy kept")
                return
            if await follow_layer_owner(conn, layer_id, actor=holder, previous_owner=str(owner_id), new_owner=holder,
                                        at_run_start=True) is None:
                await _mark_failed(conn, run_id, "the source or its layer no longer exists")
            return
        actor = await _load_actor(conn, str(owner_id))
        if actor is None or not await owner_is_active(conn, owner_id):
            await _mark_failed(conn, run_id, "the source's owner is no longer active")
            return
        # And the owner must still hold a role that may keep a source. The door that changes a role
        # pauses that person's sources; if it did not, they are paused here and this run does not happen.
        await conn.rollback()
        try:
            allowed = await _may_keep_a_source(owner_id)
        except Exception:  # noqa: BLE001
            await _mark_failed(conn, run_id, "could not confirm the owner's role; last good copy kept")
            return
        if not allowed:
            if not await pause_owner_sources(conn, owner_id, event="role_changed", actor=owner_id, at_run_start=True):
                await _mark_failed(conn, run_id, "the source or its layer no longer exists")
            return
        field_defs = await active_field_defs(conn, layer_id)
        for p in plan:
            if not p.get("isNotes") and p.get("fieldKey") not in field_defs:
                await _mark_failed(conn, run_id, f"the field for '{p['name']}' was removed from the layer")
                return
        await conn.commit()             # nothing is held open while the source is fetched and described

        async with get_pool().connection() as pconn:
            # A second connection, committing as it goes: progress the owner can watch, the cancel
            # check, and every approval lookup, each read as things stand at that moment. It is put
            # back as it was found before it returns to the pool, where every request shares it.
            await pconn.set_autocommit(True)
            try:
                fetcher = reader.Fetcher(access.policy(pconn), limits(), transport)
                try:
                    async with asyncio.timeout(settings.web_source_run_timeout_seconds) as deadline:
                        try:
                            target = netfetch.parse_url(url)
                            if kind == "arcgis-feature":
                                live = await reader.arcgis_info(fetcher, target)
                                changed = _drift(plan, live)
                                if changed:
                                    raise _RunAbort(f"{changed}; last good copy kept")
                                total: int | None = live.total
                                pages = reader.arcgis_pages(fetcher, live, max_features=settings.web_source_max_features,
                                                            max_page_bytes=_page_bytes())
                            else:
                                features = reader.geojson_features(await fetcher.json(target.url, _document_bytes()), target.host)
                                total = len(features)
                                pages = _chunks(features)
                            if total is not None and total > settings.web_source_max_features:
                                raise _RunAbort(f"the source has {total} features, above the limit of {settings.web_source_max_features}")
                            await _apply(conn, pconn, fetcher, run_id=run_id, source_id=str(source_id), layer_id=layer_id,
                                         geom_type=geom_type, storage_srid=int(working_srid) if native else 4326, plan=plan,
                                         key_kind=key_kind, key_field=key_field, can_be_empty=bool(can_be_empty), total=total,
                                         pages=pages, field_defs=field_defs, actor=actor, arcgis=kind == "arcgis-feature",
                                         zone=_source_zone(zone_name))
                        except (netfetch.FetchError, SourceProblem) as exc:
                            raise _RunAbort(f"{exc}; last good copy kept") from None
                except TimeoutError:
                    if not deadline.expired():
                        raise
                    raise _RunAbort(f"the run took longer than {int(settings.web_source_run_timeout_seconds // 60)} minutes; "
                                    "last good copy kept") from None
            finally:
                try:
                    await pconn.set_autocommit(False)
                except Exception:  # noqa: BLE001 — a connection that cannot be put back is not reused
                    await pconn.close()
    except _RunAbort as exc:
        try:
            await conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        if exc.reason == "canceled":
            # The person stopped it: nothing was written, and the source is not at fault.
            log.info("web_source_run_canceled", run_id=run_id)
            return
        log.warning("web_source_run_failed", run_id=run_id, reason=exc.reason)
        await _mark_failed(conn, run_id, exc.reason, fetcher)
    except Exception as exc:  # noqa: BLE001 — the worker never dies on a bad run
        try:
            await conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        log.warning("web_source_run_crashed", run_id=run_id, exc_info=True)
        try:
            await _mark_failed(conn, run_id, f"the run stopped on an error ({type(exc).__name__}); last good copy kept", fetcher)
        except Exception:  # noqa: BLE001
            log.warning("web_source_run_mark_failed", run_id=run_id, exc_info=True)


_STATE_INSERT = ("INSERT INTO platform.web_source_rows (source_id, source_key, row_id, row_hash, seen_run_id) "
                 "VALUES (%s, %s, %s, %s, %s)")
_STATE_UPDATE = "UPDATE platform.web_source_rows SET row_hash = %s, seen_run_id = %s WHERE source_id = %s AND source_key = %s"


def _source_zone(name: str | None) -> _dt.tzinfo:
    """The zone a source's times with no zone of their own are read in: the source's own, the one its
    schedule keeps, which is the zone of the browser that set the source up unless someone changed
    it. A feed's time with no zone is that feed's local time; reading it here means no such time is
    ever refused or stored without a zone. A name the zone list no longer knows is read as UTC."""
    if not name:
        return _dt.timezone.utc
    try:
        return zoneinfo.ZoneInfo(name)
    except Exception:  # noqa: BLE001 — any way of not being a zone is the same fall-back
        return _dt.timezone.utc


async def _apply(conn: AsyncConnection, pconn: AsyncConnection, fetcher: reader.Fetcher, *, run_id: str, source_id: str,
                 layer_id: str, geom_type: str, storage_srid: int, plan: list[dict[str, Any]], key_kind: str,
                 key_field: str | None, can_be_empty: bool, total: int | None, pages: AsyncIterator[list[Any]],
                 field_defs: dict[str, Any], actor: Any, arcgis: bool, zone: _dt.tzinfo) -> None:
    """The comparison and the writes, in ONE transaction on `conn`. Raises `_RunAbort` to roll it
    all back. `zone` is the source's own time zone: a time with no zone of its own is read in it.

    The rule that shapes it: a run may remove a feature only when it is sure the source no longer
    has it. So a feature that cannot be stored never removes the row the layer already holds for
    it, and when a refused feature cannot be told apart from the ones that seem to have gone, the
    run stops and nothing changes."""
    from ..audit_context import set_audit_context
    from ..layer_props import ROW_REFUSALS, PropsError, validate_props
    from ..routers.layer_features import _ingest_geom_expr, _slot_table

    tbl = _slot_table(layer_id)
    geom_expr = sql.SQL(_ingest_geom_expr("geojson", geom_type))
    insert = sql.SQL("INSERT INTO {tbl} (id, geom, notes, props, created_by, updated_by) "
                     "VALUES (%(id)s, {g}, %(notes)s, %(props)s, %(actor)s, %(actor)s)").format(tbl=tbl, g=geom_expr)
    field_key = {p["name"]: p["fieldKey"] for p in plan if not p.get("isNotes")}
    # The source's own fields are replaced, all of them, so a value it has dropped goes. A field the owner
    # added beside them keeps what it holds: a value worked out once, when the record was made, is not
    # worked out again on a change and would be lost for good.
    update = sql.SQL("UPDATE {tbl} SET geom = {g}, notes = %(notes)s, "
                     "props = (COALESCE(props, '{{}}'::jsonb) - {own}::text[]) || %(props)s, updated_by = %(actor)s, "
                     "updated_at = now() WHERE id = %(id)s").format(tbl=tbl, g=geom_expr,
                                                                    own=sql.Literal(list(field_key.values())))
    notes_name = next((p["name"] for p in plan if p.get("isNotes")), None)
    actor_id = str(actor.id)
    keyed = key_kind != "content"

    received = inserted = updated = unchanged = deleted = failed = kept = unknown = 0
    samples: list[dict[str, Any]] = []
    existing: dict[str, tuple[str, str]] = {}
    seen: set[str] = set()

    def note(row: int, reason: str) -> None:
        nonlocal failed
        failed += 1
        if len(samples) < ERROR_SAMPLE_MAX:
            samples.append({"row": row, "reason": reason[:200]})

    def refuse(row: int, reason: str, key: str | None) -> None:
        """A feature that cannot be stored. If the layer already holds it (its key says so), that
        row is KEPT as it was. If it has no key to say which feature it is, it is counted as
        unknown: it might be any of the ones that look gone."""
        nonlocal kept, unknown
        note(row, reason)
        if key is None:
            unknown += 1
        elif key in existing and key not in seen:
            seen.add(key)
            kept += 1

    async def progress() -> None:
        async with pconn.cursor() as pc:
            await pc.execute(
                "UPDATE platform.web_source_runs SET total_rows = %s, processed_rows = %s, inserted_rows = %s, updated_rows = %s, "
                "unchanged_rows = %s, failed_rows = %s, error_sample = %s, bytes_fetched = %s, pages_fetched = %s, updated_at = now() "
                "WHERE id = %s", (total, received, inserted, updated, unchanged, failed, Jsonb(samples), fetcher.wire_bytes,
                                  fetcher.requests, run_id))

    async def stop_asked() -> str | None:
        """Why the run should stop now, read as things stand: the person canceled it, or an
        administrator switched the feature off."""
        async with pconn.cursor() as pc:
            await pc.execute("SELECT status FROM platform.web_source_runs WHERE id = %s", (run_id,))
            st = await pc.fetchone()
        if st is None or st[0] == "canceled":
            return "canceled"
        if not await access.is_enabled(pconn):
            return "scheduled web sources were switched off during this run; last good copy kept"
        return None

    async with conn.transaction():
        async with conn.cursor() as cur:
            await set_audit_context(cur, actor, "web-source")
            # The comparison state, for rows the layer really holds. A state row whose layer row
            # is missing is dropped first, so its feature is simply copied again.
            await cur.execute(sql.SQL("DELETE FROM platform.web_source_rows r WHERE r.source_id = %s "
                                      "AND NOT EXISTS (SELECT 1 FROM {tbl} t WHERE t.id = r.row_id)").format(tbl=tbl), (source_id,))
            await cur.execute("SELECT source_key, row_id, row_hash FROM platform.web_source_rows WHERE source_id = %s", (source_id,))
            existing.update({k: (str(rid), h) for k, rid, h in await cur.fetchall()})
            duplicates: dict[str, int] = {}

            async def write(ops: list[tuple[str, str, str, dict[str, Any], int]]) -> None:
                """One page's writes. All together under one savepoint; if the database refuses
                any of them, again one by one, so a feature it cannot store costs that feature."""
                nonlocal inserted, updated, kept, unknown
                new = [op for op in ops if op[0] == "new"]
                changed = [op for op in ops if op[0] == "changed"]
                try:
                    async with conn.transaction():
                        if new:
                            await cur.executemany(insert, [op[3] for op in new])
                            await cur.executemany(_STATE_INSERT, [(source_id, op[1], op[3]["id"], op[2], run_id) for op in new])
                        if changed:
                            await cur.executemany(update, [op[3] for op in changed])
                            await cur.executemany(_STATE_UPDATE, [(op[2], run_id, source_id, op[1]) for op in changed])
                    inserted += len(new)
                    updated += len(changed)
                    return
                except ROW_REFUSALS:
                    pass
                for kind, key, digest, params, row_no in ops:
                    try:
                        async with conn.transaction():
                            if kind == "new":
                                await cur.execute(insert, params)
                                await cur.execute(_STATE_INSERT, (source_id, key, params["id"], digest, run_id))
                            else:
                                await cur.execute(update, params)
                                await cur.execute(_STATE_UPDATE, (digest, run_id, source_id, key))
                        if kind == "new":
                            inserted += 1
                        else:
                            updated += 1
                    except ROW_REFUSALS as exc:
                        note(row_no, str(exc).splitlines()[0].removeprefix("layer_fields: "))
                        if kind == "changed":
                            kept += 1               # the savepoint undid it: the last good row stands
                        else:
                            seen.discard(key)       # a new feature the database refused is simply absent
                            if not keyed:
                                unknown += 1        # with content as identity it may be a changed one

            async for page in pages:
                why = await stop_asked()
                if why is not None:
                    raise _RunAbort(why)
                ops: list[tuple[str, str, str, dict[str, Any], int]] = []
                for f in page:
                    received += 1
                    if received > settings.web_source_max_features:
                        raise _RunAbort(f"the source has more than {settings.web_source_max_features} features, above the limit")
                    key: str | None = None
                    try:
                        raw = reader.raw_feature(f, plan)
                        # The key first, so a feature refused below is still recognised.
                        if keyed:
                            value = raw["props"].get(key_field)
                            if value is None or isinstance(value, (dict, list)):
                                refuse(received, f"no value in '{key_field}', which identifies a feature", None)
                                continue
                            key = str(value)[:512]
                            if key in seen:
                                if arcgis:
                                    # An ArcGIS layer never holds one id twice: the service repeated itself.
                                    raise _RunAbort(f"the source sent the same feature twice ('{key_field}' {key[:60]}); "
                                                    "last good copy kept")
                                note(received, f"'{key_field}' is repeated in the source: {key[:60]}")
                                continue
                        if raw["error"] is not None:
                            refuse(received, raw["error"], key)
                            continue
                        if raw["family"] != geom_type:
                            refuse(received, f"shape is a {raw['family']}, but this is a {geom_type} layer", key)
                            continue
                        notes = None
                        if notes_name is not None and raw["props"].get(notes_name) is not None:
                            notes = str(raw["props"][notes_name])
                        props = {field_key[name]: v for name, v in raw["props"].items() if name in field_key}
                        try:
                            validate_props(field_defs, props, zone=zone)
                        except PropsError as e:
                            refuse(received, "; ".join(str(x) for x in e.errors), key)
                            continue
                        digest = reader.row_hash(props, notes, raw["geom"])
                        params = {"g": json.dumps(raw["geom"]), "src": 4326, "storage": storage_srid, "notes": notes,
                                  "props": Jsonb(props), "actor": actor_id}
                    except _RunAbort:
                        raise
                    except (ValueError, TypeError, OverflowError, RecursionError):
                        # A value that cannot be read at all (text that is not valid Unicode, a number
                        # beyond any range, a shape nested without end) costs this feature only.
                        refuse(received, "a value in this feature could not be read", key)
                        continue
                    if key is None:
                        n = duplicates.get(digest, 0)
                        duplicates[digest] = n + 1
                        key = digest if n == 0 else f"{digest}#{n}"
                    seen.add(key)
                    known = existing.get(key)
                    if known is not None and known[1] == digest:
                        unchanged += 1
                    elif known is None:
                        ops.append(("new", key, digest, dict(params, id=uuid4()), received))
                    else:
                        ops.append(("changed", key, digest, dict(params, id=known[0]), received))
                if ops:
                    await write(ops)
                await progress()

            # Guards before anything is removed. A source that answers with nothing, with fewer
            # features than it said it has, or with features that cannot be told apart from the
            # ones that look gone, must not empty or shrink the layer.
            if received == 0 and not can_be_empty:
                raise _RunAbort("the source answered with no features; last good copy kept "
                                "(a source that can really be empty must be marked so)")
            if arcgis and total is not None and received < total:
                raise _RunAbort(f"the source sent {received} features but said it has {total}; last good copy kept")
            # Every feature refused is a failed run, also when each refused one keeps the row the layer
            # already holds: a source that changed a property's type would otherwise go on "succeeding"
            # while the layer quietly stopped following it.
            if received > 0 and inserted + updated + unchanged == 0:
                why = samples[0]["reason"] if samples else "every feature was refused"
                raise _RunAbort(f"every feature was refused ({why}); last good copy kept")
            gone = [(k, rid) for k, (rid, _h) in existing.items() if k not in seen]
            if gone and unknown:
                why = samples[0]["reason"] if samples else "they could not be read"
                raise _RunAbort(f"{unknown} features could not be stored ({why}) and {len(gone)} the layer holds were not found "
                                "in the source; they cannot be told apart, so nothing was changed")

            if gone:
                await cur.execute(sql.SQL("DELETE FROM {tbl} WHERE id = ANY(%s::uuid[])").format(tbl=tbl), ([rid for _k, rid in gone],))
                deleted += cur.rowcount
                await cur.execute("DELETE FROM platform.web_source_rows WHERE source_id = %s AND source_key = ANY(%s)",
                                  (source_id, [k for k, _r in gone]))
            # Rows the comparison state does not know are not the source's: none can be added while
            # the layer is locked, and if one is there it goes, so the layer equals the source.
            await cur.execute(sql.SQL("DELETE FROM {tbl} t WHERE NOT EXISTS (SELECT 1 FROM platform.web_source_rows r "
                                      "WHERE r.source_id = %s AND r.row_id = t.id)").format(tbl=tbl), (source_id,))
            deleted += cur.rowcount

            await cur.execute(sql.SQL("SELECT count(*) FROM {tbl}").format(tbl=tbl))
            (in_layer,) = await cur.fetchone()
            expected = inserted + updated + unchanged + kept
            if int(in_layer) != expected:
                raise _RunAbort(f"the layer would hold {in_layer} features but {expected} were expected; last good copy kept")
            await cur.execute(
                "UPDATE platform.web_source_runs SET status = 'completed', total_rows = %s, processed_rows = %s, inserted_rows = %s, "
                "updated_rows = %s, deleted_rows = %s, unchanged_rows = %s, failed_rows = %s, error_sample = %s, bytes_fetched = %s, "
                "pages_fetched = %s, finished_at = now(), updated_at = now() WHERE id = %s AND status = 'running'",
                (received, received, inserted, updated, deleted, unchanged, failed, Jsonb(samples), fetcher.wire_bytes,
                 fetcher.requests, run_id))
            if cur.rowcount != 1:
                # The person stopped the run at the last moment: this statement takes the row, so
                # it is final. Nothing is kept.
                raise _RunAbort("canceled")
            await cur.execute("UPDATE platform.web_sources SET stale_since = NULL, last_error = NULL, last_success_at = now(), "
                              "updated_at = now() WHERE id = %s", (source_id,))
    log.info("web_source_run_completed", run_id=run_id, layer_id=layer_id, received=received, inserted=inserted,
             updated=updated, deleted=deleted, unchanged=unchanged, failed=failed, kept=kept, requests=fetcher.requests)
