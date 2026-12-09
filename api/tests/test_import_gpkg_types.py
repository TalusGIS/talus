"""A GeoPackage's column types, as both import doors read them.

No database: the files are built here with SQLite, and one is written by the export of everything's
own layer writer. What is held:

  * a column declared with one of the standard's whole-number names (TINYINT, SMALLINT, MEDIUMINT,
    INTEGER) becomes a whole-number field, short or long, never a text field;
  * a yes/no column, which the standard stores as 1 and 0, becomes a yes/no field whose rows go in;
  * every row of such a file passes the field validator the import runs, through the bulk door and
    through the single-file door;
  * the two doors give the same column the same field type;
  * a file the export writes goes back in whole, with the field types it was written from;
  * a date-and-time column is kept whole, as text, and no row is refused for it;
  * a whole-number column declared wider than 32 bits, holding values that need the width, becomes
    a decimal number, by a look that reads a bounded number of rows and stays inside the budget;
  * a binary column is left out of a bulk import, by name and with the reason, and the rows go in.

The rows are checked by the validator the doors call (`validate_props`) and by the database's
range rule for whole numbers, repeated here because no database is running.
"""
from __future__ import annotations

import base64
import sqlite3
import struct
from datetime import datetime, timezone

import pytest
from gpkg_async import all_rows, first_row, run

from fastapi import HTTPException

from app import gpkg_guard, gpkg_read, gpkg_types
from app import import_jobs_service as svc
from app.exportall.gpkg_writer import FieldSpec, GeoPackageLayerWriter, LayerSpec, geopackage_binary
from app.layer_props import FieldDef, PropsError, validate_props
from app.routers.layer_features import _geopackage_to_features
from app.routers.layer_fields import _geopackage_to_drafts, _normalize_type, _sanitize_key

_RANGE = {"short_integer": (-32768, 32767), "long_integer": (-2147483648, 2147483647)}


def _point(x: float, y: float) -> bytes:
    return geopackage_binary(4326, struct.pack("<BIdd", 1, 1, x, y))


# The columns of the hand-built file: name, declared type, the value in each of its three rows.
_COLUMNS = [
    ("tiny", "TINYINT", (1, 2, None)),
    ("small", "SMALLINT", (120, -5, None)),
    ("medium", "MEDIUMINT", (70000, 12, None)),
    ("whole", "INTEGER", (7, 2000000, None)),
    ("in_service", "BOOLEAN", (1, 0, None)),
    ("flow", "FLOAT", (1.5, 2.25, None)),
    ("pressure", "DOUBLE", (60.125, 55.0, None)),
    ("depth", "REAL", (4.5, 3.0, None)),
    ("installed", "DATE", ("2019-04-23", "2021-11-02", None)),
    ("name", "TEXT", ("H-1", "H-2", None)),
    ("code", "TEXT(10)", ("A", "B", None)),
]


def _hand_built(path: str, columns=_COLUMNS, rows: int = 3) -> str:
    """A feature table as QGIS or GDAL would declare it, with the standard's own type names."""
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, "
        "identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME, min_x DOUBLE, "
        "min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER)")
    con.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, srs_id) "
                "VALUES ('hydrants', 'features', 'hydrants', 4326)")
    con.execute(
        "CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL, "
        "geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('hydrants', 'geom', 'POINT', 4326, 0, 0)")
    declared = ", ".join(f'"{name}" {ctype}' for name, ctype, _values in columns)
    con.execute(f"CREATE TABLE hydrants (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB, {declared})")
    marks = ", ".join("?" for _ in columns)
    for i in range(rows):
        con.execute(f"INSERT INTO hydrants VALUES (NULL, ?, {marks})",
                    [_point(-82.5 + i / 100, 27.3)] + [values[i] for _n, _t, values in columns])
    con.commit()
    con.close()
    return path


def _typed(drafts: list[dict]) -> dict[str, tuple[str, str | None]]:
    return {d["field_key"]: (d["data_type"], d["numeric_subtype"]) for d in drafts}


