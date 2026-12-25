"""A person who still owns something is not deleted, and Transfer hands over everything that refusal counts.

The delete used to look at maps and layers only, and so did Transfer. A person could be deleted while they
owned a group, a raster, a dashboard or a picklist, and the item went on naming somebody who was gone. A
report was worse off: it runs as its owner, so it stopped.

What this holds:

- the delete is refused for each kind, says what is owned, and changes nothing;
- Transfer moves each of them, after which the same delete goes through;
- a group's new owner is one of its members, whether or not they were before, and the group never ends
  with no owner;
- an owner of a group that was never made does not keep the account, and that line goes with the person;
- one item that cannot be moved is reported and the others still move;
- a reference to a layer kept elsewhere moves in its own row as well as in the authorization store, or
  the leaver's row could never be deleted outright;
- a report the new owner cannot run is named with what they cannot view, and lets them into nothing; one
  that stopped only because its owner had left goes back on its schedule, and no other pause is lifted;
- a picklist whose name the new owner already uses gets a number, and never the leaver's name;
- a field project whose crews are signed in as anybody but its new owner is named, for a new one to be made;
- with the authorization service away, nothing is touched.

The authorization store is stood in for as it behaves: a write is taken whole or not at all, and one that
holds a line already there writes none of it. No server and no database are needed.
"""
from __future__ import annotations

import asyncio
import re
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app import authz, handover
from app.models.user import User
from app.routers import users

LEAVER, NEXT, COLLEAGUE = (str(uuid.uuid4()) for _ in range(3))
ADMIN = User(id=uuid.uuid4(), username="admin", email="admin@example.org", display_name="Admin")
_SINCE = datetime(2026, 1, 2, tzinfo=timezone.utc)
_TABLES = {"web_map": "platform.web_maps", "raster": "platform.rasters", "field_project": "platform.field_projects",
           "dashboard": "platform.dashboards", "story_map": "platform.story_maps", "report": "platform.reports",
           "picklist": "platform.domains"}
_GONE = "last scheduled run failed: owner_unavailable: the report owner is disabled or removed"


def _u(person: str) -> str:
    return f"user:{person}"


