"""The import doors and the date-and-time field type.

A file's times reach a date-and-time field through the one converter (app.datetime_value). A time
that carries no zone of its own is read in the zone the importer chose for that import, and refused
when none was chosen; an API write never gets a zone. A GeoPackage's zoneless times are UTC by its
standard. The importer's zone name is untrusted and is accepted only from the server's own list.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app import datetime_value as dv
from app import gpkg_types
from app import import_jobs_service as svc
from app.layer_props import FieldDef, PropsError, validate_props
from app.routers import import_jobs as import_jobs_router
from app.routers import layer_features
from app.routers.layer_fields import (
    _csvdata_to_drafts,
    _esri_domain_kinds,
    _esri_parse,
    _esri_table_drafts,
    _esri_tables,
    _geojson_to_drafts,
    _normalize_type,
)

NY = dv.zone_named("America/New_York")


# --- the converter, given a zone -----------------------------------------------------------------

@pytest.mark.parametrize("text, stored", [
    ("2026-07-01T12:00", "2026-07-01T16:00:00Z"),            # summer: four hours behind
    ("2026-01-01 12:00:00", "2026-01-01T17:00:00Z"),         # winter: five, a space between
    ("2026-11-01T01:30", "2026-11-01T05:30:00Z"),            # the autumn hour happens twice: the first
    ("2026-03-08T02:30", "2026-03-08T07:30:00Z"),            # the spring hour is skipped: moved forward
    ("1960-06-15T08:00:00.999", "1960-06-15T12:00:00Z"),     # before 1970, a fraction cut
    ("1899-12-30T00:00", "1899-12-30T05:00:00Z"),
    ("2026-12-05T14:30:00-05:00", "2026-12-05T19:30:00Z"),   # its own offset wins over the zone
    ("2026-12-05T14:30:00Z", "2026-12-05T14:30:00Z"),
])
def test_zoneless_text_read_in_the_importers_zone(text, stored):
    assert dv.from_text(text, NY) == stored
    assert dv.to_stored(text, NY) == stored


def test_naive_datetime_read_in_the_importers_zone():
    assert dv.to_stored(datetime(2026, 7, 1, 12, 0), NY) == "2026-07-01T16:00:00Z"
    aware = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    assert dv.to_stored(aware, NY) == "2026-07-01T12:00:00Z"


@pytest.mark.parametrize("text", [
    "2026-12-05T14:30", "2026-12-05 14:30:00", "2026-12-05T14:30:00.123", "1899-12-30T00:00:00",
])
def test_zoneless_text_still_refused_without_a_zone(text):
    with pytest.raises(ValueError):
        dv.from_text(text)
    with pytest.raises(ValueError):
        dv.to_stored(text)
    with pytest.raises(ValueError):
        dv.to_stored(datetime(2026, 7, 1, 12, 0))


@pytest.mark.parametrize("text", ["2026-12-05", "12/05/2026 2:30 PM", "2026-13-05T14:30", "2026-12-05T24:30",
                                  "2026-12-05T14:30+25:00", "x" * 41, ""])
def test_what_is_not_a_time_is_refused_even_with_a_zone(text):
    with pytest.raises(ValueError):
        dv.from_text(text, NY)


def test_an_api_write_is_unchanged():
    """The field check with no zone: a zoneless time is refused by name, as dt1 made it."""
    defs = {"seen": FieldDef("datetime", None)}
    with pytest.raises(PropsError) as e:
        validate_props(defs, {"seen": "2026-12-05T14:30:00"})
    assert "field 'seen' must be a date and time with a time zone" in e.value.errors[0]
    props = {"seen": "2026-12-05T14:30:00"}
    validate_props(defs, props, zone=NY)
    assert props == {"seen": "2026-12-05T19:30:00Z"}


def test_a_time_for_a_date_field_is_refused_not_cut():
    defs = {"built": FieldDef("date", None)}
    for value in ("2026-12-05T14:30:00Z", "2026-12-05T14:30:00", "2026-12-05 14:30"):
        with pytest.raises(PropsError):
            validate_props(defs, {"built": value}, zone=NY)


# --- the zone name is untrusted ------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "", " ", "x" * 65, "../../etc/passwd", "/etc/localtime", "America/../../etc/passwd", "Local",
    "localtime", "posixrules", "Factory", "Not/AZone", "America/New_York\x00", "America/New_York ", "america/new_york",
    None, 5, ["UTC"],
])
def test_zone_names_not_on_the_servers_list_are_refused(name):
    with pytest.raises(ValueError):
        dv.zone_named(name)


@pytest.mark.parametrize("name", ["UTC", "America/New_York", "Europe/Paris", "Asia/Kolkata", "Etc/UTC"])
def test_zone_names_on_the_list_are_accepted(name):
    assert dv.zone_named(name) is not None


def test_import_route_zone_check_answers_422():
    with pytest.raises(HTTPException) as e:
        layer_features.import_zone("../../etc/passwd")
    assert e.value.status_code == 422 and e.value.detail == layer_features.ZONE_REFUSAL
    assert layer_features.import_zone(None) is None
    assert layer_features.import_zone("UTC") is timezone.utc


def test_bulk_route_refuses_a_bad_zone_before_staging(monkeypatch):
    """The bulk door checks the name before it makes a staging folder or reads a byte."""
    made: list[str] = []
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: made.append(a[0]))

    async def call():
        return await import_jobs_router.create_import_job(
            request=None, format="geojson", name="x", time_zone="/etc/localtime",
            conn=None, claims=None, user=None)

    with pytest.raises(HTTPException) as e:
        asyncio.run(call())
    assert e.value.status_code == 422 and made == []


@pytest.mark.parametrize("text, shape", [
    ("2026-12-05T14:30:00Z", True), ("2026-12-05 14:30-05:00", True), ("2026-12-05T14:30", False),
    ("2026-12-05", None), ("14:30", None), ("next tuesday", None), (46000, None), (None, None),
    ("2026-02-30T10:00", None), ("2026-12-05T14:30+99:00", None),
])
def test_time_shape(text, shape):
    assert dv.time_shape(text) is shape


# --- Add from file's preview (the wizard) --------------------------------------------------------

def _fc(rows: list[dict]) -> bytes:
    return json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-82.5, 27.3]}, "properties": p}
        for p in rows]}).encode()


def _types(drafts):
    return {d["field_key"]: d["data_type"] for d in drafts}


def test_geojson_preview_types_times_and_names_the_zoneless():
    rows = [
        {"zoned": "2026-12-05T14:30:00Z", "zoneless": "2026-12-05 14:30", "mixed_zone": "2026-12-05T14:30:00Z",
         "day": "2026-12-05", "with_day": "2026-12-05", "ms": 1764945000000, "words": "soon"},
        {"zoned": "2026-12-06T01:00:00-05:00", "zoneless": "2026-12-06T09:00:00", "mixed_zone": "2026-12-06T09:00",
         "day": "2026-12-06", "with_day": "2026-12-06T09:00:00Z", "ms": 1764999999999, "words": "2026-12-05T14:30Z"},
        {"zoned": None, "zoneless": None, "mixed_zone": None, "day": None, "with_day": None, "ms": None, "words": None},
    ]
    drafts, meta = _geojson_to_drafts(_fc(rows))
    assert _types(drafts) == {"zoned": "datetime", "zoneless": "datetime", "mixed_zone": "datetime",
                              "day": "date", "with_day": "text", "ms": "number", "words": "text"}
    assert meta["zonelessTimes"] == ["zoneless", "mixed_zone"]


def test_csv_preview_types_times_and_names_the_zoneless():
    text = ("lon,lat,inspected,logged,built,note\n"
            "-82.5,27.3,2026-12-05 14:30,2026-12-05T14:30:00Z,2026-12-05,a\n"
            "-82.5,27.3,2026-12-06 09:00:15,2026-12-06T09:00:00+01:00,2026-12-06,2026-12-05 14:30\n")
    drafts, meta = _csvdata_to_drafts(text)
    t = _types(drafts)
    assert (t["inspected"], t["logged"], t["built"], t["note"]) == ("datetime", "datetime", "date", "text")
    assert meta["zonelessTimes"] == ["inspected"]


def test_a_file_with_no_times_asks_nothing():
    drafts, meta = _geojson_to_drafts(_fc([{"name": "a", "n": 1}]))
    assert meta["zonelessTimes"] == []


# --- the Catalog's Import data (bulk) ------------------------------------------------------------

def test_bulk_geojson_sniff(tmp_path):
    p = tmp_path / "f.geojson"
    p.write_bytes(_fc([{"zoned": "2026-12-05T14:30:00Z", "zoneless": "2026-12-05T14:30"},
                       {"zoned": "2026-12-06T14:30:00Z", "zoneless": "2026-12-06T14:30"}]))
    drafts, _family, _srid, zoneless = svc.sniff_geojson_columns(str(p))
    assert _types(drafts) == {"zoned": "datetime", "zoneless": "datetime"}
    assert zoneless == ["zoneless"]
    assert svc.sniff_geojson(str(p))[0] == drafts


def test_bulk_csv_sniff_learns_times_not_days(tmp_path):
    p = tmp_path / "f.csv"
    p.write_text("lon,lat,inspected,logged,built,id\n"
                 "-82.5,27.3,2026-12-05 14:30,2026-12-05T14:30:00Z,2026-12-05,01\n"
                 "-82.5,27.3,2026-12-06 09:00,2026-12-06T09:00:00Z,2026-12-06,02\n")
    drafts, _family, _srid, zoneless = svc.sniff_csv_columns(str(p))
    assert _types(drafts) == {"inspected": "datetime", "logged": "datetime", "built": "text", "id": "text"}
    assert zoneless == ["inspected"]
    rows = list(svc._iter_csv(str(p)))
    assert rows[0]["props"] == {"inspected": "2026-12-05 14:30", "logged": "2026-12-05T14:30:00Z",
                                "built": "2026-12-05", "id": "01"}


def test_bulk_csv_a_mixed_column_stays_text(tmp_path):
    p = tmp_path / "f.csv"
    p.write_text("lon,lat,when\n-82.5,27.3,2026-12-05 14:30\n-82.5,27.3,unknown\n")
    drafts, _f, _s, zoneless = svc.sniff_csv_columns(str(p))
    assert _types(drafts) == {"when": "text"} and zoneless == []


def test_job_zone_is_kept_for_the_job_and_checked_again(tmp_path):
    jail = str(tmp_path)
    assert svc.read_job_zone(jail, "geojson") is None
    svc.write_job_zone(jail, "America/New_York")
    assert svc.read_job_zone(jail, "geojson") is not None
    assert svc.read_job_zone(jail, "csv") is not None
    # The unpacked formats never read it, so a member of an archive cannot pose as it.
    assert svc.read_job_zone(jail, "shp-zip") is None and svc.read_job_zone(jail, "kml") is None
    assert svc.read_job_zone(jail, "gpkg") is gpkg_types.TIME_ZONE
    with open(os.path.join(jail, ".time_zone"), "w") as fh:
        fh.write("../../etc/passwd")
    with pytest.raises(ValueError):
        svc.read_job_zone(jail, "geojson")


# --- rows into an existing layer: features/import ------------------------------------------------

def test_zoneless_keys_names_only_date_and_time_fields():
    defs = {"seen": FieldDef("datetime", None), "note": FieldDef("text", None), "built": FieldDef("date", None)}
    props = {"seen": "2026-12-05 14:30", "note": "2026-12-05 14:30", "built": "2026-12-05"}
    assert layer_features.zoneless_keys(defs, props) == {"seen"}
    assert layer_features.zoneless_keys(defs, {"seen": "2026-12-05T14:30Z"}) == set()


def test_geoparquet_times_reach_the_check():
    """A naive arrow timestamp arrives as zoneless text (read in the importer's zone); an aware one
    keeps its instant; a date column arrives as a day, which a date-and-time field refuses."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    wkb = bytes.fromhex("0101000000000000000000F03F0000000000000040")
    table = pa.table({
        "geometry": pa.array([wkb], pa.binary()),
        "naive": pa.array([datetime(2026, 7, 1, 12, 0)], pa.timestamp("us")),
        "aware": pa.array([datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)], pa.timestamp("us", tz="UTC")),
    })
    geo = {"version": "1.0.0", "primary_column": "geometry",
           "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Point"]}}}
    table = table.replace_schema_metadata({b"geo": json.dumps(geo).encode()})
    buf = io.BytesIO()
    pq.write_table(table, buf)
    _srid, _kind, rows = layer_features._geoparquet_to_features(base64.b64encode(buf.getvalue()).decode())
    props = rows[0]["props"]
    defs = {"naive": FieldDef("datetime", None), "aware": FieldDef("datetime", None)}
    with pytest.raises(PropsError):
        validate_props(defs, dict(props))  # no zone chosen: the naive one is refused
    validate_props(defs, props, zone=NY)
    assert props == {"naive": "2026-07-01T16:00:00Z", "aware": "2026-07-01T12:00:00Z"}


