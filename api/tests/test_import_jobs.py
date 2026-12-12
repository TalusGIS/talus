"""9d bulk-import door — pure-function guards (decision-9d-bulk-import.md §8).

No live DB, no stack: the archive fences and the sniffers' DRAFT CONTRACT are pure and
testable, and both are the parts whose silent failure is expensive.

★ The headline test is `test_draft_shape_is_the_field_import_contract`. On 2026-08-21 the
sniffers emitted camelCase drafts (`fieldKey`/`dataType`) while the shared field-import core
reads snake_case (`field_key`/`data_type`), so EVERY draft was rejected with "unknown data
type ''" — and the router ignored the returned summary. A 330,645-row county import
"succeeded" with 0 failed rows and every attribute silently dropped: geometry-only layer,
empty props. Row counts looked perfect; the data was gutted. The guard below fails the
moment a draft stops speaking the core's dialect.
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import struct
import zipfile

import pytest
from gpkg_async import all_rows, first_row, run
import shapefile  # pyshp
from fastapi import HTTPException

from app import import_jobs_service as svc
from app.routers.layer_fields import _normalize_type


# --- fixtures: real files, built in-process ------------------------------------------------------

def _write_shapefile(dir_path: str, *, name: str = "pts", with_prj: bool = True) -> None:
    w = shapefile.Writer(os.path.join(dir_path, name))
    w.field("ADDNUMBER", "C", size=12)
    w.field("COUNT", "N", size=9)
    w.field("HEIGHT", "F", size=13, decimal=3)
    w.field("OBJECTID", "N", size=9)      # reserved on the ESRI door -> must be RENAMED, not lost
    w.point(-82.5, 27.3)
    w.record("4141", 7, 1.5, 1)
    w.close()
    if with_prj:
        with open(os.path.join(dir_path, f"{name}.prj"), "w", encoding="utf-8") as fh:
            fh.write('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
                     'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')


def _gpkg(path: str) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, "
                "geometry_type_name TEXT, srs_id INTEGER)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('feats', 'geom', 'POINT', 4326)")
    con.execute("CREATE TABLE feats (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT, qty INTEGER, val REAL)")
    con.commit()
    con.close()


# --- ★ the draft contract ------------------------------------------------------------------------

_HOUSE_KEYS = {"field_key", "_renamed_from", "label", "data_type", "required",
               "default_value", "default_kind", "constraints", "numeric_subtype"}


def _assert_house_drafts(drafts: list[dict]) -> None:
    assert drafts, "the sniffer produced no drafts at all"
    for d in drafts:
        # snake_case dialect, exactly what _run_field_import reads
        assert set(d) == _HOUSE_KEYS, f"draft keys drifted from the core's contract: {sorted(d)}"
        assert d["field_key"], "empty field_key — the core would record it as an anonymous error row"
        # the exact check that silently rejected every draft in the 2026-08-21 bug
        assert _normalize_type(d["data_type"]) is not None, f"unknown data type {d['data_type']!r}"


def test_draft_shape_is_the_field_import_contract_shp(tmp_path):
    _write_shapefile(str(tmp_path))
    drafts, family, srid, shp = svc.sniff_shp(str(tmp_path))
    assert family == "point" and shp == "pts.shp" and srid == 4326
    _assert_house_drafts(drafts)
    keys = {d["field_key"] for d in drafts}
    # §3.1 reserved-name rename must fire (and be legible), never silently drop the column
    assert "objectid_src" in keys and "objectid" not in keys
    assert next(d for d in drafts if d["field_key"] == "objectid_src")["_renamed_from"] == "OBJECTID"
    # dbf types map to the house vocabulary
    by_key = {d["field_key"]: d for d in drafts}
    assert by_key["addnumber"]["data_type"] == "text"
    assert by_key["count"]["data_type"] == "number" and by_key["count"]["numeric_subtype"] == "long_integer"
    assert by_key["height"]["numeric_subtype"] == "double"


def test_draft_shape_is_the_field_import_contract_gpkg(tmp_path):
    p = str(tmp_path / "x.gpkg")
    _gpkg(p)
    drafts, family, srid, table = run(svc.sniff_gpkg(p))
    assert family == "point" and srid == 4326 and table == "feats"
    _assert_house_drafts(drafts)
    by_key = {d["field_key"]: d["data_type"] for d in drafts}
    assert by_key == {"name": "text", "qty": "number", "val": "number"}  # fid + geom excluded


def test_draft_shape_is_the_field_import_contract_geojson(tmp_path):
    p = str(tmp_path / "x.geojson")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-82.5, 27.3]},
             "properties": {"name": "a", "n": 3, "f": 1.25, "b": True}}]}, fh)
    drafts, family, srid = svc.sniff_geojson(p)
    assert family == "point" and srid == 4326
    _assert_house_drafts(drafts)
    assert {d["field_key"]: d["data_type"] for d in drafts} == {
        "name": "text", "n": "number", "f": "number", "b": "boolean"}


# --- GeoJSON field typing: the sniff must agree with what the validator will accept --------------
#
# `_iter_geojson` hands values to the insert untouched, and the field validator refuses a value
# its field's type cannot hold. So a column typed from too little evidence refuses real rows. The
# first cut typed every column from the FIRST feature alone, and a feature layer copied from an
# ArcGIS service lost every row: the service writes a date as epoch milliseconds, a whole number
# far past 32 bits, and the column was typed long_integer.

_INT32 = (-2147483648, 2147483647)


def _geojson_file(tmp_path, rows: list[dict]) -> str:
    p = str(tmp_path / "typed.geojson")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-82.5, 27.3]},
             "properties": r} for r in rows]}, fh)
    return p


def _refusals(drafts: list[dict], rows: list[dict]) -> list[str]:
    """Every (row, column) the field validator would refuse, by the validator's own rules for
    text / number / boolean / date and the two integer subtypes. Empty = the whole file goes in."""
    by_label = {d["label"]: d for d in drafts}
    out = []
    for i, r in enumerate(rows):
        for k, v in r.items():
            if v is None:
                continue
            d = by_label.get(k)
            if d is None:
                out.append(f"row {i}: {k} has no field")
                continue
            dt, sub = d["data_type"], d["numeric_subtype"]
            is_num = isinstance(v, (int, float)) and not isinstance(v, bool)
            if dt == "text" and not isinstance(v, str):
                out.append(f"row {i}: {k} must be text")
            elif dt == "boolean" and not isinstance(v, bool):
                out.append(f"row {i}: {k} must be true or false")
            elif dt == "date" and not (isinstance(v, str) and len(v) == 10):
                out.append(f"row {i}: {k} must be a date")
            elif dt == "number" and not is_num:
                out.append(f"row {i}: {k} must be a number")
            elif dt == "number" and sub == "long_integer":
                if v != int(v):
                    out.append(f"row {i}: {k} must be a whole number")
                elif not _INT32[0] <= v <= _INT32[1]:
                    out.append(f"row {i}: {k} is out of range for a long integer")
    return out


def test_geojson_epoch_millisecond_column_is_not_a_long_integer(tmp_path):
    """The reported failure: every row carries a 13-digit whole number in one column."""
    rows = [{"stopid": i, "lastupdate": 1776959682000 + i} for i in range(1, 6)]
    drafts, _family, _srid = svc.sniff_geojson(_geojson_file(tmp_path, rows))
    _assert_house_drafts(drafts)
    by_key = {d["field_key"]: d for d in drafts}
    assert by_key["lastupdate"]["data_type"] == "number"
    assert by_key["lastupdate"]["numeric_subtype"] == "double"
    assert by_key["stopid"]["numeric_subtype"] == "long_integer"   # an ordinary id stays an integer
    assert _refusals(drafts, rows) == []


def test_geojson_typing_reads_past_the_first_feature(tmp_path):
    rows = [
        {"count": None, "height": 3, "seen": None, "note": None},
        {"count": 7, "height": 2.5, "seen": "2026-04-23", "note": "a", "late": 1},
        {"count": 9, "height": 4, "seen": "2026-04-24", "note": None, "late": 2},
    ]
    drafts, _family, _srid = svc.sniff_geojson(_geojson_file(tmp_path, rows))
    _assert_house_drafts(drafts)
    typed = {d["field_key"]: (d["data_type"], d["numeric_subtype"]) for d in drafts}
    assert typed == {
        "count": ("number", "long_integer"),   # null in the first feature — was typed text
        "height": ("number", "double"),         # a decimal after a whole number
        "seen": ("date", None),                 # YYYY-MM-DD strings
        "note": ("text", None),
        "late": ("number", "long_integer"),     # a column the first feature does not carry
    }
    assert _refusals(drafts, rows) == []


def test_geojson_number_shape_is_tracked_past_the_type_sample(tmp_path):
    """One oversized value and one decimal, both beyond the per-column sample, still widen."""
    from app.routers.layer_fields import _SNIFF_SAMPLE

    rows = [{"big": i, "frac": i} for i in range(_SNIFF_SAMPLE + 5)]
    rows.append({"big": 5000000000, "frac": 0.5})
    drafts, _family, _srid = svc.sniff_geojson(_geojson_file(tmp_path, rows))
    typed = {d["field_key"]: d["numeric_subtype"] for d in drafts}
    assert typed == {"big": "double", "frac": "double"}
    assert _refusals(drafts, rows) == []


def test_refusal_model_catches_the_first_feature_typing(tmp_path):
    """The fixture must be able to fail: typed the old way (first feature only), the same rows
    are refused. Without this the three tests above could pass on a model that refuses nothing."""
    rows = [{"lastupdate": 1776959682000}, {"lastupdate": 1776959694000}]
    old_way = [dict(svc._draft("lastupdate", "number", set(), "long_integer"))]
    assert len(_refusals(old_way, rows)) == 2


def test_geojson_new_key_per_feature_cannot_grow_the_draft_list(tmp_path):
    from app.routers.layer_fields import _MAX_IMPORT_FIELDS

    rows = [{f"k{i}": i} for i in range(_MAX_IMPORT_FIELDS * 3)]
    drafts, _family, _srid = svc.sniff_geojson(_geojson_file(tmp_path, rows))
    # one past the cap: enough for the shared core to refuse the file with "too many fields"
    assert len(drafts) == _MAX_IMPORT_FIELDS + 1


# --- GeoJSON geometry: checked before the database, one row at a time ---------------------------
#
# The database reads a coordinate that is not a number as 0, and stores NaN, an infinity, a line of
# one point and an open ring as they come. So `_iter_geojson` runs the structural check the other
# GeoJSON doors run, and a geometry that fails it is that row's error: the rows around it go in.

_GOOD_POINT = '{"type": "Point", "coordinates": [-82.5, 27.3]}'
_RING = "[[0, 0], [1, 0], [1, 1], [0, 0]]"


def _geometries_file(tmp_path, geometries: list[str]) -> str:
    """A FeatureCollection written as text, so a number arrives as a file would carry it."""
    p = str(tmp_path / "shapes.geojson")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write('{"type": "FeatureCollection", "features": [%s]}' % ", ".join(
            '{"type": "Feature", "properties": {"n": %d}, "geometry": %s}' % (i, g) for i, g in enumerate(geometries)))
    return p


@pytest.mark.parametrize("bad", [
    '{"type": "Point", "coordinates": [null, 27]}',
    '{"type": "Point", "coordinates": ["abc", 27]}',
    '{"type": "Point", "coordinates": [true, 27]}',
    '{"type": "Point", "coordinates": [NaN, 27]}',
    '{"type": "Point", "coordinates": [-82.5, Infinity]}',
    '{"type": "Point", "coordinates": [-Infinity, 27]}',
    '{"type": "Point", "coordinates": [1e999, 27]}',                            # read as an infinity
    '{"type": "Point", "coordinates": [1%s, 27]}' % ("0" * 400),                # a whole number no float can hold
    '{"type": "Point", "coordinates": [-82.5, 27.3, NaN]}',                     # a height that is not finite
    '{"type": "Point", "coordinates": [-82.5]}',
    '{"type": "Point", "coordinates": {"x": -82.5, "y": 27.3}}',
    '{"type": "MultiPoint", "coordinates": [[1, 2], [null, 3]]}',
    '{"type": "LineString", "coordinates": [[1, 2]]}',                          # a line of one point
    '{"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6], [7, "8"]]]}',
    '{"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]}',           # three points are no ring
    '{"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}',   # a ring left open
    '{"type": "Polygon", "coordinates": [%s, [[0, 0], [Infinity, 0], [1, 1], [0, 0]]]}' % _RING,
    '{"type": "MultiPolygon", "coordinates": [[%s], [[[0, 0], [1, 0], [1, 1], [0, 1]]]]}' % _RING,
])
def test_a_geojson_geometry_the_database_would_misread_is_that_rows_error(tmp_path, bad):
    rows = list(svc._iter_geojson(_geometries_file(tmp_path, [_GOOD_POINT, bad, _GOOD_POINT])))
    assert [r["error"] is None for r in rows] == [True, False, True]            # the file goes on past it
    assert rows[1]["error"].startswith("invalid geometry: ")
    assert rows[1]["geom"] is None and rows[1]["family"] is None and rows[1]["props"] == {"n": 1}
    assert rows[0]["geom"] == {"type": "Point", "coordinates": [-82.5, 27.3]} and rows[0]["family"] == "point"


def test_a_geojson_geometry_whose_type_is_not_text_is_a_row_error_not_a_crash(tmp_path):
    rows = list(svc._iter_geojson(_geometries_file(tmp_path, [
        _GOOD_POINT, '{"type": ["Point"], "coordinates": [1, 2]}', '{"type": {"a": 1}, "coordinates": [1, 2]}', _GOOD_POINT])))
    assert [r["error"] for r in rows] == [None, "missing or unsupported geometry", "missing or unsupported geometry", None]


def test_well_formed_geojson_geometries_and_ones_with_none_are_treated_as_before(tmp_path):
    good = [
        _GOOD_POINT,
        '{"type": "Point", "coordinates": [-82.5, 27.3, 12.5]}',
        '{"type": "Point", "coordinates": [-82.5, 27.3, null]}',        # a height that is no number is dropped with the height
        '{"type": "Point", "coordinates": [500000, 4000000]}',          # not longitude and latitude: not this check's question
        '{"type": "MultiPoint", "coordinates": [[1, 2], [3, 4]]}',
        '{"type": "LineString", "coordinates": [[1, 2], [3, 4]]}',
        '{"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6], [7, 8]]]}',
        '{"type": "Polygon", "coordinates": [%s]}' % _RING,
        '{"type": "MultiPolygon", "coordinates": [[%s], [%s]]}' % (_RING, _RING),
    ]
    none = ["null", '{"type": "Point", "coordinates": []}',
            '{"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [NaN, 1]}]}']
    rows = list(svc._iter_geojson(_geometries_file(tmp_path, good + none)))
    assert [r["error"] for r in rows] == [None] * len(good) + ["missing or unsupported geometry"] * len(none)
    assert [r["geom"] for r in rows[:len(good)]] == [json.loads(g) for g in good]


# --- the structural check itself, as every GeoJSON door calls it --------------------------------

def _depths(value) -> list[dict]:
    """One geometry of each kind the check knows, with `value` as one coordinate at its deepest
    level, never in the first position (so a check that looked only at the start would miss it)."""
    bad = [value, 1]
    ring_with = [[0, 0], [1, 0], bad, [0, 0]]
    ring = [[0, 0], [1, 0], [1, 1], [0, 0]]
    return [
        {"type": "Point", "coordinates": [1, value]},
        {"type": "MultiPoint", "coordinates": [[1, 2], bad]},
        {"type": "LineString", "coordinates": [[1, 2], [3, 4], bad]},
        {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6], bad]]},
        {"type": "Polygon", "coordinates": [ring, ring_with]},
        {"type": "MultiPolygon", "coordinates": [[ring], [ring, ring_with]]},
    ]


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, False, "abc", "1.5", None, [1], {}])
def test_the_shape_check_refuses_a_coordinate_that_is_not_a_finite_number_at_every_depth(value):
    from app.routers.layer_features import _validate_geojson_geometry

    for geometry in _depths(value):
        assert _validate_geojson_geometry(geometry) == "coordinate values must be finite numbers", geometry["type"]


def test_the_shape_check_answers_for_a_whole_number_no_float_can_hold():
    """`math.isfinite` raises on such a number; the check must answer, not raise, or one feature
    would fail a whole file."""
    from app.routers.layer_features import _validate_geojson_geometry

    for geometry in _depths(10 ** 400) + _depths(-(10 ** 400)):
        assert _validate_geojson_geometry(geometry) == "coordinate values must be finite numbers", geometry["type"]


@pytest.mark.parametrize("height", [float("nan"), float("inf"), float("-inf"), 10 ** 400])
def test_the_shape_check_refuses_a_height_that_is_a_number_but_not_a_finite_one(height):
    """The stored shape is flat, but the height is still there when a position is reprojected, and
    a NaN or infinite height can turn the whole position into NaN."""
    from app.routers.layer_features import _validate_geojson_geometry

    high = [1, 2, height]
    ring = [[0, 0], [1, 0], [1, 1], [0, 0]]
    for geometry in [
        {"type": "Point", "coordinates": high},
        {"type": "MultiPoint", "coordinates": [[1, 2], high]},
        {"type": "LineString", "coordinates": [[3, 4], high]},
        {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6], high]]},
        {"type": "Polygon", "coordinates": [ring, [[0, 0], [1, 0], high, [0, 0]]]},
        {"type": "MultiPolygon", "coordinates": [[ring], [[[0, 0], [1, 0], high, [0, 0]]]]},
    ]:
        assert _validate_geojson_geometry(geometry) == "coordinate values must be finite numbers", geometry["type"]


@pytest.mark.parametrize("position", [[1, 2], [1.5, -2.5], [1, 2, 3.5], [1, 2, 0], [1, 2, None], [1, 2, "high"], [500000, 4000000]])
def test_the_shape_check_takes_a_finite_position_with_or_without_a_height(position):
    from app.routers.layer_features import _validate_geojson_geometry

    ring = [[0, 0], [1, 0], position, [0, 0]]
    for geometry in [
        {"type": "Point", "coordinates": position},
        {"type": "MultiPoint", "coordinates": [position]},
        {"type": "LineString", "coordinates": [[3, 4], position]},
        {"type": "MultiLineString", "coordinates": [[[5, 6], position]]},
        {"type": "Polygon", "coordinates": [ring]},
        {"type": "MultiPolygon", "coordinates": [[ring]]},
    ]:
        assert _validate_geojson_geometry(geometry) is None, geometry["type"]


def test_one_very_large_shape_in_a_file_is_imported(tmp_path):
    """A flood zone or a coastline can be one shape of several hundred thousand points. The import job and
    a web source load it, as every other kind of file does; only the doors where one shape is one request
    keep the limit."""
    import math

    from app.import_jobs_service import _iter_geojson
    from app.routers.layer_features import _validate_geojson_geometry
    from app.websource.reader import raw_feature

    n = 120_000
    ring = [[-82 + math.cos(2 * math.pi * i / n), 27 + math.sin(2 * math.pi * i / n)] for i in range(n)]
    shape = {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}
    feature = {"type": "Feature", "properties": {"name": "big"}, "geometry": shape}
    path = tmp_path / "big.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature]}), encoding="utf-8")
    (row,) = list(_iter_geojson(str(path)))
    assert (row["family"], row["error"]) == ("polygon", None)
    assert raw_feature(feature, [])["error"] is None
    assert "too many vertices" in _validate_geojson_geometry(shape)
    # the limit apart, the same checks are made
    open_ring = {"type": "Polygon", "coordinates": [ring]}
    assert "closed" in _validate_geojson_geometry(open_ring, max_vertices=None)


def test_data_table_import_shares_the_32_bit_rule():
    """The data-table Import types GeoJSON and CSV columns with the same sampler."""
    from app.routers.layer_fields import _geojson_to_drafts, _new_sniff, _sniff_csv_cell, _sniffed_type

    doc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]},
         "properties": {"big": 1776959682000, "small": 12}}]}
    drafts, _meta = _geojson_to_drafts(json.dumps(doc).encode())
    typed = {d["field_key"]: d["numeric_subtype"] for d in drafts}
    assert typed == {"big": "double", "small": "long_integer"}

    acc = _new_sniff()
    for cell in ("12", "1776959682000"):
        _sniff_csv_cell(acc, cell)
    assert _sniffed_type(acc) == ("number", "double")


def test_sniffer_field_keys_match_the_workers_props_matcher(tmp_path):
    """The worker matches a source column to a field with _sanitize_key; if the sniffer used a
    private slug the fields would exist but every value would land in unmatched (silent loss)."""
    from app.routers.layer_fields import _sanitize_key

    _write_shapefile(str(tmp_path))
    drafts, _f, _s, _shp = svc.sniff_shp(str(tmp_path))
    for d in drafts:
        source_name = d["_renamed_from"] or d["label"]
        assert _sanitize_key(source_name) == d["field_key"]


# --- archive fences ------------------------------------------------------------------------------

def _zip_with(entries: list[tuple[str, bytes]], path: str) -> str:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries:
            z.writestr(name, data)
    return path


def test_zip_slip_entry_is_refused_by_name(tmp_path):
    p = _zip_with([("../../evil.txt", b"x"), ("ok.shp", b"y")], str(tmp_path / "s.zip"))
    dest = tmp_path / "out"; dest.mkdir()
    with pytest.raises(HTTPException) as e:
        svc.validate_and_extract_zip(p, str(dest))
    assert e.value.status_code == 422 and "evil.txt" in str(e.value.detail)
    assert not (tmp_path.parent / "evil.txt").exists()
    assert not any(dest.iterdir()), "a refused archive must leave nothing behind"


def test_absolute_path_entry_is_refused(tmp_path):
    p = _zip_with([("/etc/passwd", b"x")], str(tmp_path / "a.zip"))
    dest = tmp_path / "out"; dest.mkdir()
    with pytest.raises(HTTPException) as e:
        svc.validate_and_extract_zip(p, str(dest))
    assert e.value.status_code == 422


def test_symlink_entry_is_refused(tmp_path):
    p = str(tmp_path / "l.zip")
    with zipfile.ZipFile(p, "w") as z:
        info = zipfile.ZipInfo("link")
        info.external_attr = (0o120777 << 16)  # S_IFLNK
        z.writestr(info, "/etc/passwd")
    dest = tmp_path / "out"; dest.mkdir()
    with pytest.raises(HTTPException) as e:
        svc.validate_and_extract_zip(p, str(dest))
    assert e.value.status_code == 422 and "symlink" in str(e.value.detail)


def test_decompression_budget_stops_a_bomb(tmp_path, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "import_max_unpacked_mb", 1)
    p = _zip_with([("big.bin", b"\0" * (4 * 1024 * 1024))], str(tmp_path / "b.zip"))
    dest = tmp_path / "out"; dest.mkdir()
    with pytest.raises(HTTPException) as e:
        svc.validate_and_extract_zip(p, str(dest))
    assert e.value.status_code == 413


def test_duplicate_member_names_are_refused(tmp_path):
    p = _zip_with([("a/x.shp", b"1"), ("b/x.shp", b"2")], str(tmp_path / "d.zip"))
    dest = tmp_path / "out"; dest.mkdir()
    with pytest.raises(HTTPException) as e:
        svc.validate_and_extract_zip(p, str(dest))
    assert e.value.status_code == 422


# --- malformed input is 4xx, never a 500 (the P6 precedent) --------------------------------------

def test_corrupt_zip_is_422(tmp_path):
    p = tmp_path / "junk.zip"; p.write_bytes(b"not a zip at all")
    dest = tmp_path / "out"; dest.mkdir()
    with pytest.raises(HTTPException) as e:
        svc.validate_and_extract_zip(str(p), str(dest))
    assert e.value.status_code == 422


def test_zip_without_shp_member_is_422(tmp_path):
    (tmp_path / "readme.txt").write_text("no shapefile here")
    with pytest.raises(HTTPException) as e:
        svc.sniff_shp(str(tmp_path))
    assert e.value.status_code == 422 and ".shp" in str(e.value.detail)


def test_corrupt_gpkg_is_422(tmp_path):
    p = tmp_path / "x.gpkg"; p.write_bytes(b"definitely not sqlite")
    with pytest.raises(HTTPException) as e:
        run(svc.sniff_gpkg(str(p)))
    assert e.value.status_code == 422


def test_gpkg_without_feature_layer_is_422(tmp_path):
    p = str(tmp_path / "empty.gpkg")
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, "
                "geometry_type_name TEXT, srs_id INTEGER)")
    con.commit(); con.close()
    with pytest.raises(HTTPException) as e:
        run(svc.sniff_gpkg(p))
    assert e.value.status_code == 422


def test_invalid_geojson_is_422(tmp_path):
    p = tmp_path / "x.geojson"; p.write_text("{not json")
    with pytest.raises(HTTPException) as e:
        svc.sniff_geojson(str(p))
    assert e.value.status_code == 422


def test_geojson_without_features_is_422(tmp_path):
    p = tmp_path / "x.geojson"; p.write_text('{"type":"FeatureCollection","features":[]}')
    with pytest.raises(HTTPException) as e:
        svc.sniff_geojson(str(p))
    assert e.value.status_code == 422


def test_unsupported_geometry_type_is_422(tmp_path):
    p = tmp_path / "x.geojson"
    p.write_text('{"type":"FeatureCollection","features":[{"type":"Feature",'
                 '"geometry":{"type":"GeometryCollection","geometries":[]},"properties":{}}]}')
    with pytest.raises(HTTPException) as e:
        svc.sniff_geojson(str(p))
    assert e.value.status_code == 422


def test_shapefile_without_prj_reports_no_srid(tmp_path):
    """No .prj => srid None => the door demands an explicit source_srid (the county HARN case)."""
    _write_shapefile(str(tmp_path), with_prj=False)
    _drafts, _family, srid, _shp = svc.sniff_shp(str(tmp_path))
    assert srid is None


# --- staging jail --------------------------------------------------------------------------------

def test_job_dir_is_derived_from_the_job_id_only():
    """A client filename must never reach a path component."""
    root = svc.staging_root()
    d = svc.job_dir("3351af56-1b22-4977-ae5a-1d9209dbd7c7")
    assert d == os.path.join(root, "3351af56-1b22-4977-ae5a-1d9209dbd7c7")
    assert os.path.commonpath([root, d]) == root


def test_reap_staging_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(svc.settings, "import_staging_dir", str(tmp_path))
    jid = "0" * 8 + "-0000-0000-0000-" + "0" * 12
    os.makedirs(svc.job_dir(jid), exist_ok=True)
    svc.reap_staging(jid)
    svc.reap_staging(jid)  # second call must not raise
    assert not os.path.exists(svc.job_dir(jid))


# --- CSV parsing ---------------------------------------------------------------------------------
# ★ The format shipped 2026-09-03 with NO unit tests while every other format carried sniff and
# negative coverage here. These are the baseline: the draft contract, the CRS-family split, the
# sniff↔iterator agreement, and the three 422s.

def _csv(tmp_path, body: str, name: str = "x.csv") -> str:
    p = str(tmp_path / name)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(body)
    return p


def test_draft_shape_is_the_field_import_contract_csv(tmp_path):
    p = _csv(tmp_path, "lon,lat,name,qty,val\n-82.5,27.3,a,3,1.25\n")
    drafts, family, srid = svc.sniff_csv(p)
    assert family == "point" and srid == 4326
    _assert_house_drafts(drafts)
    assert {d["field_key"]: d["data_type"] for d in drafts} == {
        "name": "text", "qty": "number", "val": "number"}  # lon/lat become geometry, not fields


def test_projected_xy_reports_no_srid_so_the_caller_must_declare_it(tmp_path):
    """lat/lon-family ⇒ 4326; a projected x/y pair has no defensible default, so the sniff
    reports None and the router's existing "supply source_srid" 422 fires."""
    p = _csv(tmp_path, "easting,northing,name\n500000,4649776,a\n")
    _drafts, family, srid = svc.sniff_csv(p)
    assert family == "point" and srid is None


