"""Reading a web source (`app/websource/reader.py`) and the parts of the service that need no
database (`app/websource/service.py`): describing an address, planning the fields, the reasons a
door answers with.

The other server is `httpx.MockTransport`; names resolve through a stub. No socket is opened.
What a run writes to a layer is shown against a running stack, not here.

Run:   cd api && python -m pytest tests/test_web_source_reader.py -q
"""
from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import ValidationError

from app import netfetch
from app.config import settings
from app.websource import reader, service
from app.websource.reader import SourceProblem

PUBLIC = "93.184.216.34"
INSIDE = "10.20.30.40"
LAYER = "https://gis.example.org/arcgis/rest/services/Parcels/FeatureServer/0"
LAYER_PATH = "/arcgis/rest/services/Parcels/FeatureServer/0"


def _run(coro):
    return asyncio.run(coro)


def _target(url: str) -> netfetch.Target:
    return netfetch.parse_url(url)


class Server:
    """Answers by path (and, for an ArcGIS query, by what the query asks), streaming its bodies as a
    real server does, and remembers every request."""

    def __init__(self, handler):
        self.handler = handler
        self.seen: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        answer = self.handler(request)
        if isinstance(answer, httpx.Response):
            return answer
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()

        async def pieces():
            for i in range(0, len(body), 8192):
                yield body[i:i + 8192]
        return httpx.Response(200, content=pieces(), headers={"content-type": "application/json"})

    @property
    def urls(self) -> list[str]:
        return [f"{r.url.path}?{r.url.query.decode()}" if r.url.query else r.url.path for r in self.seen]


def _fetcher(server: Server, table: dict[str, list[str]] | None = None) -> reader.Fetcher:
    table = table or {"gis.example.org": [PUBLIC]}

    async def resolve(host, port):
        return list(table[host])
    return reader.Fetcher(netfetch.Policy(resolver=resolve), netfetch.Limits(), httpx.MockTransport(server))


def _layer(**over) -> dict:
    doc = {
        "name": "Parcels", "type": "Feature Layer", "geometryType": "esriGeometryPolygon",
        "supportedQueryFormats": "JSON, geoJSON, PBF", "advancedQueryCapabilities": {"supportsPagination": True},
        "maxRecordCount": 2, "objectIdField": "OBJECTID", "globalIdField": "",
        "fields": [
            {"name": "OBJECTID", "type": "esriFieldTypeOID"},
            {"name": "PIN", "type": "esriFieldTypeString"},
            {"name": "ACRES", "type": "esriFieldTypeDouble"},
            {"name": "SOLD", "type": "esriFieldTypeDate"},
            {"name": "FLOORS", "type": "esriFieldTypeSmallInteger"},
            {"name": "Shape", "type": "esriFieldTypeGeometry"},
            {"name": "PHOTO", "type": "esriFieldTypeBlob"},
        ],
    }
    doc.update(over)
    return doc


def _feature(oid: int, **props) -> dict:
    return {"type": "Feature", "id": oid, "properties": {"OBJECTID": oid, "PIN": f"P{oid}", **props},
            "geometry": {"type": "Polygon", "coordinates": [[[-82.5, 27.3], [-82.4, 27.3], [-82.4, 27.4], [-82.5, 27.3]]]}}


def _after(q: dict[str, str]) -> int:
    """The object id a page is asked to start after."""
    return -1 if q["where"] == "1=1" else int(q["where"].removeprefix("OBJECTID > "))


def _arcgis(features: list[dict], layer: dict | None = None, *, lie_about_count: int | None = None):
    """A feature layer that pages honestly: `maxRecordCount` features a page, in id order, of those after
    the object id it is asked for. `features` is read at every request, so a test can edit it between two."""
    layer = layer or _layer()

    def handler(request: httpx.Request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return layer
        assert request.url.path == LAYER_PATH + "/query"
        if q.get("returnCountOnly") == "true":
            return {"count": len(features) if lie_about_count is None else lie_about_count}
        offset, size = int(q["resultOffset"]), min(int(q["resultRecordCount"]), layer["maxRecordCount"])
        asked = [f for f in features if f["id"] > _after(q)]
        return {"type": "FeatureCollection", "features": asked[offset:offset + size],
                "exceededTransferLimit": offset + size < len(asked)}
    return handler


# ---------------------------------------------------------------------------------------------
# Which kind of source, and the address every request is built on
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url,kind", [
    (LAYER, "arcgis-feature"),
    (LAYER + "/", "arcgis-feature"),
    (LAYER + "?f=json", "arcgis-feature"),
    ("https://gis.example.org/server/rest/services/Roads/MapServer/12", "arcgis-feature"),
    ("https://gis.example.org/arcgis/rest/services/Parcels/FeatureServer", "geojson"),     # the service, not a layer
    ("https://data.example.org/zoning.geojson", "geojson"),
    ("https://data.example.org/api/geo?format=geojson", "geojson"),
])
def test_kind_of(url, kind):
    assert reader.kind_of(_target(url)) == kind


def test_an_arcgis_address_is_stored_without_its_query_and_every_request_is_written_here():
    t = _target("https://GIS.Example.org:6443/arcgis/rest/services/P/FeatureServer/0/?where=OWNER%3D%27x%27&f=pjson")
    base = reader.arcgis_base(t)
    assert base == "https://gis.example.org:6443/arcgis/rest/services/P/FeatureServer/0"
    q = parse_qs(urlsplit(reader.arcgis_page_url(base, "OBJECTID", 1000, after=4000)).query)
    assert q == {"where": ["OBJECTID > 4000"], "outFields": ["*"], "f": ["geojson"], "outSR": ["4326"],
                 "orderByFields": ["OBJECTID ASC"], "resultOffset": ["0"], "resultRecordCount": ["1000"]}
    assert "OWNER" not in reader.arcgis_page_url(base, "OBJECTID", 1000)           # the typed filter is not carried


