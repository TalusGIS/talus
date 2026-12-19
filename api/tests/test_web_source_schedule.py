"""Web sources: the schedule, and what happens to a source when its owner or its layer changes.

Two halves. The first needs nothing: the schedule's rules, when it next fires, the schedule door,
and the check at the start of a run that the source's owner still owns the layer. The second runs
the real SQL against a database that has the schema (TEST_DATABASE_URL, else the usual local one;
skipped when there is none, or when it has no web-source tables). It commits nothing: every write
sits under a savepoint on one connection that is rolled back at the end, so a database that is in
use is left exactly as it was.
"""
from __future__ import annotations

import ast
import asyncio
import datetime as dt
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors as pg_errors
from pydantic import ValidationError

from app.config import settings
from app.db import get_db
from app.routers import web_sources as router_mod
from app.websource import access
from app.websource import service as svc
from app.websource.service import PAUSED, SourceCreate, SourceSchedule, WebSourceError, next_fire

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")
UTC = dt.timezone.utc


def _run(coro):
    return asyncio.run(coro)


# ── the schedule's rules ─────────────────────────────────────────────────────────────────────────

def test_left_out_a_schedule_is_by_hand_only():
    assert SourceSchedule().normalised().kind == "manual"
    assert SourceCreate(name="a", url="https://x.example.org/a.geojson").schedule is None


@pytest.mark.parametrize("minutes", [0, 1, 30, 59, -60])
def test_an_interval_under_sixty_minutes_is_refused(minutes):
    with pytest.raises(ValidationError):
        SourceSchedule(kind="interval", minutes=minutes)


def test_sixty_minutes_is_allowed_and_is_what_an_interval_with_no_number_means():
    assert SourceSchedule(kind="interval", minutes=60).normalised().minutes == 60
    assert SourceSchedule(kind="interval").normalised().minutes == 60


@pytest.mark.parametrize("hour", [-1, 24, 99])
def test_an_hour_that_is_not_an_hour_is_refused(hour):
    with pytest.raises(ValidationError):
        SourceSchedule(kind="nightly", hour=hour)


def test_nightly_with_no_hour_is_two_in_the_morning_and_keeps_nothing_else():
    s = SourceSchedule(kind="nightly", minutes=120).normalised()
    assert (s.kind, s.hour, s.minutes) == ("nightly", 2, None)
    s = SourceSchedule(kind="manual", hour=5, minutes=90).normalised()
    assert (s.kind, s.hour, s.minutes) == ("manual", None, None)


@pytest.mark.parametrize("kind", ["hourly", "cron", "", "MANUAL"])
def test_a_kind_that_is_not_one_of_the_three_is_refused(kind):
    with pytest.raises(ValidationError):
        SourceSchedule(kind=kind)


@pytest.mark.parametrize("kind, fields, expected", [
    ("geojson", [{"name": "seen", "dataType": "datetime"}], True),
    ("geojson", [{"name": "seen", "dataType": "date"}, {"name": "n", "dataType": "number"}], False),
    ("geojson", None, False),
    ("arcgis-feature", [{"name": "seen", "dataType": "datetime"}], False),  # its times are counted from a fixed moment
])
def test_a_source_says_whether_its_own_times_are_read_in_its_zone(kind, fields, expected):
    row = ("s", "tal_0a1b2c3d", "Layer", kind, "https://x.example.org/a", "x.example.org", 443, fields, "content", None,
           False, "America/Chicago", "manual", None, None, None, None, None, None, "o", "Pat", None)
    assert svc._source_dict(row, None)["timesReadInZone"] is expected


def test_a_member_the_schedule_does_not_have_is_refused():
    with pytest.raises(ValidationError):
        SourceSchedule(kind="manual", every="5s")


@pytest.mark.parametrize("zone", ["America/Chicago", "UTC", "Europe/Berlin", "America/Argentina/Buenos_Aires"])
def test_a_real_time_zone_is_kept(zone):
    assert SourceSchedule(kind="nightly", timezone=zone).timezone == zone


@pytest.mark.parametrize("zone", ["Mars/Olympus", "../../etc/passwd", "/etc/localtime", "America/Chicago; DROP", "",
                                  "a" * 65, "America//Chicago", "posix/../UTC", "UTC\n"])
def test_a_name_that_is_not_a_time_zone_is_refused(zone):
    with pytest.raises(ValidationError):
        SourceSchedule(kind="nightly", timezone=zone)


def test_the_shape_of_a_zone_name_is_checked_before_the_zone_is_looked_up(monkeypatch):
    looked_up: list[str] = []
    monkeypatch.setattr(svc.zoneinfo, "ZoneInfo", lambda name: looked_up.append(name))
    for zone in ["../../etc/passwd", "/etc/localtime", "America/Chicago; DROP", "a/b/c/d", "UTC\n", ".hidden", "a" * 65]:
        with pytest.raises(ValidationError):
            SourceSchedule(kind="nightly", timezone=zone)
    assert looked_up == []


# ── when it next fires ───────────────────────────────────────────────────────────────────────────

def test_by_hand_never_fires():
    assert next_fire("manual", None, None, "UTC") is None


def test_an_interval_fires_that_many_minutes_from_now():
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    assert next_fire("interval", None, 90, "America/Chicago", now) == now + dt.timedelta(minutes=90)


def test_nightly_fires_at_that_hour_on_the_wall_clock_of_its_zone():
    # 15:00 UTC is 09:00 in Chicago in December: the next 02:00 there is tomorrow, 08:00 UTC.
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    assert next_fire("nightly", 2, None, "America/Chicago", now) == dt.datetime(2026, 12, 5, 8, 0, tzinfo=UTC)
    # In July the same wall-clock hour is 07:00 UTC: the zone's own clock is followed, not a fixed offset.
    july = dt.datetime(2026, 7, 4, 15, 0, tzinfo=UTC)
    assert next_fire("nightly", 2, None, "America/Chicago", july) == dt.datetime(2026, 7, 5, 7, 0, tzinfo=UTC)


def test_nightly_later_today_fires_today():
    now = dt.datetime(2026, 12, 4, 5, 0, tzinfo=UTC)       # 23:00 the day before in Chicago
    assert next_fire("nightly", 2, None, "America/Chicago", now) == dt.datetime(2026, 12, 4, 8, 0, tzinfo=UTC)


