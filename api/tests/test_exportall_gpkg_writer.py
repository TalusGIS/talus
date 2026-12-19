"""The writer that puts one layer into a GeoPackage for the export of everything.

No database: rows are handed to the writer as the database would return them, and the file is read
back with SQLite. What is held here:

  * the file is a GeoPackage by the standard's own marks, and names the layer's coordinate system;
  * each field the owner defined is its own column with its own type, never one column of JSON;
  * a value that does not fit its field's type is kept as text beside it, and counted, not dropped;
  * a value stored under a name that is no field of the layer is kept, and counted;
  * a pick-list field keeps its code and the list is written where the standard puts coded values;
  * a server column that would collide with an owner's field gives way to the owner's field;
  * the spatial index holds one entry per row with geometry, and its triggers keep it in step when
    software that knows GeoPackage edits the file;
  * a table with no geometry is written as an attribute table;
  * the attachments table lists each file against its row.
"""
import sqlite3
import struct
from datetime import datetime, timezone

import pytest

from app.exportall.gpkg_writer import (
    ATTACHMENTS_TABLE, FieldSpec, GeoPackageLayerWriter, LayerSpec, PickList, fit_value,
    geopackage_binary, split_geometry_type,
)


def _point_wkb(x: float, y: float) -> bytes:
    return struct.pack("<BIdd", 1, 1, x, y)


def _row(objectid: int, x: float, y: float, props: dict, **over) -> dict:
    row = {
        "id": f"00000000-0000-0000-0000-{objectid:012d}", "objectid": objectid, "notes": None,
        "created_at": datetime(2026, 12, 5, 14, 30, 15, 250000, tzinfo=timezone.utc),
        "created_by": "Pat Example", "updated_at": None, "updated_by": None, "ai_provenance": None,
        "props": props, "_wkb": _point_wkb(x, y), "_minx": x, "_maxx": x, "_miny": y, "_maxy": y,
    }
    row.update(over)
    return row


SIGNS = LayerSpec(
    layer_id="tal_0a1b2c3d",
    display_name="Street Signs",
    fields=(
        FieldSpec("sign_type", "Sign type", "coded", pick_list="list-1"),
        FieldSpec("height_ft", "Height (ft)", "number", "double"),
        FieldSpec("post_count", "Posts", "number", "short_integer"),
        FieldSpec("installed", "Installed", "date"),
        FieldSpec("reflective", "Reflective", "boolean"),
        FieldSpec("comment", "Comment", "text"),
    ),
    pick_lists={"list-1": PickList("Sign types", (("1", "Stop"), ("2", "Yield")))},
    geometry_type="POINT", srid=26917, srs_organization="EPSG", srs_code=26917,
    srs_definition='PROJCS["NAD83 / UTM zone 17N"]',
)


def _write(tmp_path, spec, rows, attachments=None):
    path = str(tmp_path / "layer.gpkg")
    writer = GeoPackageLayerWriter(path, spec)
    writer.open()
    writer.write_rows(rows)
    if attachments:
        writer.write_attachments(attachments)
    stats = writer.close()
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con, stats, writer.table


def test_the_file_is_a_geopackage_and_names_the_coordinate_system(tmp_path):
    con, _stats, table = _write(tmp_path, SIGNS, [_row(1, 900000.25, 520000.75, {})])
    assert con.execute("PRAGMA application_id").fetchone()[0] == 0x47504B47
    assert con.execute("PRAGMA user_version").fetchone()[0] == 10300
    srs = {r["srs_id"] for r in con.execute("SELECT srs_id FROM gpkg_spatial_ref_sys")}
    assert {-1, 0, 4326, 26917} <= srs  # the three the standard always asks for, and the layer's own
    contents = con.execute("SELECT * FROM gpkg_contents WHERE table_name = ?", (table,)).fetchone()
    assert (contents["data_type"], contents["srs_id"], contents["identifier"]) == ("features", 26917, "Street Signs")
    assert (contents["min_x"], contents["max_y"]) == (900000.25, 520000.75)
    geom = con.execute("SELECT * FROM gpkg_geometry_columns").fetchone()
    assert (geom["table_name"], geom["geometry_type_name"], geom["srs_id"], geom["z"], geom["m"]) == (
        table, "POINT", 26917, 0, 0)
    blob = con.execute(f'SELECT geom FROM "{table}"').fetchone()[0]
    assert blob == geopackage_binary(26917, _point_wkb(900000.25, 520000.75))
    assert struct.unpack("<dd", blob[8 + 5:]) == (900000.25, 520000.75)  # the coordinates, exact


