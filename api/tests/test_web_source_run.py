"""What one refresh of a web source writes (`app/websource/service.py`, `_apply`), run against an
in-memory stand-in for the database: a layer's rows, the comparison state, the run's status.

The rule under test: a refresh may remove a feature only when it is sure the source no longer has
it, and a refresh that cannot complete changes nothing. The same behaviour is shown against a real
database by the invariant suite; these cases cover the orderings a live server cannot stage.

Run:   cd api && python -m pytest tests/test_web_source_run.py -q
"""
from __future__ import annotations

import asyncio
import copy
import uuid
import zoneinfo
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from psycopg import errors as pg_errors

from app.config import settings
from app.layer_props import FieldDef
from app.websource import service

LAYER = "tal_0a1b2c3d"
# A well-formed position the stand-in's database refuses, as a real one refuses a position its
# projection cannot take. It has to be well formed: a shape that is not never reaches the database.
UNSTORABLE = 4000000


class Db:
    """The three things a refresh touches, and a log of every statement that writes the layer."""

    def __init__(self):
        self.layer: dict[str, dict] = {}                # row id -> {g, notes, props}
        self.state: dict[str, tuple[str, str]] = {}     # source key -> (row id, hash)
        self.run_status = "running"
        self.source_ok = False
        self.enabled = True
        self.layer_writes = 0
        self.shapes_offered = 0                         # every shape handed to the layer, stored or refused
        self.savepoints = 0
        self.refuses_with = pg_errors.InternalError_    # what the database says of UNSTORABLE
        self.cancel_after_status_reads: int | None = None
        self.switch_off_after_status_reads: int | None = None
        self.status_reads = 0

    def snapshot(self):
        return copy.deepcopy((self.layer, self.state, self.run_status, self.source_ok))

    def restore(self, snap):
        # A cancel is made on another connection and is already committed: a rollback here does not undo it.
        canceled = self.run_status == "canceled"
        self.layer, self.state, self.run_status, self.source_ok = snap
        if canceled:
            self.run_status = "canceled"


class Cur:
    def __init__(self, db: Db):
        self.db, self.rows, self.rowcount = db, [], -1

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def fetchone(self):
        return self.rows[0] if self.rows else None

    async def fetchall(self):
        return list(self.rows)

    async def executemany(self, query, seq):
        for params in seq:
            await self.execute(query, params)

    async def execute(self, query, p=None):
        s = query if isinstance(query, str) else query.as_string(None)
        db = self.db
        self.rows, self.rowcount = [], 0
        if "set_config" in s:
            return
        if s.startswith("DELETE FROM platform.web_source_rows r WHERE r.source_id"):
            for key in [k for k, (rid, _h) in db.state.items() if rid not in db.layer]:
                del db.state[key]
        elif s.startswith("SELECT source_key, row_id, row_hash"):
            self.rows = [(k, uuid.UUID(rid), h) for k, (rid, h) in db.state.items()]
        elif s.startswith('INSERT INTO "assets"'):
            db.shapes_offered += 1
            if str(UNSTORABLE) in p["g"]:
                raise db.refuses_with("transform: Invalid coordinate")
            db.layer[str(p["id"])] = {"g": p["g"], "notes": p["notes"], "props": p["props"].obj}
            db.layer_writes += 1
        elif s.startswith("INSERT INTO platform.web_source_rows"):
            _sid, key, rid, digest, _run = p
            db.state[key] = (str(rid), digest)
        elif s.startswith('UPDATE "assets"'):
            db.shapes_offered += 1
            if str(UNSTORABLE) in p["g"]:
                raise pg_errors.InternalError_("transform: Invalid coordinate")
            assert str(p["id"]) in db.layer
            db.layer[str(p["id"])] = {"g": p["g"], "notes": p["notes"], "props": p["props"].obj}
            db.layer_writes += 1
        elif s.startswith("UPDATE platform.web_source_rows SET row_hash"):
            digest, _run, _sid, key = p
            db.state[key] = (db.state[key][0], digest)
        elif s.startswith('DELETE FROM "assets"') and "ANY" in s:
            for rid in p[0]:
                if db.layer.pop(rid, None) is not None:
                    self.rowcount += 1
                    db.layer_writes += 1
        elif s.startswith("DELETE FROM platform.web_source_rows WHERE source_id"):
            for key in p[1]:
                db.state.pop(key, None)
        elif s.startswith('DELETE FROM "assets"') and "NOT EXISTS" in s:
            known = {rid for rid, _h in db.state.values()}
            for rid in [r for r in db.layer if r not in known]:
                del db.layer[rid]
                self.rowcount += 1
                db.layer_writes += 1
        elif s.startswith("SELECT count(*)"):
            self.rows = [(len(db.layer),)]
        elif s.startswith("UPDATE platform.web_source_runs SET status = 'completed'"):
            if db.run_status == "running":
                db.run_status, self.rowcount = "completed", 1
        elif s.startswith("UPDATE platform.web_sources SET stale_since = NULL"):
            db.source_ok = True
        elif s.startswith("UPDATE platform.web_source_runs SET total_rows"):
            pass
        elif s.startswith("SELECT status FROM platform.web_source_runs"):
            db.status_reads += 1
            self.rows = [(db.run_status,)]
            if db.cancel_after_status_reads == db.status_reads and db.run_status == "running":
                db.run_status = "canceled"                  # the person's cancel lands right after this read
            if db.switch_off_after_status_reads == db.status_reads:
                db.enabled = False
        elif s.startswith("SELECT enabled FROM platform.web_source_settings"):
            self.rows = [(db.enabled,)]
        else:
            raise AssertionError("a statement the stand-in does not know: " + s[:90])