class _World:
    def __init__(self, monkeypatch):
        self.store: set[tuple[str, str, str]] = {(_u(p), "member", users._ORG_OBJECT) for p in (LEAVER, NEXT, COLLEAGUE)}
        self.rows: dict[str, dict[str, str]] = {t: {} for t in _TABLES.values()}
        self.references: dict[str, str] = {}
        self.unsaved: dict[str, str] = {}   # reference rows changed and not committed
        self.groups: set[str] = set()
        self.names: dict[str, str] = {}     # picklists, by id
        self.reports: dict[str, dict] = {}  # title, definition, paused
        self.lifted: dict[str, None] = {}   # pauses lifted and not committed
        self.reworded: dict[str, str] = {}  # pauses given another reason and not committed
        self.gone: set[str] = set()         # layers since deleted
        # field projects whose file holds a sign-in: id -> title, whose it is, whether it still works
        self.crews: dict[str, tuple[str, str, bool]] = {}
        self.people = {LEAVER, NEXT, COLLEAGUE}
        self.did: list[str] = []
        self.audit: list[dict] = []
        self.away = False
        self.refuses: set[str] = set()   # ids whose row the database will not change
        self.broken = False              # a statement failed and nobody has rolled back

        async def no_admins(_role, strict=False):
            return set()

        async def account_goes(_sub):
            self.did.append("account")
            return True

        async def record(_conn, **what):
            self.audit.append(what)

        async def nothing(*_a, **_k):
            return None

        async def is_a_person(_conn, _user_id):
            return "Pat Example"

        monkeypatch.setattr(users, "_require_human", is_a_person)
        monkeypatch.setattr(users.keycloak_admin, "delete_user", account_goes)
        monkeypatch.setattr(users.keycloak_admin, "subs_with_realm_role", no_admins)
        monkeypatch.setattr(users.admin_audit, "record", record)
        for module, name in ((users.sql_pulls, "purge_owner_connections"), (users.sql_pulls, "detach_layer_pull"),
                             (users.web_sources, "follow_layer_owner")):
            monkeypatch.setattr(module, name, nothing)
        for name, stand_in in (("_openfga_write", self.write), ("_openfga_delete", self.delete),
                               ("_openfga_read_object_tuples", self.read), ("_openfga_list_objects", self.list),
                               ("_openfga_read_user_groups", self.groups_of), ("_openfga_check", self.check)):
            monkeypatch.setattr(authz, name, stand_in)
            for module in (users, handover):
                if hasattr(module, name):
                    monkeypatch.setattr(module, name, stand_in)

    def owns(self, kind: str, item: str, *, members: tuple[str, ...] = (), made: bool = True) -> None:
        """The leaver owns this, as the door that makes it leaves things."""
        if kind == "picklist":
            self.names[item] = f"List {item}"
        else:
            self.store.add((_u(LEAVER), "owner", f"{kind}:{item}"))
        if kind == "report":
            self.reports[item] = {"title": f"Report {item}", "definition": {"sections": []}, "paused": None}
        if kind == "group":
            self.store |= {(_u(p), "member", f"group:{item}") for p in (LEAVER, *members)}
            if made:
                self.groups.add(item)
        elif kind != "layer":
            self.rows[_TABLES[kind]][item] = LEAVER

    def owners(self, ref: str) -> set[str]:
        return {u for u, r, o in self.store if r == "owner" and o == ref}

    # -- the authorization store --

    def _here(self) -> None:
        if self.away:
            raise HTTPException(503, "authorization service unavailable")

    async def write(self, lines, **_k):
        self._here()
        if not set(lines) & self.store:
            self.store |= set(lines)

    async def delete(self, lines):
        self._here()
        self.store -= set(lines)

    async def read(self, ref):
        self._here()
        return [t for t in self.store if t[2] == ref]

    async def list(self, user_id, relation, kind):
        self._here()
        return [o.split(":", 1)[1] for u, r, o in self.store
                if u == _u(str(user_id)) and r == relation and o.startswith(f"{kind}:")]

    async def check(self, user_id, relation, layer, object_type="layer"):
        self._here()
        assert (relation, object_type) == ("can_view", "layer")
        mine = {o for u, r, o in self.store if u == _u(str(user_id)) and r == "member"}
        return any(o == f"layer:{layer}" and (u == _u(str(user_id)) and r == "owner" or r == "shared_group" and u in mine)
                   for u, r, o in self.store)

    async def groups_of(self, user_id):
        return await self.list(user_id, "member", "group")

    # -- the database --

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, q, params=None):
        assert not self.broken, "the database refuses everything until the failed statement is rolled back"
        self.answer: list = []
        if m := re.match(r"SELECT id::text FROM (\S+) WHERE owner_id", q):
            self.answer = [(i,) for i, owner in self.rows[m[1]].items() if owner == params[0]]
        elif (m := re.match(r"SELECT count\(\*\) FROM (\S+) WHERE owner_id", q)) and "schedule" not in q:
            self.answer = [(sum(owner == params[0] for owner in self.rows[m[1]].values()),)]
        elif q.startswith("UPDATE platform.external_refs SET owner_id"):
            if params[1] in self.references:
                self.unsaved[params[1]] = params[0]
        elif q.startswith("SELECT count(*) FROM platform.reports"):
            running = "schedule_paused_reason IS NULL" in q
            self.answer = [(sum(o == params[0] and "schedule" in self.reports[i] and not (running and self.reports[i]["paused"])
                                for i, o in self.rows["platform.reports"].items()),)]
        elif q.startswith("SELECT title, definition FROM platform.reports"):
            self.answer = [(self.reports[params[0]]["title"], self.reports[params[0]]["definition"])]
        elif q.startswith("UPDATE platform.reports SET schedule_paused_reason = NULL"):
            assert q.count("starts_with(schedule_paused_reason, %s)") == len(params) - 1
            assert "updated_at = now()" in q, "or the schedule makes up the run it missed, and sends it"
            if (self.reports[params[0]]["paused"] or "").startswith(tuple(params[1:])):
                self.lifted[params[0]] = None
        elif q.startswith("UPDATE platform.reports SET schedule_paused_reason = %s"):
            assert "starts_with(schedule_paused_reason, %s)" in q, "no other pause is this door's to reword"
            assert "updated_at" not in q, "it stays paused: nothing about its schedule moves"
            if (self.reports[params[1]]["paused"] or "").startswith(tuple(params[2:])):
                self.reworded[params[1]] = params[0]
        elif q.startswith("SELECT layer_id, display_name FROM platform.layers"):
            self.answer = [(i, i.title()) for i in params[0] if i not in self.gone]
        elif "JOIN platform.personal_access_tokens" in q:
            assert "count(*)" in q or ("LEFT JOIN platform.personal_access_tokens" in q and "IS DISTINCT FROM" in q
                                       and "embedded_pat_ciphertext IS NOT NULL" in q), "a token cleared away is no reason to say nothing"
            assert all(c in q for c in ("t.revoked_at IS NULL", "t.expires_at", "u.disabled_at IS NULL", "u.removed_at IS NULL"))
            mine = self.rows["platform.field_projects"]
            if "count(*)" in q:
                live = [(i, who) for i, (_t, who, works) in self.crews.items() if works]
                self.answer = [(sum(who == params["who"] for _i, who in live), sum(mine.get(i) == params["who"] for i, _w in live))]
            else:
                self.answer = [(t, f"Name of {who}", works) for i, (t, who, works) in self.crews.items()
                               if i in params[0] and who != params[1]]
        elif q.startswith("SELECT name FROM platform.domains"):
            self.answer = [(self.names[params[0]],)]
        elif q.startswith("UPDATE platform.domains SET owner_id"):
            to, name, item = params
            taken = {self.names[i] for i, o in self.rows["platform.domains"].items() if o == to and i != item}
            if name in taken:
                self.broken = True
                raise handover.pg_errors.UniqueViolation("one of that name")
            self.rows["platform.domains"][item], self.names[item] = to, name
        elif m := re.match(r"UPDATE (platform\.\w+) SET owner_id", q):
            if params[1] in self.refuses:
                self.broken = True
                raise RuntimeError("not now")
            self.rows[m[1]][params[1]] = params[0]
        elif "FROM platform.groups WHERE group_id = ANY" in q:
            self.answer = [(g,) for g in params[0] if g in self.groups]
        elif "SELECT principal_type, disabled_at" in q:
            self.answer = [("human", None)]
        elif "SELECT disabled_at, COALESCE" in q:
            self.answer = [(_SINCE, "Pat Example")]
        elif q.startswith("DELETE FROM platform.users"):
            self.people.discard(params[0])

    async def fetchone(self):
        return self.answer[0] if self.answer else None

    async def fetchall(self):
        return self.answer

    async def commit(self):
        self.references |= self.unsaved
        for item in self.lifted:
            self.reports[item]["paused"] = None
        for item, why in self.reworded.items():
            self.reports[item]["paused"] = why
        self.unsaved, self.lifted, self.reworded = {}, {}, {}

    async def rollback(self):
        self.broken, self.unsaved, self.lifted, self.reworded = False, {}, {}, {}


