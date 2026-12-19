"""The lists of an export, written whole with stand-ins for the database and the two sign-in services.

Held here:

  * a key or a password in an item's description or in its metadata does not reach the archive, and the
    rest of what the person wrote does, an ordinary link's query included;
  * a view is described by its columns and its joined table as well as its filter;
  * the descriptions of imagery, outside services, field projects and pick-lists are in the lists;
  * metadata with a character XML cannot hold still opens.
"""
import asyncio
import csv
import io
import json
import time
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

import pytest

from app.exportall import lists
from app.metadata_serializers import to_iso19139, to_qmd

_WHEN = datetime(2026, 12, 18, tzinfo=timezone.utc)
_LINK = "Agenda: https://city.example.org/agenda?meeting=42&page=3#top"
_SECRETS = ("The service is https://gis.example.org/x?token=SECRET1&f=json and "
            "https://bob:SECRET2@files.example.org/y. " + _LINK)


class _Archive:
    def __init__(self):
        self.files = {}

    def add_text(self, name, text):
        self.files[name] = text


class _Conn:
    async def rollback(self):
        pass


def _item(item_id, title, **more):
    return {"id": item_id, "title": title, "description": None, "owner_id": None, "created_at": _WHEN,
            "updated_at": _WHEN, **more}


def _write(monkeypatch, tables):
    async def rows(_conn, table, _order_by=None):
        # as the real one: exactly the columns the allow-list names, so a column that is used and not
        # listed there fails here too
        return [{c: r[c] for c in lists.READS[table]} for r in tables.get(table, [])]

    async def no_tuples(_ref):
        return []

    async def no_shares(_ref):
        return {"publicAccess": False, "organizationOnly": False, "groups": []}, None

    async def no_subs(_role, strict=True):
        return []
    monkeypatch.setattr(lists, "_rows", rows)
    monkeypatch.setattr(lists, "_openfga_read_object_tuples", no_tuples)
    monkeypatch.setattr(lists, "get_object_shares_and_owner", no_shares)
    monkeypatch.setattr(lists.keycloak_admin, "subs_with_realm_role", no_subs)
    archive, warnings = _Archive(), []
    asyncio.run(lists.write_lists(_Conn(), archive, warnings.append))
    return archive.files, warnings


def _csv(text):
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


def test_a_key_in_a_description_or_in_metadata_does_not_reach_the_archive(monkeypatch):
    files, warnings = _write(monkeypatch, {
        "platform.web_maps": [_item("m1", "Water", description=_SECRETS, definition={"note": _SECRETS})],
        "platform.dashboards": [_item("d1", "Board", description=_SECRETS, definition={})],
        "platform.item_metadata": [{"item_type": "web_map", "item_id": "m1", "updated_at": _WHEN,
                                    "doc": {"title": "Water", "abstract": _SECRETS, "keywords": [_SECRETS],
                                            "pointOfContact": {"name": _SECRETS, "email": "gis@city.example.org"}}}],
    })
    for name, text in files.items():
        assert "SECRET" not in text, name
    water = json.loads(files["web-maps/water__m1.json"])
    kept = ("The service is https://gis.example.org/x?token=&f=json and https://files.example.org/y. " + _LINK)
    assert water["description"] == kept and water["definition"]["note"] == kept  # one rule, the same result
    assert json.loads(files["dashboards/board__d1.json"])["description"] == kept
    metadata = files["metadata/web_map__m1.xml"]
    assert "meeting=42&amp;page=3#top" in metadata and "gis@city.example.org" in metadata
    assert len(warnings) == 1
    # two in each place: the map's description and its definition, the board's description, three in the metadata
    assert warnings[0].startswith("12 web address(es) in maps, other items, descriptions and metadata were written")


@pytest.mark.parametrize("address", [
    "https://maps.example.org/viewer.html?url=https%3A%2F%2Fgis.example.org%2FMapServer%3Ftoken%3DSECRET",
    "https://maps.example.org/viewer.html?url=https%3A%2F%2Fgis.example.org%2FMapServer%3Ff%3Djson%26token%3DSECRET%26x%3D1&basemap=streets",
    "https://maps.example.org/v?back=https%3a%2f%2fgis.example.org%2f%3furl%3dhttps%253A%252F%252Fa%253Fapi%255Fkey%253DSECRET",
    "https://maps.example.org/v?back=https%3A%2F%2Fgis.example.org%2F%23access_token%3DSECRET",
    "https://proxy.example.org/https%3A%2F%2Fgis.example.org%2FMapServer%3Ftoken%3DSECRET",
])
def test_a_key_in_an_address_inside_another_address_is_cut_too(address):
    """A link that opens a service in a map viewer carries the service's own address, percent-encoded."""
    for value in (address, f"Open it here: {address}, then zoom in."):
        for cut in (lists.cut_written, lists.cut_addresses):
            kept, removed = cut(value)
            assert "SECRET" not in kept and removed == 1, kept
    kept, _ = lists.cut_written(f"Open it here: {address} then zoom in.")
    assert kept.startswith("Open it here: https://") and kept.endswith(" then zoom in.")


