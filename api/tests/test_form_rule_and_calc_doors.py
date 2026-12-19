"""A form may not show or require a field by a value only the server works out, whichever is saved first.

Two doors can make that combination: the form door (the rule is saved after the calculation) and the calculation
door (the calculation is saved after the rule). The database requires a field by the value the server filled in,
so a record would be refused on a field the form is hiding. Both doors refuse it, for a field the server works out
itself and for a field calculated from one.

Pure units against a fake connection, mutation-check style: undo one thing and a named test goes red.

  * the calculation door stops reading the stored form           -> test_rule_first_then_a_server_calculation_is_refused
  * it looks only at the field being saved                       -> test_rule_on_a_field_calculated_from_it_is_refused
  * it looks only at the operation being saved                   -> test_a_calculation_reading_a_server_filled_field_is_refused
  * it runs the whole form check on the stored form              -> test_a_form_out_of_date_in_other_ways_does_not_block
  * it refuses whatever the stored form already holds            -> test_a_calculation_that_changes_nothing_for_the_form_is_saved
  * it writes before it reads the form                           -> test_nothing_is_written_when_refused
  * either door reads before it holds the layer                  -> test_*_holds_the_layer_before_it_reads
  * the form door looks only at a field's own operation          -> test_form_door_refuses_a_field_calculated_from_a_server_one

asyncio.run(case()) idiom, as elsewhere in this suite (no pytest-asyncio).
"""
import asyncio
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.routers import layer_fields, layer_forms

LAYER = "tal_0a0a0a0a"
_USER = SimpleNamespace(id="11111111-1111-1111-1111-111111111111", is_admin=False)
NUMBER = {"op": "number", "prefix": "W-", "start": 1, "width": 3}


def _field_id(n: int) -> str:
    return f"00000000-0000-0000-0000-{n:012d}"


class _Layer:
    """One layer as the doors read it: its fields (key -> type, calculation, active) and its stored form."""

    def __init__(self, fields, form=None):
        self.fields = {k: {"type": "text", "calc": None, "active": True, **v} for k, v in fields.items()}
        self.ids = {k: _field_id(i + 1) for i, k in enumerate(self.fields)}
        self.form = form
        self.gone = False  # removed between the door's first look and its hold on the row


class _FakeCursor:
    def __init__(self, conn):
        self._conn = conn
        self._rows = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, query, params=None):
        layer = self._conn.layer
        if not isinstance(query, str):  # composed: the count of the layer's records
            self._conn.sql.append("COUNT RECORDS")
            self._rows = [{"count": 4}]
            return
        self._conn.sql.append(query)
        if query.startswith("SELECT status FROM platform.layers"):
            self._rows = [("ready",)]
        elif query.startswith("SELECT geom_type") and "FROM platform.layers" in query:
            self._rows = [] if layer.gone else [("point", layer.form) if "form_config" in query else ("point",)]
        elif query.startswith("SELECT 1 FROM platform.layers"):
            self._rows = [(1,)]
        elif query.startswith("SELECT id::text, field_key, data_type, active"):  # the calculation door's fields
            self._rows = [(layer.ids[k], k, f["type"], f["active"], None, False, f["calc"])
                          for k, f in layer.fields.items()]
        elif query.startswith("SELECT f.field_key, f.data_type, f.constraints"):  # the form door's fields
            whole = "f.calc ->> 'op'" not in query
            self._rows = [(k, f["type"], None, None, False, None,
                           f["calc"] if whole else (f["calc"] or {}).get("op"))
                          for k, f in layer.fields.items() if f["active"]]
        elif query.startswith("SELECT EXISTS (SELECT 1 FROM platform.web_sources"):
            self._rows = [(False,)]  # an ordinary layer, kept up to date from nowhere
        elif query.startswith("UPDATE platform.layer_fields SET calc = "):
            self._conn.writes.append(("calc", params["calc"]))
            self._rows = [{"id": params["id"], "field_key": "x", "label": "X", "data_type": "text",
                           "required": False, "default_value": None, "sort_order": 0, "active": True,
                           "default_kind": "constant", "created_at": None, "updated_at": None}]
        elif query.startswith("UPDATE platform.layer_fields SET calc_rank"):
            self._conn.writes.append(("rank", params[2]))
        elif query.startswith("UPDATE platform.layers SET form_config"):
            self._conn.writes.append(("form", params["c"]))
        else:  # pragma: no cover - a query this test does not know is a test bug
            raise AssertionError(f"unexpected query: {query}")

    async def fetchone(self):
        return self._rows[0] if self._rows else None

    async def fetchall(self):
        return self._rows