def test_a_zone_the_server_no_longer_knows_is_read_as_utc_and_the_schedule_still_fires():
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    assert next_fire("nightly", 2, None, "Mars/Olympus", now) == dt.datetime(2026, 12, 5, 2, 0, tzinfo=UTC)


# ── the schedule door ────────────────────────────────────────────────────────────────────────────

OWNER = "00000000-0000-0000-0000-0000000000a1"
OTHER = "00000000-0000-0000-0000-0000000000b2"
SID = "11111111-1111-1111-1111-111111111111"


def _door(monkeypatch, *, caller=OWNER, source_owner=OWNER, on_set=None):
    calls: list = []

    async def get_source(_conn, sid):
        return {"id": str(sid), "ownerId": source_owner} if str(sid) == SID else None

    async def set_schedule(_conn, sid, schedule, actor):
        calls.append((str(sid), schedule, str(actor)))
        if on_set:
            return on_set()
        return {"id": str(sid), "schedule": {"kind": schedule.kind}}

    monkeypatch.setattr(svc, "get_source", get_source)
    monkeypatch.setattr(svc, "set_schedule", set_schedule)
    app = FastAPI()
    app.include_router(router_mod.router)
    app.dependency_overrides[get_db] = lambda: object()
    app.dependency_overrides[router_mod._require_publisher] = lambda: SimpleNamespace(id=caller)
    return TestClient(app), calls


def test_the_owner_sets_a_schedule(monkeypatch):
    client, calls = _door(monkeypatch)
    r = client.put(f"/web-sources/{SID}/schedule", json={"kind": "interval", "minutes": 120})
    assert r.status_code == 200 and r.json()["schedule"]["kind"] == "interval"
    assert calls[0][0] == SID and calls[0][1].minutes == 120 and calls[0][2] == OWNER


def test_another_publisher_is_told_there_is_no_such_source_and_nothing_is_set(monkeypatch):
    client, calls = _door(monkeypatch, caller=OTHER)
    r = client.put(f"/web-sources/{SID}/schedule", json={"kind": "manual"})
    assert r.status_code == 404 and calls == []


def test_the_door_refuses_an_interval_under_sixty_minutes_before_anything_is_read(monkeypatch):
    client, calls = _door(monkeypatch)
    r = client.put(f"/web-sources/{SID}/schedule", json={"kind": "interval", "minutes": 5})
    assert r.status_code == 422 and calls == []


def test_an_id_that_is_not_an_id_is_no_such_source(monkeypatch):
    client, calls = _door(monkeypatch)
    assert client.put("/web-sources/not-an-id/schedule", json={"kind": "manual"}).status_code == 404
    assert calls == []


def test_the_detach_door_answers_not_found_when_the_source_was_no_longer_the_callers_by_the_time_it_wrote(monkeypatch):
    client, _calls = _door(monkeypatch)
    said: list = []

    async def delete_source(_conn, sid, actor, *, as_admin=False):
        said.append((str(sid), str(actor), as_admin))
        return False

    monkeypatch.setattr(svc, "delete_source", delete_source)
    client.app.dependency_overrides[router_mod._is_admin] = lambda: False
    assert client.delete(f"/web-sources/{SID}").status_code == 404
    assert said == [(SID, OWNER, False)]


def test_a_clock_while_the_feature_is_off_is_refused_with_the_reason(monkeypatch):
    def refuse():
        raise WebSourceError(409, "switched_off", "scheduled web sources are switched off")

    client, _calls = _door(monkeypatch, on_set=refuse)
    r = client.put(f"/web-sources/{SID}/schedule", json={"kind": "nightly", "hour": 3})
    assert r.status_code == 409 and r.json()["detail"]["reason"] == "switched_off"


# ── a run writes as the layer's owner, or not at all ─────────────────────────────────────────────

class _OneRow:
    """The run's first read: the source and its layer. Nothing else is asked of it in these tests."""

    def __init__(self, row):
        self.row = row
        self.executed: list[str] = []

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, sql, *a):
        self.executed.append(" ".join(str(sql).split()))
        return None

    async def fetchone(self):
        return self.row

    async def commit(self):
        return None

    async def rollback(self):
        return None


def _start(monkeypatch, *, holder, account=False, may_keep=True, asked_by=OWNER):
    """Run `process_run` as far as its questions about identity, and say what it did. With no
    account found (the default) the run stops just after the question of who owns the layer."""
    did: dict = {"failed": [], "followed": [], "paused": [], "loaded_actor": False}
    row = (SID, "tal_aaaa0001", "geojson", "https://x.example.org/a.geojson", [], "content", None, False, OWNER,
           "polygon", False, None, "America/Chicago")

    async def enabled(_conn):
        return True

    async def layer_owner(_layer):
        if isinstance(holder, Exception):
            raise holder
        return holder

    async def mark_failed(_conn, run_id, reason, fetcher=None):
        did["failed"].append(reason)

    async def follow(_conn, layer_id, *, actor, previous_owner, new_owner, at_run_start=False):
        did["followed"].append((layer_id, str(actor), previous_owner, new_owner, at_run_start))
        return SID

    async def load_actor(_conn, user_id):
        did["loaded_actor"] = True
        return SimpleNamespace(id=user_id) if account else None

    async def active(_conn, _owner):
        return True

    async def keeps(user_id):
        if isinstance(may_keep, Exception):
            raise may_keep
        return may_keep

    async def pause(_conn, owner_id, *, event, actor, role=None, at_run_start=False):
        did["paused"].append((str(owner_id), event, str(actor), at_run_start))
        return [SID]

    async def no_fields(_conn, _layer):
        raise AssertionError("the run went on past the questions about identity")

    monkeypatch.setattr(access, "is_enabled", enabled)
    monkeypatch.setattr(svc, "_layer_owner", layer_owner)
    monkeypatch.setattr(svc, "_mark_failed", mark_failed)
    monkeypatch.setattr(svc, "follow_layer_owner", follow)
    monkeypatch.setattr(svc, "owner_is_active", active)
    monkeypatch.setattr(svc, "_may_keep_a_source", keeps)
    monkeypatch.setattr(svc, "pause_owner_sources", pause)
    import app.import_jobs_service as jobs
    import app.layer_props as layer_props
    monkeypatch.setattr(jobs, "_load_actor", load_actor)
    if account and may_keep is not True:
        monkeypatch.setattr(layer_props, "active_field_defs", no_fields)
    conn = _OneRow(row)
    _run(svc.process_run(conn, {"id": "r1", "sourceId": SID, "createdBy": asked_by}))
    did["executed"] = conn.executed
    return did


