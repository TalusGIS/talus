"""Make a layer from an XLSForm (forms-and-tasks ft6): `POST /layers/from-xlsform`.

For the same people as `POST /layers` (a publisher or an administrator), and it makes nothing they could not make by
hand: a layer (or a table, when the form has no location question), its fields, pick lists, form document and
calculations, and for each repeat a table with a relate from the layer, keyed on the parent record's id. Everything is
owned by the person importing, and nothing is shared.

`commit: false` reads the file and returns the report without making anything; `commit: true` reads it again and makes
what the report says. If any step fails, everything made is removed again, as the task layer template does. The
converter reports whatever the database would refuse, so the preview and the commit agree; should the database still
refuse a value at commit, the answer is a 422 with a sentence, after the same clean-up.

The file is untrusted: `app.xlsform.reader` reads cell values only, under caps, in a worker thread, and never fetches
anything; `app.xlsform.convert` reads expressions once into fixed operations and conditions and stores none of them.
The pick lists are named for what they are and the layer's id, never the form's title: pick lists are seen by
everyone signed in, which the dialog says.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import AsyncConnection
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from ..db import get_owner_db
from ..form_config import FormConfigError, refuse_misfit_templates, validate_form_config
from ..models.user import User
from ..unfinished_layer import left_behind, take_away
from ..xlsform.convert import Entry, FormPlan, Plan, convert
from ..xlsform.reader import MAX_FILE_BYTES, XlsxError, read_xlsform
from .layer_fields import _assert_pg_pattern
from .layer_forms import _field_facts
from .publisher import (
    _AUDIT_CLIENT,
    _create_hosted_table,
    _create_spatial_layer,
    _require_publisher,
    _set_audit_context,
)

log = structlog.get_logger(__name__)

router = APIRouter(tags=["form-import"])

_MAX_B64 = (MAX_FILE_BYTES * 4) // 3 + 8


class XlsformImport(BaseModel):
    # the .xlsx, base64 (the schema imports' JSON transport); the body ceiling bounds it, the door gives the sentence
    file_base64: str
    name: str | None = Field(default=None, max_length=120)
    commit: bool = False

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if any(ord(c) < 0x20 for c in v):
            raise ValueError("a name with no control characters")
        return v or None


def _decode(payload: XlsformImport) -> bytes:
    if len(payload.file_base64) > _MAX_B64:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    try:
        data = base64.b64decode(payload.file_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The file was not sent whole.")
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    return data


def _read_and_convert(data: bytes, name: str | None) -> Plan:
    return convert(read_xlsform(data), name)


# Different patterns one import asks the database about. A form has a handful (a postcode, a phone number, an asset
# tag), each used on as many fields as it likes; each one asked is three statements on the request's connection.
MAX_PATTERNS_ASKED = 200


async def _check_patterns(conn: AsyncConnection, plan: Plan) -> None:
    """A pattern from the form must also be one the database can run (the field door's own check); one that is not
    is dropped and reported. A pattern is asked about once, however many fields carry it, and no more than
    MAX_PATTERNS_ASKED different ones are asked about: a field whose pattern is past that is made without it and
    reported, as one the database cannot run is."""
    answers: dict[str, bool] = {}
    for form in [plan.layer, *plan.tables]:
        for f in form.fields:
            pattern = (f.constraints or {}).get("pattern")
            if not pattern:
                continue
            if pattern not in answers:
                if len(answers) >= MAX_PATTERNS_ASKED:
                    usable, code = False, "pattern_many"
                else:
                    try:
                        await _assert_pg_pattern(conn, pattern)
                        answers[pattern] = True
                    except HTTPException:
                        answers[pattern] = False
                    usable, code = answers[pattern], "constraint"
            else:
                usable, code = answers[pattern], "constraint"
            if not usable:
                rest = {k: v for k, v in (f.constraints or {}).items() if k != "pattern"}
                f.constraints = rest or None
                plan.entries.append(Entry("survey", f.row, f.name, "not_converted", "constraint", code))


async def _domain(cur: Any, actor: str, list_name: str, layer_id: str, values: list[tuple[str, str]]) -> str:
    """One pick list, named "Form list <list> (<layer id>)": pick-list names are seen by everyone signed in, so the
    form's title is never used. The list's own name is the form author's."""
    base = f"Form list {list_name}"[: 120 - len(layer_id) - 10]
    for name in (f"{base} ({layer_id})", f"{base} ({layer_id}, {len(values)})"):
        try:
            await cur.execute("SAVEPOINT dom")
            await cur.execute(
                "INSERT INTO platform.domains (owner_id, name, description, created_by, updated_by) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING id::text",
                (actor, name, "Made by an XLSForm import", actor, actor),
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


async def _fields(cur: Any, actor: str, layer_id: str, form: FormPlan, lists: dict[str, str]) -> None:
    for i, f in enumerate(form.fields):
        await cur.execute(
            "INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, required, default_value, "
            " sort_order, domain_id, constraints, default_kind, numeric_subtype, calc, calc_mode, calc_rank, "
            " created_by, updated_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (layer_id, f.key, f.label, f.data_type, f.required,
             Jsonb(f.default_value) if f.default_value is not None else None, (i + 1) * 10,
             lists.get(f.list_name) if f.list_name else None,
             Jsonb(f.constraints) if f.constraints else None, f.default_kind,
             f.subtype if f.data_type == "number" else None,
             Jsonb(f.calc) if f.calc else None, f.calc_mode if f.calc else None,
             int(f.raw.get("_rank", "1")) if f.calc else None, actor, actor),
        )
    for f in form.fields:  # the parent of a dependent pick list must exist first (a foreign key)
        if f.parent_key and f.contingent:
            await cur.execute(
                "UPDATE platform.layer_fields SET parent_field_key = %s, contingent_values = %s "
                "WHERE layer_id = %s AND field_key = %s",
                (f.parent_key, Jsonb(f.contingent), layer_id, f.key),
            )


async def _finish_form(conn: AsyncConnection, layer_id: str, form: FormPlan) -> None:
    """The form document, checked against the fields as stored, exactly as the form door checks one."""
    facts = await _field_facts(conn, layer_id)
    cfg = validate_form_config(form.form or {"version": 1}, facts)
    await refuse_misfit_templates(conn, cfg, facts)
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE platform.layers SET form_config = %s, display_field = %s, "
            "attachments_enabled = attachments_enabled OR %s WHERE layer_id = %s",
            (Jsonb(cfg.model_dump(by_alias=True, exclude_none=True)), form.display_field, form.photo, layer_id),
        )