def test_each_field_is_its_own_typed_column(tmp_path):
    props = {"sign_type": "1", "height_ft": 7, "post_count": 2, "installed": "2019-04-01",
             "reflective": True, "comment": "faded"}
    con, stats, table = _write(tmp_path, SIGNS, [_row(41, 1.0, 2.0, props)])
    declared = {r["name"]: r["type"] for r in con.execute(f'PRAGMA table_info("{table}")')}
    assert declared["height_ft"] == "DOUBLE" and declared["post_count"] == "SMALLINT"
    assert declared["installed"] == "DATE" and declared["reflective"] == "BOOLEAN"
    assert "props" not in declared  # never the one column of JSON
    row = con.execute(f'SELECT * FROM "{table}"').fetchone()
    assert row["fid"] == 41  # the number desktop software showed for the row
    assert (row["sign_type"], row["height_ft"], row["post_count"], row["installed"], row["reflective"],
            row["comment"]) == ("1", 7.0, 2, "2019-04-01", 1, "faded")
    assert (row["id"], row["created_by"]) == ("00000000-0000-0000-0000-000000000041", "Pat Example")
    assert row["created_at"] == "2026-12-05T14:30:15.250Z"
    assert stats.rows == 1 and stats.not_as_typed == {} and stats.other_values == 0
    titles = {r["column_name"]: r["title"] for r in con.execute("SELECT * FROM gpkg_data_columns")}
    assert titles["height_ft"] == "Height (ft)"


def test_a_value_that_does_not_fit_its_type_is_kept_beside_it_and_counted(tmp_path):
    rows = [
        _row(1, 0, 0, {"height_ft": "about seven", "post_count": 2.5, "installed": "2019-04-01T10:00:00",
                       "reflective": "yes"}),
        _row(2, 0, 0, {"height_ft": 6.5, "post_count": 3.0}),
    ]
    con, stats, table = _write(tmp_path, SIGNS, rows)
    first, second = con.execute(f'SELECT * FROM "{table}" ORDER BY fid').fetchall()
    assert first["height_ft"] is None and first["height_ft__as_stored"] == "about seven"
    assert first["post_count"] is None and first["post_count__as_stored"] == "2.5"
    assert first["installed"] is None and first["installed__as_stored"] == "2019-04-01T10:00:00"
    assert first["reflective"] is None and first["reflective__as_stored"] == "yes"
    assert (second["height_ft"], second["post_count"], second["height_ft__as_stored"]) == (6.5, 3, None)
    assert stats.not_as_typed == {"height_ft": 1, "post_count": 1, "installed": 1, "reflective": 1}
    assert stats.text_columns["height_ft"] == "height_ft__as_stored"


def test_a_value_under_no_field_is_kept_and_counted(tmp_path):
    con, stats, table = _write(tmp_path, SIGNS, [
        _row(1, 0, 0, {"comment": "ok", "retired_field": 9}), _row(2, 0, 0, {"comment": "ok"}),
    ])
    first, second = con.execute(f'SELECT * FROM "{table}" ORDER BY fid').fetchall()
    assert first["talus_other_values"] == '{"retired_field":9}' and second["talus_other_values"] is None
    assert stats.other_values == 1