class _FakeConn:
    def __init__(self, layer):
        self.layer = layer
        self.sql = []
        self.writes = []
        self.committed = False

    def cursor(self, row_factory=None):
        return _FakeCursor(self)

    async def commit(self):
        self.committed = True


def _put_calc(monkeypatch, layer, key, calc, mode="always"):
    """Call the calculation door for one field. Returns (reply or the HTTPException, conn)."""
    conn = _FakeConn(layer)

    async def allow(claims, user, lid):
        return True

    monkeypatch.setattr(layer_fields, "manage_allowed", allow)
    try:
        reply = asyncio.run(layer_fields.put_field_calc(
            LAYER, UUID(layer.ids[key]), layer_fields.CalcPut(calc=calc, mode=mode), conn=conn, claims={}, user=_USER))
    except HTTPException as exc:
        reply = exc
    return reply, conn


def _put_form(monkeypatch, layer, doc):
    """Call the form door. Returns (reply or the HTTPException, conn)."""
    conn = _FakeConn(layer)

    async def registered(c, lid):
        return None

    async def manage(claims, user, lid):
        return "owner"

    async def audit(cur, actor):
        return None

    monkeypatch.setattr(layer_forms, "_require_registered", registered)
    monkeypatch.setattr(layer_forms, "_require_manage", manage)
    monkeypatch.setattr(layer_forms, "_set_audit_context", audit)
    try:
        reply = asyncio.run(layer_forms.set_layer_form(LAYER, doc, conn=conn, claims={}, user=_USER))
    except HTTPException as exc:
        reply = exc
    return reply, conn


def _refused(reply) -> str:
    assert isinstance(reply, HTTPException), f"saved, not refused: {reply}"
    assert reply.status_code == 422
    assert isinstance(reply.detail, list) and all(isinstance(line, str) for line in reply.detail)
    return "\n".join(reply.detail)


def _saved(reply, conn):
    assert not isinstance(reply, HTTPException), getattr(reply, "detail", None)
    assert conn.committed and any(kind == "calc" for kind, _ in conn.writes)


WARD_RULE = {"version": 1, "fields": {
    "ward_note": {"visibleIf": {"field": "ward", "notEmpty": True}, "requiredIf": {"field": "ward", "notEmpty": True}},
}}
LABEL_RULE = {"version": 1, "fields": {"ward_note": {"requiredIf": {"field": "ward_label", "notEmpty": True}}}}


# --- the calculation door, the rule saved first ---------------------------------------------------------------


def test_rule_first_then_a_server_calculation_is_refused(monkeypatch):
    layer = _Layer({"ward": {}, "ward_note": {}}, form=WARD_RULE)
    reply, _ = _put_calc(monkeypatch, layer, "ward", NUMBER)
    text = _refused(reply)
    assert "'ward_note' is shown and required by 'ward'" in text
    assert "with this calculation 'ward' would be filled in by the server when the record is saved" in text
    assert "change the form so that 'ward_note' does not depend on 'ward'" in text


def test_nothing_is_written_when_refused(monkeypatch):
    layer = _Layer({"ward": {}, "ward_note": {}}, form=WARD_RULE)
    reply, conn = _put_calc(monkeypatch, layer, "ward", NUMBER)
    _refused(reply)
    assert conn.writes == [] and not conn.committed
    assert not any(q.startswith("UPDATE") for q in conn.sql)


def test_a_stamp_is_refused_the_same_way(monkeypatch):
    layer = _Layer({"status": {}, "closed_at": {"type": "datetime"}, "ward_note": {}},
                   form={"fields": {"ward_note": {"visibleIf": {"field": "closed_at", "notEmpty": True}}}})
    reply, _ = _put_calc(monkeypatch, layer, "closed_at", {"op": "stamp", "field": "status", "value": "done"})
    assert "'ward_note' is shown by 'closed_at'" in _refused(reply)


def test_rule_on_a_field_calculated_from_it_is_refused(monkeypatch):
    """The form's condition is on a copy; the field being saved is the one the copy reads."""
    layer = _Layer({"ward": {}, "ward_label": {"calc": {"op": "copy", "field": "ward"}}, "ward_note": {}},
                   form=LABEL_RULE)
    reply, conn = _put_calc(monkeypatch, layer, "ward", NUMBER)
    text = _refused(reply)
    assert "'ward_note' is required by 'ward_label'" in text
    assert "'ward_label', which is worked out from 'ward', would be filled in by the server" in text
    assert conn.writes == []