def test_sniff_and_iterator_share_one_per_column_decision(tmp_path):
    """The 2,977-refusal contract (2b33573): a column the SAMPLE typed text must not receive
    numbers from later numeric-looking cells, or the E4 validator refuses every such row."""
    body = "lon,lat,trunk_height\n-82.5,27.3,10-15\n" + "".join(
        f"-82.5,27.3,{i}\n" for i in range(50))
    p = _csv(tmp_path, body)
    drafts, _f, _s = svc.sniff_csv(p)
    assert {d["field_key"]: d["data_type"] for d in drafts} == {"trunk_height": "text"}
    for r in svc._iter_csv(p):
        assert isinstance(r["props"]["trunk_height"], str)


def test_csv_without_coordinate_columns_is_422(tmp_path):
    p = _csv(tmp_path, "name,qty\na,1\n")
    with pytest.raises(HTTPException) as e:
        svc.sniff_csv(p)
    assert e.value.status_code == 422 and "no coordinate columns" in e.value.detail


def test_ambiguous_coordinate_columns_are_422(tmp_path):
    p = _csv(tmp_path, "lon,lng,lat,name\n-82.5,-82.5,27.3,a\n")
    with pytest.raises(HTTPException) as e:
        svc.sniff_csv(p)
    assert e.value.status_code == 422 and "multiple coordinate-candidate" in e.value.detail


