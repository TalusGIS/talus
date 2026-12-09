"""An uploaded GeoPackage is read as data, within a budget (once-over 2026-11-15 K1).

A GeoPackage is a SQLite file its uploader wrote, and the names in its `gpkg_*` tables point at
whatever the file defines under them: a view, a virtual table, or a table with generated columns is
SQL the uploader chose. It ran with no limit on the api's only event loop. Every reader now refuses
those, opens the file read-only with its schema's functions untrusted, and stops past a budget of
SQLite work. These tests use small ordinary files; the budget is tested by setting it low.
"""
import base64
import sqlite3

import pytest
from gpkg_async import all_rows, first_row, run
from fastapi import HTTPException

from app import gpkg_guard
from app import import_jobs_service as svc
from app.routers.layer_features import _geopackage_to_features
from app.routers.layer_fields import _geopackage_to_drafts


def _write(path: str, *, layer: str = "table", metadata_view: bool = False, rows: int = 3,
           encoding: str | None = None) -> None:
    """A minimal GeoPackage. `layer`: "table" (the control), "view", "generated" or "virtual".
    `encoding`: the text encoding the file is written in, when not SQLite's usual UTF-8."""
    con = sqlite3.connect(path)
    if encoding is not None:
        con.execute(f"PRAGMA encoding = '{encoding}'")
    con.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, identifier TEXT)")
    con.execute("INSERT INTO gpkg_contents VALUES ('feats', 'features', 'feats')")
    gc_name = "gpkg_geometry_columns_data" if metadata_view else "gpkg_geometry_columns"
    con.execute(f"CREATE TABLE {gc_name} (table_name TEXT, column_name TEXT, "
                "geometry_type_name TEXT, srs_id INTEGER)")
    con.execute(f"INSERT INTO {gc_name} VALUES ('feats', 'geom', 'POINT', 4326)")
    if metadata_view:
        con.execute("CREATE VIEW gpkg_geometry_columns AS SELECT * FROM gpkg_geometry_columns_data")
    if layer == "table":
        con.execute("CREATE TABLE feats (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT)")
    elif layer == "view":
        con.execute("CREATE TABLE feats_data (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT)")
        con.execute("CREATE VIEW feats AS SELECT * FROM feats_data")
    elif layer == "generated":
        con.execute("CREATE TABLE feats (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT, "
                    "loud TEXT GENERATED ALWAYS AS (upper(name)) VIRTUAL)")
    elif layer == "virtual":
        con.execute("CREATE VIRTUAL TABLE feats USING fts5(geom, name)")
    target = "feats_data" if layer == "view" else "feats"
    con.executemany(f"INSERT INTO {target} (geom, name) VALUES (?, ?)",
                    ((None, f"n{i}") for i in range(rows)))
    con.commit()
    con.close()


def _bytes(tmp_path, **kw) -> bytes:
    p = tmp_path / "upload.gpkg"
    _write(str(p), **kw)
    return p.read_bytes()


REFUSALS = [
    ("view", {"layer": "view"}, gpkg_guard.REFUSED_VIEW),
    ("generated column", {"layer": "generated"}, gpkg_guard.REFUSED_GENERATED),
    ("virtual table", {"layer": "virtual"}, gpkg_guard.REFUSED_VIEW),
    ("metadata table as a view", {"metadata_view": True}, gpkg_guard.REFUSED_VIEW),
]


# --- each reader refuses, with the fixed sentence ---------------------------------------------------


@pytest.mark.parametrize("label,kw,sentence", REFUSALS[:3])
def test_the_schema_preview_refuses(tmp_path, label, kw, sentence):
    with pytest.raises(HTTPException) as exc:
        run(_geopackage_to_drafts(_bytes(tmp_path, **kw)))
    assert exc.value.status_code == 422 and exc.value.detail == sentence, label


def test_the_schema_preview_never_queries_a_metadata_view(tmp_path, monkeypatch):
    """The preview reads gpkg_geometry_columns only when it is a real table (`_sqlite_has_table`), so
    a view under that name is skipped unread: no refusal is needed, and the geometry stays unknown."""
    drafts, meta = run(_geopackage_to_drafts(_bytes(tmp_path, metadata_view=True)))
    assert meta["geometry"] is None and meta["detectedSrid"] is None