def test_a_run_goes_on_when_the_sources_owner_owns_the_layer(monkeypatch):
    did = _start(monkeypatch, holder=OWNER)
    assert did["followed"] == [] and did["loaded_actor"] is True


def test_a_layer_that_changed_hands_takes_its_source_with_it_and_the_run_does_not_happen(monkeypatch):
    did = _start(monkeypatch, holder=OTHER)
    assert did["followed"] == [("tal_aaaa0001", OTHER, OWNER, OTHER, True)]
    assert did["loaded_actor"] is False and did["failed"] == []


def test_an_owner_id_in_another_spelling_is_the_same_owner(monkeypatch):
    async def tuples(_ref):
        return {}, OWNER.upper()

    import app.authz as authz
    monkeypatch.setattr(authz, "get_object_shares_and_owner", tuples)
    assert _run(svc._layer_owner("tal_aaaa0001")) == OWNER


def test_an_owner_who_no_longer_holds_the_role_has_their_sources_paused_and_the_run_does_not_happen(monkeypatch):
    did = _start(monkeypatch, holder=OWNER, account=True, may_keep=False)
    assert did["paused"] == [(OWNER, "role_changed", OWNER, True)] and did["failed"] == []


def test_not_being_able_to_ask_what_role_the_owner_holds_is_a_reason_not_to_write(monkeypatch):
    did = _start(monkeypatch, holder=OWNER, account=True, may_keep=RuntimeError("the identity provider did not answer"))
    assert did["failed"] == ["could not confirm the owner's role; last good copy kept"] and did["paused"] == []


def test_a_run_asked_for_by_someone_who_is_no_longer_the_owner_is_dropped_and_the_source_left_as_it_is(monkeypatch):
    asked = []

    async def layer_owner(_layer):
        asked.append(_layer)
        return OWNER

    did = _start(monkeypatch, holder=OWNER, account=True, asked_by=OTHER)
    assert did["loaded_actor"] is False and did["followed"] == [] and did["paused"] == [] and did["failed"] == []
    stops = [q for q in did["executed"] if q.startswith("UPDATE platform.web_source_runs SET status = 'canceled'")]
    assert len(stops) == 1 and "web_sources" not in stops[0]


def test_a_clock_asked_for_when_a_source_is_made_is_refused_to_a_person_who_does_not_hold_the_role(monkeypatch):
    async def enabled(_conn):
        return True

    async def keeps(_user):
        return False

    monkeypatch.setattr(access, "is_enabled", enabled)
    monkeypatch.setattr(svc, "_may_keep_a_source", keeps)
    body = SourceCreate(name="a", url="https://x.example.org/a.geojson", schedule=SourceSchedule(kind="nightly"))
    with pytest.raises(WebSourceError) as refused:
        _run(svc.create_source(object(), body, SimpleNamespace(id=OWNER)))       # nothing is read or made before the refusal
    assert (refused.value.status, refused.value.reason) == (403, "not_a_publisher")

    async def cannot_ask(_user):
        raise RuntimeError("the identity provider did not answer")

    monkeypatch.setattr(svc, "_may_keep_a_source", cannot_ask)
    with pytest.raises(WebSourceError) as refused:
        _run(svc.create_source(object(), body, SimpleNamespace(id=OWNER)))
    assert (refused.value.status, refused.value.reason) == (503, "role_unconfirmed")


def test_a_layer_with_no_owner_is_not_written(monkeypatch):
    did = _start(monkeypatch, holder=None)
    assert did["failed"] == ["the layer has no owner; last good copy kept"] and did["loaded_actor"] is False


def test_not_being_able_to_ask_who_owns_the_layer_is_a_reason_not_to_write(monkeypatch):
    did = _start(monkeypatch, holder=RuntimeError("the authorization service did not answer"))
    assert did["failed"] == ["could not confirm who owns the layer; last good copy kept"]
    assert did["loaded_actor"] is False and did["followed"] == []


# ── with a database: the real SQL, nothing committed ─────────────────────────────────────────────

class _Uncommitted:
    """One real connection on which commit and rollback move a savepoint instead: the code under
    test behaves as it does in the product, and the outer transaction is never committed."""

    def __init__(self, conn):
        self._c = conn

    def cursor(self, *a, **k):
        return self._c.cursor(*a, **k)

    async def execute(self, *a, **k):
        return await self._c.execute(*a, **k)

    async def commit(self):
        await self._c.execute("RELEASE SAVEPOINT t; SAVEPOINT t")

    async def rollback(self):
        await self._c.execute("ROLLBACK TO SAVEPOINT t")


class _Box:
    """Two people, a layer with a source owned by the first, and the switch on. All uncommitted."""

    def __init__(self, conn):
        self.conn = conn
        self.a, self.b = str(uuid4()), str(uuid4())
        self.layer = "tal_" + uuid4().hex[:8]
        self.sid = None
        self.publishers = {self.a, self.b}      # who the identity provider says may keep a source
        self.asked: list[str] = []
        self.idp_error: Exception | None = None
        self.while_asking = None                # something that happens while the identity provider is asked

    async def one(self, sql, args=()):
        cur = await self.conn.execute(sql, args)
        return await cur.fetchone()

    async def source(self):
        return await self.one("SELECT owner_id::text, schedule_kind, schedule_hour, schedule_minutes, next_run_at, stale_since, "
                              "last_error, timezone FROM platform.web_sources WHERE id = %s", (self.sid,))

    async def runs(self):
        cur = await self.conn.execute("SELECT status, trigger, created_by::text FROM platform.web_source_runs "
                                      "WHERE source_id = %s ORDER BY created_at", (self.sid,))
        return await cur.fetchall()

    async def audit(self, action):
        cur = await self.conn.execute("SELECT actor_id::text, detail FROM platform.admin_audit WHERE action = %s AND target_id = %s",
                                      (action, self.sid))
        return await cur.fetchall()

    async def write(self, sql, args=()):
        """A write the code under test must see as already saved (a rollback of its own keeps it)."""
        await self.conn.execute(sql, args)
        await self.conn.commit()

    async def due(self):
        await self.write("UPDATE platform.web_sources SET schedule_kind = 'interval', schedule_minutes = 60, "
                         "schedule_hour = NULL, next_run_at = now() - interval '1 minute' WHERE id = %s", (self.sid,))