class Conn:
    def __init__(self, db: Db):
        self.db = db

    def cursor(self):
        return Cur(self.db)

    @asynccontextmanager
    async def transaction(self):
        self.db.savepoints += 1
        snap = self.db.snapshot()
        try:
            yield
        except BaseException:
            self.db.restore(snap)
            raise


PLAN = [{"name": "OBJECTID", "sourceType": "esriFieldTypeOID", "dataType": "number", "fieldKey": "objectid_src"},
        {"name": "PIN", "sourceType": "esriFieldTypeString", "dataType": "text", "fieldKey": "pin"}]
DEFS = {"objectid_src": FieldDef("number", None), "pin": FieldDef("text", None)}
ACTOR = SimpleNamespace(id=uuid.uuid4(), principal_type="human")


def feat(oid, pin=None, *, geom="ok", props="ok"):
    f = {"type": "Feature", "id": oid, "geometry": {"type": "Point", "coordinates": [oid, 1] if geom == "ok" else [oid, UNSTORABLE]}}
    if geom is None:
        f["geometry"] = None
    f["properties"] = {"OBJECTID": oid, "PIN": pin if pin is not None else f"P{oid}"} if props == "ok" else props
    return f


def shaped(oid, coordinates):
    """Feature `oid` as a point with these coordinates, whatever they are."""
    f = feat(oid)
    f["geometry"] = {"type": "Point", "coordinates": coordinates}
    return f


# Coordinates the database would take without a word and store as something else: a value that
# is not a number becomes 0, and NaN or an infinity is stored as it is and breaks later reads.
MISREAD = [
    [None, 1], ["abc", 1], [True, 1], [float("nan"), 1], [2, float("inf")], [float("-inf"), 1],
    [10 ** 400, 1],                                             # a whole number no float can hold
    [2, 1, float("nan")],                                       # a height that is not a finite number
]


async def _pages(pages):
    for page in pages:
        yield list(page)


