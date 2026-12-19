"""App-side validation of owner-defined feature attribute values (`props`) — c3 of the
data-owner-independence arc (decision-owner-defined-fields.md), extended for constraint rules (slice 3,
decision-constraint-rules.md).

The friendly half of the V044/V048 enforcement: it rejects unknown keys, type-mismatched values, AND the
declarative constraints (range/length) with clear per-field messages BEFORE the write. Kept
deliberately THIN — it mirrors the generic trigger `assets.fn_validate_layer_props`, which stays the
DB-authoritative belt and owns DEFAULTS + REQUIRED + the holistic guarantee. Anything the app misses still
fails closed at the trigger; `map_props_check_violation` surfaces that as a clean 422. Mirror the trigger's
rules — keep the two in lockstep (see V044/V048).

A field's PATTERN is never matched here. Python's matcher tries every way a pattern can divide a value, and a
short pattern with a short value that does not fit can keep it busy for hours, with no way to stop it; the
api is one process, so nobody else is answered meanwhile. PostgreSQL's matcher does not work that way, and
its trigger applies the pattern on every write. A door that must know before it writes (one that counts bad
rows, or previews) asks the database: `format_rules` and `wrong_format`.

A date-and-time field (V123) is the one type this check also CONVERTS: the database stores one spelling
(`YYYY-MM-DDTHH:MM:SSZ`, UTC) and refuses any other, so a value arriving in another ISO spelling is
rewritten to that one in the dict the caller passed. Every write door calls this check and then writes
that same dict, so every door converts the same way, and a door added later cannot forget to.
"""
import json
from dataclasses import dataclass
from datetime import date, tzinfo
from typing import Any

from fastapi import HTTPException, status
from psycopg import AsyncConnection, errors as pg_errors

from . import datetime_value


class PropsError(Exception):
    """One or more per-field validation errors (-> 422)."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


# What the database raises when it refuses one row for what the row holds: a rule of the layer, a value
# or a shape it cannot take, or a record past a limit of its own, such as over a megabyte of words for
# the search index. A job that writes many rows counts such a row as refused and goes on. The last is
# named by itself and not by its family, which is also where a full disk is reported: that is no fault
# of the row, and has to stop the job.
ROW_REFUSALS = (pg_errors.CheckViolation, pg_errors.DataError, pg_errors.InternalError_, pg_errors.ProgramLimitExceeded)


@dataclass(frozen=True)
class FieldDef:
    """The writable shape of one active field: its type + (optional) declarative constraints jsonb."""
    data_type: str
    constraints: dict | None


def as_text(v: Any) -> Any:
    """A value out of a GeoJSON file or feed for a TEXT field, as text. A property typed text can hold
    other things in some features: a number where the others are words (a height of 12 or "n/a"), or an
    object or a list, which no field type holds. Refused, they would cost every feature that has one;
    written out, nothing is lost. None stays none, and text stays as it is."""
    if v is None or isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _is_iso_date(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


# field data_type -> (predicate, human phrase). Mirrors assets.fn_validate_layer_props (V044).
# bool is a subclass of int — exclude it from `number` explicitly.
_TYPE_RULES: dict[str, tuple] = {
    "text": (lambda v: isinstance(v, str), "text"),
    "number": (lambda v: not isinstance(v, bool) and isinstance(v, (int, float)), "a number"),
    "boolean": (lambda v: isinstance(v, bool), "true or false"),
    "date": (_is_iso_date, "a valid date (YYYY-MM-DD)"),
    # V123: checked (and converted) in validate_props through datetime_value, never by this predicate;
    # the entry keeps the table complete for any reader that walks it.
    "datetime": (lambda v: isinstance(v, str), datetime_value.HUMAN),
    # 'coded' is a string code here; MEMBERSHIP (the code exists in the bound domain) is the V046
    # trigger's job — the app only shape-checks, since the edit form's dropdown offers valid codes.
    # Likewise the V077 contingency PAIR check (child valid for parent's value) is trigger-only: it
    # needs the merged row (call sites pass partial props) and the trigger's 422 is already clean.
    "coded": (lambda v: isinstance(v, str), "a code"),
}


def _check_constraints(key: str, dtype: str, value: Any, c: dict) -> list[str]:
    """Mirror the V048 trigger's range and length branches for a single (already type-valid) value.
    Returns friendly per-field messages (may be empty). Only keys relevant to `dtype` are read."""
    errs: list[str] = []
    if dtype == "number":
        if "min" in c and value < c["min"]:
            errs.append(f"field '{key}' must be at least {c['min']}")
        if "max" in c and value > c["max"]:
            errs.append(f"field '{key}' must be at most {c['max']}")
    elif dtype == "date":
        v = date.fromisoformat(value)  # value passed _is_iso_date already
        if "min" in c and v < date.fromisoformat(c["min"]):
            errs.append(f"field '{key}' must be on or after {c['min']}")
        if "max" in c and v > date.fromisoformat(c["max"]):
            errs.append(f"field '{key}' must be on or before {c['max']}")
    elif dtype == "datetime":
        # Both sides are in the one stored spelling (authoring converts min/max), so text order is
        # time order.
        if "min" in c and value < c["min"]:
            errs.append(f"field '{key}' must be at or after {c['min']}")
        if "max" in c and value > c["max"]:
            errs.append(f"field '{key}' must be at or before {c['max']}")
    elif dtype == "text":
        if "minLength" in c and len(value) < c["minLength"]:
            errs.append(f"field '{key}' must be at least {c['minLength']} characters")
        if "maxLength" in c and len(value) > c["maxLength"]:
            errs.append(f"field '{key}' must be at most {c['maxLength']} characters")
        # `pattern` is not checked here: see `format_rules`.
    return errs


async def active_field_defs(conn: AsyncConnection, layer_id: str) -> dict[str, FieldDef]:
    """field_key -> FieldDef for the layer's ACTIVE fields (the writable set)."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT field_key, data_type, constraints FROM platform.layer_fields "
            "WHERE layer_id = %s AND active",
            (layer_id,),
        )
        return {r[0]: FieldDef(r[1], r[2]) for r in await cur.fetchall()}