@pytest.mark.parametrize("label,kw,sentence", REFUSALS)
def test_the_small_import_refuses(tmp_path, label, kw, sentence):
    data = base64.b64encode(_bytes(tmp_path, **kw)).decode()
    with pytest.raises(HTTPException) as exc:
        run(_geopackage_to_features(data))
    assert exc.value.status_code == 422 and exc.value.detail == sentence, label


@pytest.mark.parametrize("label,kw,sentence", REFUSALS)
def test_the_bulk_sniff_refuses(tmp_path, label, kw, sentence):
    p = tmp_path / "upload.gpkg"
    _write(str(p), **kw)
    with pytest.raises(HTTPException) as exc:
        run(svc.sniff_gpkg(str(p)))
    assert exc.value.status_code == 422 and exc.value.detail == sentence, label


@pytest.mark.parametrize("label,kw,sentence", REFUSALS)
def test_the_bulk_worker_refuses_before_reading_a_row(tmp_path, label, kw, sentence):
    p = tmp_path / "upload.gpkg"
    _write(str(p), **kw)
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as exc:
        first_row(str(p))
    assert str(exc.value) == sentence, label


# --- the layer must be a table the file itself defines ---------------------------------------------
#
# The layer's name is a row of the file. SQLite answers to names that no file defines, and to a name
# that is simply missing; neither is the uploader's table.

NOT_THE_FILES_OWN = [
    "sqlite_master", "sqlite_schema", "sqlite_temp_master",
    "pragma_database_list", "pragma_compile_options", "pragma_function_list",
    "pragma_integrity_check", "pragma_quick_check",
    "dbstat", "json_each",
    "no_such_table",
]


def _write_naming(path: str, layer: str) -> None:
    """A file whose list of layers names `layer`, which the file does not define."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, identifier TEXT)")
    con.execute("INSERT INTO gpkg_contents VALUES (?, 'features', ?)", (layer, layer))
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, "
                "geometry_type_name TEXT, srs_id INTEGER)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', 'POINT', 4326)", (layer,))
    con.execute("CREATE TABLE feats (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT)")  # real, and not named
    con.commit()
    con.close()


@pytest.mark.parametrize("layer", NOT_THE_FILES_OWN)
def test_the_schema_preview_refuses_a_layer_the_file_does_not_define(tmp_path, layer):
    p = tmp_path / "upload.gpkg"
    _write_naming(str(p), layer)
    with pytest.raises(HTTPException) as exc:
        run(_geopackage_to_drafts(p.read_bytes()))
    assert exc.value.status_code == 422 and exc.value.detail == gpkg_guard.REFUSED_NOT_A_TABLE


@pytest.mark.parametrize("layer", NOT_THE_FILES_OWN)
def test_the_small_import_refuses_a_layer_the_file_does_not_define(tmp_path, layer):
    p = tmp_path / "upload.gpkg"
    _write_naming(str(p), layer)
    with pytest.raises(HTTPException) as exc:
        run(_geopackage_to_features(base64.b64encode(p.read_bytes()).decode()))
    assert exc.value.status_code == 422 and exc.value.detail == gpkg_guard.REFUSED_NOT_A_TABLE


@pytest.mark.parametrize("layer", NOT_THE_FILES_OWN)
def test_the_bulk_sniff_refuses_a_layer_the_file_does_not_define(tmp_path, layer):
    p = tmp_path / "upload.gpkg"
    _write_naming(str(p), layer)
    with pytest.raises(HTTPException) as exc:
        run(svc.sniff_gpkg(str(p)))
    assert exc.value.status_code == 422 and exc.value.detail == gpkg_guard.REFUSED_NOT_A_TABLE


@pytest.mark.parametrize("layer", NOT_THE_FILES_OWN)
def test_the_bulk_worker_refuses_a_layer_the_file_does_not_define_before_reading_a_row(tmp_path, layer):
    p = tmp_path / "upload.gpkg"
    _write_naming(str(p), layer)
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as exc:
        first_row(str(p))
    assert str(exc.value) == gpkg_guard.REFUSED_NOT_A_TABLE


def test_a_layer_named_in_another_case_is_still_the_files_own(tmp_path):
    """SQLite matches a table's name whatever its case, and so does the check: `FEATS` is `feats`."""
    p = tmp_path / "upload.gpkg"
    _write(str(p))
    con = sqlite3.connect(str(p))
    con.execute("UPDATE gpkg_geometry_columns SET table_name = 'FEATS'")
    con.execute("UPDATE gpkg_contents SET table_name = 'FEATS'")
    con.commit()
    con.close()
    drafts, family, srid, table = run(svc.sniff_gpkg(str(p)))
    assert table == "FEATS" and [d["field_key"] for d in drafts] == ["name"]
    assert len(all_rows(str(p))) == 3
    drafts, meta = run(_geopackage_to_drafts(p.read_bytes()))
    assert meta["featureCount"] == 3