@pytest.fixture
def world(monkeypatch):
    return _World(monkeypatch)


def _delete(w):
    return asyncio.run(users.delete_user(conn=w, _admin=ADMIN, user_id=LEAVER))


def _transfer(w, to=NEXT):
    return asyncio.run(users.reassign_content(
        payload=users.ReassignRequest(successor_id=to), conn=w, _admin=ADMIN, user_id=LEAVER))


def _count(w):
    return asyncio.run(users.owned_content(conn=w, _admin=ADMIN, user_id=LEAVER)).model_dump()


KINDS = [("web_map", "map", "maps"), ("layer", "layer", "layers"), ("raster", "raster", "rasters"),
         ("field_project", "field project", "field_projects"), ("picklist", "picklist", "picklists"),
         ("dashboard", "dashboard", "dashboards"), ("story_map", "story", "stories"), ("report", "report", "reports"),
         ("group", "group", "groups")]


@pytest.mark.parametrize("kind,noun,field", KINDS)
def test_each_kind_keeps_the_account_until_it_is_transferred(world, kind, noun, field):
    world.owns(kind, "a1")
    before, rows = set(world.store), {t: dict(r) for t, r in world.rows.items()}
    with pytest.raises(HTTPException) as e:
        _delete(world)
    assert e.value.status_code == 409
    assert e.value.detail == (f"Pat Example still owns 1 {noun}. Transfer their content to another user first, "
                              "then delete the account.")
    assert world.did == [] and LEAVER in world.people and world.store == before and world.rows == rows

    assert _count(world) == {**dict.fromkeys((f for _k, _n, f in KINDS), 0), "scheduled_reports": 0, "crew_projects": 0,
                             "live_project_files": 0,
                             field: 1}
    result = _transfer(world)
    assert getattr(result, f"moved_{field}") == ["a1"] and result.failed == []
    if kind != "picklist":
        assert world.owners(f"{kind}:a1") == {_u(NEXT)}
    if kind in _TABLES:
        assert world.rows[_TABLES[kind]] == {"a1": NEXT}

    assert _delete(world).outcome == "deleted"
    assert LEAVER not in world.people and not [t for t in world.store if t[0] == _u(LEAVER)]