def test_a_layer_with_nothing_unusual_gets_no_extra_columns(tmp_path):
    con, _stats, table = _write(tmp_path, SIGNS, [_row(1, 0, 0, {"comment": "ok"})])
    names = {r["name"] for r in con.execute(f'PRAGMA table_info("{table}")')}
    assert not any(n.endswith("__as_stored") for n in names) and "talus_other_values" not in names


def test_a_pick_list_keeps_its_code_and_is_written_as_the_standard_writes_coded_values(tmp_path):
    con, _stats, table = _write(tmp_path, SIGNS, [_row(1, 0, 0, {"sign_type": "2"})])
    assert con.execute(f'SELECT sign_type FROM "{table}"').fetchone()[0] == "2"
    column = con.execute(
        "SELECT constraint_name, description FROM gpkg_data_columns WHERE column_name = 'sign_type'").fetchone()
    assert column["description"] == "Sign types"
    values = con.execute(
        "SELECT constraint_type, value, description FROM gpkg_data_column_constraints "
        "WHERE constraint_name = ? ORDER BY value", (column["constraint_name"],)).fetchall()
    assert [tuple(v) for v in values] == [("enum", "1", "Stop"), ("enum", "2", "Yield")]
    registered = {r[0] for r in con.execute(
        "SELECT table_name FROM gpkg_extensions WHERE extension_name = 'gpkg_schema'")}
    assert registered == {"gpkg_data_columns", "gpkg_data_column_constraints"}


def test_two_fields_with_one_label_do_not_break_the_file(tmp_path):
    spec = LayerSpec("tal_0a1b2c3d", "Twins", (FieldSpec("a", "Same", "text"), FieldSpec("b", "Same", "text")))
    con, _stats, _table = _write(tmp_path, spec, [{"objectid": 1, "props": {"a": "x", "b": "y"}}])
    rows = con.execute("SELECT column_name, name, title FROM gpkg_data_columns WHERE title = 'Same' "
                       "ORDER BY column_name").fetchall()
    assert [tuple(r) for r in rows] == [("a", "Same", "Same"), ("b", None, "Same")]


def test_an_owners_field_keeps_its_name_and_the_server_column_gives_way(tmp_path):
    spec = LayerSpec("tal_0a1b2c3d", "Clash", (FieldSpec("notes", "My notes", "text"), FieldSpec("ID", "Tag", "text")))
    con, stats, table = _write(tmp_path, spec, [
        {"objectid": 1, "id": "row-id", "notes": "server note", "props": {"notes": "owner note", "ID": "T-1"}}])
    row = con.execute(f'SELECT * FROM "{table}"').fetchone()
    assert (row["notes"], row["talus_notes"], row["ID"], row["talus_id"]) == (
        "owner note", "server note", "T-1", "row-id")
    assert stats.renamed_columns == {"notes": "talus_notes", "id": "talus_id"}


