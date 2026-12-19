"""The task layer template door (forms-and-tasks ft5): make a task layer in one step.

`POST /layers/templates/tasks` is for the same people as `POST /layers` (a publisher or an administrator), and it
makes the same kind of thing: an ordinary point layer, owned by the person who made it. On top, in one go, it adds the
template's pick lists (status, priority, and the organization's people for Assigned to), fields, form document and two
stamps (see app/task_template.py). If any step after the layer itself fails, the layer and its pick lists are removed
again, so a half-made task layer never lingers.

The people list puts each active person's username (the code, which an inbox's "me" compares) beside their name (the
label). Pick lists are org-wide (any signed-in person can read one), so this makes the organization's sign-in names
visible to everyone signed in, which was accepted when it was decided; service accounts and disabled or removed users
are left out. The pick lists are named for what they are and the layer's id, never the layer's title, which may be
private. People who join later are added to the list on the Domains page.
"""
from __future__ import annotations

import secrets
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import AsyncConnection
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from .. import calc_config, task_template
from ..db import get_owner_db
from ..form_config import FormConfigError, validate_form_config
from ..models.user import User
from ..unfinished_layer import left_behind, take_away
from .layer_forms import _field_facts
from .publisher import _AUDIT_CLIENT, _create_spatial_layer, _require_publisher, _set_audit_context

log = structlog.get_logger(__name__)

router = APIRouter(tags=["task-layers"])

MAX_PEOPLE = 2000  # a pick list holds the organization's people; beyond this, add them by hand


class TaskLayerCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)
    display_color: str | None = None

    @field_validator("display_name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = v.strip()
        if not v or any(ord(c) < 0x20 for c in v):
            raise ValueError("a name with no control characters is required")
        return v


async def _domain(cur: Any, actor: str, base: str, layer_id: str, values: list[tuple[str, str]]) -> str:
    """One pick list owned by the maker, named for what it holds and the layer's id ("Task people (tal_1a2b3c4d)"):
    pick-list names are seen org-wide, so the layer's own title, which may be private, is never used."""
    for name in (f"{base} ({layer_id})", f"{base} ({layer_id}, {secrets.token_hex(2)})"):
        try:
            await cur.execute("SAVEPOINT dom")
            await cur.execute(
                "INSERT INTO platform.domains (owner_id, name, description, created_by, updated_by) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING id::text",
                (actor, name, "Made by the task layer template", actor, actor),
            )
            did = (await cur.fetchone())[0]
            await cur.execute("RELEASE SAVEPOINT dom")
            break
        except pg_errors.UniqueViolation:
            await cur.execute("ROLLBACK TO SAVEPOINT dom")
    else:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"a pick list named '{base}' already exists")
    for i, (code, label) in enumerate(values):
        await cur.execute(
            "INSERT INTO platform.domain_values (domain_id, code, label, sort_order, created_by, updated_by) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (did, code, label, i * 10, actor, actor),
        )
    return did


async def _people(cur: Any) -> list[tuple[str, str]]:
    """The organization's active people: (username, name), by name."""
    await cur.execute(
        "SELECT username, COALESCE(NULLIF(display_name, ''), username) FROM platform.users "
        "WHERE principal_type = 'human' AND disabled_at IS NULL AND removed_at IS NULL "
        "AND username IS NOT NULL AND username <> '' ORDER BY 2, 1 LIMIT %s",
        (MAX_PEOPLE,),
    )
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for username, name in await cur.fetchall():
        if username not in seen:
            seen.add(username)
            out.append((username, name))
    return out


@router.post(
    "/layers/templates/tasks",
    status_code=status.HTTP_201_CREATED,
    summary="Make a task layer in one step (publisher only)",
)
async def create_task_layer(
    payload: TaskLayerCreate,
    conn: AsyncConnection = Depends(get_owner_db, scope="function"),  # provisions a table (runtime DDL), as POST /layers does
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    created = await _create_spatial_layer(conn, payload.display_name, payload.display_color, 4326, False,
                                          "point", user.id)
    layer_id = str(created["layer_id"])
    actor = str(user.id)
    domain_ids: list[str] = []
    try:
        async with conn.cursor() as cur:
            await _set_audit_context(cur, user.id)
            lists = {
                "status": await _domain(cur, actor, "Task status", layer_id, task_template.STATUS),
                "priority": await _domain(cur, actor, "Task priority", layer_id, task_template.PRIORITY),
                "people": await _domain(cur, actor, "Task people", layer_id, await _people(cur)),
            }
            domain_ids = list(lists.values())
            for i, (key, label, dtype, plist, required, default) in enumerate(task_template.FIELDS):
                stamp = task_template.STAMPS.get(key)
                await cur.execute(
                    "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, required, "
                    " default_value, sort_order, domain_id, calc, calc_mode, calc_rank, created_by, updated_by) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (layer_id, key, label, dtype, required, Jsonb(default) if default is not None else None,
                     (i + 1) * 10, lists.get(plist) if plist else None,
                     Jsonb({"op": "stamp", "field": "status", "value": stamp}) if stamp else None,
                     "always" if stamp else None, 1 if stamp else None, actor, actor),
                )
            await cur.execute("UPDATE platform.layers SET display_field = 'task' WHERE layer_id = %s", (layer_id,))
        # the form document, checked exactly as the form door checks one
        facts = await _field_facts(conn, layer_id)
        cfg = validate_form_config(task_template.form_document(), facts)
        async with conn.cursor() as cur:
            await cur.execute("UPDATE platform.layers SET form_config = %s WHERE layer_id = %s",
                              (Jsonb(cfg.model_dump(by_alias=True, exclude_none=True)), layer_id))
        # the stamps pass the calculation door's own checks too
        for key, value in task_template.STAMPS.items():
            fx = {k: calc_config.FieldFacts(data_type=f.data_type, codes=f.domain_codes) for k, f in facts.items()}
            calc_config.validate_calc({"op": "stamp", "field": "status", "value": value}, "always", key, fx,
                                      geom_type="point")
        await conn.commit()
    except Exception as exc:
        await conn.rollback()
        log.error("task_layer_template_failed", layer_id=layer_id, error=str(exc)[:300])
        gone = await take_away(conn, [layer_id], user.id, _AUDIT_CLIENT)
        stayed = "" if gone else left_behind([str(created["display_name"])])
        if domain_ids:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM platform.domains WHERE id = ANY(%s::uuid[])", (domain_ids,))
            await conn.commit()
        if isinstance(exc, HTTPException):
            if stayed:
                raise HTTPException(status_code=exc.status_code, detail=f"{str(exc.detail).rstrip('.')}. {stayed}") from exc
            raise
        if isinstance(exc, (FormConfigError, calc_config.CalcError)):
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"The task template is inconsistent. {stayed or 'Nothing was made.'}")
        raise
    log.info("task_layer_created", layer_id=layer_id, actor=actor)
    return {**created, "template": "tasks", "people": len(await _count_people(conn, domain_ids[2]))}


async def _count_people(conn: AsyncConnection, domain_id: str) -> list[str]:
    async with conn.cursor() as cur:
        await cur.execute("SELECT code FROM platform.domain_values WHERE domain_id = %s", (domain_id,))
        return [r[0] for r in await cur.fetchall()]