def test_the_refusal_says_all_of_it(world):
    for kind, item in (("web_map", "m1"), ("layer", "l1"), ("layer", "l2"), ("raster", "r1"), ("picklist", "p1"),
                       ("story_map", "s1"), ("story_map", "s2"), ("report", "q1"), ("group", "parks"),
                       ("group", "roads")):
        world.owns(kind, item)
    with pytest.raises(HTTPException) as e:
        _delete(world)
    assert "Pat Example still owns 1 map, 2 layers, 1 raster, 1 picklist, 2 stories, 1 report and 2 groups. " in e.value.detail


@pytest.mark.parametrize("already", [False, True])
def test_a_groups_new_owner_is_one_of_its_members(world, already):
    world.owns("group", "parks", members=(COLLEAGUE, NEXT) if already else (COLLEAGUE,))
    assert _transfer(world).moved_groups == ["parks"]
    lines = {(u, r) for u, r, o in world.store if o == "group:parks"}
    assert lines == {(_u(NEXT), "owner"), (_u(NEXT), "member"), (_u(COLLEAGUE), "member"), (_u(LEAVER), "member")}
    assert world.audit[-1]["detail"]["movedGroups"] == ["parks"], "who was let into which group is on the record"


def test_a_group_that_was_never_made_keeps_nobody(world):
    world.owns("group", "half", made=False)
    assert _count(world)["groups"] == 0
    assert _transfer(world).moved_groups == [] and world.owners("group:half") == {_u(LEAVER)}
    assert _delete(world).outcome == "deleted"
    assert not [t for t in world.store if t[0] == _u(LEAVER)]


def test_a_group_whose_owner_could_not_be_changed_is_named_in_the_log(world, monkeypatch):
    world.owns("group", "parks")

    async def cannot(_ref, _successor):
        raise HTTPException(503, "authorization service unavailable")

    monkeypatch.setattr(users, "transfer_object_owner", cannot)
    assert [f["id"] for f in _transfer(world).failed] == ["parks"]
    assert (_u(NEXT), "member", "group:parks") in world.store, "they joined before it failed"
    detail = world.audit[-1]["detail"]
    assert (detail["movedGroups"], detail["failedGroups"]) == ([], ["parks"])


def test_a_group_deleted_while_the_rest_was_moving_is_not_written_back(world, monkeypatch):
    world.owns("layer", "l1")
    world.owns("group", "parks")
    move = users.transfer_object_owner

    async def meanwhile(ref, successor):
        world.groups.discard("parks")
        world.store = {t for t in world.store if t[2] != "group:parks"}
        return await move(ref, successor)

    monkeypatch.setattr(users, "transfer_object_owner", meanwhile)
    result = _transfer(world)
    assert (result.moved_layers, result.moved_groups, result.failed) == (["l1"], [], [])
    assert not [t for t in world.store if t[2] == "group:parks"]


def test_one_item_that_cannot_be_moved_does_not_stop_the_others(world):
    for item in ("m1", "m2"):
        world.owns("web_map", item)
    world.owns("raster", "r1")
    world.owns("group", "parks")
    world.refuses = {"m1"}
    result = _transfer(world)
    assert [(f["type"], f["id"]) for f in result.failed] == [("web_map", "m1")]
    assert (result.moved_maps, result.moved_rasters, result.moved_groups) == (["m2"], ["r1"], ["parks"])
    with pytest.raises(HTTPException) as e:
        _delete(world)
    assert "still owns 1 map. " in e.value.detail
    world.refuses = set()
    assert _transfer(world).moved_maps == ["m1"] and _delete(world).outcome == "deleted"