def test_the_spatial_index_holds_each_row_and_its_triggers_work_for_software_that_knows_geopackage(tmp_path):
    rows = [_row(1, 10.0, 20.0, {}), _row(2, 30.0, 40.0, {}), _row(3, 0, 0, {}, _wkb=None)]
    con, _stats, table = _write(tmp_path, SIGNS, rows)
    index = f"rtree_{table}_geom"
    assert [tuple(r) for r in con.execute(f'SELECT id, minx, maxy FROM "{index}" ORDER BY id')] == [
        (1, 10.0, 20.0), (2, 30.0, 40.0)]  # the row with no geometry has no entry
    assert con.execute("SELECT scope FROM gpkg_extensions WHERE extension_name = 'gpkg_rtree_index' "
                       "AND table_name = ? AND column_name = 'geom'", (table,)).fetchone()[0] == "write-only"
    triggers = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert triggers == {f"{index}_{s}" for s in ("insert", "update1", "update2", "update3", "update4", "delete")}

    # Plain SQLite has none of the functions the triggers call, so it cannot change the table...
    with pytest.raises(sqlite3.OperationalError):
        con.execute(f'INSERT INTO "{table}" (fid, geom) VALUES (9, ?)', (geopackage_binary(26917, _point_wkb(5, 6)),))
    con.rollback()

    # ...and software that provides them, as every GeoPackage reader does, keeps the index in step.
    def coordinate(n):
        return lambda blob: struct.unpack("<dd", blob[13:29])[n]
    con.create_function("ST_IsEmpty", 1, lambda blob: 0)
    for name, n in (("ST_MinX", 0), ("ST_MaxX", 0), ("ST_MinY", 1), ("ST_MaxY", 1)):
        con.create_function(name, 1, coordinate(n))
    con.execute(f'INSERT INTO "{table}" (fid, geom) VALUES (9, ?)', (geopackage_binary(26917, _point_wkb(5, 6)),))
    assert tuple(con.execute(f'SELECT minx, miny FROM "{index}" WHERE id = 9').fetchone()) == (5.0, 6.0)
    con.execute(f'UPDATE "{table}" SET geom = ? WHERE fid = 9', (geopackage_binary(26917, _point_wkb(7, 8)),))
    assert tuple(con.execute(f'SELECT minx, miny FROM "{index}" WHERE id = 9').fetchone()) == (7.0, 8.0)
    con.execute(f'DELETE FROM "{table}" WHERE fid = 9')
    assert con.execute(f'SELECT count(*) FROM "{index}" WHERE id = 9').fetchone()[0] == 0


def test_a_table_with_no_geometry_is_an_attribute_table(tmp_path):
    spec = LayerSpec("tal_0a1b2c3d", "Inspections", (FieldSpec("result", "Result", "text"),))
    con, stats, table = _write(tmp_path, spec, [{"objectid": 5, "props": {"result": "pass"}}])
    contents = con.execute("SELECT data_type, srs_id FROM gpkg_contents WHERE table_name = ?", (table,)).fetchone()
    assert tuple(contents) == ("attributes", None)
    assert con.execute("SELECT count(*) FROM gpkg_geometry_columns").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE type = 'trigger'").fetchone()[0] == 0
    assert "geom" not in {r["name"] for r in con.execute(f'PRAGMA table_info("{table}")')}
    assert stats.rows == 1 and stats.extent is None


def test_attachments_are_listed_against_their_row(tmp_path):
    attachments = [{
        "feature_fid": 1, "feature_id": "00000000-0000-0000-0000-000000000001", "file_name": "IMG 1.JPG",
        "path": "attachments/street_signs__tal_0a1b2c3d/00000000-0000-0000-0000-000000000001/001_img_1.jpg",
        "content_type": "image/jpeg", "size_bytes": 1234, "added_by": "Pat Example",
        "added_at": datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc), "captured_at": None,
    }]
    con, stats, table = _write(tmp_path, SIGNS, [_row(1, 0, 0, {})], attachments)
    listed = con.execute(f'SELECT a.path, a.size_bytes, a.added_at FROM "{ATTACHMENTS_TABLE}" a '
                         f'JOIN "{table}" t ON t.fid = a.feature_fid').fetchone()
    assert tuple(listed) == (attachments[0]["path"], 1234, "2026-01-02T03:04:05.000Z")
    kinds = {r["table_name"]: r["data_type"] for r in con.execute("SELECT * FROM gpkg_contents")}
    assert kinds == {table: "features", ATTACHMENTS_TABLE: "attributes"}
    assert stats.attachments == 1


def test_rows_without_an_objectid_are_numbered_in_order(tmp_path):
    spec = LayerSpec("tal_0a1b2c3d", "Plain", ())
    con, _stats, table = _write(tmp_path, spec, [{"props": {}}, {"props": {}}, {"props": None}])
    assert [r[0] for r in con.execute(f'SELECT fid FROM "{table}" ORDER BY fid')] == [1, 2, 3]


