"""Reading a web source: an ArcGIS feature layer, page by page, or one GeoJSON document.

Everything here goes through `app.netfetch`, which judges the address before each request. This
module adds what is particular to the two kinds of source, and treats every answer as untrusted:

- the only addresses requested are the one the person saved and, for an ArcGIS layer, that same
  address with a query this module writes itself (a count, then numbered pages). An address found
  INSIDE an answer is never requested. Names taken from an answer (the id field, the page size)
  are used only as query values;
- an answer is JSON or it is an error. Nothing else is parsed, nothing is written to disk;
- paging stops at the feature ceiling, when a page comes back empty or short, or when a page
  repeats;
- an ArcGIS error arrives as a JSON `error` member with HTTP 200. It is always a failure, never an
  empty layer, and its text is not passed on (only its code).

What comes out is format-neutral: a description of the source (`SourceInfo`) and features in the
same raw shape the file import uses, so both doors validate and store rows the same way.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from urllib.parse import urlencode

import httpx

from .. import netfetch

MAX_FIELDS = 200
MAX_DESCRIPTION_BYTES = 5 * 1024 * 1024       # an ArcGIS layer's own description, or a count
DEFAULT_PAGE = 1000
MAX_PAGE = 2000

_ARCGIS_LAYER_RE = re.compile(r"/(?:FeatureServer|MapServer)/\d+/?$", re.IGNORECASE)
_ARCGIS_QUERY_RE = re.compile(r"/(?:FeatureServer|MapServer)/\d+/query/?$", re.IGNORECASE)
_FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,127}$")

# A point layer holds one point per feature, so a multipoint shape has no family here: a source
# made of them is refused when it is described, and a stray one is refused as a feature.
FAMILY_BY_GEOJSON = {
    "Point": "point",
    "LineString": "line", "MultiLineString": "line",
    "Polygon": "polygon", "MultiPolygon": "polygon",
}
_FAMILY_BY_ESRI = {
    "esriGeometryPoint": "point",
    "esriGeometryPolyline": "line", "esriGeometryPolygon": "polygon",
}
# An ArcGIS field type -> (Talus data type, number subtype). A type not listed is not copied.
_ESRI_TYPES: dict[str, tuple[str, str | None]] = {
    "esriFieldTypeOID": ("number", "long_integer"),
    "esriFieldTypeSmallInteger": ("number", "short_integer"),
    "esriFieldTypeInteger": ("number", "long_integer"),
    "esriFieldTypeBigInteger": ("number", "double"),
    "esriFieldTypeSingle": ("number", "double"),
    "esriFieldTypeDouble": ("number", "double"),
    "esriFieldTypeString": ("text", None),
    "esriFieldTypeGUID": ("text", None),
    "esriFieldTypeGlobalID": ("text", None),
    "esriFieldTypeDate": ("date", None),
    "esriFieldTypeDateOnly": ("date", None),
    "esriFieldTypeTimeOnly": ("text", None),
    "esriFieldTypeTimestampOffset": ("text", None),
}
_SIGN_IN_CODES = frozenset({401, 403, 498, 499})


class SourceProblem(Exception):
    """The address was fetched but is not a source this version reads, or its answer is wrong.
    `reason` is a stable code; the message is safe to show the person who set the source and never
    repeats the other server's text. `upstream` is True when the other server is at fault now
    (it may answer differently later) and False when the address can never be a source. `code` is the
    number an ArcGIS service gave with its error, when it gave one."""

    def __init__(self, reason: str, message: str, *, upstream: bool = False, code: int | None = None):
        super().__init__(message)
        self.reason = reason
        self.upstream = upstream
        self.code = code


@dataclass
class SourceInfo:
    kind: str                       # "arcgis-feature" | "geojson"
    url: str                        # the address as stored (an ArcGIS layer's has no query)
    host: str
    port: int
    title: str
    family: str                     # "point" | "line" | "polygon"
    total: int | None
    fields: list[dict[str, Any]]    # the plan: {name, sourceType, dataType, numericSubtype}
    skipped: list[str] = field(default_factory=list)   # source fields of a type that is not copied
    key_kind: str = "content"       # "globalid" | "objectid" | "field" | "content"
    key_field: str | None = None
    oid_field: str | None = None    # orders the pages of an ArcGIS layer
    page_size: int = DEFAULT_PAGE


class Fetcher:
    """Every request a run or a check makes, counted. `transport` is the test seam."""

    def __init__(self, policy: netfetch.Policy, limits: netfetch.Limits,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.policy = policy
        self.limits = limits
        self.transport = transport
        self.requests = 0
        self.wire_bytes = 0

    async def json(self, url: str, max_bytes: int) -> Any:
        self.requests += 1
        got = await netfetch.fetch(url, self.policy, max_bytes=max_bytes, limits=self.limits, transport=self.transport)
        self.wire_bytes += got.wire_bytes
        try:
            # Parsing a document at the ceiling takes most of a second, and the whole process waits
            # for it. That is the cost the size ceilings are set against.
            return json.loads(got.content)
        except (ValueError, RecursionError):
            raise SourceProblem("not_json", f"'{got.host}' did not answer with JSON", upstream=True) from None


# ---------------------------------------------------------------------------------------------
# Which kind of source an address is
# ---------------------------------------------------------------------------------------------
def kind_of(target: netfetch.Target) -> str:
    path = target.path_qs.partition("?")[0]
    if _ARCGIS_QUERY_RE.search(path):
        # One query against a layer is one page of it. The layer's own address reads all of it.
        raise SourceProblem("is_a_query", "that is a query against an ArcGIS layer, which returns one page of it; "
                                          "give the layer's own address, ending in /FeatureServer/<number> or /MapServer/<number>")
    return "arcgis-feature" if _ARCGIS_LAYER_RE.search(path) else "geojson"


def arcgis_base(target: netfetch.Target) -> str:
    """An ArcGIS layer's address with no query and no trailing slash: every request is built on it."""
    path = target.path_qs.partition("?")[0].rstrip("/")
    port = "" if target.port == target.default_port else f":{target.port}"
    host = f"[{target.host}]" if ":" in target.host else target.host
    return f"{target.scheme}://{host}{port}{path}"