def test_rule_on_a_field_at_the_end_of_a_chain_is_refused(monkeypatch):
    layer = _Layer({"ward": {}, "ward_copy": {"calc": {"op": "copy", "field": "ward"}},
                    "ward_label": {"calc": {"op": "join", "fields": ["ward_copy", "street"]}}, "street": {},
                    "ward_note": {}}, form=LABEL_RULE)
    reply, _ = _put_calc(monkeypatch, layer, "ward", NUMBER)
    assert "'ward_note' is required by 'ward_label'" in _refused(reply)


@pytest.mark.parametrize("mode", ["always", "on_create"])
def test_a_calculation_reading_a_server_filled_field_is_refused(monkeypatch, mode):
    """The field being saved gets an ordinary copy, but of a value only the server works out. Made on every save or
    only when the record is made, the form cannot know it on a new record."""
    layer = _Layer({"ward": {"calc": NUMBER}, "ward_label": {}, "ward_note": {}}, form=LABEL_RULE)
    reply, _ = _put_calc(monkeypatch, layer, "ward_label", {"op": "copy", "field": "ward"}, mode=mode)
    text = _refused(reply)
    assert "'ward_note' is required by 'ward_label'" in text
    assert "with this calculation 'ward_label' would be filled in by the server" in text


def test_a_retired_field_that_reads_it_counts(monkeypatch):
    """A retired field keeps its calculation and would read the value again if restored."""
    layer = _Layer({"ward": {}, "ward_label": {"calc": {"op": "copy", "field": "ward"}, "active": False},
                    "ward_note": {}}, form=LABEL_RULE)
    reply, _ = _put_calc(monkeypatch, layer, "ward", NUMBER)
    assert "'ward_note' is required by 'ward_label'" in _refused(reply)


# --- the calculation door, what it must not stop ----------------------------------------------------------------


def test_a_server_calculation_is_saved_when_the_form_has_no_such_condition(monkeypatch):
    form = {"version": 1, "fields": {"ward_note": {"visibleIf": {"field": "street", "notEmpty": True}}},
            "inboxes": [{"id": "w", "name": "W", "where": [{"field": "ward", "notEmpty": True}]}]}
    for stored in (None, {"version": 1}, form):
        layer = _Layer({"ward": {}, "street": {}, "ward_note": {}}, form=stored)
        reply, conn = _put_calc(monkeypatch, layer, "ward", NUMBER)
        _saved(reply, conn)


def test_an_ordinary_calculation_is_saved_on_a_field_the_form_depends_on(monkeypatch):
    """A calculation over fields the form holds can be worked out in the form: the rule stays good."""
    layer = _Layer({"ward": {}, "street": {}, "ward_note": {}}, form=WARD_RULE)
    reply, conn = _put_calc(monkeypatch, layer, "ward", {"op": "copy", "field": "street"})
    _saved(reply, conn)


def test_clearing_a_calculation_is_never_refused(monkeypatch):
    layer = _Layer({"ward": {"calc": NUMBER}, "ward_label": {"calc": {"op": "copy", "field": "ward"}},
                    "ward_note": {}}, form={"fields": {**WARD_RULE["fields"], "street": LABEL_RULE["fields"]["ward_note"]}})
    for key in ("ward", "ward_label"):
        reply, conn = _put_calc(monkeypatch, layer, key, None)
        assert not isinstance(reply, HTTPException), getattr(reply, "detail", None)
        assert conn.committed and ("calc", None) in conn.writes


def test_a_form_out_of_date_in_other_ways_does_not_block(monkeypatch):
    """The stored form names a field that is gone, a code that is gone, and keys the form door would refuse today.
    None of that is this door's business."""
    stale = {"version": 7, "surprise": True,
             "groups": [{"title": "", "fields": ["gone", "gone"]}],
             "fields": {"gone": {"visibleIf": {"field": "also_gone", "eq": "x"}},
                        "ward_note": {"visibleIf": {"field": "ward_note", "eq": 3}, "readOnly": "yes"},
                        "street": None},
             "templates": [{"id": "Bad Id", "name": "", "defaults": {"gone": 1}}]}
    layer = _Layer({"ward": {}, "street": {}, "ward_note": {}}, form=stale)
    reply, conn = _put_calc(monkeypatch, layer, "ward", NUMBER)
    _saved(reply, conn)