def _refused(drafts: list[dict], rows: list[dict]) -> list[str]:
    """Every row the import would refuse, with its reason. The columns are matched to fields the
    way both doors match them, the values are checked by the validator both doors call, and a whole
    number is held to its field's range as the database holds it."""
    defs = {d["field_key"]: FieldDef(d["data_type"], None) for d in drafts}
    subtype = {d["field_key"]: d["numeric_subtype"] for d in drafts}
    by_lower = {k.lower(): k for k in defs}
    out: list[str] = []
    for i, row in enumerate(rows):
        if row["error"] is not None:
            out.append(f"row {i}: {row['error']}")
            continue
        props = {}
        for k, v in row["props"].items():
            fk = by_lower.get(str(k).lower()) or by_lower.get(_sanitize_key(str(k)))
            if fk is not None:
                props[fk] = v
        try:
            validate_props(defs, props, zone=gpkg_types.TIME_ZONE)  # as both doors read a GeoPackage
        except PropsError as e:
            out.append(f"row {i}: " + "; ".join(e.errors))
            continue
        for k, v in props.items():
            if v is None or subtype[k] not in _RANGE:
                continue
            low, high = _RANGE[subtype[k]]
            if v != int(v) or not low <= v <= high:
                out.append(f"row {i}: field '{k}' does not fit a {subtype[k]}")
    return out


_EXPECTED = {
    "tiny": ("number", "short_integer"),
    "small": ("number", "short_integer"),
    "medium": ("number", "long_integer"),
    "whole": ("number", "long_integer"),
    "in_service": ("boolean", None),
    "flow": ("number", "float"),
    "pressure": ("number", "double"),
    "depth": ("number", "double"),
    "installed": ("date", None),
    "name": ("text", None),
    "code": ("text", None),
}


# --- the bulk door -------------------------------------------------------------------------------

def test_bulk_door_types_the_standards_columns(tmp_path):
    drafts, family, srid, table = run(svc.sniff_gpkg(_hand_built(str(tmp_path / "h.gpkg"))))
    assert (family, srid, table) == ("point", 4326, "hydrants")
    assert _typed(drafts) == _EXPECTED


def test_bulk_door_takes_every_row(tmp_path):
    path = _hand_built(str(tmp_path / "h.gpkg"))
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(path))
    rows = all_rows(path)
    assert len(rows) == 3
    assert _refused(drafts, rows) == []
    assert [r["props"]["in_service"] for r in rows] == [True, False, None]


# --- the single-file door ------------------------------------------------------------------------

def _single_file(path: str) -> tuple[list[dict], list[dict]]:
    with open(path, "rb") as fh:
        data = fh.read()
    drafts, _meta = run(_geopackage_to_drafts(data))
    _srid, _kind, rows = run(_geopackage_to_features(base64.b64encode(data).decode()))
    return drafts, rows


def test_single_file_door_types_the_standards_columns(tmp_path):
    drafts, _rows = _single_file(_hand_built(str(tmp_path / "h.gpkg")))
    assert _typed(drafts) == _EXPECTED


def test_single_file_door_takes_every_row(tmp_path):
    drafts, rows = _single_file(_hand_built(str(tmp_path / "h.gpkg")))
    assert len(rows) == 3
    assert _refused(drafts, rows) == []
    assert [r["props"]["in_service"] for r in rows] == [True, False, None]


def test_the_two_doors_type_a_column_alike(tmp_path):
    path = _hand_built(str(tmp_path / "h.gpkg"))
    bulk, _family, _srid, _table = run(svc.sniff_gpkg(path))
    single, _rows = _single_file(path)
    assert _typed(bulk) == _typed(single)


# --- a file the export writes --------------------------------------------------------------------

_SIGNS = LayerSpec(
    layer_id="tal_0a1b2c3d",
    display_name="Street Signs",
    fields=(
        FieldSpec("height_ft", "Height (ft)", "number", "double"),
        FieldSpec("post_count", "Posts", "number", "short_integer"),
        FieldSpec("asset_no", "Asset number", "number", "long_integer"),
        FieldSpec("weight", "Weight", "number", "float"),
        FieldSpec("installed", "Installed", "date"),
        FieldSpec("reflective", "Reflective", "boolean"),
        FieldSpec("comment", "Comment", "text"),
    ),
    geometry_type="POINT", srid=4326, srs_organization="EPSG", srs_code=4326,
    srs_definition='GEOGCS["WGS 84"]',
)