@router.post(
    "/layers/from-xlsform",
    summary="Make a layer from an XLSForm (publisher only; commit=false previews and makes nothing)",
)
async def import_xlsform(
    payload: XlsformImport,
    conn: AsyncConnection = Depends(get_owner_db, scope="function"),  # provisions tables (runtime DDL), as POST /layers does
    user: User = Depends(_require_publisher),
) -> dict[str, Any]:
    data = _decode(payload)
    try:
        plan = await asyncio.to_thread(_read_and_convert, data, payload.name)
    except XlsxError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)[:200])
    await _check_patterns(conn, plan)
    await conn.rollback()
    if not payload.commit:
        return {"committed": False, **plan.report()}

    actor = str(user.id)
    made: list[str] = []
    domain_ids: list[str] = []
    try:
        if plan.layer.geom_type == "none":
            created = await _create_hosted_table(conn, plan.title, None, user.id)
        else:
            created = await _create_spatial_layer(conn, plan.title, None, 4326, False, plan.layer.geom_type, user.id)
        layer_id = str(created["layer_id"])
        made.append(layer_id)
        table_ids: list[str] = []
        for t in plan.tables:
            tc = await _create_hosted_table(conn, t.title, None, user.id)
            table_ids.append(str(tc["layer_id"]))
            made.append(table_ids[-1])
        async with conn.cursor() as cur:
            await _set_audit_context(cur, user.id)
            lists: dict[str, str] = {}
            for list_name, values in plan.lists.items():
                lists[list_name] = await _domain(cur, actor, list_name, layer_id, values)
                domain_ids.append(lists[list_name])
            await _fields(cur, actor, layer_id, plan.layer, lists)
            for tid, t in zip(table_ids, plan.tables):
                await _fields(cur, actor, tid, t, lists)
        await _finish_form(conn, layer_id, plan.layer)
        for i, (tid, t) in enumerate(zip(table_ids, plan.tables)):
            await _finish_form(conn, tid, t)
            async with conn.cursor() as cur:
                await cur.execute(
                    "INSERT INTO platform.layer_relates (origin_layer_id, origin_field_key, related_table_id, "
                    " related_field_key, display_name, cardinality, sort_order, created_by, updated_by) "
                    "VALUES (%s, 'id', %s, 'parent_id', %s, '1:M', %s, %s, %s)",
                    (layer_id, tid, (t.repeat_label or t.repeat_name or t.title)[:200], i * 10, actor, actor),
                )
        await conn.commit()
    except Exception as exc:
        await conn.rollback()
        log.error("xlsform_import_failed", made=made, error=str(exc)[:300])
        gone = await take_away(conn, made, user.id, _AUDIT_CLIENT)
        stayed = "" if gone else left_behind([plan.title, *(t.title for t in plan.tables)][:len(made)])
        if domain_ids:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM platform.domains WHERE id = ANY(%s::uuid[])", (domain_ids,))
            await conn.commit()
        if isinstance(exc, HTTPException):
            if stayed:
                raise HTTPException(status_code=exc.status_code, detail=f"{str(exc.detail).rstrip('.')}. {stayed}") from exc
            raise
        if isinstance(exc, FormConfigError):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"The form could not be set up as read. {stayed or 'Nothing was made.'}")
        if isinstance(exc, (pg_errors.IntegrityError, pg_errors.DataError)):
            # The database refused a value the preview let through (one of its checks, or a value it cannot hold).
            # The converter is meant to report every such value on its row, so this is a gap in it, logged above
            # with the database's own words; the person is told what happened and what was made, not shown a
            # server fault. Only these two families are answered this way: they are the database judging the
            # form's values. Anything else (a lost connection, a fault in this code) is still raised as it is.
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The form holds a value Talus could not store, which the preview did not catch. "
                       f"{stayed or 'Nothing was made.'} Check the form's choice names, defaults and limits for "
                       "unusual characters or numbers, then import it again.")
        raise
    log.info("layer_imported_from_xlsform", layer_id=layer_id, tables=table_ids, actor=actor,
             fields=len(plan.layer.fields), lists=len(plan.lists))
    return {"committed": True, "layerId": layer_id, "tableIds": table_ids, "geomType": plan.layer.geom_type,
            **plan.report()}