def run(db: Db, *pages, key_kind="objectid", key_field="OBJECTID", total=None, arcgis=True, can_be_empty=False,
        plan=PLAN, defs=DEFS, zone=service._dt.timezone.utc) -> str:
    """One refresh. Returns "done", or the reason it changed nothing."""
    db.run_status = "running"
    db.source_ok = False
    conn = Conn(db)
    fetcher = SimpleNamespace(wire_bytes=0, requests=0)
    try:
        asyncio.run(service._apply(
            conn, conn, fetcher, run_id="run", source_id="source", layer_id=LAYER, geom_type="point", storage_srid=4326,
            plan=plan, key_kind=key_kind, key_field=key_field, can_be_empty=can_be_empty, total=total,
            pages=_pages(pages), field_defs=defs, actor=ACTOR, arcgis=arcgis, zone=zone))
        return "done"
    except service._RunAbort as exc:
        return exc.reason


def pins(db: Db) -> list[str]:
    return sorted(row["props"]["pin"] for row in db.layer.values())


def content(**kw):
    return dict(key_kind="content", key_field=None, arcgis=False, **kw)


@pytest.fixture
def three() -> Db:
    db = Db()
    assert run(db, [feat(1), feat(2)], [feat(3)], total=3) == "done"
    db.layer_writes = db.status_reads = db.savepoints = db.shapes_offered = 0
    return db


# ---------------------------------------------------------------------------------------------
# The ordinary runs
# ---------------------------------------------------------------------------------------------
def test_a_first_run_copies_every_feature_and_marks_the_source_good():
    db = Db()
    assert run(db, [feat(1), feat(2)], [feat(3)], total=3) == "done"
    assert pins(db) == ["P1", "P2", "P3"] and len(db.state) == 3
    assert db.run_status == "completed" and db.source_ok is True


def test_a_run_with_nothing_changed_writes_nothing(three):
    assert run(three, [feat(1), feat(2)], [feat(3)], total=3) == "done"
    assert three.layer_writes == 0                      # no write, so no audit row


def test_a_changed_feature_is_updated_in_place_and_a_removed_one_goes(three):
    ids_before = {row["props"]["pin"]: rid for rid, row in three.layer.items()}
    assert run(three, [feat(1, "CHANGED"), feat(2)], total=2) == "done"
    assert pins(three) == ["CHANGED", "P2"]
    changed_id = next(rid for rid, row in three.layer.items() if row["props"]["pin"] == "CHANGED")
    assert changed_id == ids_before["P1"]               # the same row: what points at it still does
    assert three.layer_writes == 2                      # one update, one delete; P2 untouched


def test_a_new_feature_is_added_beside_the_old_ones(three):
    assert run(three, [feat(1), feat(2)], [feat(3), feat(4)], total=4) == "done"
    assert pins(three) == ["P1", "P2", "P3", "P4"] and three.layer_writes == 1


def test_a_page_is_written_under_one_savepoint_not_one_for_each_feature():
    db = Db()
    assert run(db, [feat(n) for n in range(1, 201)], total=200) == "done"
    assert len(db.layer) == 200 and db.savepoints <= 3      # the run, and one for the page


# ---------------------------------------------------------------------------------------------
# A refused feature never removes the row the layer already holds for it
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    feat(2, geom=None),                                         # no shape now
    feat(2, 7),                                                 # a number where the field is text
    {"type": "Feature", "id": 2, "properties": {"OBJECTID": 2, "PIN": "P2"},
     "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}},      # another kind of shape
    feat(2, "bad \ud800 text"),                                 # text that is not valid Unicode
    *[shaped(2, coordinates) for coordinates in MISREAD],       # a shape the database would misread
])
def test_a_refused_feature_the_layer_holds_keeps_its_last_good_row(three, bad):
    assert run(three, [feat(1), bad], [feat(3)], total=3) == "done"
    assert pins(three) == ["P1", "P2", "P3"] and three.layer_writes == 0
    assert three.shapes_offered == 0                    # refused before the database, not by it


@pytest.mark.parametrize("coordinates", MISREAD)
def test_a_shape_the_database_would_misread_costs_that_feature_only_and_is_never_offered(coordinates):
    db = Db()
    assert run(db, [feat(1), shaped(2, coordinates)], [feat(3)], total=3) == "done"
    assert pins(db) == ["P1", "P3"] and db.shapes_offered == 2      # the two good ones; the third never got that far
    assert db.run_status == "completed" and db.source_ok is True


