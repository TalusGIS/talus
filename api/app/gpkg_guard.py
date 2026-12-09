"""Reading an uploaded GeoPackage as data, within a budget (once-over 2026-11-15 K1).

A GeoPackage is a SQLite database the uploader wrote. The names in its `gpkg_*` tables point at
whatever the file defines under those names, and a "table" can be a view, a virtual table or a table
with generated columns: SQL the uploader chose, which ran here with no limit, synchronously on the
api's only event loop. One upload could stop the api for everyone.

Every reader of an uploaded GeoPackage now:
- opens it read-only, with the schema's own functions untrusted (`query_only`, `trusted_schema=OFF`);
- reads only plain tables: `require_plain_table` refuses a view, a virtual table, or a table with a
  generated column, for the feature table and for every `gpkg_*` table it queries. The file's own
  table of its tables is read for this the way SQLite reads it, and views are switched off on the
  connection besides;
- reads as the layer only a table the file itself defines (`require_layer_table`), because the
  layer's name is taken from the file;
- runs under a budget of SQLite work (`set_progress_handler` counts the VM's own operations, so time
  the import worker spends inserting between rows does not count). Measured 2026-11-15: an ordinary
  full read costs about 9 operations a row, at about 16 million a second;
- quotes a name taken from the file with `quote_ident`.

The interactive readers also leave the event loop (their callers use the thread pool).
"""
from __future__ import annotations

import sqlite3
import time

# Budgets in SQLite VM operations. The handler is called every _STEP operations.
_STEP = 1000
# Preview, sniff and the small (50,000-feature) import: about six seconds of SQLite work at most.
PREVIEW_BUDGET_OPS = 100_000_000
# The bulk worker: 2.5x what the largest honest import needs (2 million rows x 200 columns at about
# one operation a column). With views, virtual tables and generated columns refused it is a backstop.
WORKER_BUDGET_OPS = 1_000_000_000

REFUSED_VIEW = ("this GeoPackage's layer is a view or a virtual table, not a table. "
                "Save the layer as an ordinary table in a new GeoPackage and upload that.")
REFUSED_GENERATED = ("this GeoPackage's layer has computed (generated) columns. "
                     "Save the layer as an ordinary table in a new GeoPackage and upload that.")
REFUSED_NOT_A_TABLE = ("this GeoPackage names a layer that is not a table in the file. "
                       "Save the layer as an ordinary table in a new GeoPackage and upload that.")
TOO_COSTLY = ("reading this GeoPackage took too much work and was stopped. "
              "Save the layer as an ordinary table in a new GeoPackage and upload that.")


class UnsafeGeoPackage(ValueError):
    """The file asks for something this importer does not do. `str(exc)` is a fixed sentence."""


class Clock:
    """A time limit the budget check also keeps, so a read stops at a time as well as at a count of
    operations, and can stop itself with the fixed sentence before the process that started it has
    to kill it."""

    def __init__(self, seconds: float) -> None:
        self.seconds = float(seconds)
        self.reset()

    def reset(self) -> None:
        self._end = time.monotonic() + self.seconds

    def over(self) -> bool:
        return time.monotonic() > self._end


