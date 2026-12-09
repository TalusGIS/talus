"""What a GeoPackage's column types and stored values mean, for every door that imports one.

A GeoPackage is a SQLite file. Each column of a feature table is declared with a type name, and the
standard lists the names a file may use. QGIS and GDAL write `MEDIUMINT` for an ordinary whole-number
field, `SMALLINT` for a 16-bit one and `BOOLEAN` for a yes/no field, and a yes/no value is stored as
the integer 1 or 0.

There was a reading of these names in each import door, and they disagreed: one took `MEDIUMINT` for
text and then refused every row that held a number; both made a yes/no field and then refused its
1s and 0s. A file written by this server's own export lost rows on the way back in. So there is one
reading, here, and both doors use it.

Nothing in this module trusts the file. A declared type is text the uploader wrote: it is looked up
in a fixed table and never put into SQL. The one query here runs on a connection the caller has
already guarded (read-only, budgeted), names each file-given column once, quoted, and reads a
bounded number of rows.
"""
from __future__ import annotations

import sqlite3
from datetime import timezone
from typing import Any, Iterable

from . import gpkg_guard

# The standard's own type names (GeoPackage 1.3, table 1) -> (field type, number subtype).
# TINYINT is 8-bit and SMALLINT 16-bit: both fit a short whole number. MEDIUMINT is 32-bit, a long
# whole number. INT and INTEGER are 64-bit, wider than a long whole number; see past_32_bits.
# DOUBLE and REAL are the same 64-bit type; FLOAT is 32-bit. DATETIME is a day and a time, and makes
# a date-and-time field (a date field would cut the time off, and move an evening edit to the next day).
_STANDARD: dict[str, tuple[str, str | None]] = {
    "boolean": ("boolean", None),
    "tinyint": ("number", "short_integer"),
    "smallint": ("number", "short_integer"),
    "mediumint": ("number", "long_integer"),
    "int": ("number", "long_integer"),
    "integer": ("number", "long_integer"),
    "float": ("number", "float"),
    "double": ("number", "double"),
    "real": ("number", "double"),
    "text": ("text", None),
    "date": ("date", None),
    "datetime": ("datetime", None),
}
# The zone of a GeoPackage's times that carry none. The standard stores every date and time in UTC,
# so the file has already said which zone it means and the importer is not asked.
TIME_ZONE = timezone.utc

# Long whole numbers declared as exactly 32 bits: a value past 32 bits in one of these broke the
# file's own promise, and is refused by the range rule like any other value that does not fit.
_EXACTLY_32_BITS = frozenset({"mediumint", "int32"})

BINARY_REASON = "binary data, which Talus has no field type for"

# How far past_32_bits reads: this many rows, or fewer when a file has many whole-number columns,
# so the work stays a small share of the preview budget whatever the file declares.
_LOOK_ROWS = 100_000
_LOOK_VALUES = 2_000_000
_LOOK_COLUMNS = 200
_INT32_MIN, _INT32_MAX = -2_147_483_648, 2_147_483_647


def base_name(declared: str | None) -> str:
    """`TEXT(50)` -> `text`. Case, spaces and a width in brackets do not change the type."""
    return (declared or "").split("(", 1)[0].strip().lower()


def is_binary(declared: str | None) -> bool:
    return base_name(declared) == "blob"


# The field-list names (NUMERIC, VARCHAR, BIGINT and the like), when they are handed in rather than
# read from the field router: the process that reads an uploaded file loads no router (gpkg_child).
_aliases: tuple[dict[str, str], dict[str, str]] | None = None


def use_aliases(types: dict[str, str], subtypes: dict[str, str]) -> None:
    global _aliases
    _aliases = ({str(k): str(v) for k, v in types.items()}, {str(k): str(v) for k, v in subtypes.items()})


def column_type(declared: str | None) -> tuple[str | None, str | None]:
    """(field type, number subtype) for a declared column type; (None, None) when no reading of
    the name is known. The standard's names first; then the names this server accepts in a field
    list (NUMERIC, VARCHAR, BIGINT and the like), so a file that is not strictly to the standard
    still reads as it did; then any other name beginning `int`, which SQLite itself stores as a
    whole number."""
    base = base_name(declared)
    hit = _STANDARD.get(base)
    if hit is not None:
        return hit
    if _aliases is not None:
        canon = _aliases[0].get(base)
        if canon is not None:
            return (canon, _aliases[1].get(base) if canon == "number" else None)
    else:
        # Imported here, not at the top: that module imports this one.
        from .routers.layer_fields import _normalize_subtype, _normalize_type

        canon = _normalize_type(base)
        if canon is not None:
            return (canon, _normalize_subtype(base) if canon == "number" else None)
    if base.startswith("int"):
        return ("number", "long_integer")
    return (None, None)


def may_pass_32_bits(declared: str | None) -> bool:
    """True for a whole-number column whose declared type is wider than 32 bits."""
    return column_type(declared) == ("number", "long_integer") and base_name(declared) not in _EXACTLY_32_BITS


def yes_no(value: Any) -> Any:
    """A yes/no column's stored value as true or false. Only the integers 1 and 0 are a yes or a
    no. SQLite lets a column hold anything, and anything else is handed on untouched, so the field
    check refuses that row by name instead of this function guessing what was meant."""
    if type(value) is int and value in (0, 1):
        return value == 1
    return value


def yes_no_columns(table_info: Iterable[tuple]) -> set[str]:
    """The names of the columns declared yes/no, from `PRAGMA table_info` rows."""
    return {row[1] for row in table_info if column_type(row[2])[0] == "boolean"}


def past_32_bits(con: sqlite3.Connection, table: str, columns: list[str]) -> set[str]:
    """Which of `columns` hold a whole number that does not fit 32 bits, among the first rows.

    A long whole-number field holds 32 bits and the standard's INTEGER holds 64, so a parcel number
    of twelve digits, or a time counted in milliseconds, would be refused row after row. A column
    found here is made a decimal number instead, which holds it; the same rule the GeoJSON import
    follows. Only values SQLite stores as integers are compared, so text in the column cannot decide
    it. A column that is large only after the rows read keeps its whole-number type, and those rows
    are refused with the reason.

    `con` must already be guarded. A budget stop raises sqlite3.OperationalError, as any query
    does, for the caller to report. Rows that cannot be read for another reason (a damaged file)
    decide nothing here: the import that follows reads the same rows and reports that itself."""
    names = columns[:_LOOK_COLUMNS]
    if not names:
        return set()
    rows = max(1, min(_LOOK_ROWS, _LOOK_VALUES // len(names)))
    # Each file-given name appears once, quoted; the comparisons use our own aliases.
    picks = ", ".join(f"{gpkg_guard.quote_ident(name)} AS c{i}" for i, name in enumerate(names))
    spans = ", ".join(
        f"min(CASE WHEN typeof(c{i}) = 'integer' THEN c{i} END), max(CASE WHEN typeof(c{i}) = 'integer' THEN c{i} END)"
        for i in range(len(names))
    )
    try:
        found = con.execute(
            f"SELECT {spans} FROM (SELECT {picks} FROM {gpkg_guard.quote_ident(table)} LIMIT {rows})"
        ).fetchone()
    except sqlite3.Error as exc:
        if gpkg_guard.is_budget_stop(exc):
            raise
        return set()
    wide: set[str] = set()
    for i, name in enumerate(names):
        low, high = found[2 * i], found[2 * i + 1]
        if low is not None and (low < _INT32_MIN or high > _INT32_MAX):
            wide.add(name)
    return wide