@pytest.mark.parametrize("geometry", [
    {"type": "LineString", "coordinates": [[0, 0]]},                                    # a line of one point
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]},             # a ring left open
])
def test_a_line_of_one_point_and_an_open_ring_are_refused_for_their_shape_not_for_the_layers_kind(geometry):
    db = Db()
    odd = feat(2)
    odd["geometry"] = geometry
    conn, fetcher = Conn(db), SimpleNamespace(wire_bytes=0, requests=0)
    kind = "line" if geometry["type"] == "LineString" else "polygon"
    good = feat(1)
    good["geometry"] = ({"type": "LineString", "coordinates": [[0, 0], [1, 1]]} if kind == "line" else
                        {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]})
    asyncio.run(service._apply(
        conn, conn, fetcher, run_id="run", source_id="source", layer_id=LAYER, geom_type=kind, storage_srid=4326,
        plan=PLAN, key_kind="objectid", key_field="OBJECTID", can_be_empty=False, total=2,
        pages=_pages([[good, odd]]), field_defs=DEFS, actor=ACTOR, arcgis=True, zone=service._dt.timezone.utc))
    assert pins(db) == ["P1"] and db.shapes_offered == 1 and db.run_status == "completed"


def test_an_update_the_database_refuses_keeps_the_row_and_the_rest_of_the_page_is_written(three):
    assert run(three, [feat(1, "X", geom="bad"), feat(2, "CHANGED")], [feat(3), feat(4)], total=4) == "done"
    assert pins(three) == ["CHANGED", "P1", "P3", "P4"]        # 1 kept as it was; 2 updated; 4 added
    assert three.shapes_offered == 4                    # 1 reached the database: with its page, then 1 and 2 each alone; then 4


def test_a_new_feature_the_database_refuses_is_simply_absent(three):
    assert run(three, [feat(1), feat(2)], [feat(3), feat(9, geom="bad")], total=4) == "done"
    assert pins(three) == ["P1", "P2", "P3"]
    assert three.shapes_offered == 2                    # it reached the database: with the page, then by itself


def test_a_feature_past_a_limit_of_the_databases_costs_that_feature_only(three):
    three.refuses_with = pg_errors.ProgramLimitExceeded         # over a megabyte of words for the search index
    assert run(three, [feat(1), feat(2)], [feat(3), feat(9, geom="bad")], total=4) == "done"
    assert pins(three) == ["P1", "P2", "P3"]


def test_a_full_disk_stops_the_run_and_is_not_counted_as_a_bad_feature(three):
    three.refuses_with = pg_errors.DiskFull
    with pytest.raises(pg_errors.DiskFull):
        run(three, [feat(1), feat(2)], [feat(3), feat(9, geom="bad")], total=4)
    assert pins(three) == ["P1", "P2", "P3"] and three.run_status != "completed"


def test_a_key_that_changes_its_type_is_the_same_feature(three):
    as_text = feat(3)
    as_text["properties"]["OBJECTID"] = "3"                     # refused (text in a number field), and recognised
    assert run(three, [feat(1), feat(2)], [as_text], total=3) == "done"
    assert pins(three) == ["P1", "P2", "P3"]


# ---------------------------------------------------------------------------------------------
# A source that misbehaves must not empty or shrink the layer
# ---------------------------------------------------------------------------------------------
def unchanged_after(db: Db, reason: str, *needles: str) -> None:
    assert reason != "done" and all(n in reason for n in needles), reason
    assert pins(db) == ["P1", "P2", "P3"] and len(db.state) == 3
    assert db.run_status == "running" and db.source_ok is False and db.layer_writes == 0


def test_an_empty_answer_changes_nothing(three):
    unchanged_after(three, run(three, total=0), "no features", "last good copy kept")
    unchanged_after(three, run(three, [], total=0), "no features")