def _exported(path: str, count: int = 4) -> str:
    writer = GeoPackageLayerWriter(path, _SIGNS)
    writer.open()
    rows = []
    for i in range(1, count + 1):
        x, y = -82.5 + i / 100, 27.3
        rows.append({
            "id": f"00000000-0000-0000-0000-{i:012d}", "objectid": i, "notes": None,
            "created_at": datetime(2026, 12, 5, 14, 30, 15, tzinfo=timezone.utc), "created_by": "Pat Example",
            "updated_at": None, "updated_by": None, "ai_provenance": None,
            "props": {"height_ft": 7.5, "post_count": i, "asset_no": 100000 + i, "weight": 2.5,
                      "installed": "2020-06-01", "reflective": i % 2 == 0, "comment": "ok"},
            "_wkb": struct.pack("<BIdd", 1, 1, x, y), "_minx": x, "_maxx": x, "_miny": y, "_maxy": y,
        })
    writer.write_rows(rows)
    writer.close()
    return path


def test_a_file_the_export_writes_goes_back_in_whole_through_the_bulk_door(tmp_path):
    path = _exported(str(tmp_path / "signs.gpkg"))
    drafts, family, _srid, _table = run(svc.sniff_gpkg(path))
    assert family == "point"
    typed = _typed(drafts)
    for f in _SIGNS.fields:
        assert typed[f.key] == (f.data_type, f.numeric_subtype), f.key
    rows = all_rows(path)
    assert len(rows) == 4
    assert _refused(drafts, rows) == []
    assert [r["props"]["reflective"] for r in rows] == [False, True, False, True]


def test_a_file_the_export_writes_goes_back_in_whole_through_the_single_file_door(tmp_path):
    drafts, rows = _single_file(_exported(str(tmp_path / "signs.gpkg")))
    typed = _typed(drafts)
    for f in _SIGNS.fields:
        assert typed[f.key] == (f.data_type, f.numeric_subtype), f.key
    assert len(rows) == 4
    assert _refused(drafts, rows) == []


# --- the checks above can fail -------------------------------------------------------------------

def test_a_value_that_does_not_fit_its_column_is_still_refused(tmp_path):
    """SQLite lets a column hold anything. A yes/no column holding something other than 1 or 0,
    words in a whole-number column, and a number too large for a 16-bit column are each refused,
    one row each, and the rows beside them go in."""
    columns = [
        ("in_service", "BOOLEAN", (1, 2, "maybe", 0)),
        ("small", "SMALLINT", (5, 6, 7, 40000)),
        ("medium", "MEDIUMINT", ("twelve", 1, 2, 3)),
    ]
    path = _hand_built(str(tmp_path / "odd.gpkg"), columns, rows=4)
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(path))
    refused = _refused(drafts, all_rows(path))
    assert len(refused) == 4
    assert "field 'medium' must be a number" in refused[0]
    assert "field 'in_service' must be true or false" in refused[1]
    assert "field 'in_service' must be true or false" in refused[2]
    assert "field 'small' does not fit a short_integer" in refused[3]


@pytest.mark.parametrize("declared", ["mediumint", "MediumInt", " MEDIUMINT ", "MEDIUMINT(9)"])
def test_a_type_name_is_read_whatever_its_case_or_width(tmp_path, declared):
    path = _hand_built(str(tmp_path / "c.gpkg"), [("n", declared, (1, 2, 3))])
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(path))
    assert _typed(drafts) == {"n": ("number", "long_integer")}
    single, _rows = _single_file(path)
    assert _typed(single) == {"n": ("number", "long_integer")}


# --- the reading itself --------------------------------------------------------------------------

@pytest.mark.parametrize("declared, expected", [
    ("BOOLEAN", ("boolean", None)),
    ("TINYINT", ("number", "short_integer")),
    ("SMALLINT", ("number", "short_integer")),
    ("MEDIUMINT", ("number", "long_integer")),
    ("INT", ("number", "long_integer")),
    ("INTEGER", ("number", "long_integer")),
    ("FLOAT", ("number", "float")),
    ("DOUBLE", ("number", "double")),
    ("REAL", ("number", "double")),
    ("TEXT", ("text", None)),
    ("TEXT(255)", ("text", None)),
    ("DATE", ("date", None)),
    ("DATETIME", ("datetime", None)),
    ("TIMESTAMP", ("datetime", None)),
    # not the standard's, but written by other software: read as they were before
    ("NUMERIC", ("number", "double")),
    ("VARCHAR(40)", ("text", None)),
    ("BIGINT", ("number", "long_integer")),
    ("INT8", ("number", "long_integer")),
    # nothing knows these
    ("BLOB", (None, None)),
    ("", (None, None)),
    (None, (None, None)),
    ("GEOMETRYCOLLECTION", (None, None)),
])
def test_every_declared_type_has_one_reading(declared, expected):
    assert gpkg_types.column_type(declared) == expected