# ---------------------------------------------------------------------------------------------
# ArcGIS feature layer
# ---------------------------------------------------------------------------------------------
def _arcgis_error(doc: Any, host: str) -> None:
    """Raise when an ArcGIS answer is its error form (HTTP 200 with an `error` member)."""
    if not isinstance(doc, dict) or "error" not in doc:
        return
    err = doc.get("error")
    code = err.get("code") if isinstance(err, dict) else None
    if code in _SIGN_IN_CODES:
        raise SourceProblem("sign_in_required",
                            f"the service on '{host}' needs a sign-in; only a public service can be a source")
    shown = code if isinstance(code, int) and not isinstance(code, bool) else "unknown"
    raise SourceProblem("source_error", f"the service on '{host}' answered with an error (code {shown})", upstream=True,
                        code=shown if isinstance(shown, int) else None)


def _text(v: Any, limit: int = 200) -> str:
    s = v if isinstance(v, str) else ""
    return "".join(ch for ch in s if ch.isprintable())[:limit].strip()


def describe_arcgis(doc: Any, target: netfetch.Target) -> SourceInfo:
    """A feature layer's own description -> what will be copied. `doc` is untrusted."""
    host = target.host
    _arcgis_error(doc, host)
    if not isinstance(doc, dict):
        raise SourceProblem("not_a_layer", f"'{host}' did not describe a feature layer at that address", upstream=True)
    if doc.get("type") == "Table":
        raise SourceProblem("is_a_table", "that address is a table with no shapes; only a layer with shapes can be a source for now")
    if doc.get("geometryType") == "esriGeometryMultipoint":
        raise SourceProblem("multipoint", "this layer's features are groups of points (multipoint), which a point layer cannot hold")
    family = _FAMILY_BY_ESRI.get(doc.get("geometryType") if isinstance(doc.get("geometryType"), str) else "")
    if family is None:
        raise SourceProblem("not_a_layer", f"'{host}' did not describe a point, line or polygon layer at that address")
    if "geojson" not in str(doc.get("supportedQueryFormats") or "").lower():
        raise SourceProblem("no_geojson", "this service cannot answer in GeoJSON (an older ArcGIS Server); it cannot be a source")
    advanced = doc.get("advancedQueryCapabilities")
    if not (isinstance(advanced, dict) and advanced.get("supportsPagination") is True):
        raise SourceProblem("no_paging", "this service cannot be read page by page (an older ArcGIS Server); it cannot be a source")

    raw_fields = doc.get("fields") if isinstance(doc.get("fields"), list) else []
    plan: list[dict[str, Any]] = []
    skipped: list[str] = []
    oid = gid = None
    seen: set[str] = set()
    for f in raw_fields[:2000]:
        if not isinstance(f, dict):
            continue
        name, ftype = f.get("name"), f.get("type")
        if not (isinstance(name, str) and isinstance(ftype, str) and _FIELD_NAME_RE.match(name)) or name.lower() in seen:
            continue
        seen.add(name.lower())
        mapped = _ESRI_TYPES.get(ftype)
        if mapped is None:
            if ftype != "esriFieldTypeGeometry":
                skipped.append(name)
            continue
        if ftype == "esriFieldTypeOID" and oid is None:
            oid = name
        if ftype == "esriFieldTypeGlobalID" and gid is None:
            gid = name
        plan.append({"name": name, "sourceType": ftype, "dataType": mapped[0], "numericSubtype": mapped[1]})
    names = {p["name"] for p in plan}
    for declared, kind in ((doc.get("objectIdField"), "oid"), (doc.get("globalIdField"), "gid")):
        if isinstance(declared, str) and declared in names:
            if kind == "oid":
                oid = declared
            else:
                gid = declared
    if oid is None:
        raise SourceProblem("no_paging", "this layer names no object id field, so it cannot be read page by page")
    if len(plan) > MAX_FIELDS:
        raise SourceProblem("too_many_fields", f"this layer has {len(plan)} fields; at most {MAX_FIELDS} can be copied")

    size = doc.get("maxRecordCount")
    page = DEFAULT_PAGE if not isinstance(size, int) or isinstance(size, bool) or size < 1 else min(size, MAX_PAGE)
    return SourceInfo(kind="arcgis-feature", url=arcgis_base(target), host=host, port=target.port,
                      title=_text(doc.get("name")) or host, family=family, total=None, fields=plan, skipped=skipped[:50],
                      key_kind="globalid" if gid else "objectid", key_field=gid or oid, oid_field=oid, page_size=page)