def validate_props(defs: dict[str, FieldDef], props: dict[str, Any], *, zone: tzinfo | None = None) -> None:
    """Reject unknown keys, type-mismatched non-null values, and constraint violations. NULL passes here
    (the trigger enforces `required`). Raises PropsError listing every problem. Defaults + required are the
    trigger's job. A date-and-time value is rewritten IN `props` to the stored spelling (module doc).

    `zone` is for the import doors and a web source's refresh only: the zone the importer said a file's
    zoneless times are in, or the source's own zone. Every other write leaves it out, so a time with no
    zone of its own is refused there."""
    errors: list[str] = []
    for key, value in props.items():
        fd = defs.get(key)
        if fd is None:
            errors.append(f"unknown field '{key}'")
            continue
        if value is None:
            continue
        if fd.data_type == "datetime":
            try:
                value = datetime_value.to_stored(value, zone)
            except ValueError:
                errors.append(f"field '{key}' must be {datetime_value.HUMAN}")
                continue
            props[key] = value  # same key, new value: safe while iterating
        predicate, human = _TYPE_RULES[fd.data_type]
        if not predicate(value):
            errors.append(f"field '{key}' must be {human}")
            continue  # type is wrong — constraint checks below would be meaningless
        if fd.constraints:
            errors.extend(_check_constraints(key, fd.data_type, value, fd.constraints))
    if errors:
        raise PropsError(errors)


def format_rules(defs: dict[str, FieldDef], props: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(field, value, pattern) for each value that has a pattern to match, for `wrong_format`."""
    return [
        (key, value, defs[key].constraints["pattern"])
        for key, value in props.items()
        if isinstance(value, str) and key in defs and (defs[key].constraints or {}).get("pattern")
    ]


def _is_storable(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return "\x00" not in text


async def wrong_format(conn: AsyncConnection, rules: list[tuple[str, str, str]]) -> dict[int, str]:
    """Which of these values do not match their pattern, by place in the list, each with what to say. One question
    to the database however many there are, asked with the operator the trigger uses. A value the database cannot
    hold as text (a NUL, or half of a character written as two) is said to be of the wrong format too."""
    unfit = {i for i, (_f, value, _p) in enumerate(rules) if not _is_storable(value)}
    asked = [i for i in range(len(rules)) if i not in unfit]
    if asked:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT n FROM unnest(%s::int[], %s::text[], %s::text[]) AS t(n, value, pattern) WHERE value !~ pattern",
                (asked, [rules[i][1] for i in asked], [rules[i][2] for i in asked]),
            )
            unfit |= {row[0] for row in await cur.fetchall()}
    return {i: f"field '{rules[i][0]}' does not match the required format" for i in sorted(unfit)}


def map_props_check_violation(e: pg_errors.CheckViolation) -> HTTPException:
    """Translate the trigger's check_violation (the defaults/required/holistic backstop) into a clean
    422 carrying its friendly message (e.g. 'field "x" is required'), without the trigger's own prefix."""
    msg = (getattr(e.diag, "message_primary", None) or str(e)).strip().removeprefix("layer_fields: ")
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)