def test_a_calculation_that_changes_nothing_for_the_form_is_saved(monkeypatch):
    """The stored form already depends on a field the server fills in (saved before this was checked). Saving a
    calculation that does not add to that is not refused for it: the sentence would not be true of this save."""
    layer = _Layer({"ward": {"calc": NUMBER}, "ward_note": {}, "street": {}, "street_copy": {}}, form=WARD_RULE)
    reply, conn = _put_calc(monkeypatch, layer, "street_copy", {"op": "copy", "field": "street"})
    _saved(reply, conn)
    reply, conn = _put_calc(monkeypatch, layer, "ward", {**NUMBER, "prefix": "X-"})
    _saved(reply, conn)


def test_the_calculation_door_holds_the_layer_before_it_reads(monkeypatch):
    """The form is read with the layer's row held, before the fields are read, so a form save and a calculation
    save made at the same moment are checked one after the other, each seeing what the other stored."""
    layer = _Layer({"ward": {}, "ward_note": {}}, form=None)
    reply, conn = _put_calc(monkeypatch, layer, "ward", NUMBER)
    _saved(reply, conn)
    hold = next(i for i, q in enumerate(conn.sql) if "form_config" in q and "FOR NO KEY UPDATE" in q)
    fields = next(i for i, q in enumerate(conn.sql) if q.startswith("SELECT id::text, field_key"))
    write = next(i for i, q in enumerate(conn.sql) if q.startswith("UPDATE"))
    assert hold < fields < write


def test_a_layer_removed_before_the_hold_is_not_found(monkeypatch):
    layer = _Layer({"ward": {}, "ward_note": {}})
    layer.gone = True
    reply, conn = _put_calc(monkeypatch, layer, "ward", NUMBER)
    assert isinstance(reply, HTTPException) and reply.status_code == 404
    assert conn.writes == []


# --- the form door ----------------------------------------------------------------------------------------------


def test_form_door_refuses_a_field_the_server_fills(monkeypatch):
    layer = _Layer({"ward": {"calc": NUMBER}, "ward_note": {}})
    reply, conn = _put_form(monkeypatch, layer, WARD_RULE)
    assert isinstance(reply, HTTPException) and reply.status_code == 400
    assert "'ward' is filled in by the server" in "\n".join(reply.detail)
    assert conn.writes == []


def test_form_door_refuses_a_field_calculated_from_a_server_one(monkeypatch):
    layer = _Layer({"ward": {"calc": NUMBER}, "ward_copy": {"calc": {"op": "copy", "field": "ward"}},
                    "ward_label": {"calc": {"op": "join", "fields": ["ward_copy", "street"]}}, "street": {},
                    "ward_note": {}})
    reply, conn = _put_form(monkeypatch, layer, LABEL_RULE)
    assert isinstance(reply, HTTPException), f"saved, not refused: {reply}"
    assert reply.status_code == 400
    text = "\n".join(reply.detail)
    assert "fields.ward_note.requiredIf: 'ward_label' is calculated from a value the server fills in" in text
    assert conn.writes == []


def test_form_door_accepts_a_field_calculated_from_fields_the_form_holds(monkeypatch):
    layer = _Layer({"ward": {}, "ward_label": {"calc": {"op": "copy", "field": "ward"}}, "ward_note": {}})
    reply, conn = _put_form(monkeypatch, layer, LABEL_RULE)
    assert not isinstance(reply, HTTPException), getattr(reply, "detail", None)
    assert conn.committed and [kind for kind, _ in conn.writes] == ["form"]


def test_the_form_door_holds_the_layer_before_it_reads(monkeypatch):
    layer = _Layer({"ward": {}, "ward_note": {}})
    reply, conn = _put_form(monkeypatch, layer, WARD_RULE)
    assert not isinstance(reply, HTTPException), getattr(reply, "detail", None)
    hold = next(i for i, q in enumerate(conn.sql) if "FROM platform.layers" in q and "FOR NO KEY UPDATE" in q)
    fields = next(i for i, q in enumerate(conn.sql) if q.startswith("SELECT f.field_key"))
    write = next(i for i, q in enumerate(conn.sql) if q.startswith("UPDATE platform.layers"))
    assert hold < fields < write