def guard(con: sqlite3.Connection, budget_ops: int, clock: Clock | None = None) -> None:
    """Make `con` read-only, untrusting and budgeted. Call before the first query on the file.
    With a `clock`, a statement is also stopped once it is past its time."""
    con.execute("PRAGMA query_only = ON")
    con.execute("PRAGMA trusted_schema = OFF")
    # No statement on this connection reads through a view, whatever a file calls it: SQLite itself
    # refuses. And the switch that lets a connection rewrite a file's description of itself stays
    # off here, which the reading of that description below relies on.
    con.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_VIEW, False)
    con.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    spent = {"steps": 0}
    limit = max(1, budget_ops // _STEP)

    def _over_budget() -> int:
        spent["steps"] += 1
        if spent["steps"] > limit:
            return 1
        return 1 if clock is not None and clock.over() else 0

    con.set_progress_handler(_over_budget, _STEP)


def is_budget_stop(exc: BaseException) -> bool:
    """A statement stopped by the budget raises sqlite3.OperationalError('interrupted')."""
    return isinstance(exc, sqlite3.OperationalError) and "interrupt" in str(exc).lower()


def is_view_stop(exc: BaseException) -> bool:
    """A statement that reached a view on a guarded connection raises
    sqlite3.OperationalError('access to view ... prohibited')."""
    return isinstance(exc, sqlite3.OperationalError) and "access to view" in str(exc).lower()


def quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


# The file's table of its tables, read the way SQLite reads it when it opens the file: each value
# as text. Only the start of a definition is fetched; that is all that is looked at, and a
# definition can be long.
_SCHEMA_ROWS = (
    "SELECT CAST(type AS TEXT), CAST(name AS TEXT), substr(CAST(sql AS TEXT), 1, 13) "
    "FROM main.sqlite_master"
)
_SPACE = b" \t\n\r\f"


def _as_sqlite_compares(value: bytes | None) -> bytes:
    """A name or a type as SQLite compares it: up to the first NUL, letters A to Z folded and no
    others. Read any other way, a row can be written that this check passes over and SQLite does
    not."""
    return (value or b"").split(b"\x00", 1)[0].lower()   # bytes.lower() folds A to Z only


def _kind(con: sqlite3.Connection, name: str) -> str | None:
    """What the uploaded file defines under `name`: "table" for an ordinary table, "other" for a
    view, a virtual table or anything else a statement could read from, None for nothing.

    SQLite will not open a file in which a row's type or name disagrees with the definition beside
    it, so the type can be believed once it is read as SQLite reads it. A row of type table is an
    ordinary table only when its definition begins CREATE TABLE: SQLite writes every ordinary
    table's definition that way, and a virtual table's begins otherwise. Rows for indexes and
    triggers name nothing a statement reads from."""
    wanted = _as_sqlite_compares(name.encode("utf-8", "surrogatepass"))
    kinds: set[str] = set()
    # The rows are taken as the UTF-8 bytes SQLite hands over, whatever encoding the file is
    # written in, and never decoded: a value that is not valid text cannot fail here, and a file
    # written in UTF-16 is read the same as any other. Put back before anything else is read.
    as_before = con.text_factory
    con.text_factory = bytes
    try:
        for row_type, row_name, definition in con.execute(_SCHEMA_ROWS):
            if _as_sqlite_compares(row_name) != wanted:
                continue
            row_type = _as_sqlite_compares(row_type)
            if row_type == b"table":
                head = definition or b""
                ordinary = len(head) >= 13 and head[:12].upper() == b"CREATE TABLE" and head[12:13] in _SPACE
                kinds.add("table" if ordinary else "other")
            elif row_type == b"view":
                kinds.add("other")
    finally:
        con.text_factory = as_before
    if not kinds:
        return None
    return "table" if kinds == {"table"} else "other"


def require_plain_table(con: sqlite3.Connection, name: str) -> None:
    """Refuse unless `name` is an ordinary table: not a view, not a virtual table, no generated
    column. Raises UnsafeGeoPackage with a fixed sentence."""
    kind = _kind(con, name)
    if kind is None:
        return  # absent: the caller's own query reports it as it does today
    if kind != "table":
        raise UnsafeGeoPackage(REFUSED_VIEW)
    # table_xinfo's `hidden` column: 2 = generated VIRTUAL, 3 = generated STORED.
    if any(col[6] in (2, 3) for col in con.execute(f"PRAGMA table_xinfo({quote_ident(name)})")):
        raise UnsafeGeoPackage(REFUSED_GENERATED)


def require_layer_table(con: sqlite3.Connection, name: str) -> None:
    """The layer's own table: an ordinary table that the file itself defines.

    The layer's name is read from a row of the file, so it is the uploader's text. SQLite answers to
    some names that no file defines, and keeps tables of its own under names beginning `sqlite_`;
    neither is the uploader's data. So before any statement uses the name, the file must define a
    table under it; then it is held to the same rules as every other table read here. Raises
    UnsafeGeoPackage with a fixed sentence.

    The fixed `gpkg_*` names keep `require_plain_table`: when a file lacks one of those, the
    reader's own query says so."""
    if not isinstance(name, str) or "\x00" in name or name.lower().startswith("sqlite_"):
        raise UnsafeGeoPackage(REFUSED_NOT_A_TABLE)
    if _kind(con, name) is None:
        raise UnsafeGeoPackage(REFUSED_NOT_A_TABLE)
    require_plain_table(con, name)


def require_plain_tables(con: sqlite3.Connection, *names: str) -> None:
    for n in names:
        require_plain_table(con, n)