def test_a_name_from_the_layers_description_stays_a_query_value():
    """An id field's name comes from the other server. Whatever it holds, it cannot change where the request goes."""
    url = reader.arcgis_page_url(LAYER, "x&f=html#@other.example/", 10, after=7)
    parts = urlsplit(url)
    assert parts.netloc == "gis.example.org" and parts.path == LAYER_PATH + "/query" and parts.fragment == ""
    assert parse_qs(parts.query)["f"] == ["geojson"]


# ---------------------------------------------------------------------------------------------
# An ArcGIS layer's description
# ---------------------------------------------------------------------------------------------
def test_describing_a_layer_maps_its_fields_and_picks_its_key():
    info = reader.describe_arcgis(_layer(), _target(LAYER + "?f=json"))
    assert (info.kind, info.url, info.host, info.title, info.family) == ("arcgis-feature", LAYER, "gis.example.org", "Parcels", "polygon")
    assert [(p["name"], p["dataType"], p["numericSubtype"]) for p in info.fields] == [
        ("OBJECTID", "number", "long_integer"), ("PIN", "text", None), ("ACRES", "number", "double"),
        ("SOLD", "date", None), ("FLOORS", "number", "short_integer")]
    assert info.skipped == ["PHOTO"]                     # a type that is not copied is named; the shape column is not a field
    assert (info.key_kind, info.key_field, info.oid_field, info.page_size) == ("objectid", "OBJECTID", "OBJECTID", 2)


def test_a_global_id_is_preferred_as_the_key():
    layer = _layer(globalIdField="GlobalID")
    layer["fields"].append({"name": "GlobalID", "type": "esriFieldTypeGlobalID"})
    info = reader.describe_arcgis(layer, _target(LAYER))
    assert (info.key_kind, info.key_field, info.oid_field) == ("globalid", "GlobalID", "OBJECTID")


def test_the_page_size_is_the_services_own_up_to_a_ceiling():
    assert reader.describe_arcgis(_layer(maxRecordCount=50000), _target(LAYER)).page_size == reader.MAX_PAGE
    for odd in (0, -5, "1000", None, True, 3.5):
        assert reader.describe_arcgis(_layer(maxRecordCount=odd), _target(LAYER)).page_size == reader.DEFAULT_PAGE


@pytest.mark.parametrize("doc,reason", [
    ({"error": {"code": 499, "message": "Token Required"}}, "sign_in_required"),
    ({"error": {"code": 403, "message": "no"}}, "sign_in_required"),
    ({"error": {"code": 400, "message": "SECRET TEXT FROM THE OTHER SERVER"}}, "source_error"),
    ({"error": "weird"}, "source_error"),
    (["not", "an", "object"], "not_a_layer"),
    (_layer(type="Table", geometryType=None), "is_a_table"),
    (_layer(geometryType="esriGeometryEnvelope"), "not_a_layer"),
    (_layer(geometryType=7), "not_a_layer"),
    (_layer(supportedQueryFormats="JSON, AMF"), "no_geojson"),
    (_layer(advancedQueryCapabilities={"supportsPagination": False}), "no_paging"),
    (_layer(advancedQueryCapabilities=None), "no_paging"),
    (_layer(objectIdField=None, fields=[{"name": "PIN", "type": "esriFieldTypeString"}]), "no_paging"),
    (_layer(fields=[{"name": "OBJECTID", "type": "esriFieldTypeOID"}]
            + [{"name": f"F{i}", "type": "esriFieldTypeString"} for i in range(reader.MAX_FIELDS)]), "too_many_fields"),
])
def test_a_layer_that_cannot_be_a_source(doc, reason):
    with pytest.raises(SourceProblem) as exc:
        reader.describe_arcgis(doc, _target(LAYER))
    assert exc.value.reason == reason
    assert "SECRET TEXT" not in str(exc.value) and "Token Required" not in str(exc.value)


def test_untrusted_field_entries_are_ignored_not_trusted():
    layer = _layer(fields=[
        {"name": "OBJECTID", "type": "esriFieldTypeOID"}, None, "text", {"name": 5, "type": "esriFieldTypeString"},
        {"name": "has space", "type": "esriFieldTypeString"}, {"name": "x" * 200, "type": "esriFieldTypeString"},
        {"name": "PIN", "type": "esriFieldTypeString"}, {"name": "pin", "type": "esriFieldTypeDouble"},      # the same name again
        {"name": "ODD", "type": "esriFieldTypeFuture"},
    ], name="<b>Parcels</b>\n\x00" + "x" * 500)
    info = reader.describe_arcgis(layer, _target(LAYER))
    assert [p["name"] for p in info.fields] == ["OBJECTID", "PIN"] and info.skipped == ["ODD"]
    assert "\n" not in info.title and "\x00" not in info.title and len(info.title) <= 200


# ---------------------------------------------------------------------------------------------
# Reading an ArcGIS layer through the checked fetch
# ---------------------------------------------------------------------------------------------
def test_a_layer_is_described_counted_and_read_page_by_page_in_id_order():
    features = [_feature(i) for i in range(1, 6)]
    server = Server(_arcgis(features))
    fetcher = _fetcher(server)
    info = _run(reader.arcgis_info(fetcher, _target(LAYER + "?token_free=1")))
    assert info.total == 5

    async def read():
        return [page async for page in reader.arcgis_pages(fetcher, info, max_features=100, max_page_bytes=10**6)]
    pages = _run(read())
    assert [[f["id"] for f in page] for page in pages] == [[1, 2], [3, 4], [5]]
    assert fetcher.requests == 5 and fetcher.wire_bytes > 0
    # every request went to the checked address, under the name, and was one this module wrote
    assert all(r.url.host == PUBLIC and r.headers["host"] == "gis.example.org" for r in server.seen)
    assert server.urls[0] == LAYER_PATH + "?f=json"
    asked = [parse_qs(urlsplit(u).query)["where"] for u in server.urls[2:]]
    assert asked == [["1=1"], ["OBJECTID > 2"], ["OBJECTID > 4"]]
    assert all(parse_qs(urlsplit(u).query)["orderByFields"] == ["OBJECTID ASC"] for u in server.urls[2:])