def _with_database(case, monkeypatch):
    monkeypatch.setattr(settings, "web_sources_available", True)

    async def go():
        try:
            real = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
            pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
        try:
            cur = await real.execute("SELECT to_regclass('platform.web_sources') IS NOT NULL")
            if not (await cur.fetchone())[0]:
                pytest.skip("this database has no web-source tables")
            await real.execute("SAVEPOINT t")
            box = _Box(_Uncommitted(real))

            async def keeps(user_id):
                box.asked.append(str(user_id))
                if box.while_asking is not None:
                    await box.while_asking()
                if box.idp_error is not None:
                    raise box.idp_error
                return str(user_id) in box.publishers

            monkeypatch.setattr(svc, "_may_keep_a_source", keeps)
            for uid, name in ((box.a, "a"), (box.b, "b")):
                await real.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, %s, %s)",
                                   (uid, f"wsched-{name}-{uid[:8]}", f"wsched-{uid[:8]}@example.org", f"Sched {name.upper()}"))
            await real.execute("INSERT INTO platform.layers (layer_id) VALUES (%s)", (box.layer,))
            await real.execute("UPDATE platform.layers SET editing_enabled = false, edit_add = false, edit_attributes = false, "
                               "edit_geometry = false, edit_delete = false WHERE layer_id = %s", (box.layer,))
            await real.execute("INSERT INTO platform.web_source_settings (id) VALUES (true) ON CONFLICT DO NOTHING")
            await real.execute("UPDATE platform.web_source_settings SET enabled = true WHERE id")
            cur = await real.execute(
                "INSERT INTO platform.web_sources (target_layer_id, kind, url, host, port, fields, owner_id, created_by) "
                "VALUES (%s, 'geojson', 'https://x.example.org/a.geojson', 'x.example.org', 443, '[]', %s, %s) RETURNING id::text",
                (box.layer, box.a, box.a))
            box.sid = (await cur.fetchone())[0]
            await real.execute("RELEASE SAVEPOINT t; SAVEPOINT t")
            await case(box)
        finally:
            await real.rollback()           # nothing was committed
            await real.close()

    _run(go())


def test_db_the_database_itself_refuses_an_interval_under_sixty_minutes(monkeypatch):
    async def case(box):
        with pytest.raises(pg_errors.CheckViolation):
            await box.conn.execute("UPDATE platform.web_sources SET schedule_kind = 'interval', schedule_minutes = 59 WHERE id = %s",
                                   (box.sid,))
        await box.conn.rollback()

    _with_database(case, monkeypatch)


def test_db_setting_a_schedule_writes_it_with_its_next_time_and_is_audited(monkeypatch):
    async def case(box):
        out = await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="nightly", hour=3, timezone="America/Chicago"), box.a)
        owner, kind, hour, minutes, nxt, _stale, _err, zone = await box.source()
        assert (owner, kind, hour, minutes, zone) == (box.a, "nightly", 3, None, "America/Chicago")
        assert nxt > dt.datetime.now(UTC) and nxt.astimezone(__import__("zoneinfo").ZoneInfo("America/Chicago")).hour == 3
        assert out["schedule"] == {"kind": "nightly", "hour": 3, "minutes": None, "timezone": "America/Chicago"}
        (actor, detail), = await box.audit("web_source.schedule_set")
        assert actor == box.a and detail["kind"] == "nightly" and detail["timezone"] == "America/Chicago"
        # Back to by hand: no next time, and the zone is kept for the next time a clock is set.
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="manual"), box.a)
        _o, kind, hour, minutes, nxt, *_rest, zone = await box.source()
        assert (kind, hour, minutes, nxt, zone) == ("manual", None, None, None, "America/Chicago")

    _with_database(case, monkeypatch)


def test_db_a_source_that_is_due_gets_one_run_under_its_owner_and_a_new_next_time(monkeypatch):
    async def case(box):
        await box.due()
        assert await svc.enqueue_due(box.conn) >= 1
        assert await box.runs() == [("pending", "schedule", box.a)]
        assert (await box.source())[4] > dt.datetime.now(UTC) + dt.timedelta(minutes=58)
        await svc.enqueue_due(box.conn)                      # not due again
        assert len(await box.runs()) == 1

    _with_database(case, monkeypatch)


def test_db_a_source_already_being_refreshed_is_not_given_a_second_run_and_its_turn_is_spent(monkeypatch):
    async def case(box):
        await box.write("INSERT INTO platform.web_source_runs (source_id, created_by) VALUES (%s, %s)", (box.sid, box.a))
        await box.due()
        await svc.enqueue_due(box.conn)
        assert await box.runs() == [("pending", "manual", box.a)]
        assert (await box.source())[4] > dt.datetime.now(UTC)     # it does not fire the moment that run ends

    _with_database(case, monkeypatch)


def test_db_a_source_by_hand_only_is_never_due(monkeypatch):
    async def case(box):
        await svc.enqueue_due(box.conn)
        assert await box.runs() == []

    _with_database(case, monkeypatch)


@pytest.mark.parametrize("minutes_ago, starts", [(10, False), (45, False), (61, True)])
def test_db_two_scheduled_runs_of_a_source_are_an_hour_apart_however_the_schedule_was_changed(monkeypatch, minutes_ago, starts):
    async def case(box):
        await box.write("INSERT INTO platform.web_source_runs (source_id, created_by, trigger, status, created_at, finished_at) "
                        "VALUES (%s, %s, 'schedule', 'completed', now() - make_interval(mins => %s), now())",
                        (box.sid, box.a, minutes_ago))
        # The owner re-aims a nightly clock at a time zone that reaches its hour sooner: it is due again.
        await box.write("UPDATE platform.web_sources SET schedule_kind = 'nightly', schedule_hour = 3, schedule_minutes = NULL, "
                        "timezone = 'Asia/Kathmandu', next_run_at = now() - interval '1 minute' WHERE id = %s", (box.sid,))
        await svc.enqueue_due(box.conn)
        assert (("pending", "schedule", box.a) in await box.runs()) is starts
        assert (await box.source())[4] > dt.datetime.now(UTC)        # either way the turn is spent

    _with_database(case, monkeypatch)