def arcgis_count_url(base: str) -> str:
    return f"{base}/query?{urlencode({'where': '1=1', 'returnCountOnly': 'true', 'f': 'json'})}"


def arcgis_page_url(base: str, oid_field: str, size: int, *, after: int | None = None, offset: int = 0) -> str:
    """One page: the first, the one after a given object id, or (for a service whose ids cannot be used)
    the one at a position. Everything in the query is written here; the values that came from the layer
    (the id field's name, the page size, an object id read as a whole number) are query values only."""
    return f"{base}/query?" + urlencode({
        "where": "1=1" if after is None else f"{oid_field} > {int(after)}", "outFields": "*", "f": "geojson", "outSR": "4326",
        "orderByFields": f"{oid_field} ASC", "resultOffset": str(offset), "resultRecordCount": str(size),
    })


def _object_ids(features: list[Any], oid_field: str) -> list[int] | None:
    """The object id of every feature on a page, or None when one of them has none that is a whole number."""
    out: list[int] = []
    for f in features:
        if not isinstance(f, dict):
            return None
        props = f.get("properties")
        # the field the page was ordered and cut by; `id` is usually the same number, and need not be
        v = props.get(oid_field) if isinstance(props, dict) else None
        if not isinstance(v, int) or isinstance(v, bool):
            v = f.get("id")
        if not isinstance(v, int) or isinstance(v, bool):
            return None
        out.append(v)
    return out


def parse_count(doc: Any, host: str) -> int:
    _arcgis_error(doc, host)
    n = doc.get("count") if isinstance(doc, dict) else None
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise SourceProblem("no_count", f"the service on '{host}' did not say how many features it has", upstream=True)
    return n


def parse_page(doc: Any, host: str) -> tuple[list[Any], bool]:
    """(features, more). `more` is the service saying it stopped at its own limit."""
    _arcgis_error(doc, host)
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
        raise SourceProblem("not_features", f"the service on '{host}' did not answer with features", upstream=True)
    props = doc.get("properties")
    more = doc.get("exceededTransferLimit") is True or (isinstance(props, dict) and props.get("exceededTransferLimit") is True)
    return doc["features"], more


async def arcgis_info(fetcher: Fetcher, target: netfetch.Target) -> SourceInfo:
    base = arcgis_base(target)
    info = describe_arcgis(await fetcher.json(f"{base}?f=json", MAX_DESCRIPTION_BYTES), target)
    info.total = parse_count(await fetcher.json(arcgis_count_url(base), MAX_DESCRIPTION_BYTES), target.host)
    return info


