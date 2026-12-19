"""Publishing to Open Data is one write, and never leaves an item public with no record of who did it.

The permission service is stood in for: it takes a write whole or not at all, as the real one does, refuses one that
names something already there, and can fail at any one call, with the work done or not. Each call in turn is made to
fail for a layer and for imagery, and the item, the answer and the activity log are compared.
"""
from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app import admin_audit, authz
from app.routers import open_data

ME = SimpleNamespace(id=uuid.UUID(int=9))
DOORS = {
    "layer": ("layer:tal_0000000a", lambda: open_data.curate_layer("tal_0000000a", conn=None, claims={}, user=ME)),
    "raster": (f"raster:{uuid.UUID(int=3)}", lambda: open_data.curate_raster(conn=None, claims={}, user=ME, raster_id=str(uuid.UUID(int=3)))),
}


class Service:
    """Who may see what. `fails_at`: the numbers of the calls that get no good answer; `done`: whether the work of
    such a call was done all the same."""

    def __init__(self, ref, held=(), fails_at=(), done=False):
        self.held = {("user:me", "owner", ref), ("group:crew", "shared_group", ref), *held}
        self.fails_at, self.done, self.calls = fails_at, done, []

    def _answers(self, kind):
        self.calls.append(kind)
        return len(self.calls) not in self.fails_at

    async def read(self, _ref):
        if not self._answers("read"):
            raise HTTPException(503, "authorization service unavailable")
        return sorted(self.held)

    async def write(self, tuples, *, new_only=False):
        ok = self._answers("write")
        if ok and self.held & set(tuples):
            assert new_only
            raise authz.AlreadyThere
        if ok or self.done:
            self.held |= set(tuples)
        if not ok:
            raise HTTPException(503, "authorization service unavailable")


def _publish(monkeypatch, kind, **how):
    ref, _ = DOORS[kind]
    service = Service(ref, **{k: v(ref) if callable(v) else v for k, v in how.items()})
    for module in (authz, open_data):
        monkeypatch.setattr(module, "_openfga_read_object_tuples", service.read, raising=False)
        monkeypatch.setattr(module, "_openfga_write", service.write, raising=False)
    answer, recorded = _ask(monkeypatch, kind, service)
    tiers = {r if r != "shared_group" else u for (u, r, _o) in service.held}
    return answer, "public_shared" in tiers, "group:open_data" in tiers, recorded, service


def _ask(monkeypatch, kind, service, refuse=None):
    """The door itself, with every question about who may answered yes but the one named in `refuse`; and what it put
    in the activity log."""
    recorded = []

    async def yes(*a, **k):
        return True

    async def complete(*a, **k):
        return True, []

    async def record(_conn, **row):
        recorded.append((row["actor_id"], row["action"], f'{row["target_type"]}:{row["target_id"]}', row["detail"], list(service.calls)))
    for name in ("_require_registered", "_require_raster", "manage_allowed", "_raster_manage", "_may_curate",
                 "_may_publish_public", "assert_may_share_public"):
        monkeypatch.setattr(open_data, name, yes)
    monkeypatch.setattr(open_data, "metadata_complete", complete)
    monkeypatch.setattr(admin_audit, "record", record)
    if refuse:
        async def no(*a, **k):
            if refuse == "assert_may_share_public":  # this one refuses by raising
                raise HTTPException(403, "public sharing is not allowed")
            return (False, ["abstract"]) if refuse == "metadata_complete" else False
        monkeypatch.setattr(open_data, refuse, no)
    try:
        answer = asyncio.run(DOORS[kind][1]())
    except HTTPException as exc:
        answer = exc.status_code
    return answer, recorded


@pytest.mark.parametrize("kind,refuse,answer", [
    ("layer", "manage_allowed", 403), ("raster", "_raster_manage", 403),
    *[(kind, gate, status) for kind in DOORS for gate, status in
      (("_may_curate", 403), ("assert_may_share_public", 403), ("metadata_complete", 422))],
])
def test_each_question_refused_by_itself_stops_the_publish(monkeypatch, kind, refuse, answer):
    ref, _ = DOORS[kind]
    service = Service(ref)
    before = set(service.held)
    for module in (authz, open_data):
        monkeypatch.setattr(module, "_openfga_read_object_tuples", service.read, raising=False)
        monkeypatch.setattr(module, "_openfga_write", service.write, raising=False)
    assert _ask(monkeypatch, kind, service, refuse=refuse) == (answer, [])
    assert service.held == before and "write" not in service.calls