@pytest.mark.parametrize("column", ["disabled_at", "removed_at"])
def test_db_no_run_starts_for_an_owner_who_is_disabled_or_removed_even_if_no_door_paused_the_source(monkeypatch, column):
    async def case(box):
        await box.due()
        await box.write(f"UPDATE platform.users SET {column} = now() WHERE id = %s", (box.a,))
        await svc.enqueue_due(box.conn)
        assert await box.runs() == []

    _with_database(case, monkeypatch)


def test_db_no_run_starts_while_the_switch_is_off_and_the_source_stays_due(monkeypatch):
    async def case(box):
        await box.due()
        before = (await box.source())[4]
        await box.write("UPDATE platform.web_source_settings SET enabled = false WHERE id")
        assert await svc.enqueue_due(box.conn) == 0 and await box.runs() == []
        assert (await box.source())[4] == before
        await box.write("UPDATE platform.web_source_settings SET enabled = true WHERE id")
        await svc.enqueue_due(box.conn)
        assert await box.runs() == [("pending", "schedule", box.a)]

    _with_database(case, monkeypatch)


def test_db_no_run_starts_when_the_deployment_does_not_offer_the_feature(monkeypatch):
    async def case(box):
        await box.due()
        monkeypatch.setattr(settings, "web_sources_available", False)
        assert await svc.enqueue_due(box.conn) == 0 and await box.runs() == []

    _with_database(case, monkeypatch)


def test_db_a_clock_is_refused_while_the_switch_is_off_and_by_hand_is_not(monkeypatch):
    async def case(box):
        await box.write("UPDATE platform.web_source_settings SET enabled = false WHERE id")
        with pytest.raises(WebSourceError) as refused:
            await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        assert refused.value.status == 409 and refused.value.reason == "switched_off"
        assert (await box.source())[1] == "manual"
        assert (await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="manual"), box.a))["schedule"]["kind"] == "manual"

    _with_database(case, monkeypatch)


@pytest.mark.parametrize("event, role, says", [("disabled", None, "owner disabled on "),
                                               ("role_changed", "talus-viewer", "owner role changed to viewer on ")])
def test_db_an_owner_who_is_disabled_or_demoted_has_every_source_paused_and_a_run_under_way_stopped(monkeypatch, event, role, says):
    async def case(box):
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        await box.write("INSERT INTO platform.web_source_runs (source_id, created_by, status) VALUES (%s, %s, 'running')",
                               (box.sid, box.a))
        admin = box.b
        assert await svc.pause_owner_sources(box.conn, box.a, event=event, actor=admin, role=role) == [box.sid]
        owner, kind, hour, minutes, nxt, stale, err, _zone = await box.source()
        assert (owner, kind, hour, minutes, nxt) == (box.a, "manual", None, None, None)
        assert stale is not None and err.startswith(PAUSED + says)
        assert [r[0] for r in await box.runs()] == ["canceled"]
        assert (await svc.get_source(box.conn, box.sid))["paused"] is True
        (actor, detail), = await box.audit("web_source.paused_by_lifecycle")
        assert actor == admin and detail["event"] == event and detail["owner"] == box.a and detail["layer"] == box.layer
        # The other person's sources are not touched, and someone with none is simply none.
        assert await svc.pause_owner_sources(box.conn, box.b, event=event, actor=admin, role=role) == []
        # Nothing resumes by itself: it is not due, whatever the clock says.
        await svc.enqueue_due(box.conn)
        assert [r[0] for r in await box.runs()] == ["canceled"]

    _with_database(case, monkeypatch)


def test_db_setting_a_clock_resumes_a_paused_source_and_clears_the_pause_note_only(monkeypatch):
    async def case(box):
        await svc.pause_owner_sources(box.conn, box.a, event="disabled", actor=box.b)
        # By hand again does not clear it: nothing was resumed.
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="manual"), box.a)
        assert (await box.source())[6].startswith(PAUSED)
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        _o, kind, _h, _m, nxt, stale, err, _z = await box.source()
        assert (kind, stale, err) == ("interval", None, None) and nxt is not None
        # A note left by a refresh that failed is not a pause, and a schedule change does not hide it.
        await box.write("UPDATE platform.web_sources SET stale_since = now(), last_error = 'the source answered 503' "
                               "WHERE id = %s", (box.sid,))
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="nightly"), box.a)
        _o, _k, _h, _m, _n, stale, err, _z = await box.source()
        assert stale is not None and err == "the source answered 503"
        assert (await svc.get_source(box.conn, box.sid))["paused"] is False

    _with_database(case, monkeypatch)


def test_db_a_layer_that_changes_hands_keeps_its_source_paused_and_the_new_owners(monkeypatch):
    async def case(box):
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        await box.write("INSERT INTO platform.web_source_runs (source_id, created_by, status) VALUES (%s, %s, 'running')",
                               (box.sid, box.a))
        admin = box.a
        assert await svc.follow_layer_owner(box.conn, box.layer, actor=admin, previous_owner=box.a, new_owner=box.b) == box.sid
        owner, kind, hour, minutes, nxt, stale, err, _zone = await box.source()
        assert (owner, kind, hour, minutes, nxt) == (box.b, "manual", None, None, None)
        assert stale is not None and err.startswith(PAUSED + "the layer changed owner on ")
        assert [r[0] for r in await box.runs()] == ["canceled"]             # it was running as the previous owner
        assert [s["id"] for s in await svc.list_sources(box.conn, box.a)] == []
        assert [s["id"] for s in await svc.list_sources(box.conn, box.b)] == [box.sid]
        (actor, detail), = await box.audit("web_source.paused_by_lifecycle")
        assert detail == {"event": "transferred", "layer": box.layer, "host": "x.example.org", "previousOwner": box.a,
                          "newOwner": box.b, "foundAtRunStart": False}
        # Who set it up is history and does not move.
        assert (await box.one("SELECT created_by::text FROM platform.web_sources WHERE id = %s", (box.sid,)))[0] == box.a
        # The same move again, and a layer with no source: nothing to do, nothing changed.
        assert await svc.follow_layer_owner(box.conn, box.layer, actor=admin, previous_owner=box.a, new_owner=box.b) is None
        assert await svc.follow_layer_owner(box.conn, "tal_nosuch00", actor=admin, previous_owner=box.a, new_owner=box.b) is None
        # The new owner resumes it, and the next run is theirs.
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.b)
        await box.due()
        await svc.enqueue_due(box.conn)
        assert ("pending", "schedule", box.b) in await box.runs()

    _with_database(case, monkeypatch)