def test_a_view_is_still_refused_as_a_view(tmp_path):
    """A name the file defines as a view keeps its own sentence: it is there, and it is not a table."""
    p = tmp_path / "upload.gpkg"
    _write(str(p), layer="view")
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as exc:
        gpkg_guard.require_layer_table(con, "feats")
    assert str(exc.value) == gpkg_guard.REFUSED_VIEW
    con.close()


# --- the file's description of itself is read as SQLite reads it -----------------------------------
#
# The file's list of its tables is a table in the file, and so the uploader's text like any other.
# SQLite compares a row's type and name without regard to case and up to the first NUL, and the
# guard must read them the same way or a row can be written that the guard passes over and SQLite
# does not. Views are switched off on the connection besides.

def _rewrite_schema_row(path: str, name: str, *, type: str | None = None, sql_prefix: str | None = None,
                        sql: str | None = None, new_name: str | None = None) -> None:
    con = sqlite3.connect(path)
    con.execute("PRAGMA writable_schema = ON")
    if type is not None:
        con.execute("UPDATE sqlite_master SET type = ? WHERE name = ?", (type, name))
    if sql_prefix is not None:
        con.execute("UPDATE sqlite_master SET sql = ? || sql WHERE name = ?", (sql_prefix, name))
    if sql is not None:
        con.execute("UPDATE sqlite_master SET sql = ? WHERE name = ?", (sql, name))
    if new_name is not None:
        con.execute("UPDATE sqlite_master SET name = ? WHERE name = ?", (new_name, name))
    con.commit()
    con.close()


def _mislabelled(tmp_path, case: str) -> str:
    p = str(tmp_path / "upload.gpkg")
    if case == "layer view called a table":
        _write(p, layer="view"); _rewrite_schema_row(p, "feats", type="table")
    elif case == "layer view called VIEW":
        _write(p, layer="view"); _rewrite_schema_row(p, "feats", type="VIEW")
    elif case == "layer virtual table behind a comment":
        _write(p, layer="virtual"); _rewrite_schema_row(p, "feats", sql_prefix="/* */ ")
    elif case == "metadata view called a table":
        _write(p, metadata_view=True); _rewrite_schema_row(p, "gpkg_geometry_columns", type="table")
    elif case == "metadata view called VIEW":
        _write(p, metadata_view=True); _rewrite_schema_row(p, "gpkg_geometry_columns", type="VIEW")
    elif case == "layer view called View":
        _write(p, layer="view"); _rewrite_schema_row(p, "feats", type="View")
    elif case == "layer view, row name with a NUL":
        _write(p, layer="view"); _rewrite_schema_row(p, "feats", new_name="feats\x00z")
    elif case == "layer virtual table, definition respelled":
        _write(p, layer="virtual")
        _rewrite_schema_row(p, "feats", type="TABLE", sql="create/**/  virtual\ntable feats USING fts5(geom, name)")
    elif case == "metadata view, row name with a NUL":
        _write(p, metadata_view=True); _rewrite_schema_row(p, "gpkg_geometry_columns", new_name="gpkg_geometry_columns\x00z")
    elif case == "metadata view, and a table posing as SQLite's own list":
        _write(p, metadata_view=True)
        con = sqlite3.connect(p)
        con.execute("CREATE TABLE pragma_table_list (schema, name, type)")
        con.execute("INSERT INTO pragma_table_list VALUES ('main', 'feats', 'table')")
        con.commit(); con.close()
    return p


