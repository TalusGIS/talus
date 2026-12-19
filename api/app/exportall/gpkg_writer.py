"""Write one layer or table into a GeoPackage file on disk, a batch of rows at a time.

The download of a single layer builds its file whole in memory, which is why it stops at a row
ceiling. This writer never holds more than one batch: rows go straight into a SQLite file, so the
size of a layer is bounded by the disk and nothing else.

What the file holds, so that it is useful with no Talus beside it:

  * One real column for each field the layer's owner defined, with the field's own type. In the
    database those values sit together in one JSON column; written out that way they would open as
    a single column of braces.
  * A pick-list field keeps its stored code, and the list itself is written in the place the
    GeoPackage standard gives for coded values, so software that reads it can show the words.
  * The server's own columns after them: the row's id, its notes, who made and last changed it and
    when.
  * A spatial index, filled as the rows are written, with the triggers the standard asks for so the
    index stays right if the file is edited later.
  * A table listing the layer's attachments and where each file sits in the archive.

Nothing is dropped without saying so. A value that does not fit its field's type (old data, a type
changed later, a whole number too long for a decimal column) is kept as text in a column beside it. A value stored under a name that is no field
of the layer is kept in one last column as JSON. Both are counted.

Everything here is plain file work and blocks; the caller runs it off the event loop.
"""
from __future__ import annotations

import json
import sqlite3
import struct
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Iterable, Mapping, Sequence

from .. import datetime_value
from .names import table_name as safe_table_name

_APPLICATION_ID = 0x47504B47  # 'GPKG', the standard's mark in the SQLite header
_USER_VERSION = 10300         # GeoPackage 1.3

_WGS84_WKT = (
    'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
    'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]'
)
_SCHEMA_EXTENSION = "http://www.geopackage.org/spec/#extension_schema"
_RTREE_EXTENSION = "http://www.geopackage.org/spec120/#extension_rtree"

# A field's type -> the column type written. The same words the field-schema export uses, so a file
# from here reads back through the import door with its types intact.
_COLUMN_TYPE = {"text": "TEXT", "number": "DOUBLE", "date": "DATE", "datetime": "DATETIME", "boolean": "BOOLEAN",
                "coded": "TEXT"}
_NUMBER_COLUMN_TYPE = {
    "short_integer": "SMALLINT", "long_integer": "MEDIUMINT", "float": "FLOAT", "double": "DOUBLE",
}
# What each whole-number column can hold. A number outside it would be written and then read back as a
# different number, so it is kept as text beside the column instead, and counted.
_WHOLE_NUMBERS = {"short_integer": (-32768, 32767), "long_integer": (-2147483648, 2147483647)}

# The server's own columns, in the order they follow the owner's fields.
_SERVER_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("notes", "TEXT", "Notes"),
    ("id", "TEXT", "The row's id in Talus"),
    ("created_at", "DATETIME", "When the row was made"),
    ("created_by", "TEXT", "Who made the row"),
    ("updated_at", "DATETIME", "When the row was last changed"),
    ("updated_by", "TEXT", "Who last changed the row"),
    ("ai_provenance", "TEXT", "Record of any AI assistance on the row, as JSON"),
)
_AS_STORED_SUFFIX = "__as_stored"
_OTHER_VALUES = "talus_other_values"
ATTACHMENTS_TABLE = "talus_attachments"
_ATTACHMENT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("feature_fid", "INTEGER"), ("feature_id", "TEXT"), ("file_name", "TEXT"), ("path", "TEXT"),
    ("content_type", "TEXT"), ("size_bytes", "INTEGER"), ("added_at", "DATETIME"), ("added_by", "TEXT"),
    ("captured_at", "DATETIME"),
)


@dataclass(frozen=True)
class FieldSpec:
    """One field the layer's owner defined."""
    key: str
    label: str
    data_type: str                      # text | number | date | datetime | boolean | coded
    numeric_subtype: str | None = None  # short_integer | long_integer | float | double
    pick_list: str | None = None        # the id of its pick-list, when coded


@dataclass(frozen=True)
class PickList:
    name: str
    values: tuple[tuple[str, str], ...]  # (code, words), in the list's own order


@dataclass(frozen=True)
class LayerSpec:
    layer_id: str
    display_name: str
    fields: tuple[FieldSpec, ...]
    pick_lists: Mapping[str, PickList] = field(default_factory=dict)
    geometry_type: str | None = None  # POINT, MULTIPOLYGON ...; None for a table with no geometry
    srid: int | None = None
    srs_organization: str = "EPSG"
    srs_code: int | None = None
    srs_definition: str | None = None
    has_z: bool = False
    has_m: bool = False