def test_db_a_source_cannot_follow_a_layer_to_someone_who_is_not_an_account(monkeypatch):
    async def case(box):
        with pytest.raises(pg_errors.ForeignKeyViolation):
            await svc.follow_layer_owner(box.conn, box.layer, actor=box.a, previous_owner=box.a, new_owner=str(uuid4()))
        await box.conn.rollback()
        assert (await box.source())[0] == box.a

    _with_database(case, monkeypatch)


def test_db_a_schedule_is_set_only_by_the_person_the_source_belongs_to_at_that_moment(monkeypatch):
    async def case(box):
        # The door let this request in while the source was still theirs; by the time it writes, the layer has moved.
        await svc.follow_layer_owner(box.conn, box.layer, actor=box.b, previous_owner=box.a, new_owner=box.b)
        before = await box.source()
        assert await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a) is None
        assert await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="manual"), box.a) is None
        assert await box.source() == before and before[6].startswith(PAUSED)
        assert await box.audit("web_source.schedule_set") == []

    _with_database(case, monkeypatch)


def test_db_a_clock_is_refused_to_a_person_who_no_longer_holds_the_role_whatever_their_token_says(monkeypatch):
    async def case(box):
        box.publishers = {box.b}
        with pytest.raises(WebSourceError) as refused:
            await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="nightly"), box.a)
        assert (refused.value.status, refused.value.reason) == (403, "not_a_publisher")
        assert (await box.source())[1] == "manual" and box.asked == [box.a]
        # Going back to by hand starts nothing, so nobody is asked.
        box.asked.clear()
        assert (await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="manual"), box.a))["schedule"]["kind"] == "manual"
        assert box.asked == []

    _with_database(case, monkeypatch)


def test_db_a_clock_is_refused_when_the_role_cannot_be_confirmed(monkeypatch):
    async def case(box):
        box.idp_error = RuntimeError("the identity provider did not answer")
        with pytest.raises(WebSourceError) as refused:
            await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        assert (refused.value.status, refused.value.reason) == (503, "role_unconfirmed")
        assert (await box.source())[1] == "manual"

    _with_database(case, monkeypatch)


def test_db_a_clock_is_not_set_for_an_account_that_was_disabled_while_the_request_was_on_its_way(monkeypatch):
    async def case(box):
        await box.write("UPDATE platform.users SET disabled_at = now() WHERE id = %s", (box.a,))
        assert await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a) is None
        assert (await box.source())[1] == "manual"

    _with_database(case, monkeypatch)


def test_db_resuming_a_source_that_was_failing_before_it_was_paused_says_so_again(monkeypatch):
    async def case(box):
        await box.write("INSERT INTO platform.web_source_runs (source_id, created_by, status, error, created_at, finished_at) VALUES "
                        "(%s, %s, 'completed', NULL, now() - interval '3 days', now() - interval '3 days'), "
                        "(%s, %s, 'failed', 'the source answered 503', now() - interval '2 days', now() - interval '2 days'), "
                        "(%s, %s, 'canceled', NULL, now() - interval '1 day', now() - interval '1 day')",
                        (box.sid, box.a, box.sid, box.a, box.sid, box.a))
        await box.write("UPDATE platform.web_sources SET stale_since = now() - interval '2 days', last_error = 'the source answered 503' "
                        "WHERE id = %s", (box.sid,))
        await svc.pause_owner_sources(box.conn, box.a, event="disabled", actor=box.b)
        assert (await box.source())[6].startswith(PAUSED)
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        _o, kind, _h, _m, _n, stale, note, _z = await box.source()
        assert kind == "interval" and note == "the source answered 503"
        assert stale < dt.datetime.now(UTC) - dt.timedelta(days=1)      # stale since the failure, not since now
        (_actor, detail), = await box.audit("web_source.schedule_set")
        assert detail["resumed"] is True

    _with_database(case, monkeypatch)


def test_db_detach_does_nothing_for_someone_the_source_stopped_belonging_to_and_works_for_an_administrator(monkeypatch):
    async def case(box):
        await box.write("INSERT INTO platform.web_source_runs (source_id, created_by, status) VALUES (%s, %s, 'running')",
                        (box.sid, box.a))
        # The door let the previous owner's request in; the layer moved before it wrote.
        await box.write("UPDATE platform.web_sources SET owner_id = %s WHERE id = %s", (box.b, box.sid))
        assert await svc.delete_source(box.conn, box.sid, box.a) is False
        assert (await box.source())[0] == box.b
        assert [r[0] for r in await box.runs()] == ["running"]                 # the new owner's run is not stopped either
        assert (await box.one("SELECT editing_enabled FROM platform.layers WHERE layer_id = %s", (box.layer,)))[0] is False
        assert await box.audit("web_source.detached") == []
        # An administrator detaches anyone's.
        assert await svc.delete_source(box.conn, box.sid, box.a, as_admin=True) is True
        assert await box.source() is None
        assert (await box.one("SELECT editing_enabled FROM platform.layers WHERE layer_id = %s", (box.layer,)))[0] is True

    _with_database(case, monkeypatch)


def test_db_a_run_is_canceled_only_by_the_person_its_source_belongs_to_at_that_moment(monkeypatch):
    async def case(box):
        cur = await box.conn.execute("INSERT INTO platform.web_source_runs (source_id, created_by, status) VALUES (%s, %s, 'running') "
                                     "RETURNING id::text", (box.sid, box.a))
        (rid,) = await cur.fetchone()
        await box.conn.commit()
        assert await svc.cancel_run(box.conn, rid, box.b) is None
        assert [r[0] for r in await box.runs()] == ["running"]
        assert (await svc.cancel_run(box.conn, rid, box.a))["status"] == "canceled"

    _with_database(case, monkeypatch)


# ── with a database that may be written to: what only two connections can show ───────────────────
# These commit, and remove what they made. They run only when TEST_DATABASE_DISPOSABLE=1 says the
# database at TEST_DATABASE_URL is a throwaway; a database in use is never given to them.