def test_a_link_inside_an_answer_is_never_followed():
    """The answer names other addresses; the only requests made are the ones built from the stored address."""
    features = [_feature(1)]

    def handler(request):
        doc = _arcgis(features)(request)
        if isinstance(doc, dict) and doc.get("type") == "FeatureCollection":
            doc["links"] = [{"rel": "next", "href": "https://169.254.169.254/latest/meta-data"}]
            doc["next"] = "https://other.example.net/more"
        return doc
    server = Server(handler)
    fetcher = _fetcher(server)
    info = _run(reader.arcgis_info(fetcher, _target(LAYER)))

    async def read():
        return [page async for page in reader.arcgis_pages(fetcher, info, max_features=100, max_page_bytes=10**6)]
    assert len(_run(read())) == 1
    assert {r.headers["host"] for r in server.seen} == {"gis.example.org"}
    assert all(r.url.path.startswith(LAYER_PATH) for r in server.seen)


def test_paging_stops_at_the_feature_ceiling():
    def endless(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return _layer()
        if q.get("returnCountOnly"):
            return {"count": 3}
        start = max(_after(q), 0)
        return {"type": "FeatureCollection", "features": [_feature(start + 1), _feature(start + 2)], "exceededTransferLimit": True}
    server = Server(endless)
    fetcher = _fetcher(server)
    info = _run(reader.arcgis_info(fetcher, _target(LAYER)))

    async def read():
        return [page async for page in reader.arcgis_pages(fetcher, info, max_features=6, max_page_bytes=10**6)]
    with pytest.raises(SourceProblem) as exc:
        _run(read())
    assert exc.value.reason == "too_many_features"
    assert len(server.seen) <= 2 + 5            # it stopped asking


def test_a_page_that_repeats_is_a_failure_not_a_loop():
    def stuck(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return _layer()
        if q.get("returnCountOnly"):
            return {"count": 100}
        return {"type": "FeatureCollection", "features": [_feature(1), _feature(2)], "exceededTransferLimit": True}
    fetcher = _fetcher(Server(stuck))
    info = _run(reader.arcgis_info(fetcher, _target(LAYER)))

    async def read():
        return [page async for page in reader.arcgis_pages(fetcher, info, max_features=1000, max_page_bytes=10**6)]
    with pytest.raises(SourceProblem) as exc:
        _run(read())
    assert exc.value.reason == "page_repeated"


@pytest.mark.parametrize("answer,reason", [
    ({"error": {"code": 500, "message": "SECRET"}}, "source_error"),
    ({"error": {"code": 498, "message": "Invalid token"}}, "sign_in_required"),
    ({"type": "FeatureCollection"}, "not_features"),
    ({"features": []}, "not_features"),
    ("just text", "not_features"),
])
def test_a_page_that_is_not_features(answer, reason):
    with pytest.raises(SourceProblem) as exc:
        reader.parse_page(answer, "gis.example.org")
    assert exc.value.reason == reason and "SECRET" not in str(exc.value)


def test_an_arcgis_error_is_never_read_as_an_empty_layer():
    with pytest.raises(SourceProblem):
        reader.parse_page({"error": {"code": 400}, "type": "FeatureCollection", "features": []}, "gis.example.org")
    with pytest.raises(SourceProblem):
        reader.parse_count({"error": {"code": 400}, "count": 0}, "gis.example.org")
    for bad in ({"count": -1}, {"count": "5"}, {"count": True}, {}, []):
        with pytest.raises(SourceProblem):
            reader.parse_count(bad, "gis.example.org")


def test_an_answer_that_is_not_json():
    fetcher = _fetcher(Server(lambda request: b"<html>Service unavailable</html>"))
    with pytest.raises(SourceProblem) as exc:
        _run(fetcher.json(LAYER + "?f=json", 10**6))
    assert exc.value.reason == "not_json" and exc.value.upstream is True and "unavailable" not in str(exc.value)


def test_an_inside_address_is_refused_before_any_request_through_the_reader_too():
    server = Server(_arcgis([]))
    fetcher = _fetcher(server, {"gis.example.org": [INSIDE]})
    with pytest.raises(netfetch.FetchError) as exc:
        _run(reader.arcgis_info(fetcher, _target(LAYER)))
    assert exc.value.reason == "inside_not_approved" and server.seen == []


# ---------------------------------------------------------------------------------------------
# A GeoJSON document
# ---------------------------------------------------------------------------------------------
def _point(n: int, **props) -> dict:
    return {"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [-82.5 + n / 1000, 27.3]}}


def test_a_geojson_document_is_described_from_every_feature():
    doc = {"type": "FeatureCollection", "features": [
        _point(1, name=None, count=1, opened="2026-01-02", ratio=1),
        _point(2, name="Depot", count=2, opened="2026-03-04", ratio=1.5),
        {"type": "Feature", "properties": {"name": "No shape"}, "geometry": None},
    ]}
    features = reader.geojson_features(doc, "data.example.org")
    info = reader.describe_geojson(features, _target("https://data.example.org/open/Fire_Stations.GeoJSON?v=3"))
    assert (info.kind, info.family, info.total, info.title, info.key_kind) == ("geojson", "point", 3, "Fire_Stations", "content")
    assert info.url == "https://data.example.org/open/Fire_Stations.GeoJSON?v=3"        # a document's query is kept
    assert {p["name"]: (p["dataType"], p["numericSubtype"]) for p in info.fields} == {
        "name": ("text", None), "count": ("number", "long_integer"), "opened": ("date", None), "ratio": ("number", "double")}


@pytest.mark.parametrize("doc,reason", [
    ({"type": "Topology"}, "not_features"),
    ([1, 2], "not_features"),
    ({"type": "FeatureCollection", "features": "many"}, "not_features"),
    ({"type": "FeatureCollection", "features": [], "crs": {"type": "name", "properties": {"name": "EPSG:3435"}}}, "not_wgs84"),
    ({"type": "FeatureCollection", "features": [], "crs": "odd"}, "not_wgs84"),
])
def test_a_document_that_is_not_a_source(doc, reason):
    with pytest.raises(SourceProblem) as exc:
        reader.geojson_features(doc, "data.example.org")
    assert exc.value.reason == reason


def test_a_document_in_longitude_and_latitude_is_accepted_and_a_single_feature_is_a_list_of_one():
    crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}
    assert reader.geojson_features({"type": "FeatureCollection", "features": [], "crs": crs}, "h") == []
    assert len(reader.geojson_features(_point(1, a=1), "h")) == 1


def test_a_document_with_no_shapes_or_too_many_properties():
    with pytest.raises(SourceProblem) as exc:
        reader.describe_geojson([{"type": "Feature", "properties": {"a": 1}, "geometry": None}], _target("https://d.example.org/a"))
    assert exc.value.reason == "no_shapes"
    wide = [_point(1, **{f"p{i}": i for i in range(reader.MAX_FIELDS + 5)})]
    with pytest.raises(SourceProblem) as exc:
        reader.describe_geojson(wide, _target("https://d.example.org/a"))
    assert exc.value.reason == "too_many_fields"


# ---------------------------------------------------------------------------------------------
# One feature
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value,day", [
    (1700000000000, "2023-11-14"), (0, "1970-01-01"), (-86400000, "1969-12-31"), (1700000000000.0, "2023-11-14"),
    (None, None), ("2026-01-02", "2026-01-02"), (True, True), (1e30, 1e30), (float("nan"), None), (float("inf"), float("inf")),
])
def test_an_arcgis_date_becomes_a_day_and_anything_else_is_left_alone(value, day):
    got = reader.esri_date_to_day(value)
    if isinstance(value, float) and value != value:
        assert got != got            # NaN in, NaN out
    else:
        assert got == day


