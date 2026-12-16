"""The layer document's `drawingInfo`: a layer's own style as ArcGIS Pro, the Esri Map Viewer and QGIS
read it when the layer is added.

What these guard:
- each style type (none, one colour, categories, number ranges) on each shape (point, line, polygon)
  comes out as Esri's renderer of the same name, with the style's widths, dash, fill and outline;
- a record exactly on a range edge lands in the range ABOVE, as Talus draws it, under both Esri's rule
  (`min < v <= max`) and QGIS's (`min <= v <= max`, the first range wins). Sent as typed, the edges would
  put it one range lower in both;
- the range words are the portal legend's words (one shared case file, also read by the web tests);
- a style on a field this caller is not given, or that is gone, draws in one colour and names nothing.

The pure cases need no database. The last case reads a real layer document from the dev database,
read-only and rolled back, and skips when there is none.
"""
import asyncio
import json
import math
import os
from pathlib import Path

import psycopg
import pytest

from app.routers.geoservices import (
    _NO_END,
    _drawing_info,
    _esri_fields,
    _format_edge,
    _layer_doc,
    _layer_row,
    _range_label,
    _visitor_renderer,
)

GEOMS = ("point", "line", "polygon")
SYMBOL_TYPE = {"point": "esriSMS", "line": "esriSLS", "polygon": "esriSFS"}

# Shaped like `_esri_fields`' two return values.
FIELDS = [{"name": n} for n in ("OBJECTID", "GlobalID", "year_built", "market_value", "zone", "cond",
                                "inspected", "lit", "Zone_1")]
LOOKUP = {
    "OBJECTID": {"source": "objectid", "kind": "real", "esri_type": "esriFieldTypeOID"},
    "GlobalID": {"source": "id", "kind": "fid", "esri_type": "esriFieldTypeGlobalID"},
    "year_built": {"source": "year_built", "kind": "real", "esri_type": "esriFieldTypeInteger", "pg_type": "integer"},
    "market_value": {"source": "market_value", "kind": "real", "esri_type": "esriFieldTypeDouble", "pg_type": "numeric"},
    "zone": {"source": "zone", "kind": "real", "esri_type": "esriFieldTypeString", "pg_type": "text"},
    "cond": {"source": "cond", "kind": "props", "esri_type": "esriFieldTypeDouble", "dtype": "number"},
    "inspected": {"source": "inspected", "kind": "real", "esri_type": "esriFieldTypeDate", "pg_type": "date"},
    "lit": {"source": "lit", "kind": "real", "esri_type": "esriFieldTypeString", "pg_type": "boolean"},
    # What the duplicate-name safeguard makes of a second "zone"-like name: advertised renamed.
    "Zone_1": {"source": "ZONE", "kind": "props", "esri_type": "esriFieldTypeString", "dtype": "text"},
}


def info(geom, renderer, display_color=None, fields=FIELDS, lookup=LOOKUP, is_anon=False):
    out = _drawing_info(geom, renderer, display_color, fields, lookup, is_anon=is_anon)
    json.dumps(out, allow_nan=False)  # every number is one JSON can carry
    return out["renderer"]


def cats(**extra):
    return {"type": "uniqueValue", "field": "zone",
            "stops": [{"value": "R1", "color": "#aa0000", "label": "Homes"}, {"value": "C2", "color": "#00aa00"}],
            "default": {"color": "#cccccc", "label": "«No value»"}, **extra}


def ranges(field="year_built", mins=(None, 1950, 1980), **extra):
    colors = ["#111111", "#222222", "#333333", "#444444"]
    return {"type": "classBreaks", "field": field,
            "breaks": [{"min": m, "color": colors[i], "label": None} for i, m in enumerate(mins)],
            "default": {"color": "#cccccc", "label": "«Other or no value»"}, **extra}


# ---- each type on each shape ---------------------------------------------------------------------