def _with_two_connections(case, monkeypatch):
    if os.environ.get("TEST_DATABASE_DISPOSABLE") != "1":
        pytest.skip("needs a throwaway database: TEST_DATABASE_URL with TEST_DATABASE_DISPOSABLE=1")
    monkeypatch.setattr(settings, "web_sources_available", True)

    async def keeps(_user_id):
        return True

    monkeypatch.setattr(svc, "_may_keep_a_source", keeps)

    async def go():
        one = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        two = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        box = _Box(one)
        try:
            for uid, name in ((box.a, "a"), (box.b, "b")):
                await one.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, %s, %s)",
                                  (uid, f"wsched-{name}-{uid[:8]}", f"wsched-{uid[:8]}@example.org", f"Sched {name.upper()}"))
            await one.execute("INSERT INTO platform.layers (layer_id) VALUES (%s)", (box.layer,))
            await one.execute("UPDATE platform.layers SET editing_enabled = false, edit_add = false, edit_attributes = false, "
                              "edit_geometry = false, edit_delete = false WHERE layer_id = %s", (box.layer,))
            await one.execute("INSERT INTO platform.web_source_settings (id) VALUES (true) ON CONFLICT DO NOTHING")
            await one.execute("UPDATE platform.web_source_settings SET enabled = true WHERE id")
            cur = await one.execute(
                "INSERT INTO platform.web_sources (target_layer_id, kind, url, host, port, fields, owner_id, created_by) "
                "VALUES (%s, 'geojson', 'https://x.example.org/a.geojson', 'x.example.org', 443, '[]', %s, %s) RETURNING id::text",
                (box.layer, box.a, box.a))
            box.sid = (await cur.fetchone())[0]
            await one.commit()
            await case(box, two)
        finally:
            await two.rollback()
            await one.rollback()
            await one.execute("DELETE FROM platform.admin_audit WHERE target_id = %s", (box.sid,))
            await one.execute("DELETE FROM platform.layers WHERE layer_id = %s", (box.layer,))      # the source and its runs go with it
            await one.execute("DELETE FROM platform.users WHERE id = ANY(%s::uuid[])", ([box.a, box.b],))
            await one.commit()
            await one.close()
            await two.close()

    _run(go())


async def _seen_by(two, sql, args=()):
    row = await (await two.execute(sql, args)).fetchone()
    await two.rollback()
    return row


def test_two_what_a_schedule_a_pause_and_a_transfer_write_is_saved_for_every_other_connection(monkeypatch):
    async def case(box, two):
        read = "SELECT owner_id::text, schedule_kind, last_error FROM platform.web_sources WHERE id = %s"
        await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        assert (await _seen_by(two, read, (box.sid,)))[1] == "interval"
        await svc.pause_owner_sources(box.conn, box.a, event="disabled", actor=box.b)
        owner, kind, note = await _seen_by(two, read, (box.sid,))
        assert (owner, kind) == (box.a, "manual") and note.startswith(PAUSED)
        await svc.follow_layer_owner(box.conn, box.layer, actor=box.b, previous_owner=box.a, new_owner=box.b)
        assert (await _seen_by(two, read, (box.sid,)))[0] == box.b
        await box.due()
        await svc.enqueue_due(box.conn)
        assert await _seen_by(two, "SELECT count(*) FROM platform.web_source_runs WHERE source_id = %s AND trigger = 'schedule'",
                              (box.sid,)) == (1,)
        actions = await _seen_by(two, "SELECT array_agg(action ORDER BY action) FROM platform.admin_audit WHERE target_id = %s",
                                 (box.sid,))
        assert actions[0] == ["web_source.paused_by_lifecycle", "web_source.paused_by_lifecycle", "web_source.schedule_set"]

    _with_two_connections(case, monkeypatch)


def test_two_a_source_paused_while_the_request_was_on_its_way_is_not_given_a_clock(monkeypatch):
    # (Needs real saves: a pause is told by when the row last changed, and inside one transaction that never moves.)
    async def case(box, two):
        async def keeps(_user_id):
            await svc.pause_owner_sources(box.conn, box.a, event="role_changed", actor=box.b, role="talus-viewer")
            return True                             # the identity provider still said yes; the pause landed just after

        monkeypatch.setattr(svc, "_may_keep_a_source", keeps)
        with pytest.raises(WebSourceError) as refused:
            await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        assert (refused.value.status, refused.value.reason) == (409, "paused_meanwhile")
        kind, nxt, note = await _seen_by(two, "SELECT schedule_kind, next_run_at, last_error FROM platform.web_sources WHERE id = %s",
                                         (box.sid,))
        assert (kind, nxt) == ("manual", None) and note.startswith(PAUSED)

    _with_two_connections(case, monkeypatch)


def test_two_a_source_paused_again_in_the_same_words_while_the_request_was_on_its_way_is_not_given_a_clock(monkeypatch):
    async def case(box, two):
        # Demoted this morning, promoted back, and demoted again while this request is on its way:
        # the second pause reads exactly as the first did.
        await svc.pause_owner_sources(box.conn, box.a, event="role_changed", actor=box.b, role="talus-viewer")
        first = await _seen_by(two, "SELECT last_error FROM platform.web_sources WHERE id = %s", (box.sid,))

        async def keeps(_user_id):
            await svc.pause_owner_sources(box.conn, box.a, event="role_changed", actor=box.b, role="talus-viewer")
            return True                             # the identity provider answered just before the second change

        monkeypatch.setattr(svc, "_may_keep_a_source", keeps)
        with pytest.raises(WebSourceError) as refused:
            await svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a)
        assert refused.value.reason == "paused_meanwhile"
        kind, note = await _seen_by(two, "SELECT schedule_kind, last_error FROM platform.web_sources WHERE id = %s", (box.sid,))
        assert kind == "manual" and (note,) == first

    _with_two_connections(case, monkeypatch)


def test_two_a_schedule_is_set_while_a_refresh_is_under_way_without_waiting_for_it(monkeypatch):
    async def case(box, two):
        # A refresh in flight holds the source's row the way writing its comparison rows does.
        await two.execute("SELECT 1 FROM platform.web_sources WHERE id = %s FOR KEY SHARE", (box.sid,))
        out = await asyncio.wait_for(svc.set_schedule(box.conn, box.sid, SourceSchedule(kind="interval", minutes=60), box.a), 3)
        assert out["schedule"]["kind"] == "interval"

    _with_two_connections(case, monkeypatch)