def test_empty_csv_is_422(tmp_path):
    with pytest.raises(HTTPException) as e:
        svc.sniff_csv(_csv(tmp_path, ""))
    assert e.value.status_code == 422


@pytest.mark.parametrize("cell", ["01234", "007", "-01", "00"])
def test_leading_zero_identifiers_survive_as_text(tmp_path, cell):
    """A ZIP, FIPS code, parcel PIN or well ID is an identifier, not a number. int() renders
    '01234' as 1234 and the staged file is reaped on completion, so the original is gone."""
    assert svc._csv_num(cell) == cell
    p = _csv(tmp_path, f"lon,lat,zip\n-82.5,27.3,{cell}\n")
    drafts, _f, _s = svc.sniff_csv(p)
    assert {d["field_key"]: d["data_type"] for d in drafts} == {"zip": "text"}
    rows = list(svc._iter_csv(p))
    assert rows[0]["props"]["zip"] == cell  # verbatim, not coerced


def test_plain_zero_and_decimals_are_still_numbers():
    """The leading-zero rule must not swallow legitimate numerics."""
    assert svc._csv_num("0") == 0
    assert svc._csv_num("0.5") == 0.5
    assert svc._csv_num("-0.25") == -0.25
    assert svc._csv_num("42") == 42


@pytest.mark.parametrize("cell", ["nan", "NaN", "inf", "-inf", "Infinity", "1e999", "9" * 5000])
def test_non_finite_spellings_never_become_numbers(cell):
    """float() accepts every one of these. As a COORDINATE they pass an isinstance() guard and
    PostGIS stores them without complaint — ST_IsValid(POINT(NaN NaN)) is even true."""
    assert svc._csv_num(cell) == cell