def test_a_number_too_large_for_its_column_is_kept_as_text_and_reads_back_whole(tmp_path):
    spec = LayerSpec(
        layer_id="tal_0a1b2c3d", display_name="Phones",
        fields=(FieldSpec("phone", "Phone", "number", "long_integer"), FieldSpec("big", "Big", "number", "double")),
    )
    rows = [{"id": "11111111-1111-1111-1111-111111111111", "props": {"phone": 5551234567, "big": 10**400}},
            {"id": "22222222-2222-2222-2222-222222222222", "props": {"phone": 2**70, "big": 1.5}}]
    con, stats, table = _write(tmp_path, spec, rows)
    got = [tuple(r) for r in con.execute(
        f'SELECT phone, "phone__as_stored", big, "big__as_stored" FROM "{table}" ORDER BY fid')]
    assert got == [(None, "5551234567", None, str(10**400)), (None, str(2**70), 1.5, None)]
    assert stats.not_as_typed == {"phone": 2, "big": 1}


def test_a_whole_number_a_decimal_column_would_change_is_kept_as_text_beside_it(tmp_path):
    """A 17-digit parcel number in a decimal field is a different parcel once it has been a decimal."""
    spec = LayerSpec(
        layer_id="tal_0a1b2c3d", display_name="Parcels",
        fields=(FieldSpec("pcn", "PCN", "number", "double"), FieldSpec("acct", "Account", "number", "float"),
                FieldSpec("any", "Any", "number")),
    )
    parcel = 12345678901234567
    rows = [{"props": {"pcn": parcel, "acct": parcel, "any": -parcel}},
            {"props": {"pcn": 1234567890123457, "acct": 2.5, "any": 7}}]
    con, stats, table = _write(tmp_path, spec, rows)
    first, second = con.execute(f'SELECT * FROM "{table}" ORDER BY fid').fetchall()
    assert (first["pcn"], first["acct"], first["any"]) == (None, None, None)
    assert (first["pcn__as_stored"], first["acct__as_stored"], first["any__as_stored"]) == (
        "12345678901234567", "12345678901234567", "-12345678901234567")
    assert (second["pcn"], second["acct"], second["any"], second["pcn__as_stored"]) == (
        1234567890123457.0, 2.5, 7.0, None)
    assert stats.not_as_typed == {"pcn": 1, "acct": 1, "any": 1}
    assert {r["name"]: r["type"] for r in con.execute(f'PRAGMA table_info("{table}")')}["pcn"] == "DOUBLE"


def test_the_columns_that_hold_odd_values_are_reported_by_the_name_they_have_in_the_file(tmp_path):
    """A field called `fid` gives way to the file's own, and an owner may have a field with the name
    the text column would take. What is reported must be where the values are."""
    spec = LayerSpec("tal_0a1b2c3d", "Odd names", (
        FieldSpec("fid", "Number", "number", "long_integer"), FieldSpec("n", "N", "number", "long_integer"),
        FieldSpec("n__as_stored", "Mine", "text"), FieldSpec("talus_other_values", "Mine too", "text")))
    con, stats, table = _write(tmp_path, spec, [
        {"objectid": 1, "props": {"fid": "x", "n": "y", "n__as_stored": "mine", "talus_other_values": "mine", "gone": 1}}])
    row = con.execute(f'SELECT * FROM "{table}"').fetchone()
    assert set(stats.text_columns) == {"fid", "n"}
    assert (row[stats.text_columns["fid"]], row[stats.text_columns["n"]]) == ("x", "y")
    assert row[stats.other_values_column] == '{"gone":1}'
    assert (row["n__as_stored"], row["talus_other_values"]) == ("mine", "mine")