def test_a_reference_moves_in_its_own_row_too(world, monkeypatch):
    world.owns("layer", "xref_1")
    world.references = {"xref_1": LEAVER, "xref_2": COLLEAGUE}
    move, tries = users.transfer_object_owner, []

    async def fails_once(ref, successor):
        tries.append(ref)
        if len(tries) == 1:
            raise HTTPException(503, "authorization service unavailable")
        return await move(ref, successor)

    monkeypatch.setattr(users, "transfer_object_owner", fails_once)
    assert [f["id"] for f in _transfer(world).failed] == ["xref_1"]
    assert world.references["xref_1"] == LEAVER and world.owners("layer:xref_1") == {_u(LEAVER)}
    assert _transfer(world).moved_layers == ["xref_1"]
    assert world.references == {"xref_1": NEXT, "xref_2": COLLEAGUE} and world.owners("layer:xref_1") == {_u(NEXT)}


def _report(w, item, *layers, paused=None):
    """A report over these layers, on a schedule: the first is what it is about, the rest are in its parts."""
    w.owns("report", item)
    parts = [{"kind": "indicators", "items": [{"layerId": lid} for lid in layers[1:]]}, {"kind": "text", "body": "layerId"}]
    w.reports[item] |= {"definition": {"scope": {"kind": "per_feature", "layerId": layers[0]}, "sections": parts},
                        "schedule": True, "paused": paused}


def test_a_report_its_new_owner_cannot_run_is_named_and_lets_them_into_nothing(world):
    _report(world, "q1", "permits", "hydrants", "wells", "culverts", paused=_GONE)
    world.gone = {"culverts"}
    world.store.add((_u(NEXT), "owner", "layer:hydrants"))
    before = {t for t in world.store if t[2].startswith("layer:")}
    result = _transfer(world)
    assert result.moved_reports == ["q1"] and result.failed == []
    assert [b.model_dump() for b in result.blocked_reports] == [
        {"id": "q1", "title": "Report q1", "layers": ["Permits", "Wells"], "deleted_layers": 1}]
    assert {t for t in world.store if t[2].startswith("layer:")} == before
    why = world.reports["q1"]["paused"]
    assert why is not None, "it would only fail again"
    assert why.startswith(handover.REPORT_OWNER_CANNOT_VIEW), "and it no longer says its owner is disabled or removed"
    assert "disabled" not in why and "removed" not in why
    assert "share those layers with the owner, and edit the report: a layer it reads has been deleted" in why


@pytest.mark.parametrize("was", [_GONE, handover.REPORT_OWNER_CANNOT_VIEW + ": share those layers with the owner, then run the report"])
@pytest.mark.parametrize("gone, said", [({"wells"}, "a layer it reads has"), ({"wells", "culverts"}, "layers it reads have")])
def test_a_report_stopped_only_by_deleted_layers_is_not_told_to_share_them(world, was, gone, said):
    """There is nothing to share: an edit mends it. Also where an earlier owner had been told to have them shared."""
    _report(world, "q1", "hydrants", *sorted(gone), paused=was)
    world.gone = gone
    world.store.add((_u(NEXT), "owner", "layer:hydrants"))
    result = _transfer(world)
    assert [(b.layers, b.deleted_layers) for b in result.blocked_reports] == [([], len(gone))]
    why = world.reports["q1"]["paused"]
    assert why == f"{handover.REPORT_OWNER_CANNOT_VIEW}: edit the report: {said} been deleted"


def test_a_pause_reworded_for_a_new_owner_is_lifted_when_the_next_owner_can_run_it(world):
    """The report was handed to somebody who could not view all it reads; its pause says so. Handed on to
    somebody who can, it goes back on its schedule, as one paused for a departed owner does."""
    _report(world, "q1", "permits", paused=handover.REPORT_OWNER_CANNOT_VIEW + ": share them with the owner, then run the report")
    world.store.add((_u(NEXT), "owner", "layer:permits"))
    result = _transfer(world)
    assert result.blocked_reports == [] and world.reports["q1"]["paused"] is None


def test_a_pause_for_another_reason_is_not_reworded(world):
    other = "last scheduled run failed: permits: 403 not authorized to view permits"
    _report(world, "q1", "permits", paused=other)
    _report(world, "q2", "permits", paused=None)
    result = _transfer(world)
    assert sorted(b.id for b in result.blocked_reports) == ["q1", "q2"]
    assert [world.reports[i]["paused"] for i in ("q1", "q2")] == [other, None], "nor is a report that was running paused here"