@pytest.mark.parametrize("geom", GEOMS)
def test_no_style_draws_in_the_layer_colour_or_the_portal_default(geom):
    r = info(geom, None)
    assert r["type"] == "simple" and r["symbol"]["type"] == SYMBOL_TYPE[geom]
    assert r["symbol"]["color"][:3] == [0x2a, 0x9d, 0x8f]
    assert info(geom, None, "#ff0000")["symbol"]["color"][:3] == [255, 0, 0]


@pytest.mark.parametrize("geom", GEOMS)
def test_one_colour(geom):
    r = info(geom, {"type": "simple", "symbol": {"color": "#102030"}}, "#ff0000")
    assert r["type"] == "simple" and r["symbol"]["type"] == SYMBOL_TYPE[geom]
    assert r["symbol"]["color"][:3] == [0x10, 0x20, 0x30]


@pytest.mark.parametrize("geom", GEOMS)
def test_categories(geom):
    r = info(geom, cats())
    assert r["type"] == "uniqueValue" and r["field1"] == "zone"
    assert [(i["value"], i["label"], i["symbol"]["color"][:3]) for i in r["uniqueValueInfos"]] == [
        ("R1", "Homes", [0xaa, 0, 0]), ("C2", "C2", [0, 0xaa, 0])]
    assert all(i["symbol"]["type"] == SYMBOL_TYPE[geom] for i in r["uniqueValueInfos"])
    assert r["defaultSymbol"]["color"][:3] == [0xcc, 0xcc, 0xcc] and r["defaultLabel"] == "«No value»"


@pytest.mark.parametrize("geom", GEOMS)
def test_ranges(geom):
    r = info(geom, ranges())
    assert r["type"] == "classBreaks" and r["field"] == "year_built"
    assert [i["label"] for i in r["classBreakInfos"]] == ["Under 1950", "1950 to under 1980", "1980 or more"]
    assert [i["symbol"]["color"][:3] for i in r["classBreakInfos"]] == [[0x11] * 3, [0x22] * 3, [0x33] * 3]
    assert all(i["symbol"]["type"] == SYMBOL_TYPE[geom] for i in r["classBreakInfos"])
    assert r["defaultLabel"] == "«Other or no value»" and r["defaultSymbol"]["type"] == SYMBOL_TYPE[geom]


def test_a_style_with_no_default_uses_the_layer_colour_for_the_rest_as_the_portal_does():
    r = info("point", cats(default=None), "#123456")
    assert r["defaultSymbol"]["color"][:3] == [0x12, 0x34, 0x56] and r["defaultLabel"] == "Other"


# ---- the layer-wide settings ---------------------------------------------------------------------

def test_point_size_is_a_pixel_diameter_sent_in_points_and_an_icon_becomes_a_circle():
    s = info("point", {"type": "simple", "symbol": {"color": "#000000"}, "pointSize": 14,
                       "pointIcon": "hydrant"})["symbol"]
    assert s["style"] == "esriSMSCircle" and s["size"] == 10.5
    assert info("point", None)["symbol"]["size"] == 8


@pytest.mark.parametrize("dash,style", [(None, "esriSLSSolid"), ([], "esriSLSSolid"), ([3, 2], "esriSLSDash"),
                                        ([1, 2], "esriSLSDot"), ([4, 1, 1, 1], "esriSLSDash")])
def test_line_width_and_dash(dash, style):
    s = info("line", {"type": "simple", "symbol": {"color": "#000000"}, "lineWidth": 4, "lineDash": dash})["symbol"]
    assert s["style"] == style and s["width"] == 3.0
    assert info("line", None)["symbol"]["width"] == 1.5


def test_polygon_fill_and_outline():
    s = info("polygon", {"type": "simple", "symbol": {"color": "#000000"}, "fillOpacity": 0.5,
                         "outlineColor": "#ffffff", "outlineWidth": 4})["symbol"]
    assert s["color"][3] == 128
    assert s["outline"]["color"][:3] == [255, 255, 255] and s["outline"]["width"] == 3.0
    plain = info("polygon", {"type": "simple", "symbol": {"color": "#0000ff"}})["symbol"]
    assert plain["color"][3] == 77  # the portal's 30 %
    assert plain["outline"]["color"][:3] == [0, 0, 255] and plain["outline"]["width"] == 1.5