# Some versions of SQLite read such a file and go by the definition; then the guard refuses it.
# Later versions will not open a file whose row contradicts its definition; then the reader says
# the file is not readable. Either way nothing of it is read.
_NOT_READABLE = "not a readable GeoPackage"


# The four the schema preview refuses come first; the rest name a metadata view that the preview
# never reads (it reads that table only where the file lists it, letter for letter, as a table).
MISLABELLED = [
    "layer view called a table", "layer view called VIEW", "layer virtual table behind a comment",
    "metadata view called a table",
    "layer view called View", "layer view, row name with a NUL", "layer virtual table, definition respelled",
    "metadata view called VIEW", "metadata view, row name with a NUL",
    "metadata view, and a table posing as SQLite's own list",
]
_PREVIEW_REFUSES = MISLABELLED[:7]
_PREVIEW_LEAVES_UNREAD = MISLABELLED[7:]


@pytest.mark.parametrize("case", MISLABELLED)
def test_the_bulk_sniff_refuses_a_mislabelled_view_or_virtual_table(tmp_path, case):
    with pytest.raises(HTTPException) as exc:
        run(svc.sniff_gpkg(_mislabelled(tmp_path, case)))
    assert exc.value.status_code == 422 and exc.value.detail in (gpkg_guard.REFUSED_VIEW, _NOT_READABLE)


@pytest.mark.parametrize("case", MISLABELLED)
def test_the_bulk_worker_refuses_a_mislabelled_view_or_virtual_table(tmp_path, case):
    # Refused by the guard, or by SQLite itself as a file it will not open: the reading process
    # answers that as not readable.
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as exc:
        first_row(_mislabelled(tmp_path, case))
    assert str(exc.value) in (gpkg_guard.REFUSED_VIEW, _NOT_READABLE)


@pytest.mark.parametrize("case", MISLABELLED)
def test_the_small_import_refuses_a_mislabelled_view_or_virtual_table(tmp_path, case):
    with open(_mislabelled(tmp_path, case), "rb") as fh:
        data = base64.b64encode(fh.read()).decode()
    with pytest.raises(HTTPException) as exc:
        run(_geopackage_to_features(data))
    assert exc.value.status_code == 422 and exc.value.detail in (gpkg_guard.REFUSED_VIEW, _NOT_READABLE)


@pytest.mark.parametrize("case", _PREVIEW_REFUSES)
def test_the_schema_preview_refuses_a_mislabelled_view_or_virtual_table(tmp_path, case):
    with open(_mislabelled(tmp_path, case), "rb") as fh:
        data = fh.read()
    with pytest.raises(HTTPException) as exc:
        run(_geopackage_to_drafts(data))
    assert exc.value.status_code == 422
    assert exc.value.detail in (gpkg_guard.REFUSED_VIEW, _NOT_READABLE, "not a readable GeoPackage (SQLite) file")


@pytest.mark.parametrize("case", _PREVIEW_LEAVES_UNREAD)
def test_the_schema_preview_leaves_unread_a_metadata_view_not_listed_as_a_table(tmp_path, case):
    """The preview reads that table only when the file lists it as one; listed as anything else it
    is skipped unread, as a plain view is."""
    with open(_mislabelled(tmp_path, case), "rb") as fh:
        drafts, meta = run(_geopackage_to_drafts(fh.read()))
    assert meta["geometry"] is None and meta["detectedSrid"] is None


def test_no_statement_on_a_guarded_connection_reads_through_a_view(tmp_path):
    """The second wall: whatever a file calls it, SQLite itself refuses a view here."""
    p = tmp_path / "upload.gpkg"
    _write(str(p), layer="view")
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    gpkg_guard.guard(con, gpkg_guard.PREVIEW_BUDGET_OPS)
    with pytest.raises(sqlite3.OperationalError) as exc:
        con.execute("SELECT * FROM feats").fetchall()
    assert gpkg_guard.is_view_stop(exc.value) and not gpkg_guard.is_budget_stop(exc.value)
    assert con.execute("SELECT count(*) FROM feats_data").fetchone()[0] == 3   # a table still reads
    con.close()