@pytest.mark.parametrize("cell", ["1_000", "١٢٣", "１２３"])
def test_python_literal_spellings_a_csv_never_means_stay_text(cell):
    """int()/float() accept underscores and non-ASCII digit systems; a spreadsheet does not."""
    assert svc._csv_num(cell) == cell


@pytest.mark.parametrize("bad", ["nan", "inf", "1e999"])
def test_non_finite_coordinates_are_a_counted_row_error_not_a_stored_point(tmp_path, bad):
    """The wall: one NaN point turns the layer's whole ST_Extent into BOX(NaN NaN,NaN NaN),
    breaking zoom-to-layer and the extent picker for every clean feature in it. These must land
    as counted row errors — which is what _iter_csv's docstring already promised."""
    p = _csv(tmp_path, f"lon,lat,name\n{bad},{bad},a\n-82.5,27.3,b\n")
    rows = list(svc._iter_csv(p))
    assert rows[0]["geom"] is None and rows[0]["error"] == "missing or non-numeric coordinates"
    assert rows[1]["geom"] == {"type": "Point", "coordinates": [-82.5, 27.3]}


def test_csv_finite_rejects_nan_and_infinity_directly():
    assert svc._csv_finite(1) and svc._csv_finite(-0.5) and svc._csv_finite(0)
    assert not svc._csv_finite(float("nan"))
    assert not svc._csv_finite(float("inf"))
    assert not svc._csv_finite(float("-inf"))
    assert not svc._csv_finite("3") and not svc._csv_finite(None)