@dataclass
class WriteStats:
    rows: int = 0
    attachments: int = 0
    not_as_typed: dict[str, int] = field(default_factory=dict)  # field key -> values kept as text
    text_columns: dict[str, str] = field(default_factory=dict)  # field key -> the column that text is in
    other_values: int = 0                                       # rows holding a value under no field
    other_values_column: str | None = None                      # the column those are in
    renamed_columns: dict[str, str] = field(default_factory=dict)  # server column -> name it was given
    extent: tuple[float, float, float, float] | None = None


def _q(name: str) -> str:
    """A SQLite identifier, quoted."""
    return '"' + str(name).replace('"', '""') + '"'


def geopackage_binary(srid: int, wkb: bytes) -> bytes:
    """Little-endian WKB wrapped as the standard's geometry blob: 'GP', version 0, flags (header in
    little-endian, no envelope), the coordinate system's id, then the WKB."""
    return b"GP" + bytes([0x00, 0x01]) + struct.pack("<i", int(srid)) + bytes(wkb)


def split_geometry_type(postgis_type: str | None, coord_dimension: int | None) -> tuple[str, bool, bool]:
    """(the standard's geometry type name, has Z, has M) from what PostGIS records for a column.
    PostGIS writes a measured type with a trailing M ('POINTM') and counts Z in the dimension."""
    name = (postgis_type or "GEOMETRY").upper()
    dims = int(coord_dimension or 2)
    has_m = dims == 4
    if name.endswith("ZM"):
        return name[:-2], True, True
    if name.endswith("M"):
        name, has_m = name[:-1], True
    if name.endswith("Z"):
        return name[:-1], True, has_m
    return name, dims - (1 if has_m else 0) >= 3, has_m