def test_a_file_that_also_holds_a_view_nobody_names_still_reads(tmp_path):
    """Other software writes GeoPackages with views beside the tables. They are not read, and they
    are no reason to refuse the file."""
    p = tmp_path / "upload.gpkg"
    _write(str(p))
    con = sqlite3.connect(str(p))
    con.execute("CREATE VIEW geometry_columns AS SELECT table_name, column_name FROM gpkg_geometry_columns")
    con.execute("CREATE VIEW st_spatial_ref_sys AS SELECT 4326 AS srid")
    con.commit(); con.close()
    drafts, family, srid, table = run(svc.sniff_gpkg(str(p)))
    assert table == "feats" and len(all_rows(str(p))) == 3
    drafts, meta = run(_geopackage_to_drafts(p.read_bytes()))
    assert meta["featureCount"] == 3
    _srid, _kind, rows = run(_geopackage_to_features(base64.b64encode(p.read_bytes()).decode()))
    assert len(rows) == 3


@pytest.mark.parametrize("layer", ["feats\x00z", 7, b"feats", None, 1.5])
def test_a_layer_name_that_is_not_plain_text_is_refused(tmp_path, layer):
    p = tmp_path / "upload.gpkg"
    _write(str(p))
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    gpkg_guard.guard(con, gpkg_guard.PREVIEW_BUDGET_OPS)
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as exc:
        gpkg_guard.require_layer_table(con, layer)
    assert str(exc.value) == gpkg_guard.REFUSED_NOT_A_TABLE
    con.close()


def test_the_check_costs_the_same_whatever_else_the_file_holds(tmp_path):
    """The guard's own questions read the file's list of tables and nothing else: a file with
    thousands of tables and a view that cannot be worked out is checked as fast as a small one,
    and none of the uploader's SQL runs for it."""
    import time

    p = tmp_path / "upload.gpkg"
    _write(str(p))
    con = sqlite3.connect(str(p))
    terms = "+".join(["name"] * 400)
    con.execute(f"CREATE VIEW heavy AS SELECT {terms} AS c0, {terms} AS c1 FROM feats")
    root = con.execute("SELECT rootpage FROM sqlite_master WHERE name = 'feats'").fetchone()[0]
    con.commit()
    con.execute("PRAGMA writable_schema = ON")
    con.executemany(
        "INSERT INTO sqlite_master (type, name, tbl_name, rootpage, sql) VALUES ('table', ?, ?, ?, ?)",
        ((f"t{i}", f"t{i}", root, f"CREATE TABLE t{i}(fid INTEGER PRIMARY KEY, geom BLOB, name TEXT)")
         for i in range(3000)),
    )
    con.execute("UPDATE sqlite_master SET sql = replace(sql, ' FROM feats', ', nosuchcolumn FROM feats') "
                "WHERE name = 'heavy'")
    con.commit(); con.close()
    started = time.monotonic()
    drafts, family, srid, table = run(svc.sniff_gpkg(str(p)))
    rows = all_rows(str(p))
    took = time.monotonic() - started
    assert table == "feats" and len(rows) == 3
    assert took < 3.0, f"the guard's checks took {took:.1f} s"


# --- a file written in another text encoding is read the same ---------------------------------------
#
# The standard allows UTF-16. The guard reads the file's list of tables as SQLite hands it over,
# so the encoding the file is written in changes nothing: an honest file reads, and what is refused
# in a UTF-8 file is refused here.

ENCODINGS = ["UTF-16le", "UTF-16be"]