def test_a_category_outline_takes_the_category_colour():
    infos = info("polygon", cats())["uniqueValueInfos"]
    assert infos[0]["symbol"]["outline"]["color"][:3] == [0xaa, 0, 0]


# ---- values that must match what the door writes -------------------------------------------------

def test_number_categories_are_written_as_the_door_writes_the_number():
    r = info("point", {"type": "uniqueValue", "field": "cond",
                       "stops": [{"value": v, "color": "#000000"} for v in ("3.50", "3", "3.0", "x")]})
    assert [i["value"] for i in r["uniqueValueInfos"]] == ["3.5", "3", "3", "x"]
    # ...while an unlabelled category is named as the portal's legend names it: the stored text.
    assert [i["label"] for i in r["uniqueValueInfos"]] == ["3.50", "3", "3.0", "x"]


def test_true_and_false_stay_as_the_door_writes_them():
    r = info("point", {"type": "uniqueValue", "field": "lit", "stops": [{"value": "true", "color": "#000000"}]})
    assert r["uniqueValueInfos"][0]["value"] == "true"


def test_a_category_style_on_a_date_draws_in_its_default_colour():
    r = info("point", {"type": "uniqueValue", "field": "inspected",
                       "stops": [{"value": "2024-05-01", "color": "#aa0000"}], "default": {"color": "#cccccc"}})
    assert r["type"] == "simple" and r["symbol"]["color"][:3] == [0xcc] * 3


def test_a_renamed_field_is_named_as_the_door_advertises_it():
    r = info("point", {"type": "uniqueValue", "field": "ZONE", "stops": [{"value": "a", "color": "#000000"}]})
    assert r["field1"] == "Zone_1"


# ---- a list of people is not handed to visitors ---------------------------------------------------

PEOPLE_FIELDS = FIELDS + [{"name": "assigned_to", "domain": {
    "type": "codedValue", "name": "Assignees", "codedValues": [{"name": "Night crew", "code": "night_crew"}]}}]
PEOPLE_LOOKUP = {**LOOKUP, "assigned_to": {"source": "assigned_to", "kind": "props",
                                           "esri_type": "esriFieldTypeString", "dtype": "coded"}}
BY_PERSON = {"type": "uniqueValue", "field": "assigned_to", "default": {"color": "#cccccc"},
             "stops": [{"value": "jsmith", "label": "Jane Smith", "color": "#aa0000"},
                       {"value": "night_crew", "label": "Night crew", "color": "#00aa00"}]}


def test_a_visitor_gets_only_the_categories_the_field_list_shows_them():
    """The door's field list leaves every sign-in name out of a pick-list for a visitor (the
    domain above is what it sends them). Categories made from that list must not put them back."""
    r = info("point", BY_PERSON, fields=PEOPLE_FIELDS, lookup=PEOPLE_LOOKUP, is_anon=True)
    assert [i["value"] for i in r["uniqueValueInfos"]] == ["night_crew"]
    text = json.dumps(r)
    assert "jsmith" not in text and "Jane Smith" not in text
    only_people = {**BY_PERSON, "stops": BY_PERSON["stops"][:1]}
    out = info("point", only_people, fields=PEOPLE_FIELDS, lookup=PEOPLE_LOOKUP, is_anon=True)
    assert out["type"] == "simple" and "jsmith" not in json.dumps(out)


def test_the_last_row_stops_saying_no_value_when_a_visitor_loses_categories():
    style = {**BY_PERSON, "default": {"color": "#cccccc", "label": "«No value»"}}
    assert info("point", style, fields=PEOPLE_FIELDS, lookup=PEOPLE_LOOKUP, is_anon=True)["defaultLabel"] == \
        "«Other or no value»"
    assert info("point", style, fields=PEOPLE_FIELDS, lookup=PEOPLE_LOOKUP, is_anon=False)["defaultLabel"] == \
        "«No value»"