def test_a_feature_keeps_only_the_planned_fields_and_converts_dates():
    plan = [{"name": "PIN", "sourceType": "esriFieldTypeString"}, {"name": "SOLD", "sourceType": "esriFieldTypeDate"}]
    raw = reader.raw_feature(_feature(7, SOLD=1700000000000, OWNER="not planned"), plan)
    assert raw["error"] is None and raw["family"] == "polygon"
    assert raw["props"] == {"PIN": "P7", "SOLD": "2023-11-14"}
    assert set(raw["geom"]) == {"type", "coordinates"}


@pytest.mark.parametrize("feature", [
    None, "text", 5, [], {"type": "Feature"},
    {"type": "Feature", "properties": {"PIN": "x"}, "geometry": None},
    {"type": "Feature", "properties": {"PIN": "x"}, "geometry": {"type": "Point", "coordinates": []}},
    {"type": "Feature", "properties": {"PIN": "x"}, "geometry": {"type": "GeometryCollection", "geometries": []}},
    {"type": "Feature", "properties": "odd", "geometry": {"type": "Circle", "coordinates": [1, 2]}},
])
def test_a_feature_that_cannot_be_stored_says_so_and_never_raises(feature):
    raw = reader.raw_feature(feature, [{"name": "PIN", "sourceType": "esriFieldTypeString"}])
    assert raw["error"] is not None and raw["geom"] is None


# A shape is checked here, before the database, with the check a shape saved or imported by a
# person gets. The database would take each of these without a word: a coordinate that is not a
# number is read as 0, and NaN, an infinity, a line of one point and an open ring are stored.
_PIN_PLAN = [{"name": "PIN", "sourceType": "esriFieldTypeString"}]
_NAN, _INF = float("nan"), float("inf")
_RING = [[0, 0], [1, 0], [1, 1], [0, 0]]


def _shaped(geometry) -> dict:
    return {"type": "Feature", "properties": {"PIN": "x", "OWNER": "not planned"}, "geometry": geometry}


@pytest.mark.parametrize("geometry", [
    {"type": "Point", "coordinates": [None, 27]},
    {"type": "Point", "coordinates": ["abc", 27]},
    {"type": "Point", "coordinates": [True, 27]},
    {"type": "Point", "coordinates": [_NAN, 27]},
    {"type": "Point", "coordinates": [-82.5, _INF]},
    {"type": "Point", "coordinates": [-_INF, 27]},
    {"type": "Point", "coordinates": [10 ** 400, 27]},                          # a whole number no float can hold
    {"type": "Point", "coordinates": [-82.5, 27.3, _NAN]},                      # a height that is not finite
    {"type": "Point", "coordinates": [-82.5, 27.3, _INF]},
    {"type": "Point", "coordinates": [-82.5]},
    {"type": "Point", "coordinates": [[-82.5, 27.3]]},
    {"type": "Point", "coordinates": {"x": -82.5, "y": 27.3}},
    {"type": "LineString", "coordinates": [[1, 2]]},                            # a line of one point
    {"type": "LineString", "coordinates": [[1, 2], [None, 3]]},
    {"type": "LineString", "coordinates": [[1, 2], [3, 4, -_INF]]},
    {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6]]]},
    {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6], [7, "8"]]]},
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]},             # three points are no ring
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]},     # a ring left open
    {"type": "Polygon", "coordinates": [_RING, [[0, 0], [_NAN, 0], [1, 1], [0, 0]]]},       # in a hole
    {"type": "MultiPolygon", "coordinates": [[_RING], [[[0, 0], [1, 0], [True, 1], [0, 0]]]]},
    {"type": "MultiPolygon", "coordinates": [[_RING], [[[0, 0], [1, 0], [1, 1], [0, 1]]]]},
])
def test_a_shape_the_database_would_misread_is_that_features_error(geometry):
    raw = reader.raw_feature(_shaped(geometry), _PIN_PLAN)
    assert raw["error"].startswith("invalid shape: ") and raw["geom"] is None and raw["family"] is None
    assert raw["props"] == {"PIN": "x"}             # kept, so the run still knows which feature this is


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999", "null", '"abc"', "true", "1" + "0" * 400])
def test_a_coordinate_that_is_not_a_finite_number_is_refused_as_it_arrives_in_an_answer(number):
    """JSON as Python reads it: `NaN` and `Infinity` are taken, and `1e999` becomes an infinity."""
    for text in ('{"type": "Point", "coordinates": [%s, 27]}' % number,
                 '{"type": "Point", "coordinates": [-82.5, %s]}' % number,
                 '{"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [%s, 1], [0, 0]]]}' % number):
        raw = reader.raw_feature(_shaped(json.loads(text)), _PIN_PLAN)
        assert raw["error"] == "invalid shape: coordinate values must be finite numbers" and raw["geom"] is None