def test_an_empty_answer_empties_the_layer_only_when_the_owner_said_it_can_be_empty(three):
    assert run(three, total=0, can_be_empty=True) == "done"
    assert three.layer == {} and three.state == {}


def test_fewer_features_than_the_service_said_it_has_changes_nothing(three):
    unchanged_after(three, run(three, [feat(1), feat(2)], total=3), "sent 2 features but said it has 3")


def test_every_feature_refused_changes_nothing(three):
    reason = run(three, [feat(7, geom=None), feat(8, geom=None)], total=2)
    unchanged_after(three, reason, "last good copy kept")


def test_features_with_no_key_cannot_stand_in_for_ones_that_look_gone(three):
    """Two of three arrive with nothing to say which features they are. They might be the two the
    layer no longer sees, so nothing is removed."""
    reason = run(three, [feat(1), feat(2, props=None), feat(3, props=None)], total=3)
    unchanged_after(three, reason, "2 features could not be stored", "2 the layer holds were not found", "nothing was changed")


def test_the_same_holds_when_content_is_the_identity():
    db = Db()
    assert run(db, [feat(1), feat(2), feat(3)], **content(total=3)) == "done"
    db.layer_writes = 0
    reason = run(db, [feat(1), feat(2, 5), feat(3, 5)], **content(total=3))      # two now carry a number in a text field
    unchanged_after(db, reason, "cannot be told apart")


def test_refused_features_with_no_key_do_not_stop_a_run_that_removes_nothing(three):
    assert run(three, [feat(1), feat(2), feat(3), feat(4, props=None)], total=4) == "done"
    assert pins(three) == ["P1", "P2", "P3"]


def test_an_arcgis_layer_that_sends_a_feature_twice_changes_nothing():
    db = Db()
    assert run(db, [feat(1), feat(2)], [feat(3), feat(4)], total=4) == "done"
    db.layer_writes = 0
    reason = run(db, [feat(1), feat(2)], [feat(1), feat(2)], total=4)            # the first page again, in place of the second
    assert "same feature twice" in reason and pins(db) == ["P1", "P2", "P3", "P4"] and db.layer_writes == 0


def test_a_repeated_key_in_a_document_is_refused_as_a_feature():
    db = Db()
    assert run(db, [feat(1), feat(2), feat(2, "AGAIN")], key_kind="field", key_field="OBJECTID", arcgis=False, total=3) == "done"
    assert pins(db) == ["P1", "P2"]


def test_two_features_with_the_same_content_are_two_rows_when_content_is_the_identity():
    db = Db()
    assert run(db, [feat(1), feat(1), feat(2)], **content(total=3)) == "done"
    assert pins(db) == ["P1", "P1", "P2"]
    db.layer_writes = 0
    assert run(db, [feat(1), feat(1), feat(2)], **content(total=3)) == "done"
    assert db.layer_writes == 0


def test_more_features_than_the_ceiling_changes_nothing(three, monkeypatch):
    monkeypatch.setattr(settings, "web_source_max_features", 4)
    unchanged_after(three, run(three, [feat(n) for n in range(1, 7)]), "above the limit")


# ---------------------------------------------------------------------------------------------
# Stopping a run
# ---------------------------------------------------------------------------------------------
def test_a_cancel_between_pages_changes_nothing(three):
    three.cancel_after_status_reads = 1
    assert run(three, [feat(1, "CHANGED")], [feat(2)], [feat(3)], total=3) == "canceled"
    assert pins(three) == ["P1", "P2", "P3"] and three.run_status == "canceled" and three.source_ok is False


def test_a_cancel_at_the_very_end_still_changes_nothing(three):
    """The cancel lands after the last check and before the run is marked complete."""
    three.cancel_after_status_reads = 2
    assert run(three, [feat(1, "CHANGED")], [feat(2)], total=2) == "canceled"
    assert pins(three) == ["P1", "P2", "P3"] and three.run_status == "canceled" and three.source_ok is False