def test_a_signed_in_caller_gets_every_category():
    r = info("point", BY_PERSON, fields=PEOPLE_FIELDS, lookup=PEOPLE_LOOKUP, is_anon=False)
    assert [i["value"] for i in r["uniqueValueInfos"]] == ["jsmith", "night_crew"]


# A view's field: the door gives it no pick-list (a view has no field rows of its own), though the Style
# tab builds its categories from the source layer's list of people.
VIEW_FIELDS = FIELDS + [{"name": "assigned_to", "domain": None}]
VIEW_LOOKUP = {**LOOKUP, "assigned_to": {"source": "assigned_to", "kind": "real",
                                         "esri_type": "esriFieldTypeString", "pg_type": "text"}}


def _people_are(monkeypatch, *names):
    """The organization's sign-in names, as the lookup the door and the public map share would find
    them: compared without regard to case."""
    from app.routers import web_maps
    known = {n.lower() for n in names}

    async def found(_conn, values):
        return {v for v in values if v.lower() in known}
    monkeypatch.setattr(web_maps, "_sign_in_names", found)


def door_info(geom, renderer, *, fields, lookup, is_anon):
    """The drawingInfo renderer the layer document sends: the visitor's style first, then the door's."""
    from app.routers import geoservices as gs
    style = asyncio.run(gs._visitor_renderer(None, "vw_test", renderer, is_anon=is_anon))
    return info(geom, style, fields=fields, lookup=lookup, is_anon=is_anon)


def test_a_view_coloured_by_people_sends_a_visitor_no_name(monkeypatch):
    """A public view coloured by "assigned to" must not give a visitor every person's sign-in name and name:
    the door's own visitor filter runs only on a field with a pick-list, and a view's fields carry none."""
    _people_are(monkeypatch, "JSmith")
    r = door_info("point", BY_PERSON, fields=VIEW_FIELDS, lookup=VIEW_LOOKUP, is_anon=True)
    assert [i["value"] for i in r["uniqueValueInfos"]] == ["night_crew"]
    assert "jsmith" not in json.dumps(r) and "Jane Smith" not in json.dumps(r)
    only_people = {**BY_PERSON, "stops": BY_PERSON["stops"][:1]}
    out = door_info("point", only_people, fields=VIEW_FIELDS, lookup=VIEW_LOOKUP, is_anon=True)
    assert out["type"] == "simple" and "jsmith" not in json.dumps(out) and "Jane Smith" not in json.dumps(out)


def test_a_view_visitor_last_row_stops_saying_no_value(monkeypatch):
    _people_are(monkeypatch, "jsmith")
    style = {**BY_PERSON, "default": {"color": "#cccccc", "label": "«No value»"}}
    r = door_info("point", style, fields=VIEW_FIELDS, lookup=VIEW_LOOKUP, is_anon=True)
    assert r["defaultLabel"] == "«Other or no value»"


def test_the_people_test_runs_beside_the_pick_list_test(monkeypatch):
    """On a hosted pick-list both tests run: the list's own (what the visitor's list shows) and the
    names one. Signed in, the style goes out whole, and the names are not even looked up."""
    _people_are(monkeypatch, "jsmith")
    r = door_info("point", BY_PERSON, fields=PEOPLE_FIELDS, lookup=PEOPLE_LOOKUP, is_anon=True)
    assert [i["value"] for i in r["uniqueValueInfos"]] == ["night_crew"]

    from app.routers import web_maps

    async def never(_conn, _values):
        raise AssertionError("a signed-in caller's style needs no lookup")
    monkeypatch.setattr(web_maps, "_sign_in_names", never)
    r = door_info("point", BY_PERSON, fields=VIEW_FIELDS, lookup=VIEW_LOOKUP, is_anon=False)
    assert [i["value"] for i in r["uniqueValueInfos"]] == ["jsmith", "night_crew"]