async def arcgis_pages(fetcher: Fetcher, info: SourceInfo, *, max_features: int, max_page_bytes: int) -> AsyncIterator[list[Any]]:
    """Every page, in id order. Stops when a page is empty or short and the service does not say
    there is more; fails past the feature ceiling or when a page repeats.

    Each page asks for what comes after the last object id received, not for a position in the list.
    A layer can be edited while it is read: one feature deleted from a page already read moves every
    later one up a place, and reading by position then steps over a feature that is still there. The
    refresh would take it for gone and delete it. By id nothing moves. A service that cannot be read that
    way is read by position, as every service once was: its first page has no usable ids or is not in
    their order, or it does not answer the second question, which asks what comes after an id."""
    assert info.oid_field is not None
    received, pages, last, by_id = 0, 0, None, True
    last_first: Any = object()
    first_of_page: Any = None
    while True:
        if received > max_features:
            raise SourceProblem("too_many_features", f"the source has more than {max_features} features, above the limit")
        url = (arcgis_page_url(info.url, info.oid_field, info.page_size, after=last) if by_id
               else arcgis_page_url(info.url, info.oid_field, info.page_size, offset=received))
        try:
            features, more = parse_page(await fetcher.json(url, max_page_bytes), info.host)
        except (SourceProblem, netfetch.FetchError) as exc:
            # It does not take a question that starts after an id: it said 400, "bad request". Any other fault is a
            # passing one and fails the run, as ever: reading by position is for services that leave no choice.
            refused = 400 in (getattr(exc, "code", None), getattr(exc, "status", None))
            if by_id and pages == 1 and refused:
                by_id, last_first = False, first_of_page
                continue
            raise
        if not features:
            if by_id and pages == 1 and info.total is not None and received < info.total:  # nothing, where there is more
                by_id, last_first = False, first_of_page
                continue
            return
        ids = _object_ids(features, info.oid_field) if by_id else None
        if by_id and pages == 0 and (ids is None or ids != sorted(set(ids))):
            by_id = False
        if by_id:
            if ids is None:
                raise SourceProblem("no_paging", f"the service on '{info.host}' sent a feature with no object id", upstream=True)
            if last is not None and min(ids) <= last:
                if pages == 1:  # it does not go by the id it is asked to start after
                    by_id, last_first = False, first_of_page
                    continue
                raise SourceProblem("page_repeated", f"the service on '{info.host}' sent features it had sent already",
                                    upstream=True)
            last = max(ids)
            first_of_page = features[0].get("id")
        else:
            first = features[0].get("id") if isinstance(features[0], dict) else None
            if received > 0 and first is not None and first == last_first:
                raise SourceProblem("page_repeated", f"the service on '{info.host}' sent the same page twice", upstream=True)
            last_first = first
        yield features
        if len(features) < info.page_size and not more:
            return
        received += len(features)
        pages += 1


# ---------------------------------------------------------------------------------------------
# GeoJSON document
# ---------------------------------------------------------------------------------------------
def geojson_features(doc: Any, host: str) -> list[Any]:
    if isinstance(doc, dict) and doc.get("type") == "FeatureCollection" and isinstance(doc.get("features"), list):
        features = doc["features"]
    elif isinstance(doc, dict) and doc.get("type") == "Feature":
        features = [doc]
    else:
        raise SourceProblem("not_features", f"'{host}' did not answer with a GeoJSON FeatureCollection or Feature")
    # A document that says it is one part of more is not the whole source, and nothing here would
    # ever fetch the rest (an address inside an answer is never followed).
    props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}
    matched, returned = doc.get("numberMatched"), doc.get("numberReturned")
    links = doc.get("links") if isinstance(doc.get("links"), list) else []
    if (doc.get("exceededTransferLimit") is True or props.get("exceededTransferLimit") is True
            or (isinstance(matched, int) and isinstance(returned, int) and matched > returned)
            or any(isinstance(link, dict) and link.get("rel") == "next" for link in links)):
        raise SourceProblem("is_one_page", f"'{host}' answered with one page of a longer result; the address must return "
                                           "every feature in one document")
    crs = doc.get("crs")
    if crs is not None:
        name = str((crs.get("properties") or {}).get("name") if isinstance(crs, dict) and isinstance(crs.get("properties"), dict) else "")
        if not (name.endswith("CRS84") or name.endswith(":4326") or name.endswith("::4326")):
            raise SourceProblem("not_wgs84", "this GeoJSON names a coordinate system other than longitude and latitude (WGS 84)")
    return features


def _usable_name(name: Any) -> bool:
    """A property name a field can be made from: text, not blank, not padded, of a sane length, and
    text that can be written down (JSON allows names that are not valid Unicode)."""
    if not isinstance(name, str) or not name or name != name.strip() or len(name) > 128:
        return False
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return name.isprintable()