def _timestamp(value: Any) -> str | None:
    """A time as the standard writes it: UTC, to the millisecond, ending in Z."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(timezone.utc)
        return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"
    return str(value)


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, separators=(",", ":"), default=str)


def _decimal_holds(value: int, decimal: float) -> bool:
    """Whether a decimal column gives this whole number back. A decimal has room for about 16 digits,
    so a longer number is either held exactly, or held as its nearest neighbour. The neighbour still
    gives the number back when the number is the shortest way to write it: 1e23, or a measurement with
    more noughts than the column has room for, is read back as what was stored. A 17-digit parcel
    number is not, and comes back as a different parcel."""
    return int(decimal) == value or Decimal(repr(decimal)) == value


def fit_value(spec: FieldSpec, value: Any) -> tuple[Any, bool]:
    """(what goes in the field's column, whether the value fitted the field's type). A value that
    does not fit is never bent to the type: its column is left empty and the caller keeps the value
    as text beside it."""
    if value is None:
        return None, True
    kind = spec.data_type
    if kind in ("text", "coded"):
        return _as_text(value), True
    if kind == "boolean":
        return (1 if value else 0, True) if isinstance(value, bool) else (None, False)
    if kind == "date":
        if isinstance(value, str) and len(value) == 10:
            try:
                date.fromisoformat(value)
            except ValueError:
                return None, False
            return value, True
        return None, False
    if kind == "datetime":
        # Stored as YYYY-MM-DDTHH:MM:SSZ (V123). The standard writes a DATETIME with milliseconds.
        if isinstance(value, str):
            try:
                if datetime_value.to_stored(value) == value:
                    return value[:-1] + ".000Z", True
            except ValueError:
                pass
        return None, False
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None, False
        if spec.numeric_subtype in _WHOLE_NUMBERS:
            if isinstance(value, float):
                if not value.is_integer():  # also says no for infinity and not-a-number
                    return None, False
                value = int(value)
            lowest, highest = _WHOLE_NUMBERS[spec.numeric_subtype]
            return (value, True) if lowest <= value <= highest else (None, False)
        try:
            decimal = float(value)
        except OverflowError:  # a whole number too large for any decimal column
            return None, False
        if decimal != decimal or abs(decimal) == float("inf"):
            return None, False
        if isinstance(value, int) and not _decimal_holds(value, decimal):
            return None, False
        return decimal, True
    return _as_text(value), True  # a type this writer has not heard of is kept as text


class GeoPackageLayerWriter:
    """One layer into one file. Use: open(), write_rows() as often as needed, write_attachments()
    as often as needed, close(). On any failure call abort() and delete the file."""

    def __init__(self, path: str, spec: LayerSpec):
        self.path = path
        self.spec = spec
        self.table = safe_table_name(spec.display_name)
        self.stats = WriteStats()
        self._con: sqlite3.Connection | None = None
        self._spatial = spec.geometry_type is not None
        self._field_columns: list[tuple[FieldSpec, str]] = []
        self._server_columns: list[tuple[str, str]] = []  # (source name, column name)
        self._insert_sql = ""
        self._extra_columns: dict[str, str] = {}  # the name asked for -> the column it became
        self._taken: set[str] = set()
        self._next_fid = 1
        self._attachments_ready = False
        self._field_keys = frozenset(f.key for f in spec.fields)

    # -- set-up ------------------------------------------------------------------------------

    def open(self) -> None:
        # check_same_thread off: the caller hands each batch to a worker thread, one at a time.
        con = sqlite3.connect(self.path, check_same_thread=False)
        self._con = con
        con.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
        con.execute(f"PRAGMA user_version = {_USER_VERSION}")
        # The file is new and is thrown away whole if the export fails, so it needs no journal.
        con.execute("PRAGMA journal_mode = OFF")
        con.execute("PRAGMA synchronous = OFF")
        self._create_core_tables(con)
        self._create_layer_table(con)
        con.commit()

    def _create_core_tables(self, con: sqlite3.Connection) -> None:
        spec = self.spec
        con.execute(
            "CREATE TABLE gpkg_spatial_ref_sys ("
            " srs_name TEXT NOT NULL, srs_id INTEGER NOT NULL PRIMARY KEY, organization TEXT NOT NULL,"
            " organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT)"
        )
        srs_rows = [
            ("Undefined cartesian SRS", -1, "NONE", -1, "undefined", None),
            ("Undefined geographic SRS", 0, "NONE", 0, "undefined", None),
            ("WGS 84 geodetic", 4326, "EPSG", 4326, _WGS84_WKT, None),
        ]
        if self._spatial and spec.srid not in (None, 4326, 0, -1):
            srs_rows.append((
                f"{spec.srs_organization}:{spec.srs_code or spec.srid}", int(spec.srid),
                spec.srs_organization or "NONE", int(spec.srs_code or spec.srid),
                spec.srs_definition or "undefined", None,
            ))
        con.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", srs_rows)
        con.execute(
            "CREATE TABLE gpkg_contents ("
            " table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,"
            " description TEXT DEFAULT '', last_change DATETIME NOT NULL"
            " DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),"
            " min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER)"
        )
        con.execute(
            "CREATE TABLE gpkg_geometry_columns ("
            " table_name TEXT NOT NULL, column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL,"
            " srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL,"
            " CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name))"
        )
        con.execute(
            "CREATE TABLE gpkg_extensions ("
            " table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL, definition TEXT NOT NULL,"
            " scope TEXT NOT NULL, CONSTRAINT ge_tce UNIQUE (table_name, column_name, extension_name))"
        )
        con.executemany(
            "INSERT INTO gpkg_extensions VALUES (?, NULL, 'gpkg_schema', ?, 'read-write')",
            [("gpkg_data_columns", _SCHEMA_EXTENSION), ("gpkg_data_column_constraints", _SCHEMA_EXTENSION)],
        )
        con.execute(
            "CREATE TABLE gpkg_data_columns ("
            " table_name TEXT NOT NULL, column_name TEXT NOT NULL, name TEXT, title TEXT, description TEXT,"
            " mime_type TEXT, constraint_name TEXT, CONSTRAINT pk_gdc PRIMARY KEY (table_name, column_name),"
            " CONSTRAINT gdc_tn UNIQUE (table_name, name))"
        )
        con.execute(
            "CREATE TABLE gpkg_data_column_constraints ("
            " constraint_name TEXT NOT NULL, constraint_type TEXT NOT NULL, value TEXT,"
            " min NUMERIC, min_is_inclusive BOOLEAN, max NUMERIC, max_is_inclusive BOOLEAN, description TEXT,"
            " CONSTRAINT gdcc_ntv UNIQUE (constraint_name, constraint_type, value))"
        )

    def _create_layer_table(self, con: sqlite3.Connection) -> None:
        spec, table = self.spec, self.table
        taken = {"fid", "geom"}
        columns = ['"fid" INTEGER PRIMARY KEY']
        if self._spatial:
            columns.append(f'"geom" {spec.geometry_type}')

        labels_seen: set[str] = set()
        pick_list_names: dict[str, str] = {}
        for f in spec.fields:
            column = f.key
            while column.lower() in taken:  # two fields may not share a column, whatever their case
                column += "_"
            taken.add(column.lower())
            self._field_columns.append((f, column))
            col_type = _NUMBER_COLUMN_TYPE.get(f.numeric_subtype or "") if f.data_type == "number" else None
            columns.append(f"{_q(column)} {col_type or _COLUMN_TYPE.get(f.data_type, 'TEXT')}")

            constraint = None
            plist = spec.pick_lists.get(f.pick_list) if f.pick_list else None
            if plist is not None:
                constraint = pick_list_names.get(f.pick_list)
                if constraint is None:
                    constraint = f"picklist_{len(pick_list_names) + 1}"
                    pick_list_names[f.pick_list] = constraint
                    con.executemany(
                        "INSERT OR IGNORE INTO gpkg_data_column_constraints"
                        " (constraint_name, constraint_type, value, description) VALUES (?, 'enum', ?, ?)",
                        [(constraint, code, words) for code, words in plist.values],
                    )
            # `name` must be unique in a table by the standard, and two fields may share a label;
            # the label always goes in `title`, and in `name` only the first time it is seen.
            label = f.label or f.key
            name = label if label not in labels_seen else None
            labels_seen.add(label)
            con.execute(
                "INSERT INTO gpkg_data_columns (table_name, column_name, name, title, description, constraint_name)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (table, column, name, label, plist.name if plist else None, constraint),
            )

        for source, col_type, title in _SERVER_COLUMNS:
            column = source
            if column.lower() in taken:  # the owner already has a field of this name: theirs keeps it
                column = f"talus_{source}"
                while column.lower() in taken:
                    column += "_"
                self.stats.renamed_columns[source] = column
            taken.add(column.lower())
            self._server_columns.append((source, column))
            columns.append(f"{_q(column)} {col_type}")
            con.execute(
                "INSERT INTO gpkg_data_columns (table_name, column_name, title) VALUES (?, ?, ?)",
                (table, column, title),
            )
        self._taken = taken

        con.execute(f"CREATE TABLE {_q(table)} (" + ", ".join(columns) + ")")
        con.execute(
            "INSERT INTO gpkg_contents (table_name, data_type, identifier, description, srs_id)"
            " VALUES (?, ?, ?, ?, ?)",
            (table, "features" if self._spatial else "attributes", spec.display_name or table,
             f"Talus layer {spec.layer_id}", int(spec.srid) if self._spatial else None),
        )
        if self._spatial:
            con.execute(
                "INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, ?, ?, ?)",
                (table, spec.geometry_type, int(spec.srid), 1 if spec.has_z else 0, 1 if spec.has_m else 0),
            )
            con.execute(f"CREATE VIRTUAL TABLE {_q(self._rtree)} USING rtree(id, minx, maxx, miny, maxy)")
            con.execute(
                "INSERT INTO gpkg_extensions VALUES (?, 'geom', 'gpkg_rtree_index', ?, 'write-only')",
                (table, _RTREE_EXTENSION),
            )

        names = ["fid"] + (["geom"] if self._spatial else [])
        names += [c for _, c in self._field_columns] + [c for _, c in self._server_columns]
        self._insert_sql = (
            f"INSERT INTO {_q(table)} (" + ", ".join(_q(n) for n in names) + ") VALUES ("
            + ", ".join("?" * len(names)) + ")"
        )

    @property
    def _rtree(self) -> str:
        return f"rtree_{self.table}_geom"

    # -- rows --------------------------------------------------------------------------------

    def write_rows(self, rows: Iterable[Mapping[str, Any]]) -> int:
        """Write one batch. Each row carries the server's columns by name, `props` (the owner's
        fields as one mapping), and for a layer with geometry `_wkb` and its bounds `_minx`,
        `_maxx`, `_miny`, `_maxy`. `objectid`, when present, becomes the row's number in the file,
        so it matches the number desktop software showed for the row."""
        con = self._require_open()
        inserts: list[list[Any]] = []
        index_rows: list[tuple[Any, ...]] = []
        kept_as_text: dict[tuple[str, str], list[tuple[str, int]]] = {}  # (field key, its column) -> values
        others: list[tuple[str, int]] = []

        for row in rows:
            fid = row.get("objectid")
            if fid is None:
                fid = self._next_fid
            self._next_fid = max(self._next_fid, int(fid) + 1)
            values: list[Any] = [fid]
            if self._spatial:
                wkb = row.get("_wkb")
                values.append(geopackage_binary(self.spec.srid, wkb) if wkb is not None else None)
                bounds = (row.get("_minx"), row.get("_maxx"), row.get("_miny"), row.get("_maxy"))
                if wkb is not None and None not in bounds:
                    index_rows.append((fid, *bounds))
                    self._widen_extent(bounds)

            props = row.get("props") or {}
            if not isinstance(props, Mapping):
                props = {}
            for spec, column in self._field_columns:
                stored, fitted = fit_value(spec, props.get(spec.key))
                values.append(stored)
                if not fitted:
                    kept_as_text.setdefault((spec.key, column), []).append((_as_text(props.get(spec.key)), fid))
                    self.stats.not_as_typed[spec.key] = self.stats.not_as_typed.get(spec.key, 0) + 1
            leftover = {k: v for k, v in props.items() if k not in self._field_keys}
            if leftover:
                others.append((json.dumps(leftover, separators=(",", ":"), default=str), fid))

            for source, _column in self._server_columns:
                value = row.get(source)
                if source in ("created_at", "updated_at"):
                    value = _timestamp(value)
                elif source == "ai_provenance":
                    value = None if value is None else _as_text(value)
                elif value is not None and not isinstance(value, (int, float, str)):
                    value = str(value)
                values.append(value)
            inserts.append(values)

        con.executemany(self._insert_sql, inserts)
        if index_rows:
            con.executemany(f"INSERT INTO {_q(self._rtree)} VALUES (?, ?, ?, ?, ?)", index_rows)
        for (key, column), pairs in kept_as_text.items():
            extra = self._extra_column(con, column + _AS_STORED_SUFFIX,
                                       f"Values of {column} that did not fit its type, as stored")
            self.stats.text_columns[key] = extra
            con.executemany(f"UPDATE {_q(self.table)} SET {_q(extra)} = ? WHERE fid = ?", pairs)
        if others:
            extra = self._extra_column(con, _OTHER_VALUES,
                                       "Values stored on the row under a name that is no field of the layer, as JSON")
            self.stats.other_values_column = extra
            con.executemany(f"UPDATE {_q(self.table)} SET {_q(extra)} = ? WHERE fid = ?", others)
            self.stats.other_values += len(others)
        con.commit()
        self.stats.rows += len(inserts)
        return len(inserts)

    def _extra_column(self, con: sqlite3.Connection, wanted: str, title: str) -> str:
        """A text column added the first time it is needed, so a layer with nothing unusual in it
        gets no empty columns."""
        if wanted in self._extra_columns:
            return self._extra_columns[wanted]
        column = wanted
        while column.lower() in self._taken:
            column += "_"
        self._taken.add(column.lower())
        self._extra_columns[wanted] = column
        con.execute(f"ALTER TABLE {_q(self.table)} ADD COLUMN {_q(column)} TEXT")
        con.execute(
            "INSERT INTO gpkg_data_columns (table_name, column_name, title) VALUES (?, ?, ?)",
            (self.table, column, title),
        )
        return column

    def _widen_extent(self, bounds: Sequence[float]) -> None:
        minx, maxx, miny, maxy = bounds
        if self.stats.extent is None:
            self.stats.extent = (minx, miny, maxx, maxy)
            return
        a, b, c, d = self.stats.extent
        self.stats.extent = (min(a, minx), min(b, miny), max(c, maxx), max(d, maxy))

    # -- attachments -------------------------------------------------------------------------

    def write_attachments(self, rows: Iterable[Mapping[str, Any]]) -> int:
        """List a batch of the layer's attachments: which row each belongs to and where its file is
        in the archive. The files themselves are not put in the GeoPackage."""
        con = self._require_open()
        if not self._attachments_ready:
            con.execute(
                f"CREATE TABLE {_q(ATTACHMENTS_TABLE)} (\"fid\" INTEGER PRIMARY KEY AUTOINCREMENT, "
                + ", ".join(f"{_q(n)} {t}" for n, t in _ATTACHMENT_COLUMNS) + ")"
            )
            con.execute(
                "INSERT INTO gpkg_contents (table_name, data_type, identifier, description)"
                " VALUES (?, 'attributes', ?, ?)",
                (ATTACHMENTS_TABLE, f"{self.spec.display_name or self.table} (attachments)",
                 f"Files attached to rows of {self.table}; feature_fid is that table's fid"),
            )
            self._attachments_ready = True
        batch = [
            (r.get("feature_fid"), None if r.get("feature_id") is None else str(r.get("feature_id")),
             r.get("file_name"), r.get("path"), r.get("content_type"), r.get("size_bytes"),
             _timestamp(r.get("added_at")), r.get("added_by"), _timestamp(r.get("captured_at")))
            for r in rows
        ]
        con.executemany(
            f"INSERT INTO {_q(ATTACHMENTS_TABLE)} (" + ", ".join(_q(n) for n, _ in _ATTACHMENT_COLUMNS)
            + ") VALUES (" + ", ".join("?" * len(_ATTACHMENT_COLUMNS)) + ")",
            batch,
        )
        con.commit()
        self.stats.attachments += len(batch)
        return len(batch)

    # -- finish ------------------------------------------------------------------------------

    def close(self) -> WriteStats:
        """Record the layer's bounds, add the index's triggers, and close the file. The triggers
        come last on purpose: they call functions only GeoPackage-aware software provides, so from
        here on plain SQLite can read the table and not change it."""
        con = self._require_open()
        if self._spatial and self.stats.extent is not None:
            con.execute(
                "UPDATE gpkg_contents SET min_x = ?, min_y = ?, max_x = ?, max_y = ? WHERE table_name = ?",
                (*self.stats.extent, self.table),
            )
        if self._spatial:
            for statement in _rtree_triggers(self.table, "geom", "fid"):
                con.execute(statement)
        con.commit()
        con.close()
        self._con = None
        return self.stats

    def abort(self) -> None:
        """Close without finishing. The caller deletes the file."""
        if self._con is not None:
            try:
                self._con.close()
            finally:
                self._con = None

    def _require_open(self) -> sqlite3.Connection:
        if self._con is None:
            raise RuntimeError("the GeoPackage is not open")
        return self._con


def _rtree_triggers(table: str, column: str, pk: str) -> list[str]:
    """The triggers the GeoPackage standard gives for keeping a spatial index in step with its
    table (version 1.2 and 1.3 of the standard, its annex on the index)."""
    t, c, i, r = _q(table), _q(column), _q(pk), _q(f"rtree_{table}_{column}")

    def name(suffix: str) -> str:
        return _q(f"rtree_{table}_{column}_{suffix}")

    bounds = f"ST_MinX(NEW.{c}), ST_MaxX(NEW.{c}), ST_MinY(NEW.{c}), ST_MaxY(NEW.{c})"
    return [
        f"CREATE TRIGGER {name('insert')} AFTER INSERT ON {t} "
        f"WHEN (NEW.{c} NOT NULL AND NOT ST_IsEmpty(NEW.{c})) "
        f"BEGIN INSERT OR REPLACE INTO {r} VALUES (NEW.{i}, {bounds}); END",
        f"CREATE TRIGGER {name('update1')} AFTER UPDATE OF {c} ON {t} "
        f"WHEN OLD.{i} = NEW.{i} AND (NEW.{c} NOTNULL AND NOT ST_IsEmpty(NEW.{c})) "
        f"BEGIN INSERT OR REPLACE INTO {r} VALUES (NEW.{i}, {bounds}); END",
        f"CREATE TRIGGER {name('update2')} AFTER UPDATE OF {c} ON {t} "
        f"WHEN OLD.{i} = NEW.{i} AND (NEW.{c} ISNULL OR ST_IsEmpty(NEW.{c})) "
        f"BEGIN DELETE FROM {r} WHERE id = OLD.{i}; END",
        f"CREATE TRIGGER {name('update3')} AFTER UPDATE ON {t} "
        f"WHEN OLD.{i} != NEW.{i} AND (NEW.{c} NOTNULL AND NOT ST_IsEmpty(NEW.{c})) "
        f"BEGIN DELETE FROM {r} WHERE id = OLD.{i}; "
        f"INSERT OR REPLACE INTO {r} VALUES (NEW.{i}, {bounds}); END",
        f"CREATE TRIGGER {name('update4')} AFTER UPDATE ON {t} "
        f"WHEN OLD.{i} != NEW.{i} AND (NEW.{c} ISNULL OR ST_IsEmpty(NEW.{c})) "
        f"BEGIN DELETE FROM {r} WHERE id IN (OLD.{i}, NEW.{i}); END",
        f"CREATE TRIGGER {name('delete')} AFTER DELETE ON {t} "
        f"WHEN OLD.{c} NOT NULL "
        f"BEGIN DELETE FROM {r} WHERE id = OLD.{i}; END",
    ]