def test_the_layer_document_itself_runs_the_visitor_step(monkeypatch):
    """The wiring, not only the parts: `_layer_doc` with its database reads stood in. A visitor's
    document for a view coloured by people names no one; a signed-in caller's is the style whole."""
    from app.routers import geoservices as gs

    async def esri_fields(_conn, _layer_id, *, is_anon, chute):
        full = [{"alias": f["name"], "type": VIEW_LOOKUP[f["name"]]["esri_type"], "editable": False,
                 "nullable": True, "domain": None, **f} for f in VIEW_FIELDS]
        return full, VIEW_LOOKUP

    async def nothing(*_a, **_k):
        return None

    async def extent(*_a, **_k):
        return {"xmin": 0, "ymin": 0, "xmax": 1, "ymax": 1}
    monkeypatch.setattr(gs, "_esri_fields", esri_fields)
    monkeypatch.setattr(gs, "derive_display_field", nothing)
    monkeypatch.setattr(gs, "_extent_doc", extent)
    _people_are(monkeypatch, "jsmith")
    meta = {"geom_type": "point", "display_name": "Tasks view", "renderer": BY_PERSON, "display_color": None,
            "display_field": None, "editable": False, "editing_enabled": False, "attachments_enabled": False,
            "edit_add": False, "edit_attributes": False, "edit_geometry": False, "edit_delete": False}
    seen = asyncio.run(gs._layer_doc(None, "vw_test", meta, is_anon=True))["drawingInfo"]["renderer"]
    assert [i["value"] for i in seen["uniqueValueInfos"]] == ["night_crew"]
    assert "jsmith" not in json.dumps(seen) and "Jane Smith" not in json.dumps(seen)
    whole = asyncio.run(gs._layer_doc(None, "vw_test", meta, is_anon=False))["drawingInfo"]["renderer"]
    assert [i["value"] for i in whole["uniqueValueInfos"]] == ["jsmith", "night_crew"]


def test_a_visitor_style_that_cannot_be_read_goes_out_in_one_colour(monkeypatch):
    """If the names cannot be looked up, a visitor is sent no category: one colour, never the stored list."""
    from app.routers import web_maps

    async def broken(_conn, _values):
        raise RuntimeError("database gone")
    monkeypatch.setattr(web_maps, "_sign_in_names", broken)
    r = door_info("point", BY_PERSON, fields=VIEW_FIELDS, lookup=VIEW_LOOKUP, is_anon=True)
    assert r["type"] == "simple" and "jsmith" not in json.dumps(r)


# ---- the edge rule -------------------------------------------------------------------------------

def talus_range(mins, v):
    """Which range the portal draws `v` in (MapLibre `step`): the last whose start is at or below it."""
    hit = None
    for i, m in enumerate(mins):
        if m is None or v >= m:
            hit = i
    return hit


def esri_range(r, v):
    low = r["minValue"]
    for i, c in enumerate(r["classBreakInfos"]):
        if (low < v if i else low <= v) and v <= c["classMaxValue"]:  # first class may count its start
            return i
        low = c["classMaxValue"]
    return None


def esri_range_strict(r, v):
    low = r["minValue"]
    for i, c in enumerate(r["classBreakInfos"]):
        if low < v <= c["classMaxValue"]:
            return i
        low = c["classMaxValue"]
    return None


def qgis_range(r, v):
    low = r["minValue"]
    for i, c in enumerate(r["classBreakInfos"]):
        if low <= v <= c["classMaxValue"]:
            return i
        low = c["classMaxValue"]
    return None


@pytest.mark.parametrize("field,mins,values", [
    ("year_built", (None, 1950, 1980), [-5, 0, 1949, 1950, 1951, 1979, 1980, 2025]),
    ("year_built", (1800, 1950, 1980), [0, 1799, 1800, 1801, 1950, 1980, 2025]),
    ("year_built", (None, 1845.5, 1900), [1845, 1846, 1899, 1900]),
    ("market_value", (None, 100000, 250000.75), [0, 99999.99, 100000, 100000.01, 250000.74, 250000.75, 1e12]),
    ("market_value", (0.5, 12.25), [0, 0.4999, 0.5, 0.5001, 12.2499, 12.25, 99]),
    ("cond", (None, 70, 85), [69, 69.9999, 70, 84.99, 85, 100]),
])
def test_a_number_on_an_edge_lands_where_talus_draws_it_in_pro_and_in_qgis(field, mins, values):
    r = info("polygon", ranges(field, mins))
    for v in values:
        want = talus_range(mins, v)
        assert esri_range(r, v) == want, (v, "Esri")
        assert esri_range_strict(r, v) == want, (v, "Esri, first class not counting its start")
        assert qgis_range(r, v) == want, (v, "QGIS")


