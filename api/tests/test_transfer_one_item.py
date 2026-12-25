"""An item's own transfer serves dashboards, stories, reports and picklists too.

They could change hands only with everything else a person owned, so a report whose owner had already been
deleted could never run again. What this holds:

- an administrator gives each of them a new owner, in its row and, but for a picklist, in the authorization
  store, whoever owned it before;
- an owner may do so where the organization allows it, except for a report: it runs with its owner's access,
  so handing one to somebody who sees more would show the old owner, and every reader, what they may not see;
- nobody else can, and a refusal changes nothing;
- a report goes to somebody who can run it, and what they cannot view is said; a picklist whose name the new
  owner uses already is renamed.
"""
import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import handover
from app.models.user import User
from app.routers import ownership

OLD, NEXT, OTHER = (uuid.uuid4() for _ in range(3))
ITEM = str(uuid.uuid4())
ADMIN = {"realm_access": {"roles": ["talus-admin"]}}
GONE = "last scheduled run failed: owner_unavailable: the report owner is disabled or removed"
KINDS = ["dashboard", "story_map", "report", "picklist"]
TABLES = {"dashboard": "platform.dashboards", "story_map": "platform.story_maps", "report": "platform.reports",
          "picklist": "platform.domains"}


class _World:
    def __init__(self, monkeypatch, kind, *, owners_may=True, disabled=False, views=("permits",), taken=()):
        self.kind, self.disabled, self.taken = kind, disabled, set(taken)
        self.row = str(OLD)
        self.store = None if kind == "picklist" else str(OLD)
        self.name, self.paused, self.saved = "Condition", GONE, None
        self.audit = []

        async def owner_of(ref):
            assert ref == f"{kind}:{ITEM}" and kind != "picklist", "the authorization store knows no picklists"
            return {}, self.store

        async def move(ref, to):
            assert ref == f"{kind}:{ITEM}" and kind != "picklist"
            before, self.store = self.store, to
            return before

        async def policy(_conn):
            return SimpleNamespace(nonadminCanTransferOwnership=owners_may)

        async def record(_conn, **what):
            self.audit.append(what)

        async def can_view(person, relation, layer, **_k):
            assert (person, relation) == (NEXT, "can_view")
            return layer in views

        for module, name, stand_in in ((ownership, "get_object_shares_and_owner", owner_of), (ownership, "transfer_object_owner", move),
                                       (ownership, "read_org_settings", policy), (ownership.admin_audit, "record", record),
                                       (handover, "_openfga_check", can_view)):
            monkeypatch.setattr(module, name, stand_in)

    def state(self):
        return self.row, self.store, self.name, self.paused

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, q, params=None):
        table = TABLES[self.kind]
        self.answer = []
        if q.startswith(f"SELECT 1 FROM {table}"):
            self.answer = [(1,)] if params[0] == ITEM else []
        elif q.startswith("SELECT owner_id::text FROM platform.domains"):
            self.answer = [(self.row,)]
        elif "FROM platform.users" in q:
            self.answer = [("human", "Sam", "2026-01-02" if self.disabled else None)]
        elif q.startswith("SELECT title, definition"):
            self.answer = [("Monthly", {"scope": {"layerId": "permits"}, "sections": [{"layerId": "wells"}]})]
        elif q.startswith("SELECT layer_id, display_name"):
            self.answer = [(i, i.title()) for i in params[0]]
        elif q.startswith("SELECT name FROM platform.domains"):
            self.answer = [(self.name,)]
        elif "SET schedule_paused_reason = NULL" in q:
            self.paused = None
        elif "SET schedule_paused_reason = %s" in q:
            assert "starts_with(schedule_paused_reason, %s)" in q
            if (self.paused or "").startswith(tuple(params[2:])):
                self.paused = params[0]
        elif q.startswith("UPDATE platform.domains SET owner_id"):
            if params[1] in self.taken:
                raise handover.pg_errors.UniqueViolation("one of that name")
            self.row, self.name = params[0], params[1]
        elif q.startswith(f"UPDATE {table} SET owner_id"):
            self.row = params[0]
        else:
            raise AssertionError(q)

    async def fetchone(self):
        return self.answer[0] if self.answer else None

    async def fetchall(self):
        return self.answer

    async def commit(self):
        self.saved = self.state()

    async def rollback(self):
        pass


