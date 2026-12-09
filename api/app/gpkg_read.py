"""What the import doors read out of an uploaded GeoPackage: the SQLite work, and nothing else.

This runs only in the short-lived process `gpkg_child` starts for one read; the api itself never opens
an uploaded GeoPackage. It loads nothing of the server's configuration, database or web framework, so
that process holds no secret and no address. Every function here takes a connection `open_path` or
`open_bytes` made and guarded, and returns plain values; turning them into fields, features and
answers is the api's work, done on its side of the pipe.

A refusal is raised as `Refused(code)`, never as free text: the api answers each code with a sentence
of its own.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Iterator

from . import gpkg_geometry, gpkg_guard, gpkg_types


class Refused(Exception):
    """The file cannot be read as asked. `code` is one of a fixed set the api knows; `names` is set
    only for "multiple_tables"."""

    def __init__(self, code: str, names: list[str] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.names = names or []


def open_path(path: str, budget_ops: int, clock: gpkg_guard.Clock | None) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    gpkg_guard.guard(con, budget_ops, clock)
    return con


def open_bytes(data: bytes, budget_ops: int, clock: gpkg_guard.Clock | None) -> sqlite3.Connection:
    """The two single-file doors hand the file over as bytes; it is loaded the way they loaded it."""
    con = sqlite3.connect(":memory:")
    try:
        con.deserialize(data)
        con.execute("PRAGMA schema_version")  # forces a read: raises if this is not a SQLite file
    except sqlite3.DatabaseError:
        con.close()
        raise Refused("unreadable") from None
    gpkg_guard.guard(con, budget_ops, clock)
    return con


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


# --- the bulk door: the look at upload, then the rows ---------------------------------------------

def sniff(con: sqlite3.Connection) -> dict[str, Any]:
    """The layer's table, geometry type and column, its CRS, its columns, and which whole-number
    columns hold values past 32 bits among the first rows."""
    gpkg_guard.require_plain_table(con, "gpkg_geometry_columns")
    row = con.execute(
        "SELECT table_name, geometry_type_name, srs_id, column_name "
        "FROM gpkg_geometry_columns LIMIT 1"
    ).fetchone()
    if row is None:
        raise Refused("no_layer")
    table, gtype, srs_id, geom_col = row
    # the file's own, ordinary table: a view / virtual table / generated column is refused
    gpkg_guard.require_layer_table(con, table)
    cols = [list(c) for c in con.execute(f"PRAGMA table_info({gpkg_guard.quote_ident(table)})").fetchall()
            if not c[5] and c[1] != geom_col]  # not the key, not the shape
    wide = gpkg_types.past_32_bits(con, table, [c[1] for c in cols if gpkg_types.may_pass_32_bits(c[2])])
    return {"table": table, "gtype": gtype, "srs_id": srs_id, "cols": cols, "wide": sorted(wide)}


Row = tuple[list[Any], "str | None", "bytes | None", "str | None"]


def rows(con: sqlite3.Connection, skip: int) -> tuple[Any, list[str], Iterator[Row]]:
    """(the layer's declared geometry type, the attribute columns, every row after the first `skip`).
    A row is (values in the columns' order, family, WKB, error).

    The `fid` column and columns declared binary are not read: no field holds either, and the bulk
    door says at upload that a binary column is left out."""
    gpkg_guard.require_plain_table(con, "gpkg_geometry_columns")
    found = con.execute(
        "SELECT table_name, geometry_type_name, column_name FROM gpkg_geometry_columns LIMIT 1"
    ).fetchone()
    if found is None:
        raise Refused("no_layer")
    table, gtype, geom_col = found
    gpkg_guard.require_layer_table(con, table)
    q = gpkg_guard.quote_ident(table)
    info = con.execute(f"PRAGMA table_info({q})").fetchall()
    if geom_col not in [i[1] for i in info]:
        raise Refused("no_layer")
    attrs = [i[1] for i in info
             if i[1] != geom_col and str(i[1]).lower() != "fid" and not gpkg_types.is_binary(i[2])]
    # The standard stores a yes/no value as the integer 1 or 0; the field check wants true or false.
    yes_no = gpkg_types.yes_no_columns(info)
    flags = [c in yes_no for c in attrs]
    sel = ", ".join(gpkg_guard.quote_ident(c) for c in [geom_col] + attrs)
    cur = con.execute(f"SELECT {sel} FROM {q} LIMIT -1 OFFSET ?", (max(0, int(skip)),))

    def _each():
        for row in cur:
            values = [gpkg_types.yes_no(v) if f else v for v, f in zip(row[1:], flags)]
            fam, wkb = (None, None)
            if isinstance(row[0], (bytes, bytearray)):
                try:
                    fam, wkb = gpkg_geometry.gpkg_geometry(bytes(row[0]))
                except Exception:  # noqa: BLE001 — a malformed shape is a row error
                    fam, wkb = None, None
            if wkb is None:
                yield values, None, None, "missing or unreadable geometry"
            else:
                yield values, fam, wkb, None

    return gtype, attrs, _each()


# --- the single-file door ------------------------------------------------------------------------

def features(con: sqlite3.Connection) -> tuple[int, list[str], Iterator[Row]]:
    """(the layer's CRS, the attribute columns, every row). The first feature table by name, as this
    door has always read."""
    gpkg_guard.require_plain_table(con, "gpkg_geometry_columns")
    gc = con.execute(
        "SELECT table_name, column_name, srs_id FROM gpkg_geometry_columns ORDER BY table_name"
    ).fetchall()
    if not gc:
        raise Refused("no_feature_table")
    table, geomcol, srs_id = gc[0][0], gc[0][1], int(gc[0][2])
    gpkg_guard.require_layer_table(con, table)
    qt = gpkg_guard.quote_ident(table)
    info = con.execute(f"PRAGMA table_info({qt})").fetchall()
    attr_cols = [r[1] for r in info if r[1] != geomcol and r[1].lower() != "fid"]
    yes_no = gpkg_types.yes_no_columns(info)
    flags = [c in yes_no for c in attr_cols]
    sel = ", ".join(gpkg_guard.quote_ident(c) for c in [geomcol] + attr_cols)
    cur = con.execute(f"SELECT {sel} FROM {qt}")

    def _each():
        for row in cur:
            values = [gpkg_types.yes_no(v) if f else v for v, f in zip(row[1:], flags)]
            fam, wkb = (None, None)
            if isinstance(row[0], (bytes, bytearray)):
                fam, wkb = gpkg_geometry.gpkg_geometry(bytes(row[0]))
            if fam is None:
                yield values, None, None, "unreadable or unsupported geometry"
            else:
                yield values, fam, wkb, None

    return srs_id, attr_cols, _each()


# --- the schema preview and Add from file ---------------------------------------------------------

def schema(con: sqlite3.Connection) -> dict[str, Any]:
    """Everything the field preview reads from the file: the one table, its geometry columns, the
    labels and constraints of the Schema extension, its columns, the wide whole-number columns, and
    its row count."""
    if not _has_table(con, "gpkg_contents"):
        raise Refused("no_contents")
    gpkg_guard.require_plain_table(con, "gpkg_contents")
    names = [r[0] for r in con.execute(
        "SELECT table_name FROM gpkg_contents WHERE data_type IN ('features','attributes') ORDER BY table_name")]
    if not names:
        raise Refused("no_tables")
    if len(names) > 1:
        raise Refused("multiple_tables", [str(n)[:200] for n in names[:50]])
    tbl = names[0]
    gpkg_guard.require_layer_table(con, tbl)
    q = gpkg_guard.quote_ident(tbl)

    geomcols: list[str] = []
    gtype_name = None
    srs_id = None
    if _has_table(con, "gpkg_geometry_columns"):
        gpkg_guard.require_plain_table(con, "gpkg_geometry_columns")
        try:
            gc_rows = con.execute(
                "SELECT column_name, geometry_type_name, srs_id FROM gpkg_geometry_columns WHERE table_name=?",
                (tbl,)).fetchall()
        except sqlite3.OperationalError as exc:
            if gpkg_guard.is_budget_stop(exc) or gpkg_guard.is_view_stop(exc):
                raise
            # A minimal gpkg_geometry_columns (e.g. our own schema-only export) lacks the spec columns —
            # the geometry-column SET still matters for field skipping; family/srid just stay unknown.
            gc_rows = [(r[0], None, None) for r in con.execute(
                "SELECT column_name FROM gpkg_geometry_columns WHERE table_name=?", (tbl,))]
        geomcols = [r[0] for r in gc_rows]
        if gc_rows:
            gtype_name, srs_id = gc_rows[0][1], gc_rows[0][2]

    labels: dict[str, Any] = {}
    col_constraint: dict[str, Any] = {}
    if _has_table(con, "gpkg_data_columns"):
        gpkg_guard.require_plain_table(con, "gpkg_data_columns")
        for r in con.execute(
                "SELECT column_name, title, name, constraint_name FROM gpkg_data_columns WHERE table_name=?", (tbl,)):
            if r[1] or r[2]:
                labels[r[0]] = r[1] or r[2]
            if r[3]:
                col_constraint[r[0]] = r[3]
    constraint_defs: dict[str, list[Any]] = {}
    if _has_table(con, "gpkg_data_column_constraints"):
        gpkg_guard.require_plain_table(con, "gpkg_data_column_constraints")
        for r in con.execute("SELECT constraint_name, constraint_type, min, max FROM gpkg_data_column_constraints"):
            constraint_defs.setdefault(r[0], [r[1], r[2], r[3]])  # first row per name: (type, min, max)

    table_info = [list(i) for i in con.execute(f"PRAGMA table_info({q})").fetchall()]
    wide = gpkg_types.past_32_bits(con, tbl, [
        i[1] for i in table_info
        if i[1] not in geomcols and not i[5] and gpkg_types.may_pass_32_bits(i[2])])
    # Counted a row at a time, so the budget and the clock can stop it like any other read.
    try:
        count: int | None = con.execute(f"SELECT count(*) FROM (SELECT 1 FROM {q} LIMIT -1 OFFSET 0)").fetchone()[0]
    except sqlite3.Error as exc:
        if gpkg_guard.is_budget_stop(exc):
            raise
        count = None
    return {"table": tbl, "geomcols": geomcols, "gtype_name": gtype_name, "srs_id": srs_id,
            "labels": labels, "col_constraint": col_constraint, "constraint_defs": constraint_defs,
            "table_info": table_info, "wide": sorted(wide), "count": count}