@pytest.mark.parametrize("encoding", ENCODINGS)
def test_an_ordinary_file_in_another_encoding_still_reads(tmp_path, encoding):
    p = tmp_path / "upload.gpkg"
    _write(str(p), encoding=encoding)
    assert sqlite3.connect(str(p)).execute("PRAGMA encoding").fetchone()[0].lower() == encoding.lower()
    drafts, family, srid, table = run(svc.sniff_gpkg(str(p)))
    assert table == "feats" and [d["field_key"] for d in drafts] == ["name"]
    rows = all_rows(str(p))
    assert len(rows) == 3 and all(r["props"]["name"].startswith("n") for r in rows)
    drafts, meta = run(_geopackage_to_drafts(p.read_bytes()))
    assert meta["featureCount"] == 3 and [d["field_key"] for d in drafts] == ["name"]
    _srid, _kind, small = run(_geopackage_to_features(base64.b64encode(p.read_bytes()).decode()))
    assert len(small) == 3


@pytest.mark.parametrize("encoding", ENCODINGS)
@pytest.mark.parametrize("label,kw,sentence", REFUSALS)
def test_the_refusals_hold_in_another_encoding(tmp_path, encoding, label, kw, sentence):
    p = tmp_path / "upload.gpkg"
    _write(str(p), encoding=encoding, **kw)
    with pytest.raises(HTTPException) as exc:
        run(svc.sniff_gpkg(str(p)))
    assert exc.value.status_code == 422 and exc.value.detail == sentence, label
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as worker:
        first_row(str(p))
    assert str(worker.value) == sentence, label
    with pytest.raises(HTTPException) as small:
        run(_geopackage_to_features(base64.b64encode(p.read_bytes()).decode()))
    assert small.value.status_code == 422 and small.value.detail == sentence, label


def _metadata_not_plain(path: str, encoding: str, how: str) -> None:
    """A file whose `gpkg_geometry_columns` is a virtual table, or a table with a computed column."""
    con = sqlite3.connect(path)
    con.execute(f"PRAGMA encoding = '{encoding}'")
    con.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, identifier TEXT)")
    con.execute("INSERT INTO gpkg_contents VALUES ('feats', 'features', 'feats')")
    if how == "virtual":
        con.execute("CREATE VIRTUAL TABLE gpkg_geometry_columns USING fts5("
                    "table_name, column_name, geometry_type_name, srs_id)")
        con.execute("INSERT INTO gpkg_geometry_columns VALUES ('feats', 'geom', 'POINT', '4326')")
    else:
        con.execute("CREATE TABLE gpkg_geometry_columns (column_name TEXT, geometry_type_name TEXT, "
                    "srs_id INTEGER, table_name TEXT GENERATED ALWAYS AS ('feats') VIRTUAL)")
        con.execute("INSERT INTO gpkg_geometry_columns VALUES ('geom', 'POINT', 4326)")
    con.execute("CREATE TABLE feats (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT)")
    con.commit()
    con.close()


@pytest.mark.parametrize("encoding", ["UTF-8"] + ENCODINGS)
@pytest.mark.parametrize("how,sentence", [("virtual", gpkg_guard.REFUSED_VIEW),
                                          ("generated", gpkg_guard.REFUSED_GENERATED)])
def test_a_metadata_table_that_is_not_plain_is_refused_in_every_encoding(tmp_path, encoding, how, sentence):
    p = tmp_path / "upload.gpkg"
    _metadata_not_plain(str(p), encoding, how)
    with pytest.raises(HTTPException) as exc:
        run(svc.sniff_gpkg(str(p)))
    assert exc.value.status_code == 422 and exc.value.detail == sentence
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as worker:
        first_row(str(p))
    assert str(worker.value) == sentence
    with pytest.raises(HTTPException) as small:
        run(_geopackage_to_features(base64.b64encode(p.read_bytes()).decode()))
    assert small.value.status_code == 422 and small.value.detail == sentence
    with pytest.raises(HTTPException) as preview:
        run(_geopackage_to_drafts(p.read_bytes()))
    assert preview.value.status_code == 422 and preview.value.detail == sentence


@pytest.mark.parametrize("encoding", ENCODINGS)
def test_a_relabelled_view_is_refused_in_another_encoding(tmp_path, encoding):
    p = str(tmp_path / "upload.gpkg")
    _write(p, layer="view", encoding=encoding)
    _rewrite_schema_row(p, "feats", type="VIEW")
    with pytest.raises(HTTPException) as exc:
        run(svc.sniff_gpkg(p))
    assert exc.value.status_code == 422 and exc.value.detail == gpkg_guard.REFUSED_VIEW
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as worker:
        first_row(p)
    assert str(worker.value) == gpkg_guard.REFUSED_VIEW