@pytest.mark.parametrize("kind", DOORS)
def test_a_publish_is_one_write_recorded_before_anything_else_is_asked(monkeypatch, kind):
    answer, public, listed, recorded, service = _publish(monkeypatch, kind)
    assert public and listed and answer.public and answer.curated
    assert recorded == [(ME.id, "open_data_curated", DOORS[kind][0], {"publicChanged": True}, ["read", "write"])]
    assert ("group:crew", "shared_group", DOORS[kind][0]) in service.held and service.calls.count("write") == 1


@pytest.mark.parametrize("kind", DOORS)
@pytest.mark.parametrize("done", [False, True])
@pytest.mark.parametrize("call", range(1, 7))
def test_whichever_call_fails_the_item_is_both_or_neither_and_never_public_unrecorded(monkeypatch, kind, call, done):
    answer, public, listed, recorded, service = _publish(monkeypatch, kind, fails_at=(call,), done=done)
    assert public == listed, "public, and not in Open Data"
    assert bool(recorded) == public, "public with no record of who did it, or a record of what did not happen"
    if answer == 503 and public:
        assert service.calls[-1] == "read" and call == len(service.calls), "only reading the state back may still fail"


@pytest.mark.parametrize("kind", DOORS)
def test_a_write_that_was_made_and_whose_answer_was_lost_is_a_publish(monkeypatch, kind):
    answer, public, listed, recorded, _ = _publish(monkeypatch, kind, fails_at=(2,), done=True)
    assert answer.public and answer.curated and public and listed
    assert [r[3] for r in recorded] == [{"publicChanged": True, "confirmed": False}]


@pytest.mark.parametrize("kind", DOORS)
@pytest.mark.parametrize("done", [False, True])
def test_where_nothing_can_be_asked_the_record_says_it_is_not_confirmed(monkeypatch, kind, done):
    answer, public, _, recorded, _ = _publish(monkeypatch, kind, fails_at=(2, 3), done=done)
    assert answer == 503 and public == done
    assert [r[3] for r in recorded] == [{"publicChanged": True, "confirmed": False}]


@pytest.mark.parametrize("kind", DOORS)
def test_only_what_is_missing_is_written(monkeypatch, kind):
    """A write that names something already there is not made, and reads as success: the rest would be missing."""
    public = lambda ref: [("user:*", "public_shared", ref)]                                     # noqa: E731
    both = lambda ref: [("user:*", "public_shared", ref), ("group:open_data", "shared_group", ref)]   # noqa: E731
    answer, _, listed, recorded, _ = _publish(monkeypatch, kind, held=public)
    assert listed and answer.curated and [r[3] for r in recorded] == [{"publicChanged": False}]
    _, _, _, recorded, service = _publish(monkeypatch, kind, held=both)
    assert "write" not in service.calls and [r[3] for r in recorded] == [{"publicChanged": False}]


# ---- a colleague at the same item in the same moment

class Shared:
    """The service itself, asked over HTTP by the product's own reads and writes. A colleague acts just before the
    calls named in `colleague`: each gets the set of what is held, and changes it. The calls in `lost` get no answer."""

    def __init__(self, ref, colleague, lost=None):
        self.held = {("user:me", "owner", ref)}
        self.colleague, self.lost, self.calls, self.mine = colleague, lost or {}, [], set()

    def get(self):
        return self

    async def post(self, url, json):
        self.calls.append(url.rsplit("/", 1)[-1])
        self.colleague.get(len(self.calls), self.colleague.get("always", lambda held, call: None))(self.held, self.calls[-1])
        if len(self.calls) in self.lost and not self.lost[len(self.calls)]:
            raise httpx.ReadTimeout("no answer, and nothing done")
        status, body = 200, {}
        if self.calls[-1] == "read":
            body = {"tuples": [{"key": {"user": u, "relation": r, "object": o}} for u, r, o in sorted(self.held)]}
        else:
            asked = {(k["user"], k["relation"], k["object"]) for k in json["writes"]["tuple_keys"]}
            if asked & self.held:
                status, body = 400, {"code": "write_failed_due_to_invalid_input",
                                     "message": "cannot write a tuple which already exists: user: 'x', relation: 'y', object: 'z'"}
            else:
                self.held |= asked
                self.mine |= asked
        if len(self.calls) in self.lost:
            raise httpx.ReadTimeout("no answer, and the work done")
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))