@pytest.mark.parametrize("stored, read", [
    (1, True), (0, False), (None, None),
    (2, 2), (-1, -1), ("1", "1"), ("true", "true"), (1.5, 1.5), (b"\x01", b"\x01"),
])
def test_only_one_and_zero_are_a_yes_or_a_no(stored, read):
    out = gpkg_types.yes_no(stored)
    assert out == read and type(out) is type(read)


# --- a date and a time ---------------------------------------------------------------------------

def test_a_date_and_time_column_makes_the_type_and_reads_zoneless_times_as_utc(tmp_path):
    """DATETIME (and a TIMESTAMP column, which some tools write) makes a date-and-time field at both
    doors. The standard stores UTC, so a time the file wrote with no zone is read as UTC; one with an
    offset keeps its instant. Every value lands in the one stored spelling."""
    columns = [
        ("inspected", "DATETIME", ("2026-12-05T14:30:15.000Z", "2026-12-06T01:00:00", "2026-12-05 09:30:00-05:00")),
        ("logged", "TIMESTAMP", ("2026-07-01T12:00:00Z", None, "1899-12-30T00:00:00")),
    ]
    path = _hand_built(str(tmp_path / "t.gpkg"), columns)
    bulk, _family, _srid, _table = run(svc.sniff_gpkg(path))
    single, single_rows = _single_file(path)
    assert _typed(bulk) == _typed(single) == {"inspected": ("datetime", None), "logged": ("datetime", None)}
    bulk_rows = all_rows(path)
    assert _refused(bulk, bulk_rows) == [] and _refused(single, single_rows) == []
    defs = {d["field_key"]: FieldDef(d["data_type"], None) for d in bulk}
    stored = []
    for row in bulk_rows:
        props = dict(row["props"])
        validate_props(defs, props, zone=gpkg_types.TIME_ZONE)
        stored.append((props["inspected"], props["logged"]))
    assert stored == [("2026-12-05T14:30:15Z", "2026-07-01T12:00:00Z"),
                      ("2026-12-06T01:00:00Z", None),
                      ("2026-12-05T14:30:00Z", "1899-12-30T00:00:00Z")]


def test_a_date_and_time_column_refuses_what_is_not_a_time(tmp_path):
    """SQLite lets a DATETIME column hold anything. A number or words in it are refused by the
    field's name, never guessed at; a day alone carries no time and is refused too."""
    columns = [("inspected", "DATETIME", ("2026-12-05T14:30:00Z", 46000.5, "next tuesday"))]
    path = _hand_built(str(tmp_path / "t.gpkg"), columns)
    single, single_rows = _single_file(path)
    refused = _refused(single, single_rows)
    assert len(refused) == 2 and all("'inspected' must be a date and time" in r for r in refused)


def test_a_date_column_holding_a_time_is_refused_not_cut(tmp_path):
    columns = [("built", "DATE", ("2026-12-05", "2026-12-05T14:30:00Z", None))]
    path = _hand_built(str(tmp_path / "t.gpkg"), columns)
    single, single_rows = _single_file(path)
    assert _typed(single) == {"built": ("date", None)}
    refused = _refused(single, single_rows)
    assert len(refused) == 1 and "'built' must be a valid date" in refused[0]


# --- whole numbers wider than 32 bits ------------------------------------------------------------

_WIDE = [
    ("pin", "INTEGER", (123456789012, 123456789013, None)),   # a parcel number
    ("seen_ms", "INT", (1776959682000, 5, None)),             # a time in milliseconds
    ("below", "INTEGER", (-5000000000, 1, None)),
    ("count", "INTEGER", (7, 2147483647, -2147483648)),       # the two ends of 32 bits still fit
    ("asset", "MEDIUMINT", (70000, 12, None)),
    ("words", "INTEGER", (3, "zzz", 4)),                      # text in the column decides nothing
]
_WIDE_TYPED = {
    "pin": ("number", "double"), "seen_ms": ("number", "double"), "below": ("number", "double"),
    "count": ("number", "long_integer"), "asset": ("number", "long_integer"),
    "words": ("number", "long_integer"),
}


