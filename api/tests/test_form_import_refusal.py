"""Making a layer from an XLSForm: what the door answers when the database refuses at commit.

The converter is meant to report every value the database would refuse, so the preview and the commit agree. If one
gets past it, the door removes what it made and answers 422 with a sentence; an error that is not the database judging
the form's values is raised as it is. No database is used here: the connection and the layer-making helpers are
stand-ins that record what was asked of them.
"""
from __future__ import annotations

import asyncio
import base64
import uuid

import pytest
from fastapi import HTTPException
from psycopg import errors as pg_errors

from app.form_config import FormConfigError
from app.routers import form_import
from app.xlsform.convert import convert
from tests.xlsx_fixture import SURVEY_HEAD, make_xlsx, survey_row as r


class _Cursor:
    def __init__(self, conn: "_Conn") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_Cursor":
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    async def execute(self, query, params=None) -> None:
        text = str(query)
        self.conn.statements.append(text)
        if self.conn.fail_on in text and self.conn.failure is not None:
            failure, self.conn.failure = self.conn.failure, None
            raise failure

    async def fetchone(self):
        return ("00000000-0000-0000-0000-0000000000aa",)


class _Conn:
    def __init__(self, fail_on: str, failure: Exception | None) -> None:
        self.fail_on, self.failure = fail_on, failure
        self.statements: list[str] = []
        self.rollbacks = self.commits = 0

    def cursor(self, **_kw) -> _Cursor:
        return _Cursor(self)

    async def rollback(self) -> None:
        self.rollbacks += 1

    async def commit(self) -> None:
        self.commits += 1


class _User:
    id = uuid.UUID("00000000-0000-0000-0000-000000000001")


FORM = make_xlsx({"survey": [SURVEY_HEAD, r("geopoint", "loc"), r("select_one l", "q"),
                             r("begin repeat", "visits", "Visits"), r("text", "note"), r("end repeat", "")],
                  "choices": [["list_name", "name", "label"], ["l", "x", "X"]]})


def _run(monkeypatch, fail_on: str, failure: Exception | None, commit: bool = True, gone: bool = True):
    made: list[str] = []
    dropped: list[str] = []

    async def _spatial(conn, title, *_a):
        made.append("tal_00000001")
        return {"layer_id": "tal_00000001"}

    async def _table(conn, title, *_a):
        made.append(f"tal_0000000{len(made) + 1}")
        return {"layer_id": made[-1]}

    async def _take_away(conn, layer_ids, actor, client):
        dropped.extend(layer_ids)
        return gone

    async def _nothing(*_a, **_kw):
        return None

    monkeypatch.setattr(form_import, "_create_spatial_layer", _spatial)
    monkeypatch.setattr(form_import, "_create_hosted_table", _table)
    monkeypatch.setattr(form_import, "take_away", _take_away)
    monkeypatch.setattr(form_import, "_set_audit_context", _nothing)
    monkeypatch.setattr(form_import, "_finish_form", _nothing)
    conn = _Conn(fail_on, failure)
    payload = form_import.XlsformImport(file_base64=base64.b64encode(FORM).decode(), commit=commit)
    try:
        out = asyncio.run(form_import.import_xlsform(payload, conn=conn, user=_User()))
    except Exception as exc:  # noqa: BLE001 — the test looks at what was raised
        out = exc
    return out, conn, made, dropped


def test_the_stand_ins_let_a_good_form_through(monkeypatch):
    out, conn, made, dropped = _run(monkeypatch, "nothing fails", None)
    assert out["committed"] is True and out["layerId"] == "tal_00000001" and out["tableIds"] == ["tal_00000002"]
    assert dropped == [] and conn.commits == 1
    assert any("INSERT INTO platform.domain_values" in q for q in conn.statements)


@pytest.mark.parametrize("fail_on, failure", [
    ("INSERT INTO platform.domain_values", pg_errors.CheckViolation(
        'new row for relation "domain_values" violates check constraint "domain_values_code_format"')),
    ("INSERT INTO platform.layer_fields", pg_errors.InvalidTextRepresentation(
        "invalid input syntax for type json")),
    ("INSERT INTO platform.layer_fields", pg_errors.NotNullViolation("null value in column")),
    ("INSERT INTO platform.layer_relates", pg_errors.StringDataRightTruncation("value too long")),
], ids=["a check", "a value that is not JSON", "a missing value", "a value too long"])
def test_a_refusal_by_the_database_at_commit_is_a_422_with_a_sentence_after_the_clean_up(monkeypatch, fail_on, failure):
    out, conn, made, dropped = _run(monkeypatch, fail_on, failure)
    assert isinstance(out, HTTPException), repr(out)
    assert out.status_code == 422
    assert "could not store" in out.detail and "Nothing was made." in out.detail
    assert "domain_values" not in out.detail and "json" not in out.detail          # the database's words stay in the log
    assert made == ["tal_00000001", "tal_00000002"] and dropped == made               # everything made was removed
    assert conn.rollbacks >= 1
    # a pick list that had been made by then is removed too
    lists_made = fail_on != "INSERT INTO platform.domain_values"
    assert any("DELETE FROM platform.domains" in q for q in conn.statements) == lists_made