def test_whole_number_edges_read_plainly_and_open_ends_are_far_but_finite():
    r = info("point", ranges("year_built", (None, 1950, 1980)))
    assert r["minValue"] == -_NO_END
    assert [c["classMaxValue"] for c in r["classBreakInfos"]] == [1949.5, 1979.5, _NO_END]
    assert math.isfinite(_NO_END - -_NO_END)
    started = info("point", ranges("year_built", (1800, 1950)))
    assert started["minValue"] == 1799.5
    decimal = info("point", ranges("market_value", (None, 1980)))
    assert decimal["classBreakInfos"][0]["classMaxValue"] == math.nextafter(1980, -math.inf)


def test_a_whole_number_edge_past_the_halves_of_a_double_still_lands_above():
    edge = 2.0 ** 53 + 2  # a double this large has no halves
    r = info("point", ranges("year_built", (None, edge)))
    assert r["classBreakInfos"][0]["classMaxValue"] < edge
    assert esri_range(r, edge) == qgis_range(r, edge) == 1


# ---- the shared words ----------------------------------------------------------------------------

def test_the_shared_cases_words_match_the_portal_legend():
    path = Path(__file__).resolve().parents[2] / "web" / "src" / "features" / "map" / "legendCases.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for n, text in data["edges"]:
        assert _format_edge(n) == text, n
    for case in data["ranges"]:
        assert [_range_label(case["breaks"], i) for i in range(len(case["breaks"]))] == case["labels"]


# ---- when the style cannot be followed ------------------------------------------------------------

@pytest.mark.parametrize("renderer", [
    {"type": "uniqueValue", "field": "created_by", "stops": [{"value": "some-user-id", "color": "#aa0000"}],
     "default": {"color": "#cccccc"}},
    {"type": "uniqueValue", "field": "retired_field", "stops": [{"value": "x", "color": "#aa0000"}],
     "default": {"color": "#cccccc"}},
    {**ranges("zone"), "default": {"color": "#cccccc"}},
    {**ranges("year_built", (None, 1980, 1950)), "default": {"color": "#cccccc"}},
    {**ranges("year_built", (None, None, 1950)), "default": {"color": "#cccccc"}},
])
def test_a_style_that_cannot_be_followed_draws_in_its_default_colour_and_names_nothing(renderer):
    out = _drawing_info("point", renderer, None, FIELDS, LOOKUP, is_anon=False)
    assert out["renderer"]["type"] == "simple" and out["renderer"]["symbol"]["color"][:3] == [0xcc] * 3
    text = json.dumps(out)
    assert renderer["field"] not in text and "some-user-id" not in text


def test_a_field_the_caller_is_not_given_is_not_followed_even_if_the_lookup_has_it():
    fields = [f for f in FIELDS if f["name"] != "zone"]
    assert info("point", cats(), fields=fields)["type"] == "simple"


@pytest.mark.parametrize("renderer", [
    {"type": "uniqueValue", "field": "zone", "stops": []},
    {"type": "uniqueValue", "stops": [{"value": "a", "color": "#000000"}]},
    {"type": "classBreaks", "field": "year_built", "breaks": []},
    {"type": "simple"},
    {"type": "heatmap"},
    "not a style",
])
def test_an_empty_or_unknown_style_draws_in_the_layer_colour(renderer):
    r = info("line", renderer, "#123456")
    assert r["type"] == "simple" and r["symbol"]["color"][:3] == [0x12, 0x34, 0x56]