@pytest.mark.parametrize("geometry", [
    {"type": "Point", "coordinates": [-82.5, 27.3]},
    {"type": "Point", "coordinates": [-82, 27]},
    {"type": "Point", "coordinates": [-82.5, 27.3, 12.5]},
    {"type": "Point", "coordinates": [-82.5, 27.3, None]},      # a height that is no number is dropped with the height
    {"type": "Point", "coordinates": [500000, 4000000]},        # not longitude and latitude: not this check's question
    {"type": "LineString", "coordinates": [[1, 2], [3, 4]]},
    {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6], [7, 8], [9, 10]]]},
    {"type": "Polygon", "coordinates": [_RING, [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.2]]]},
    {"type": "MultiPolygon", "coordinates": [[_RING], [_RING]]},
])
def test_a_well_formed_shape_is_passed_on_as_it_came(geometry):
    raw = reader.raw_feature(_shaped(geometry), _PIN_PLAN)
    assert raw["error"] is None and raw["geom"] == geometry and raw["props"] == {"PIN": "x"}


def test_the_row_hash_is_stable_and_sees_every_part_of_a_row():
    geom = {"type": "Point", "coordinates": [-82.5, 27.3]}
    base = reader.row_hash({"a": 1, "b": "x"}, None, geom)
    assert base == reader.row_hash({"b": "x", "a": 1}, None, {"coordinates": [-82.5, 27.3], "type": "Point"})   # order does not matter
    assert len(base) == 64
    for changed in (reader.row_hash({"a": 2, "b": "x"}, None, geom), reader.row_hash({"a": 1, "b": "x"}, "note", geom),
                    reader.row_hash({"a": 1, "b": "x"}, None, {"type": "Point", "coordinates": [-82.5, 27.31]})):
        assert changed != base


# ---------------------------------------------------------------------------------------------
# The service, without a database: describing, planning, answering
# ---------------------------------------------------------------------------------------------
def test_describe_reads_an_arcgis_layer_or_a_document_by_the_address():
    server = Server(_arcgis([_feature(1), _feature(2), _feature(3)]))
    info, features = _run(service.describe(_fetcher(server), LAYER))
    assert (info.kind, info.total, features) == ("arcgis-feature", 3, None)
    doc = {"type": "FeatureCollection", "features": [_point(1, a=1), _point(2, a=2)]}
    info, features = _run(service.describe(_fetcher(Server(lambda r: doc), {"data.example.org": [PUBLIC]}),
                                           "https://data.example.org/a.geojson"))
    assert (info.kind, info.total, len(features)) == ("geojson", 2, 2)


@pytest.mark.parametrize("url", [LAYER + "?token=abc", "https://data.example.org/a.geojson?api_key=abc",
                                 "https://data.example.org/a.geojson?sig=abc&se=2027"])
def test_an_address_that_carries_a_key_is_refused_before_any_request(url):
    server = Server(lambda r: {})
    with pytest.raises(SourceProblem) as exc:
        _run(service.describe(_fetcher(server, {"gis.example.org": [PUBLIC], "data.example.org": [PUBLIC]}), url))
    assert exc.value.reason == "credential_in_address" and "abc" not in str(exc.value) and server.seen == []


def _info(kind="arcgis-feature") -> reader.SourceInfo:
    fields = [{"name": n, "sourceType": "t", "dataType": "text", "numericSubtype": None} for n in ("OBJECTID", "PIN", "Notes", "ZONE")]
    return reader.SourceInfo(kind=kind, url=LAYER, host="gis.example.org", port=443, title="P", family="polygon", total=3,
                             fields=fields, key_kind="objectid" if kind == "arcgis-feature" else "content",
                             key_field="OBJECTID" if kind == "arcgis-feature" else None, oid_field="OBJECTID")


def test_planning_copies_every_field_by_default_and_always_the_key():
    plan, kind, key = service.plan_fields(_info(), None, None, None)
    assert [p["name"] for p in plan] == ["OBJECTID", "PIN", "Notes", "ZONE"] and (kind, key) == ("objectid", "OBJECTID")
    assert [p.get("isNotes", False) for p in plan] == [False, False, True, False]      # a field named notes goes to the row's notes
    plan, _kind, _key = service.plan_fields(_info(), ["ZONE"], None, None)
    assert [p["name"] for p in plan] == ["OBJECTID", "ZONE"]                           # the key comes along


def test_planning_refuses_a_field_the_source_does_not_have_and_a_key_on_an_arcgis_layer():
    for chosen, key, reason in ((["NOPE"], None, "field_missing"), (None, "PIN", "key_not_allowed")):
        with pytest.raises(SourceProblem) as exc:
            service.plan_fields(_info(), chosen, key, None)
        assert exc.value.reason == reason


def test_a_geojson_key_must_be_present_and_different_on_every_feature():
    info = _info("geojson")
    good = [_point(1, PIN="a"), _point(2, PIN="b")]
    plan, kind, key = service.plan_fields(info, ["ZONE"], "PIN", good)
    assert (kind, key) == ("field", "PIN") and [p["name"] for p in plan] == ["PIN", "ZONE"]
    assert service.plan_fields(info, None, None, good)[1:] == ("content", None)
    for bad in ([_point(1, PIN="a"), _point(2, PIN="a")], [_point(1, PIN="a"), _point(2)], [_point(1, PIN={"x": 1})]):
        with pytest.raises(SourceProblem) as exc:
            service.plan_fields(info, None, "PIN", bad)
        assert exc.value.reason == "key_not_unique"
    with pytest.raises(SourceProblem) as exc:
        service.plan_fields(info, None, "NOPE", good)
    assert exc.value.reason == "field_missing"