def test_switching_the_feature_off_stops_a_run_in_flight(three):
    three.switch_off_after_status_reads = 1
    reason = run(three, [feat(1, "CHANGED")], [feat(2)], [feat(3)], total=3)
    assert "switched off" in reason and pins(three) == ["P1", "P2", "P3"]


# ---------------------------------------------------------------------------------------------
# The comparison state and the layer disagree
# ---------------------------------------------------------------------------------------------
def test_a_feature_whose_row_is_missing_is_copied_again(three):
    del three.layer[next(rid for rid, row in three.layer.items() if row["props"]["pin"] == "P2")]
    assert run(three, [feat(1), feat(2)], [feat(3)], total=3) == "done"
    assert pins(three) == ["P1", "P2", "P3"] and len(three.state) == 3


def test_a_row_the_source_never_had_is_removed(three):
    three.layer[str(uuid.uuid4())] = {"g": "{}", "notes": None, "props": {"pin": "STRAY"}}
    assert run(three, [feat(1), feat(2)], [feat(3)], total=3) == "done"
    assert pins(three) == ["P1", "P2", "P3"]


# ---------------------------------------------------------------------------------------------
# A time with no zone of its own is read in the source's own zone
# ---------------------------------------------------------------------------------------------
TIMED_PLAN = PLAN + [{"name": "when", "sourceType": "string", "dataType": "datetime", "fieldKey": "when"}]
TIMED_DEFS = {**DEFS, "when": FieldDef("datetime", None)}


def timed(oid, when):
    f = feat(oid)
    f["properties"]["when"] = when
    return f


@pytest.mark.parametrize("when, stored", [
    ("2026-12-07T10:00:00", "2026-12-07T16:00:00Z"),           # a feed's local time, read in the source's zone
    ("2026-12-07 10:00:00", "2026-12-07T16:00:00Z"),
    ("2026-07-07T10:00:00", "2026-07-07T15:00:00Z"),           # daylight time in the same zone
    ("2026-12-07T10:00:00-05:00", "2026-12-07T15:00:00Z"),     # a time with its own zone keeps it
    ("2026-12-07T10:00:00Z", "2026-12-07T10:00:00Z"),
])
def test_a_time_with_no_zone_is_read_in_the_sources_own_zone(when, stored):
    db = Db()
    assert run(db, [timed(1, when), timed(2, when)], total=2, plan=TIMED_PLAN, defs=TIMED_DEFS,
               zone=zoneinfo.ZoneInfo("America/Chicago")) == "done"
    assert sorted(row["props"]["when"] for row in db.layer.values()) == [stored, stored]
    assert db.run_status == "completed" and db.source_ok is True


@pytest.mark.parametrize("name, zone", [
    ("America/Chicago", zoneinfo.ZoneInfo("America/Chicago")),
    (None, service._dt.timezone.utc),
    ("Not/AZone", service._dt.timezone.utc),
])
def test_the_sources_zone_name_is_read_as_a_zone_and_one_no_longer_known_as_utc(name, zone):
    assert service._source_zone(name) == zone


# ---------------------------------------------------------------------------------------------
# A run in which every feature is refused fails, also when each refused one keeps its row
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("keyed", [dict(), dict(key_kind="field", key_field="OBJECTID", arcgis=False)])
def test_a_source_whose_property_changed_type_fails_the_run_instead_of_quietly_succeeding(three, keyed):
    # PIN arrives as a number in every feature: each is refused, and each would keep its last row
    reason = run(three, [feat(1, 7), feat(2, 8)], [feat(3, 9)], total=3, **keyed)
    assert reason.startswith("every feature was refused (") and reason.endswith("; last good copy kept")
    assert pins(three) == ["P1", "P2", "P3"] and three.layer_writes == 0
    assert three.source_ok is False and three.run_status == "running"     # not marked good, not completed


def test_a_run_with_one_feature_still_stored_is_not_a_failed_run(three):
    assert run(three, [feat(1), feat(2, 8)], [feat(3, 9)], total=3) == "done"
    assert pins(three) == ["P1", "P2", "P3"] and three.source_ok is True