@pytest.mark.parametrize("renderer", [
    {"type": "simple", "symbol": "#ff0000"},
    {"type": "uniqueValue", "field": "zone", "stops": ["R1"]},
    {"type": "uniqueValue", "field": "zone", "stops": [{"value": "R1", "color": "#aa0000", "label": 7}],
     "default": {"color": "#cccccc", "label": 3}},
    {"type": "classBreaks", "field": "year_built", "breaks": [{"min": None, "color": "#111111", "label": 5},
                                                              {"min": 10, "color": "#222222"}]},
    {"type": "classBreaks", "field": "year_built", "breaks": [{"min": None}, "x"]},
    {"type": "classBreaks", "field": "year_built", "breaks": [{"min": None}, {"min": "10"}]},
    {"type": "classBreaks", "field": "year_built", "breaks": [{"min": None}, {"min": True}]},
    {"type": "classBreaks", "field": "market_value", "breaks": [{"min": -1.7976931348623157e308}, {"min": 0}]},
    {"type": "classBreaks", "field": "market_value", "breaks": [{"min": None}, {"min": 1e301}]},
    {"type": "classBreaks", "field": "market_value", "breaks": [{"min": None}, {"min": float("inf")}]},
    {"type": "simple", "symbol": {"color": "#000000"}, "lineDash": 3, "lineWidth": float("inf"),
     "pointSize": float("nan"), "fillOpacity": float("inf"), "outlineWidth": "2"},
    {"type": "uniqueValue", "field": ["zone"], "stops": [{"value": "R1", "color": "#aa0000"}]},
    {"type": "classBreaks", "field": "year_built", "breaks": [{"min": None}, {"min": 10 ** 400}],
     "pointSize": 10 ** 400, "lineWidth": 10 ** 400},
])
@pytest.mark.parametrize("geom", GEOMS)
def test_a_style_saved_around_the_checks_still_opens_as_valid_json(geom, renderer):
    """The database checks only a style's type. Whatever else is stored, the layer must open."""
    r = info(geom, renderer)  # info() refuses NaN and infinity in the JSON
    assert r["type"] in ("simple", "uniqueValue", "classBreaks")


def test_a_bad_colour_never_breaks_the_document():
    r = info("point", {"type": "uniqueValue", "field": "zone", "stops": [{"value": "a", "color": "red"}],
                       "default": {"color": "#cccccc"}}, "nonsense")
    assert r["uniqueValueInfos"][0]["symbol"]["color"][:3] == [0xcc] * 3


# ---- one real layer document (read-only) -----------------------------------------------------------

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")


def test_a_real_layer_document_carries_its_own_style_and_a_table_carries_none():
    async def case():
        try:
            conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
            pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT layer_id, geom_type FROM platform.layers WHERE status = 'ready' "
                    "AND layer_id LIKE 'tal\\_%' ORDER BY (renderer IS NULL), layer_id")
                rows = await cur.fetchall()
            spatial = [lid for lid, g in rows if g != "none"]
            if not spatial:
                pytest.skip("no ready hosted layer in this database")
            for layer_id in spatial[:5]:
                meta = await _layer_row(conn, layer_id)
                for is_anon in (False, True):
                    doc = await _layer_doc(conn, layer_id, meta, is_anon=is_anon)
                    fields, lookup = await _esri_fields(conn, layer_id, is_anon=is_anon)
                    style = await _visitor_renderer(conn, layer_id, meta["renderer"], is_anon=is_anon)
                    want = _drawing_info(meta["geom_type"], style, meta["display_color"], fields, lookup,
                                         is_anon=is_anon)
                    assert doc["drawingInfo"] == want
                    json.dumps(doc["drawingInfo"], allow_nan=False)
            tables = [lid for lid, g in rows if g == "none"]
            if tables:
                meta = await _layer_row(conn, tables[0])
                assert "drawingInfo" not in await _layer_doc(conn, tables[0], meta, is_anon=False)
        finally:
            await conn.rollback()
            await conn.close()

    asyncio.run(case())