def test_a_column_that_needs_more_than_32_bits_becomes_a_decimal_number(tmp_path):
    path = _hand_built(str(tmp_path / "w.gpkg"), _WIDE)
    bulk, _family, _srid, _table = run(svc.sniff_gpkg(path))
    single, single_rows = _single_file(path)
    assert _typed(bulk) == _WIDE_TYPED
    assert _typed(single) == _WIDE_TYPED
    # every row but the one holding words in a number column goes in, through both doors
    assert _refused(bulk, all_rows(path)) == ["row 1: field 'words' must be a number"]
    assert _refused(single, single_rows) == ["row 1: field 'words' must be a number"]


def test_typed_the_old_way_the_wide_values_are_refused(tmp_path):
    """The check above can fail: with the column left a long whole number, as it was, both rows
    holding a parcel number are refused."""
    path = _hand_built(str(tmp_path / "w.gpkg"), _WIDE[:1])
    old_way = [dict(svc._draft("pin", "number", set(), "long_integer"))]
    assert len(_refused(old_way, all_rows(path))) == 2


def test_a_column_declared_32_bits_is_not_widened(tmp_path):
    """MEDIUMINT promises 32 bits. A value past that broke the file's own promise: it is refused,
    one row, and the field stays a whole number."""
    columns = [("asset", "MEDIUMINT", (5000000000, 12, 13))]
    path = _hand_built(str(tmp_path / "m.gpkg"), columns)
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(path))
    assert _typed(drafts) == {"asset": ("number", "long_integer")}
    assert _refused(drafts, all_rows(path)) == ["row 0: field 'asset' does not fit a long_integer"]


def test_the_look_reads_a_bounded_number_of_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(gpkg_types, "_LOOK_ROWS", 2)
    columns = [("pin", "INTEGER", (1, 2, 123456789012))]   # large only after the rows looked at
    path = _hand_built(str(tmp_path / "late.gpkg"), columns)
    # Read here, not through the reading process, which cannot see the patched bound.
    con = gpkg_read.open_path(path, gpkg_guard.PREVIEW_BUDGET_OPS, None)
    try:
        assert gpkg_read.sniff(con)["wide"] == []
    finally:
        con.close()


def test_the_look_reads_fewer_rows_when_there_are_many_columns():
    """200 whole-number columns: 10,000 rows, not 100,000, so the work stays a small share of the
    budget. Read from the statement SQLite is given."""
    con = sqlite3.connect(":memory:")
    names = [f"n{i}" for i in range(250)]
    con.execute("CREATE TABLE t (" + ", ".join(f"{n} INTEGER" for n in names) + ")")
    seen: list[str] = []
    con.set_trace_callback(seen.append)
    assert gpkg_types.past_32_bits(con, "t", names) == set()
    statement = next(s for s in seen if "LIMIT" in s)
    assert statement.endswith("LIMIT 10000)")
    assert "n199" in statement and "n200" not in statement   # and no more than 200 columns


def test_the_look_names_each_column_once_and_quoted(tmp_path):
    """A column's name is the uploader's text. It goes into the statement once, quoted."""
    odd = 'pin"; DROP TABLE hydrants; --'
    con = sqlite3.connect(str(tmp_path / "q.sqlite"))
    con.execute('CREATE TABLE hydrants ("' + odd.replace('"', '""') + '" INTEGER)')
    con.execute("INSERT INTO hydrants VALUES (123456789012)")
    seen: list[str] = []
    con.set_trace_callback(seen.append)
    assert gpkg_types.past_32_bits(con, "hydrants", [odd]) == {odd}
    statement = next(s for s in seen if "LIMIT" in s)
    assert statement.count("DROP TABLE") == 1
    assert con.execute("SELECT count(*) FROM hydrants").fetchone()[0] == 1


def test_a_look_stopped_by_the_budget_is_the_too_costly_refusal(tmp_path, monkeypatch):
    """The look runs under the same budget as the rest of the read. Stopped, it is the same fixed
    sentence any too-costly file gets, through both doors, never an error page."""
    columns = [("pin", "INTEGER", tuple(range(5000)))]
    path = _hand_built(str(tmp_path / "big.gpkg"), columns, rows=5000)
    monkeypatch.setattr(gpkg_guard, "PREVIEW_BUDGET_OPS", 2000)
    with pytest.raises(HTTPException) as bulk:
        run(svc.sniff_gpkg(path))
    assert bulk.value.status_code == 422 and bulk.value.detail == gpkg_guard.TOO_COSTLY
    with open(path, "rb") as fh:
        data = fh.read()
    with pytest.raises(HTTPException) as single:
        run(_geopackage_to_drafts(data))
    assert single.value.status_code == 422 and single.value.detail == gpkg_guard.TOO_COSTLY