def test_two_a_due_source_being_refreshed_has_its_turn_spent_and_does_not_fire_when_that_refresh_ends(monkeypatch):
    async def case(box, two):
        await box.conn.execute("INSERT INTO platform.web_source_runs (source_id, created_by, status) VALUES (%s, %s, 'running')",
                               (box.sid, box.a))
        await box.due()
        await two.execute("SELECT 1 FROM platform.web_sources WHERE id = %s FOR KEY SHARE", (box.sid,))
        await asyncio.wait_for(svc.enqueue_due(box.conn), 3)
        assert await box.runs() == [("running", "manual", box.a)]
        assert (await box.source())[4] > dt.datetime.now(UTC)        # read while the refresh still holds the row
        await box.conn.rollback()

    _with_two_connections(case, monkeypatch)


def test_two_a_run_stopped_in_the_instant_it_is_picked_stays_stopped(monkeypatch):
    async def case(box, two):
        await box.conn.execute("INSERT INTO platform.web_source_runs (source_id, created_by) VALUES (%s, %s)", (box.sid, box.a))
        await box.conn.commit()
        # A pause is stopping the run, and has not saved yet, when the worker picks the oldest waiting run.
        await two.execute("UPDATE platform.web_source_runs SET status = 'canceled', finished_at = now() WHERE source_id = %s",
                          (box.sid,))
        claim = asyncio.ensure_future(svc.claim_next_run(box.conn))
        await asyncio.sleep(0.5)
        assert not claim.done()                     # it waits for the row
        await two.commit()
        claimed = await asyncio.wait_for(claim, 3)
        assert claimed is None or claimed["sourceId"] != box.sid
        assert [r[0] for r in await box.runs()] == ["canceled"]
        await box.conn.rollback()

    _with_two_connections(case, monkeypatch)


def test_two_a_pause_and_a_refresh_that_is_ending_do_not_wait_on_each_other(monkeypatch):
    async def case(box, two):
        cur = await box.conn.execute("INSERT INTO platform.web_source_runs (source_id, created_by, status) VALUES (%s, %s, 'running') "
                                     "RETURNING id::text", (box.sid, box.a))
        (rid,) = await cur.fetchone()
        await box.conn.commit()
        # The refresh has written rows (it holds the source against deletion) and is about to mark itself done.
        await two.execute("SELECT 1 FROM platform.web_sources WHERE id = %s FOR KEY SHARE", (box.sid,))
        paused = await asyncio.wait_for(svc.pause_owner_sources(box.conn, box.a, event="disabled", actor=box.b), 3)
        assert paused == [box.sid]
        done = await two.execute("UPDATE platform.web_source_runs SET status = 'completed' WHERE id = %s AND status = 'running'", (rid,))
        assert done.rowcount == 0                   # the run was stopped first; its last statement takes nothing, so it writes nothing
        await two.rollback()

    _with_two_connections(case, monkeypatch)


# ── the worker's tick ────────────────────────────────────────────────────────────────────────────

class _TickConn:
    def __init__(self):
        self.rolled_back = 0

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, *a):
        return None

    async def fetchone(self):
        return (True,)                  # the lock was taken

    async def commit(self):
        return None

    async def rollback(self):
        self.rolled_back += 1


@pytest.mark.parametrize("schedule_breaks", [False, True])
def test_a_tick_starts_due_runs_then_takes_one_and_a_schedule_that_cannot_be_read_stops_neither(monkeypatch, schedule_breaks):
    from app.websource import worker

    conn, did = _TickConn(), []

    class _Pool:
        def connection(self):
            return self

        async def __aenter__(self):
            return conn

        async def __aexit__(self, *a):
            return False

    async def orphans(_c):
        did.append("orphans")

    async def due(_c):
        did.append("due")
        if schedule_breaks:
            raise RuntimeError("the schedule could not be read")

    async def claim(_c):
        did.append("claim")
        return {"id": "r1"}

    async def process(_c, run):
        did.append("run " + run["id"])

    monkeypatch.setattr(worker, "get_pool", lambda: _Pool())
    monkeypatch.setattr(worker.svc, "fail_orphans", orphans)
    monkeypatch.setattr(worker.svc, "enqueue_due", due)
    monkeypatch.setattr(worker.svc, "claim_next_run", claim)
    monkeypatch.setattr(worker.svc, "process_run", process)
    _run(worker._run_due())
    assert did == ["orphans", "due", "claim", "run r1"]
    assert conn.rolled_back == (1 if schedule_breaks else 0)


# ── the doors that change a person or move a layer ───────────────────────────────────────────────

def _calls_by_function(path: Path) -> dict[str, list[tuple[str, str, str | None]]]:
    """For each function in a file: the (module alias, function, event) of every hook call in it, in order."""
    out: dict[str, list[tuple[str, str, str | None]]] = {}
    for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(fn, ast.AsyncFunctionDef):
            continue
        for node in ast.walk(fn):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in ("sql_pulls", "web_sources")):
                event = next((k.value.value for k in node.keywords if k.arg == "event" and isinstance(k.value, ast.Constant)), None)
                out.setdefault(fn.name, []).append((node.func.value.id, node.func.attr, event))
    return out


def test_every_door_that_pauses_or_detaches_a_database_pull_does_the_same_for_a_web_source():
    """A door that disables a person, changes a role or moves a layer already tells the database
    pulls. It must tell the web sources too, in the same function and for the same event; a door
    added later that tells only one of them fails here."""
    routers = Path(svc.__file__).resolve().parents[1] / "routers"
    pairs = {"deactivate_owner_pulls": "pause_owner_sources", "detach_layer_pull": "follow_layer_owner"}
    seen = 0
    for name in ("users.py", "ownership.py"):
        for fn, calls in _calls_by_function(routers / name).items():
            for alias, func, event in calls:
                if alias == "sql_pulls" and func in pairs:
                    seen += 1
                    assert ("web_sources", pairs[func], event) in calls, f"{name}:{fn} tells the database pulls ({func}, {event}) only"
    assert seen == 4        # disable, role change, transfer, reassign, and nothing else today


def test_a_second_stop_that_cannot_be_made_does_not_undo_or_fail_the_pause():
    class _Broken(_TickConn):
        async def execute(self, *a):
            raise psycopg.OperationalError("the connection was lost")

    conn = _Broken()
    assert _run(svc._stop_again(conn, [SID])) == 0          # the pause is already saved; this is told, not raised
    assert conn.rolled_back == 1