def _beside(monkeypatch, kind, colleague, lost=None):
    ref, _ = DOORS[kind]
    service = Shared(ref, colleague, lost)
    monkeypatch.setattr(authz, "_openfga", service)
    monkeypatch.setattr(authz.settings, "openfga_store_id", "store")
    monkeypatch.setattr(authz.settings, "openfga_model_id", "model")
    answer, recorded = _ask(monkeypatch, kind, service)
    return answer, recorded, service


@pytest.mark.parametrize("kind", DOORS)
@pytest.mark.parametrize("call", range(1, 5))
@pytest.mark.parametrize("does", ["makes it public", "puts it in the group", "publishes it"])
def test_a_colleague_at_the_same_item_never_leaves_it_half_published_or_the_record_untrue(monkeypatch, kind, call, does):
    """The service refuses a write that names something already there, whole: the rest of it is then still missing."""
    ref = DOORS[kind][0]
    public, listed = ("user:*", "public_shared", ref), ("group:open_data", "shared_group", ref)
    theirs = {"makes it public": {public}, "puts it in the group": {listed}, "publishes it": {public, listed}}[does]
    answer, recorded, service = _beside(monkeypatch, kind, {call: lambda held, _c: held.update(theirs)})
    assert answer.public and answer.curated and {public, listed} <= service.held
    assert [(r[1], r[3]) for r in recorded] == [("open_data_curated", {"publicChanged": public in service.mine})]


@pytest.mark.parametrize("kind", DOORS)
@pytest.mark.parametrize("done", [False, True])
@pytest.mark.parametrize("lost", range(1, 6))
@pytest.mark.parametrize("call", range(1, 6))
@pytest.mark.parametrize("does", ["makes it public", "puts it in the group", "publishes it", "makes it private"])
def test_the_record_is_true_whatever_a_colleague_does_and_whichever_answer_is_lost(monkeypatch, kind, does, call, lost, done):
    ref = DOORS[kind][0]
    public, listed = ("user:*", "public_shared", ref), ("group:open_data", "shared_group", ref)
    theirs = {"makes it public": {public}, "puts it in the group": {listed}, "publishes it": {public, listed}, "makes it private": set()}[does]

    def colleague(held, _call):
        held.update(theirs)
        if not theirs:
            held.discard(public)
    answer, recorded, service = _beside(monkeypatch, kind, {call: colleague}, {lost: done})
    assert len(recorded) <= 1
    if public in service.mine:
        assert recorded, "made public by this publish, with no record of it"
    if recorded and "confirmed" not in recorded[0][3]:
        assert recorded[0][3] == {"publicChanged": public in service.mine}
    if recorded and not service.mine and "confirmed" not in recorded[0][3]:
        assert theirs == {public, listed}, "nothing was written, and the item was not there already"
    if not isinstance(answer, int) and theirs:
        assert answer.public and answer.curated, "told it was published, and it was not"


@pytest.mark.parametrize("kind", DOORS)
def test_somebody_who_keeps_changing_the_item_is_told_of_and_nothing_is_recorded(monkeypatch, kind):
    public = ("user:*", "public_shared", DOORS[kind][0])

    def back_and_forth(held, call):
        held.add(public) if call == "write" else held.discard(public)
    answer, recorded, service = _beside(monkeypatch, kind, {"always": back_and_forth})
    assert answer == 409 and recorded == [] and service.mine == set() and len(service.calls) < 10


def test_every_other_writer_still_reads_already_there_as_done(monkeypatch):
    ref = DOORS["layer"][0]
    one = ("user:me", "owner", ref)
    service = Shared(ref, {})
    monkeypatch.setattr(authz, "_openfga", service)
    monkeypatch.setattr(authz.settings, "openfga_store_id", "store")
    monkeypatch.setattr(authz.settings, "openfga_model_id", "model")
    assert asyncio.run(authz._openfga_write([one])) is None
    with pytest.raises(authz.AlreadyThere):
        asyncio.run(authz._openfga_write([one], new_only=True))