@pytest.mark.parametrize("spec, value, expected", [
    (FieldSpec("f", "F", "number", "long_integer"), 5, (5, True)),
    (FieldSpec("f", "F", "number", "long_integer"), 5.0, (5, True)),
    (FieldSpec("f", "F", "number", "long_integer"), 5.5, (None, False)),
    (FieldSpec("f", "F", "number", "long_integer"), "5", (None, False)),   # never bent to the type
    (FieldSpec("f", "F", "number", "long_integer"), True, (None, False)),  # true is not the number 1
    # a whole number its column cannot hold is not written as a different number
    (FieldSpec("f", "F", "number", "long_integer"), 2147483647, (2147483647, True)),
    (FieldSpec("f", "F", "number", "long_integer"), -2147483648, (-2147483648, True)),
    (FieldSpec("f", "F", "number", "long_integer"), 5551234567, (None, False)),
    (FieldSpec("f", "F", "number", "long_integer"), 5551234567.0, (None, False)),
    (FieldSpec("f", "F", "number", "long_integer"), 2**70, (None, False)),
    (FieldSpec("f", "F", "number", "long_integer"), float("inf"), (None, False)),
    (FieldSpec("f", "F", "number", "short_integer"), 32767, (32767, True)),
    (FieldSpec("f", "F", "number", "short_integer"), 32768, (None, False)),
    (FieldSpec("f", "F", "number", "short_integer"), -32769, (None, False)),
    (FieldSpec("f", "F", "number", "double"), 10**400, (None, False)),   # too large for any decimal
    (FieldSpec("f", "F", "number", "double"), float("inf"), (None, False)),
    (FieldSpec("f", "F", "number"), 3, (3.0, True)),
    # a whole number in a decimal column: kept when the column gives it back, text when it would not
    (FieldSpec("f", "F", "number", "double"), 2**53, (9007199254740992.0, True)),
    (FieldSpec("f", "F", "number", "double"), 2**53 + 1, (None, False)),
    (FieldSpec("f", "F", "number", "double"), 2**53 + 2, (9007199254740994.0, True)),
    (FieldSpec("f", "F", "number", "double"), 12345678901234568, (12345678901234568.0, True)),
    # a decimal is stored by the database with every digit written out, and comes back as a whole number
    (FieldSpec("f", "F", "number", "double"), 10**23, (1e23, True)),
    (FieldSpec("f", "F", "number", "double"), 98765432109876540, (9.876543210987654e16, True)),
    (FieldSpec("f", "F", "number", "double"), 1e23, (1e23, True)),
    (FieldSpec("f", "F", "number", "double"), 0.1, (0.1, True)),
    (FieldSpec("f", "F", "date"), "2026-02-30", (None, False)),
    (FieldSpec("f", "F", "boolean"), False, (0, True)),
    (FieldSpec("f", "F", "boolean"), 0, (None, False)),
    (FieldSpec("f", "F", "text"), 12, ("12", True)),
    (FieldSpec("f", "F", "text"), {"a": 1}, ('{"a":1}', True)),
    (FieldSpec("f", "F", "coded"), 3, ("3", True)),
    (FieldSpec("f", "F", "date"), None, (None, True)),
])
def test_what_fits_a_field(spec, value, expected):
    assert fit_value(spec, value) == expected


@pytest.mark.parametrize("postgis_type, dims, expected", [
    ("POINT", 2, ("POINT", False, False)),
    ("MULTIPOLYGON", 3, ("MULTIPOLYGON", True, False)),
    ("POINTM", 3, ("POINT", False, True)),
    ("LINESTRING", 4, ("LINESTRING", True, True)),
    ("POINTZM", 4, ("POINT", True, True)),
    ("POINTZ", 3, ("POINT", True, False)),
    (None, None, ("GEOMETRY", False, False)),
])
def test_geometry_type_as_the_standard_names_it(postgis_type, dims, expected):
    assert split_geometry_type(postgis_type, dims) == expected