def test_a_key_in_a_groups_summary_does_not_reach_the_archive(monkeypatch):
    files, warnings = _write(monkeypatch, {"platform.groups": [
        {"group_id": "crew", "display_name": "Crew", "summary": _SECRETS, "system": False, "created_at": _WHEN}]})
    row = _csv(files["lists/groups.csv"])[0]
    assert "SECRET" not in row["summary"] and row["summary"].endswith(_LINK)
    assert warnings[0].startswith("2 web address(es)")


@pytest.mark.parametrize("run", ["%26a", "%2526", "%25", "%26token", "?url=%3F", "&a%3D", "%3Fkey%3D", "%23"])
def test_a_long_run_of_encoded_marks_is_read_quickly(run):
    began = time.perf_counter()
    lists.cut_written("https://a.example.org/?" + run * 40_000)
    lists.cut_addresses("https://a.example.org/" + run * 40_000)
    assert time.perf_counter() - began < 2


@pytest.mark.parametrize("text", [
    _LINK,
    "https://maps.example.org/viewer.html?url=https%3A%2F%2Fgis.example.org%2FMapServer%3Ff%3Djson%26layers%3D3",
    "A 5%26 share, 100%3D all, monkeys%3D3",
    "https://city.example.org/agenda?meeting=42&page=3#top",   # the link is the whole description
    "https://creativecommons.org/licenses/by/4.0/",
    "Write to gis@city.example.org about monkeys=3",
    "", None, {"spatialExtent": {"west": -80.5}}, 7,
])
def test_what_a_person_wrote_is_otherwise_left_alone(text):
    assert lists.cut_written(text) == (text, 0)


def test_a_view_is_described_by_its_columns_and_its_joined_table_as_well_as_its_filter(monkeypatch):
    layer = {"status": "ready", "geom_type": "point", "created_at": _WHEN, "updated_at": _WHEN}
    spec = {"layer_key": "permit_no", "table_key": "permit_no", "alias": "insp", "columns": ["result"],
            "sort_key": "on_date", "sort_dir": "desc"}
    files, _ = _write(monkeypatch, {
        "platform.layers": [
            {"layer_id": "tal_0000000a", "display_name": "Permits", **layer},
            {"layer_id": "tal_0000000b", "display_name": "Inspections", **layer, "geom_type": "none"},
            {"layer_id": "vw_1", "display_name": "Public permits", **layer, "geom_type": None},
            {"layer_id": "vw_2", "display_name": "Permits, inspected", **layer, "geom_type": None},
        ],
        "platform.layer_views": [
            {"view_layer_id": "vw_1", "source_layer_id": "tal_0000000a", "allowed_columns": ["id", "geom", "status"],
             "filter_def": [{"field": "status", "op": "eq", "value": "approved"}], "join_table_id": None,
             "join_spec": None},
            {"view_layer_id": "vw_2", "source_layer_id": "tal_0000000a", "allowed_columns": ["id", "status"],
             "filter_def": [], "join_table_id": "tal_0000000b", "join_spec": spec},
        ],
    })
    notes = {r["id"]: r for r in _csv(files["lists/items.csv"])}
    assert notes["vw_1"]["kind"] == "view"
    plain, joined = notes["vw_1"]["note"], notes["vw_2"]["note"]
    assert "Permits (tal_0000000a)" in plain and "only these columns of that layer: id, geom, status." in plain
    assert '"value":"approved"' in plain and "joined" not in plain
    assert "Inspections (tal_0000000b)" in joined and '"columns":["result"]' in joined and '"table_key":"permit_no"' in joined


def test_the_descriptions_of_items_that_are_only_listed_are_in_the_lists(monkeypatch):
    files, _ = _write(monkeypatch, {
        "platform.rasters": [_item("r1", "Aerials", description="Flown in spring " + _SECRETS, status="ready", size_bytes=1)],
        "platform.field_projects": [_item("f1", "Crew", description="For the crew", source_web_map_id=None)],
        "platform.external_refs": [_item("x1", "State roads", description="=From the state", external_kind="arcgis-feature",
                                         url="https://gis.example.org/x?token=SECRET3")],
        "platform.domains": [{"id": "l1", "name": "Materials", "description": "Pipe materials"}],
        "platform.domain_values": [{"domain_id": "l1", "code": "PVC", "label": "Plastic", "active": True, "sort_order": 1}],
    })
    described = {r["id"]: r["description"] for r in _csv(files["lists/items.csv"])}
    assert described["r1"].startswith("Flown in spring") and "SECRET" not in files["lists/items.csv"]
    assert described["f1"] == "For the crew" and described["x1"] == "'=From the state"  # disarmed, as any cell
    assert _csv(files["lists/pick-lists.csv"])[0]["list_description"] == "Pipe materials"


def test_metadata_with_a_character_xml_cannot_hold_still_opens():
    doc = {"title": "Mains\x0bNorth", "abstract": "One\x0btwo\x0cthree\x00\x07\ufffe & <four>\tfive\nsix",
           "keywords": ["a\x1fb"], "pointOfContact": {"organization": "City\x02", "role": "owner"}}
    for text in (to_iso19139(doc, "tal_0a1b2c3d", "2026-12-18"), to_qmd(doc, "tal_0a1b2c3d")):
        root = ET.fromstring(text)  # a file with such a character in it does not parse
        words = [t for t in root.itertext() if t.strip()]
        assert "Mains\nNorth" in words and "One\ntwo\nthree & <four>\tfive\nsix" in words
        assert "ab" in words and "City" in words