def test_a_changed_source_design_is_named():
    plan = [{"name": "PIN", "sourceType": "esriFieldTypeString"}, {"name": "ACRES", "sourceType": "esriFieldTypeDouble"}]
    live = _info()
    live.fields = [{"name": "PIN", "sourceType": "esriFieldTypeString"}, {"name": "ACRES", "sourceType": "esriFieldTypeDouble"},
                   {"name": "NEW", "sourceType": "esriFieldTypeString"}]
    assert service._drift(plan, live) is None                                         # a new field at the source changes nothing
    live.fields = [{"name": "PIN", "sourceType": "esriFieldTypeString"}]
    assert "ACRES" in service._drift(plan, live)
    live.fields = [{"name": "PIN", "sourceType": "esriFieldTypeInteger"}, {"name": "ACRES", "sourceType": "esriFieldTypeDouble"}]
    assert "PIN" in service._drift(plan, live) and "changed type" in service._drift(plan, live)


@pytest.mark.parametrize("exc,status", [
    (netfetch.FetchError("inside_not_approved", "m"), 422), (netfetch.FetchError("address_denied", "m"), 422),
    (netfetch.FetchError("scheme_not_https", "m"), 422), (netfetch.FetchError("redirect_inside", "m"), 422),
    (netfetch.FetchError("timeout", "m"), 502), (netfetch.FetchError("http_status", "m", status=503), 502),
    (netfetch.FetchError("too_large", "m"), 502), (netfetch.FetchError("dns_failed", "m"), 502),
    (SourceProblem("sign_in_required", "m"), 422), (SourceProblem("source_error", "m", upstream=True), 502),
])
def test_a_refusal_about_the_address_is_422_and_the_other_servers_fault_is_502(exc, status):
    got = service.as_error(exc)
    assert (got.status, got.reason, str(got)) == (status, exc.reason, "m")


def test_checks_are_limited_per_person(monkeypatch):
    monkeypatch.setattr(settings, "web_source_checks_per_minute", 3)
    monkeypatch.setattr(service, "_checks", {})
    assert [service._allow_check("u1", now=t) for t in (0, 1, 2, 3)] == [True, True, True, False]
    assert service._allow_check("u2", now=3) is True                  # another person has their own count
    assert service._allow_check("u1", now=61.5) is True               # and a minute later the first may again


@pytest.mark.parametrize("body", [
    {"name": "", "url": LAYER}, {"name": "x" * 81, "url": LAYER}, {"name": "two\nlines", "url": LAYER},
    {"name": "Parcels", "url": ""}, {"name": "Parcels", "url": "https://x.example/" + "a" * 3000},
    {"name": "Parcels", "url": LAYER, "fields": []}, {"name": "Parcels", "url": LAYER, "fields": [""]},
    {"name": "Parcels", "url": LAYER, "schedule": {"kind": "interval", "minutes": 5}},
    {"name": "Parcels", "url": LAYER, "token": "abc"},
])
def test_a_create_request_that_is_refused_by_its_shape(body):
    with pytest.raises(ValidationError):
        service.SourceCreate(**body)


def test_the_limits_come_from_the_settings(monkeypatch):
    monkeypatch.setattr(settings, "web_source_request_timeout_seconds", 12.0)
    monkeypatch.setattr(settings, "web_source_max_redirects", 1)
    got = service.limits()
    assert (got.total_timeout_s, got.max_redirects, got.connect_timeout_s) == (12.0, 1, settings.web_source_connect_timeout_seconds)


# ---------------------------------------------------------------------------------------------
# One page is not the source
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url", [LAYER + "/query?where=1%3D1&f=geojson", LAYER + "/query", LAYER + "/Query/"])
def test_a_query_against_a_layer_is_refused_with_the_layers_address_asked_for(url):
    with pytest.raises(SourceProblem) as exc:
        reader.kind_of(_target(url))
    assert exc.value.reason == "is_a_query" and "FeatureServer/<number>" in str(exc.value)
    server = Server(lambda r: {})
    with pytest.raises(SourceProblem):
        _run(service.describe(_fetcher(server), url))
    assert server.seen == []                              # refused before any request


@pytest.mark.parametrize("extra", [
    {"exceededTransferLimit": True},
    {"properties": {"exceededTransferLimit": True}},
    {"numberMatched": 5000, "numberReturned": 1000},
    {"links": [{"rel": "self", "href": "https://x.example/a"}, {"rel": "next", "href": "https://x.example/a?page=2"}]},
])
def test_a_document_that_says_it_is_one_page_of_more_is_refused(extra):
    doc = {"type": "FeatureCollection", "features": [_point(1, a=1)], **extra}
    with pytest.raises(SourceProblem) as exc:
        reader.geojson_features(doc, "data.example.org")
    assert exc.value.reason == "is_one_page"


def test_a_whole_document_with_harmless_extras_is_accepted():
    doc = {"type": "FeatureCollection", "features": [_point(1, a=1)], "numberMatched": 1, "numberReturned": 1,
           "exceededTransferLimit": False, "links": [{"rel": "self", "href": "https://x.example/a"}]}
    assert len(reader.geojson_features(doc, "data.example.org")) == 1


def test_the_service_saying_there_is_more_is_read_from_either_place():
    page = {"type": "FeatureCollection", "features": [_feature(1)]}
    assert reader.parse_page(page, "h")[1] is False
    assert reader.parse_page(dict(page, exceededTransferLimit=True), "h")[1] is True
    assert reader.parse_page(dict(page, properties={"exceededTransferLimit": True}), "h")[1] is True
    assert reader.parse_page(dict(page, exceededTransferLimit="yes"), "h")[1] is False