def test_reading_the_list_of_tables_leaves_the_connection_as_it_was(tmp_path):
    """The check reads its rows as bytes and puts the connection back: the rows the import reads
    afterwards are text, as before."""
    p = tmp_path / "upload.gpkg"
    _write(str(p))
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    gpkg_guard.guard(con, gpkg_guard.PREVIEW_BUDGET_OPS)
    before = con.text_factory
    gpkg_guard.require_layer_table(con, "feats")
    gpkg_guard.require_plain_table(con, "gpkg_geometry_columns")
    with pytest.raises(gpkg_guard.UnsafeGeoPackage):
        gpkg_guard.require_layer_table(con, "nothing_here")
    assert con.text_factory is before
    assert con.execute("SELECT name FROM feats LIMIT 1").fetchone()[0] == "n0"
    con.close()


def test_this_python_can_switch_views_off():
    """`guard` uses a switch Python's sqlite3 has had since 3.12."""
    assert hasattr(sqlite3.Connection, "setconfig")
    assert hasattr(sqlite3, "SQLITE_DBCONFIG_ENABLE_VIEW") and hasattr(sqlite3, "SQLITE_DBCONFIG_DEFENSIVE")


# --- the controls: an ordinary file still reads ----------------------------------------------------


def test_an_ordinary_geopackage_still_previews(tmp_path):
    drafts, meta = run(_geopackage_to_drafts(_bytes(tmp_path)))
    assert [d["field_key"] for d in drafts] == ["name"]
    assert meta["featureCount"] == 3


def test_an_ordinary_geopackage_still_sniffs_and_streams(tmp_path):
    p = tmp_path / "upload.gpkg"
    _write(str(p))
    drafts, family, srid, table = run(svc.sniff_gpkg(str(p)))
    assert table == "feats" and srid == 4326
    rows = all_rows(str(p))
    assert len(rows) == 3 and all(r["props"]["name"].startswith("n") for r in rows)


# --- the budget, the read-only switch, the quoting -------------------------------------------------


def test_a_statement_past_the_budget_is_stopped(tmp_path):
    p = tmp_path / "upload.gpkg"
    _write(str(p), rows=5000)
    con = sqlite3.connect(str(p))
    try:
        gpkg_guard.guard(con, budget_ops=1000)
        with pytest.raises(sqlite3.OperationalError) as exc:
            list(con.execute("SELECT * FROM feats"))
        assert gpkg_guard.is_budget_stop(exc.value)
    finally:
        con.close()


def test_the_budget_stop_reaches_the_caller_as_the_fixed_sentence(tmp_path, monkeypatch):
    monkeypatch.setattr(gpkg_guard, "WORKER_BUDGET_OPS", 1000)
    p = tmp_path / "upload.gpkg"
    _write(str(p), rows=5000)
    with pytest.raises(gpkg_guard.UnsafeGeoPackage) as exc:
        all_rows(str(p))
    assert str(exc.value) == gpkg_guard.TOO_COSTLY


def test_the_budget_is_wide_enough_for_an_ordinary_full_read(tmp_path):
    """The control for the budget: an ordinary 20,000-row read finishes far inside it."""
    p = tmp_path / "upload.gpkg"
    _write(str(p), rows=20000)
    assert len(all_rows(str(p))) == 20000


def test_a_guarded_connection_cannot_write(tmp_path):
    p = tmp_path / "upload.gpkg"
    _write(str(p))
    con = sqlite3.connect(str(p))
    try:
        gpkg_guard.guard(con, gpkg_guard.PREVIEW_BUDGET_OPS)
        with pytest.raises(sqlite3.OperationalError):
            con.execute("DELETE FROM feats")
    finally:
        con.close()


def test_a_name_from_the_file_is_quoted():
    assert gpkg_guard.quote_ident('a"b') == '"a""b"'