def _transfer(w, *, by=OTHER, claims=ADMIN, item=ITEM):
    who = User(id=by, username="u", email="u@example.org", display_name="U")
    return asyncio.run(ownership.transfer_ownership(
        item_type=w.kind, payload=ownership.TransferRequest(newOwnerId=str(NEXT)), conn=w, claims=claims, user=who, item_id=item))


@pytest.mark.parametrize("kind", KINDS)
def test_an_administrator_hands_on_each_kind(monkeypatch, kind):
    w = _World(monkeypatch, kind, views=("permits", "wells"))
    r = _transfer(w)
    assert (r.itemType, r.newOwnerName, r.previousOwnerId, r.renamedTo, r.blockedReport) == (kind, "Sam", str(OLD), None, None)
    assert w.saved[:2] == (str(NEXT), None if kind == "picklist" else str(NEXT)), "in both places, and kept"
    assert w.audit[-1]["target_type"] == kind and w.audit[-1]["detail"]["newOwner"] == str(NEXT)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("by,owners_may", [(OLD, True), (OLD, False), (OTHER, True)])
def test_who_else_may(monkeypatch, kind, by, owners_may):
    w = _World(monkeypatch, kind, owners_may=owners_may, views=("permits", "wells"))
    before = w.state()
    if by == OLD and owners_may and kind != "report":
        assert _transfer(w, by=by, claims={}).newOwnerId == str(NEXT)
        return
    with pytest.raises(HTTPException) as e:
        _transfer(w, by=by, claims={})
    assert e.value.status_code == 403 and w.state() == before and w.audit == []
    if kind == "report":
        assert e.value.detail == "only an administrator can transfer a report"


def test_a_report_the_new_owner_cannot_run_says_what_they_cannot_view(monkeypatch):
    w = _World(monkeypatch, "report")
    assert _transfer(w).blockedReport.model_dump() == {"id": ITEM, "title": "Monthly", "layers": ["Wells"], "deleted_layers": 0}
    assert w.row == str(NEXT)
    assert w.paused.startswith(handover.REPORT_OWNER_CANNOT_VIEW), "still paused, for a reason that is true of its new owner"


def test_a_report_whose_owner_is_gone_runs_again(monkeypatch):
    w = _World(monkeypatch, "report", views=("permits", "wells"))
    _transfer(w)
    assert w.saved == (str(NEXT), str(NEXT), "Condition", None)


def test_a_report_is_not_given_to_a_disabled_account(monkeypatch):
    w = _World(monkeypatch, "report", disabled=True)
    before = w.state()
    with pytest.raises(HTTPException) as e:
        _transfer(w)
    assert e.value.status_code == 400 and "account is disabled" in e.value.detail and w.state() == before


def test_a_report_stays_where_it_is_when_nobody_can_say_what_they_view(monkeypatch):
    w = _World(monkeypatch, "report")

    async def away(*_a, **_k):
        raise HTTPException(503, "authorization service unavailable")

    monkeypatch.setattr(handover, "_openfga_check", away)
    before = w.state()
    with pytest.raises(HTTPException) as e:
        _transfer(w)
    assert e.value.status_code == 503 and w.state() == before


def test_a_picklist_of_a_name_the_new_owner_has_is_renamed(monkeypatch):
    w = _World(monkeypatch, "picklist", taken=("Condition",))
    assert _transfer(w).renamedTo == "Condition (2)" and (w.row, w.name) == (str(NEXT), "Condition (2)")


def test_a_picklists_id_is_read_in_any_spelling_and_text_that_is_none_is_not_found(monkeypatch):
    assert _transfer(_World(monkeypatch, "picklist"), item="{" + ITEM.upper() + "}").itemId == ITEM
    with pytest.raises(HTTPException) as e:
        _transfer(_World(monkeypatch, "picklist"), item="not-an-id")
    assert e.value.status_code == 404