def _paged(script):
    """A layer whose pages are exactly `script`: a list of (features, more)."""
    calls = {"n": 0}

    def handler(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return _layer()
        if q.get("returnCountOnly"):
            return {"count": sum(len(p[0]) for p in script)}
        features, more = script[calls["n"]] if calls["n"] < len(script) else ([], False)
        calls["n"] += 1
        return {"type": "FeatureCollection", "features": features, "exceededTransferLimit": more}
    return handler


def _read_all(server):
    fetcher = _fetcher(server)
    info = _run(reader.arcgis_info(fetcher, _target(LAYER)))

    async def read():
        return [page async for page in reader.arcgis_pages(fetcher, info, max_features=1000, max_page_bytes=10**6)]
    return [[f["id"] for f in page] for page in _run(read())]


def test_a_short_page_does_not_end_the_reading_while_the_service_says_there_is_more():
    server = Server(_paged([([_feature(1)], True), ([_feature(2), _feature(3)], False)]))     # the page size is 2
    assert _read_all(server) == [[1], [2, 3]]
    asked = [parse_qs(urlsplit(u).query)["where"] for u in server.urls[2:]]
    assert asked == [["1=1"], ["OBJECTID > 1"], ["OBJECTID > 3"]]      # each page starts after what has really arrived


def test_an_edit_at_the_source_between_two_pages_loses_no_feature():
    """One feature already read is deleted and another is added while the layer is being read. By position, the
    feature that moved up onto the page already read is never sent, the total still matches, and the refresh
    deletes it here."""
    features = [_feature(i) for i in range(1, 7)]
    honest = _arcgis(features)
    pages = {"n": 0}

    def edited(request):
        answer = honest(request)
        if "features" in answer:
            pages["n"] += 1
            if pages["n"] == 1:
                del features[0]
                features.append(_feature(7))
        return answer
    got = [i for page in _read_all(Server(edited)) for i in page]
    assert got == [1, 2, 3, 4, 5, 6, 7]


def test_a_service_with_no_usable_ids_is_read_by_position():
    def bare(i):
        f = _feature(i)
        del f["id"], f["properties"]["OBJECTID"]
        return f
    everything = [bare(i) for i in range(1, 6)]

    def handler(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return _layer()
        if q.get("returnCountOnly"):
            return {"count": 5}
        assert q["where"] == "1=1"
        at = int(q["resultOffset"])
        return {"type": "FeatureCollection", "features": everything[at:at + 2], "exceededTransferLimit": at + 2 < 5}
    fetcher = _fetcher(Server(handler))
    info = _run(reader.arcgis_info(fetcher, _target(LAYER)))

    async def read():
        return [page async for page in reader.arcgis_pages(fetcher, info, max_features=100, max_page_bytes=10**6)]
    assert [f["properties"]["PIN"] for page in _run(read()) for f in page] == ["P1", "P2", "P3", "P4", "P5"]


def test_reading_ends_on_an_empty_page():
    server = Server(_paged([([_feature(1), _feature(2)], True), ([_feature(3), _feature(4)], True)]))
    assert _read_all(server) == [[1, 2], [3, 4]]           # a third request came back empty, and that was the end


def test_a_full_last_page_is_followed_by_one_more_request():
    server = Server(_paged([([_feature(1), _feature(2)], False)]))
    assert _read_all(server) == [[1, 2]] and len(server.urls) == 4       # description, count, the page, and an empty one


def test_the_declared_id_field_must_be_a_field_that_is_copied():
    layer = _layer(objectIdField="NOT_A_FIELD", fields=[{"name": "PIN", "type": "esriFieldTypeString"}])
    with pytest.raises(SourceProblem) as exc:
        reader.describe_arcgis(layer, _target(LAYER))
    assert exc.value.reason == "no_paging"


def test_only_the_first_two_thousand_field_entries_are_looked_at():
    fields = [{"name": "OBJECTID", "type": "esriFieldTypeOID"}] + [{"name": f"B{i}", "type": "esriFieldTypeBlob"} for i in range(2500)]
    fields.append({"name": "LATE", "type": "esriFieldTypeString"})
    info = reader.describe_arcgis(_layer(fields=fields), _target(LAYER))
    assert [p["name"] for p in info.fields] == ["OBJECTID"] and len(info.skipped) == 50


def test_every_sign_in_code_reads_as_needing_a_sign_in():
    for code in (401, 403, 498, 499):
        with pytest.raises(SourceProblem) as exc:
            reader.parse_count({"error": {"code": code}}, "h")
        assert exc.value.reason == "sign_in_required"


# ---------------------------------------------------------------------------------------------
# Shapes a point layer cannot hold, and names a field cannot be made from
# ---------------------------------------------------------------------------------------------
def test_a_multipoint_source_is_refused_when_it_is_described():
    with pytest.raises(SourceProblem) as exc:
        reader.describe_arcgis(_layer(geometryType="esriGeometryMultipoint"), _target(LAYER))
    assert exc.value.reason == "multipoint"
    multi = {"type": "Feature", "properties": {"a": 1}, "geometry": {"type": "MultiPoint", "coordinates": [[1, 2], [3, 4]]}}
    with pytest.raises(SourceProblem) as exc:
        reader.describe_geojson([multi], _target("https://d.example.org/a"))
    assert exc.value.reason == "multipoint"
    assert reader.raw_feature(multi, [])["error"] is not None          # and a stray one is refused as a feature


@pytest.mark.parametrize("name", ["", "   ", " padded", "padded ", "x" * 129, "bad\ud800name", "two\nlines", 7])
def test_a_property_name_no_field_can_be_made_from_is_left_out(name):
    features = [{"type": "Feature", "properties": {name: 1, "good": 2}, "geometry": {"type": "Point", "coordinates": [1, 2]}}]
    info = reader.describe_geojson(features, _target("https://d.example.org/a"))
    assert [p["name"] for p in info.fields] == ["good"]
    json.dumps(service._info_dict(info)).encode("utf-8")               # what the check door answers can be written down


def test_a_number_beyond_any_date_is_left_alone():
    assert reader.esri_date_to_day(10 ** 400) == 10 ** 400


def test_a_second_spelling_of_notes_is_left_out():
    info = _info("geojson")
    info.fields.append({"name": "NOTES", "sourceType": "t", "dataType": "text", "numericSubtype": None})
    plan, _kind, _key = service.plan_fields(info, None, None, [])
    assert [p["name"] for p in plan] == ["OBJECTID", "PIN", "Notes", "ZONE"]
    with pytest.raises(SourceProblem):
        service.plan_fields(info, None, "NOTES", [_point(1, NOTES="a")])


# ---------------------------------------------------------------------------------------------
# The doors' fetches, and what failing a run touches
# ---------------------------------------------------------------------------------------------
def test_only_a_few_door_fetches_run_at_once(monkeypatch):
    monkeypatch.setattr(service, "_door_fetches", 0)

    async def scenario():
        held = [service._DoorFetch() for _ in range(service.DOOR_FETCHES_AT_ONCE)]
        for h in held:
            await h.__aenter__()
        with pytest.raises(service.WebSourceError) as exc:
            async with service._DoorFetch():
                pass
        assert (exc.value.status, exc.value.reason) == (429, "busy")
        await held[0].__aexit__(None, None, None)
        async with service._DoorFetch():                      # a place came free
            pass
        for h in held[1:]:
            await h.__aexit__(None, None, None)
    _run(scenario())
    assert service._door_fetches == 0


def test_a_door_fetch_gives_its_place_back_when_the_fetch_fails(monkeypatch):
    monkeypatch.setattr(service, "_door_fetches", 0)

    async def scenario():
        with pytest.raises(RuntimeError):
            async with service._DoorFetch():
                raise RuntimeError("the fetch failed")
    _run(scenario())
    assert service._door_fetches == 0


class _Scripted:
    """A connection that answers each statement in turn and records it."""

    def __init__(self, *answers):
        self.answers, self.executed, self.commits, self.last = list(answers), [], 0, None

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, query, params=None):
        self.executed.append((" ".join(str(query).split()), params))
        self.last = self.answers.pop(0) if self.answers else None

    async def fetchone(self):
        return self.last

    async def fetchall(self):
        return self.last or []

    async def commit(self):
        self.commits += 1


def test_failing_a_run_marks_the_source_stale_only_if_the_run_was_still_running():
    conn = _Scripted(("source-id",))
    _run(service._mark_failed(conn, "run-id", "the source went away\nSECOND LINE " + "x" * 400))
    assert "status = 'running' RETURNING source_id" in conn.executed[0][0]
    assert conn.executed[0][1][0] == "the source went away"              # one line, bounded
    assert len(conn.executed) == 2 and conn.executed[1][0].startswith("UPDATE platform.web_sources SET stale_since")
    # a run a person stopped, or one that completed, is not running: the source is left alone
    conn = _Scripted(None)
    _run(service._mark_failed(conn, "run-id", "timed out"))
    assert len(conn.executed) == 1


def test_a_run_left_running_by_a_dead_process_is_failed_not_started_again():
    conn = _Scripted([("source-id",)])
    assert _run(service.fail_orphans(conn)) == 1
    assert "WHERE status = 'running'" in conn.executed[0][0] and "not changed" in conn.executed[0][1][0]
    assert conn.executed[1][0].startswith("UPDATE platform.web_sources SET stale_since")
    conn = _Scripted(("run", "source", "running") + (None,) * 16)
    _run(service.claim_next_run(conn))
    assert "WHERE status = 'pending'" in conn.executed[0][0] and "'running')" not in conn.executed[0][0]


def _two_pages(first, second, *, ignores_where):
    """Two pages of a service that gives its features in its own order, or never looks at `where`."""
    everything = first + second

    def handler(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return _layer()
        if q.get("returnCountOnly"):
            return {"count": len(everything)}
        asked = everything if ignores_where else [f for f in everything if f["properties"]["OBJECTID"] > _after(q)]
        at = int(q["resultOffset"])
        return {"type": "FeatureCollection", "features": asked[at:at + 2], "exceededTransferLimit": at + 2 < len(asked)}
    return Server(handler)


def test_a_service_that_ignores_where_is_read_by_position():
    server = _two_pages([_feature(1), _feature(2)], [_feature(3), _feature(4), _feature(5)], ignores_where=True)
    assert [i for page in _read_all(server) for i in page] == [1, 2, 3, 4, 5]


def test_a_service_with_its_own_order_is_read_by_position():
    server = _two_pages([_feature(9), _feature(2)], [_feature(5), _feature(1)], ignores_where=True)
    assert [i for page in _read_all(server) for i in page] == [9, 2, 5, 1]


def test_the_object_id_is_the_field_and_not_the_features_own_id():
    features = [dict(_feature(i), id=100 - i) for i in range(1, 6)]
    server = _two_pages(features[:2], features[2:], ignores_where=False)
    assert [i for page in _read_all(server) for i in page] == [99, 98, 97, 96, 95]


@pytest.mark.parametrize("second", ["an error", "nothing"])
def test_a_service_that_cannot_be_asked_what_comes_after_an_id_is_read_by_position(second):
    everything = [_feature(i) for i in range(1, 8)]

    def handler(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return _layer()
        if q.get("returnCountOnly"):
            return {"count": 7}
        if q["where"] != "1=1":
            return {"error": {"code": 400, "message": "no"}} if second == "an error" else {"type": "FeatureCollection", "features": []}
        at = int(q["resultOffset"])
        return {"type": "FeatureCollection", "features": everything[at:at + 2], "exceededTransferLimit": at + 2 < 7}
    assert [i for page in _read_all(Server(handler)) for i in page] == [1, 2, 3, 4, 5, 6, 7]


@pytest.mark.parametrize("fault", [{"error": {"code": 500, "message": "busy"}}, {"error": {"code": 498, "message": "token"}}, "not json", 503])
def test_a_passing_fault_on_the_second_page_fails_the_run(fault):
    """It must not change how the layer is read: by position, an edit made meanwhile could cost a feature."""
    everything = [_feature(i) for i in range(1, 8)]

    def handler(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.url.path == LAYER_PATH:
            return _layer()
        if q.get("returnCountOnly"):
            return {"count": 7}
        if q["where"] != "1=1":
            return httpx.Response(503) if fault == 503 else fault
        at = int(q["resultOffset"])
        return {"type": "FeatureCollection", "features": everything[at:at + 2], "exceededTransferLimit": True}
    with pytest.raises((SourceProblem, netfetch.FetchError)):
        _read_all(Server(handler))