def test_what_moves_with_the_report_counts_as_seen(world):
    """The leaver's own layers and groups come to the new owner in the same transfer, so a report over them runs."""
    _report(world, "q1", "permits", "hydrants", paused=_GONE)
    world.owns("layer", "permits")
    world.owns("group", "parks")
    world.store.add(("group:parks", "shared_group", "layer:hydrants"))
    result = _transfer(world)
    assert result.blocked_reports == [] and world.reports["q1"]["paused"] is None


def test_only_the_pause_the_leavers_account_caused_is_lifted(world):
    other = "last scheduled run failed: permits: 403 not authorized to view permits"
    for item, why in (("q1", _GONE), ("q2", other), ("q3", None)):
        _report(world, item, "permits", paused=why)
    world.store.add((_u(NEXT), "owner", "layer:permits"))
    assert _count(world)["scheduled_reports"] == 1, "one that is paused already does not stop with the account"
    assert sorted(_transfer(world).moved_reports) == ["q1", "q2", "q3"]
    assert [world.reports[i]["paused"] for i in ("q1", "q2", "q3")] == [None, other, None]


def test_a_report_that_could_not_be_moved_keeps_its_pause(world):
    _report(world, "q1", "permits", paused=_GONE)
    world.store.add((_u(NEXT), "owner", "layer:permits"))
    world.refuses = {"q1"}
    result = _transfer(world)
    assert [(f["type"], f["id"]) for f in result.failed] == [("report", "q1")] and result.blocked_reports == []
    assert world.reports["q1"]["paused"] == _GONE


def test_a_report_that_could_not_be_moved_keeps_its_reason_too(world):
    """It is still the leaver's, so what its pause says of its owner is still true."""
    _report(world, "q1", "permits", "wells", paused=_GONE)
    world.refuses = {"q1"}
    result = _transfer(world)
    assert [(f["type"], f["id"]) for f in result.failed] == [("report", "q1")]
    assert world.reports["q1"]["paused"] == _GONE


def test_a_picklist_of_a_name_the_new_owner_has_gets_a_number(world):
    long = "x" * 120
    for item, name in (("p1", "Condition"), ("p2", long), ("p3", "Material")):
        world.owns("picklist", item)
        world.names[item] = name
    for item, name in (("n1", "Condition"), ("n2", "Condition (2)"), ("n3", long)):
        world.rows["platform.domains"][item], world.names[item] = NEXT, name
    result = _transfer(world)
    assert sorted(result.moved_picklists) == ["p1", "p2", "p3"] and result.failed == []
    assert [r.model_dump() for r in result.renamed_picklists] == [
        {"old": "Condition", "new": "Condition (3)"}, {"old": long, "new": "x" * 116 + " (2)"}]
    assert world.names["p3"] == "Material" and "Example" not in "".join(world.names.values())
    assert _delete(world).outcome == "deleted"


def test_a_field_project_that_signs_in_as_somebody_else_is_named(world):
    """Who generated a project and who owns it can be two people, and both matter."""
    for item in ("f1", "f2", "f3", "f4", "uploaded"):
        world.owns("field_project", item)
    world.crews = {"f1": ("Flushing", LEAVER, True), "f2": ("Valves", COLLEAGUE, True), "f3": ("Old", LEAVER, False),
                   "f4": ("Theirs already", NEXT, True), "elsewhere": ("Not moving", LEAVER, True)}
    count = _count(world)
    assert count["crew_projects"] == 2, "Flushing and Not moving stop when the leaver's account is disabled"
    assert count["live_project_files"] == 3, "the new owner gets the files of Flushing, Valves and Theirs already"
    assert [p.model_dump() for p in _transfer(world).projects_to_remake] == [
        {"title": "Flushing", "signs_in_as": f"Name of {LEAVER}", "still_works": True},
        {"title": "Valves", "signs_in_as": f"Name of {COLLEAGUE}", "still_works": True},
        {"title": "Old", "signs_in_as": f"Name of {LEAVER}", "still_works": False}]


def test_with_the_authorization_service_away_nothing_is_touched(world):
    world.owns("group", "parks")
    world.away = True
    with pytest.raises(HTTPException) as e:
        _delete(world)
    assert e.value.status_code == 503 and world.did == [] and LEAVER in world.people