def test_a_damaged_file_decides_nothing_and_breaks_nothing(tmp_path):
    """The look is the first read of the rows themselves. Where they cannot be read, the types
    stay as declared and neither door fails for it; the import that follows reports the damage."""
    columns = [("pin", "INTEGER", tuple(123456789012 + i for i in range(3000))),
               ("name", "TEXT", tuple("x" * 200 for _ in range(3000)))]
    path = _hand_built(str(tmp_path / "torn.gpkg"), columns, rows=3000)
    con = sqlite3.connect(path)
    page_size = con.execute("PRAGMA page_size").fetchone()[0]
    root = con.execute("SELECT rootpage FROM sqlite_master WHERE name = 'hydrants'").fetchone()[0]
    con.close()
    with open(path, "r+b") as fh:           # overwrite the table's own first page
        fh.seek((root - 1) * page_size)
        fh.write(b"\xff" * page_size)
    with pytest.raises(sqlite3.DatabaseError):   # the file is damaged where the rows are
        sqlite3.connect(path).execute("SELECT max(pin) FROM hydrants").fetchone()
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(path))
    assert _typed(drafts) == {"pin": ("number", "long_integer"), "name": ("text", None)}
    with open(path, "rb") as fh:
        single, _meta = run(_geopackage_to_drafts(fh.read()))
    assert _typed(single) == {"pin": ("number", "long_integer"), "name": ("text", None)}


# --- a binary column -----------------------------------------------------------------------------

_WITH_PHOTO = [
    ("name", "TEXT", ("a", "b", None)),
    ("photo", "BLOB", (b"\x89PNG\r\n", None, b"\x00\x01")),
    ("count", "MEDIUMINT", (1, 2, 3)),
]


def test_a_binary_column_is_left_out_of_a_bulk_import_and_named(tmp_path):
    path = _hand_built(str(tmp_path / "p.gpkg"), _WITH_PHOTO)
    drafts, family, srid, table, left_out = run(svc.sniff_gpkg_columns(path))
    assert _typed(drafts) == {"name": ("text", None), "count": ("number", "long_integer")}
    assert left_out == [{"name": "photo", "reason": gpkg_types.BINARY_REASON}]
    rows = all_rows(path)
    assert len(rows) == 3 and _refused(drafts, rows) == []
    # the older call gives the same four things and no list
    assert run(svc.sniff_gpkg(path)) == (drafts, family, srid, table)


def test_the_bulk_reader_does_not_send_a_binary_column(tmp_path):
    """The column is left out of the rows as well as the fields: even a layer with a text field of the
    same name is not handed the bytes, which every row holding a value used to be refused for."""
    path = _hand_built(str(tmp_path / "p.gpkg"), _WITH_PHOTO)
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(path))
    rows = all_rows(path)
    assert all("photo" not in r["props"] for r in rows)
    old_way = drafts + [dict(svc._draft("photo", "text", set()))]
    assert _refused(old_way, rows) == []


def test_the_list_of_columns_left_out_is_bounded(tmp_path):
    columns = [(f"photo_{i}_" + "x" * 300, "BLOB", (None, None, None)) for i in range(60)]
    path = _hand_built(str(tmp_path / "many.gpkg"), columns + [("name", "TEXT", ("a", "b", "c"))])
    _drafts, _family, _srid, _table, left_out = run(svc.sniff_gpkg_columns(path))
    assert len(left_out) == 50
    assert all(len(c["name"]) <= 100 for c in left_out)


def test_the_single_file_door_still_names_a_binary_column_in_its_preview(tmp_path):
    """That door shows a preview, where a column it cannot make a field for is a row marked
    'unknown data type'. Unchanged: the rows go in without the column."""
    drafts, rows = _single_file(_hand_built(str(tmp_path / "p.gpkg"), _WITH_PHOTO))
    photo = next(d for d in drafts if d["field_key"] == "photo")
    assert _normalize_type(photo["data_type"]) is None
    kept = [d for d in drafts if d["field_key"] != "photo"]
    assert _refused(kept, rows) == []


def test_a_type_name_nothing_knows_is_a_text_field_in_a_bulk_import(tmp_path):
    columns = [("odd", "WIDGET" + "Z" * 5000, ("a", "b", None))]
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(_hand_built(str(tmp_path / "o.gpkg"), columns)))
    assert _typed(drafts) == {"odd": ("text", None)}