# --- field lists ---------------------------------------------------------------------------------

def test_field_list_timestamp():
    assert _normalize_type("timestamp") == "datetime"
    assert _normalize_type("TIMESTAMP") == "datetime"


_ESRI_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<esri:Workspace xmlns:esri="http://www.esri.com/schemas/ArcGIS/10.8" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <WorkspaceDefinition xsi:type="esri:WorkspaceDefinition">
  <Domains xsi:type="esri:ArrayOfDomain"/>
  <DatasetDefinitions xsi:type="esri:ArrayOfDataElement">
   <DataElement xsi:type="esri:DEFeatureClass">
    <Name>Inspections</Name>
    <Fields xsi:type="esri:Fields"><FieldArray xsi:type="esri:ArrayOfField">
     <Field xsi:type="esri:Field"><Name>InspDate</Name><Type>esriFieldTypeDate</Type><IsNullable>true</IsNullable></Field>
     <Field xsi:type="esri:Field"><Name>BuiltOn</Name><Type>esriFieldTypeDateOnly</Type><IsNullable>true</IsNullable></Field>
     <Field xsi:type="esri:Field"><Name>LoggedAt</Name><Type>esriFieldTypeTimestampOffset</Type><IsNullable>true</IsNullable></Field>
     <Field xsi:type="esri:Field"><Name>OpensAt</Name><Type>esriFieldTypeTimeOnly</Type><IsNullable>true</IsNullable></Field>
    </FieldArray></Fields>
   </DataElement>
  </DatasetDefinitions>
 </WorkspaceDefinition>
</esri:Workspace>"""


def test_esri_xml_date_types():
    root = _esri_parse(_ESRI_XML)
    (_name, de, _count), = _esri_tables(root)
    drafts = _esri_table_drafts(de, _esri_domain_kinds(root))
    assert _types(drafts) == {"inspdate": "date", "builton": "date", "loggedat": "datetime"}