@pytest.mark.parametrize("failure, status, said", [
    (pg_errors.CheckViolation("refused"), 422, "could not store"),
    (FormConfigError(["a rule"]), 422, "could not be set up as read"),
    (HTTPException(409, "a pick list named 'q' already exists"), 409, "already exists"),
])
def test_layers_that_could_not_be_taken_away_again_are_named(monkeypatch, failure, status, said):
    out, _, made, _ = _run(monkeypatch, "INSERT INTO platform.layer_fields", failure, gone=False)
    assert out.status_code == status and said in out.detail and len(made) == 2
    assert "othing was made" not in out.detail
    assert '. Empty layers named "Imported form", "Imported form: Visits" were made' in out.detail
    assert "delete them from the Catalog." in out.detail


@pytest.mark.parametrize("failure", [
    pg_errors.OperationalError("the connection is gone"),
    pg_errors.InsufficientPrivilege("permission denied"),
    pg_errors.QueryCanceled("canceling statement due to statement timeout"),
    RuntimeError("a fault in the code"),
], ids=["a lost connection", "a missing grant", "a timeout", "a fault in the code"])
def test_an_error_that_is_not_the_database_judging_the_form_is_raised_as_it_is(monkeypatch, failure):
    out, conn, made, dropped = _run(monkeypatch, "INSERT INTO platform.layer_fields", failure)
    assert out is failure
    assert dropped == made == ["tal_00000001", "tal_00000002"]                        # the clean-up still ran


def test_a_preview_makes_nothing(monkeypatch):
    out, conn, made, dropped = _run(monkeypatch, "INSERT", pg_errors.CheckViolation("never reached"), commit=False)
    assert out["committed"] is False and made == [] and dropped == []
    assert not any("INSERT" in q for q in conn.statements)


# --- the patterns a preview asks the database about ----------------------------------------------------------------

def _plan_with_patterns(patterns: list[str]):
    """A plan of several forms whose text fields carry these patterns, one a field."""
    rows = [(1, ["type", "name", "constraint"]), (2, ["geopoint", "loc", ""])]
    for i, pattern in enumerate(patterns):
        if i and i % 150 == 0:
            rows.append((len(rows) + 1, ["begin repeat", f"r{i}", ""]))
        rows.append((len(rows) + 1, ["text", f"t{i}", f"regex(., '^{pattern}$')"]))
    plan = convert({"survey": rows})
    fields = [f for form in [plan.layer, *plan.tables] for f in form.fields if not f.system]
    assert len(fields) == len(patterns) and all(f.constraints and f.constraints["pattern"] for f in fields)
    return plan, fields


def _asked(monkeypatch, refuse: str = "") -> list[str]:
    asked: list[str] = []

    async def _check(conn, pattern):
        asked.append(pattern)
        if refuse and refuse in pattern:
            raise HTTPException(status_code=422, detail="not a pattern the database can run")

    monkeypatch.setattr(form_import, "_assert_pg_pattern", _check)
    return asked


def test_a_pattern_is_asked_about_once_however_many_fields_carry_it(monkeypatch):
    """Each question to the database is three statements on the request's connection; 300 fields with one of three
    patterns were 900."""
    asked = _asked(monkeypatch, refuse="[x]")
    plan, fields = _plan_with_patterns([["[0-9]{5}", "[A-Z]{2}", "[x]"][i % 3] for i in range(300)])
    asyncio.run(form_import._check_patterns(None, plan))
    assert len(asked) == 3 and len(set(asked)) == 3
    kept = [f for f in fields if f.constraints]
    assert len(kept) == 200 and all("[x]" not in f.constraints["pattern"] for f in kept)
    dropped = [e for e in plan.entries if e.outcome == "not_converted"]
    assert len(dropped) == 100 and {e.code for e in dropped} == {"constraint"}


def test_no_more_than_a_cap_of_different_patterns_is_asked_about(monkeypatch):
    asked = _asked(monkeypatch)
    plan, fields = _plan_with_patterns([f"[0-9]{{{i + 1}}}" for i in range(260)] + ["[0-9]{7}"])
    asyncio.run(form_import._check_patterns(None, plan))
    assert len(asked) == 200
    assert [bool(f.constraints) for f in fields] == [True] * 200 + [False] * 60 + [True]    # the last: asked before
    past = [e for e in plan.entries if e.outcome == "not_converted"]
    assert len(past) == 60 and {e.code for e in past} == {"pattern_many"}
    assert "200" in past[0].as_dict()["reason"] and form_import.MAX_PATTERNS_ASKED == 200