def describe_geojson(features: list[Any], target: netfetch.Target) -> SourceInfo:
    """What a GeoJSON document holds: the shape family of its first feature with a shape, and
    each property typed from every value seen, the way the file import types them."""
    from ..routers.layer_fields import _new_sniff, _sniff_json_value, _sniffed_type

    family = None
    acc: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for f in features:
        if not isinstance(f, dict):
            continue
        geom = f.get("geometry")
        if family is None and isinstance(geom, dict):
            gtype = geom.get("type") if isinstance(geom.get("type"), str) else ""
            if gtype == "MultiPoint":
                raise SourceProblem("multipoint", "this GeoJSON's features are groups of points (MultiPoint), "
                                                  "which a point layer cannot hold")
            family = FAMILY_BY_GEOJSON.get(gtype)
        props = f.get("properties")
        if not isinstance(props, dict):
            continue
        for name, v in props.items():
            a = acc.get(name)
            if a is None:
                if not _usable_name(name) or len(acc) > MAX_FIELDS:
                    continue
                a = acc[name] = _new_sniff()
                order.append(name)
            _sniff_json_value(a, v)
    if family is None:
        raise SourceProblem("no_shapes", "no feature in this GeoJSON has a point, line or polygon shape")
    if len(order) > MAX_FIELDS:
        raise SourceProblem("too_many_fields", f"this GeoJSON has more than {MAX_FIELDS} properties; at most {MAX_FIELDS} can be copied")
    plan = []
    for name in order:
        data_type, subtype = _sniffed_type(acc[name])
        plan.append({"name": name, "sourceType": "geojson", "dataType": data_type, "numericSubtype": subtype})
    leaf = target.path_qs.partition("?")[0].rstrip("/").rpartition("/")[2]
    title = _text(re.sub(r"\.(geo)?json$", "", leaf, flags=re.IGNORECASE)) or target.host
    return SourceInfo(kind="geojson", url=target.url, host=target.host, port=target.port, title=title, family=family,
                      total=len(features), fields=plan)


# ---------------------------------------------------------------------------------------------
# One feature, as the import machinery takes it
# ---------------------------------------------------------------------------------------------
def esri_date_to_day(v: Any) -> Any:
    """Milliseconds since 1970 (how an ArcGIS date arrives in GeoJSON) -> `YYYY-MM-DD`, the day cut
    in UTC. Anything that is not a finite number inside years 1 to 9999 is returned untouched, so
    a value no date can hold is refused by name later, not silently dropped."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return v
    try:
        if not math.isfinite(v):
            return v
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return v


def raw_feature(f: Any, plan: list[dict[str, Any]]) -> dict[str, Any]:
    """An untrusted feature -> {family, geom, props, error}. Only the plan's fields are kept, under
    their SOURCE names; an ArcGIS date becomes a day, and in a GeoJSON's text field a value that is
    not text (a number among words, a nested object) becomes text.

    The shape gets the same check a shape saved or imported by a person gets, here and not in the
    database: the database reads a coordinate that is not a number as 0 and takes NaN, an infinity,
    a line of one point and a ring left open as they come. A shape that fails it is this feature's
    error, with its properties kept so the feature can still be recognised by its key."""
    from ..layer_props import as_text
    from ..routers.layer_features import _validate_geojson_geometry

    if not isinstance(f, dict):
        return {"family": None, "geom": None, "props": {}, "error": "not a feature"}
    props_in = f.get("properties") if isinstance(f.get("properties"), dict) else {}
    props: dict[str, Any] = {}
    for p in plan:
        name = p["name"]
        if name in props_in:
            v = props_in[name]
            if p.get("sourceType") == "esriFieldTypeDate":
                v = esri_date_to_day(v)
            # an ArcGIS layer declares its fields' types; a GeoJSON's are read from its values, which may be mixed
            props[name] = as_text(v) if p.get("sourceType") == "geojson" and p.get("dataType") == "text" else v
    geom = f.get("geometry")
    family = FAMILY_BY_GEOJSON.get(geom.get("type") if isinstance(geom, dict) and isinstance(geom.get("type"), str) else "")
    if family is None or not geom.get("coordinates"):
        return {"family": None, "geom": None, "props": props, "error": "missing or unsupported shape"}
    shape = {"type": geom["type"], "coordinates": geom["coordinates"]}
    problem = _validate_geojson_geometry(shape, max_vertices=None)
    if problem is not None:
        return {"family": None, "geom": None, "props": props, "error": f"invalid shape: {problem}"}
    return {"family": family, "geom": shape, "props": props, "error": None}


def row_hash(props: dict[str, Any], notes: str | None, geom: dict[str, Any] | None) -> str:
    """The content of one row, as received: its fields, its notes and its shape. An unchanged
    source row hashes the same run after run, so it costs no write."""
    payload = json.dumps([props, notes, geom], sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
