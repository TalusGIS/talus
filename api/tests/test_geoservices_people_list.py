"""A pick list served by the ArcGIS layer document leaves out sign-in names for an anonymous caller.

A task layer's "assigned to" list holds every person in the organization. Shared with the public, the layer
document must not hand that roster to anyone who asks; a signed-in caller sees the list whole. The stand-in
connection below answers the two reads `_custom_domain_doc` makes and applies the query's own rule (leave out a
code that is someone's sign-in name, compared without case, when the caller is anonymous), so the test fails if
the flag is not passed, not used, or passed the wrong way round. The anonymous leg of inv70 shows it on a stack.
"""
import asyncio

import pytest

from app.routers import geoservices

USERNAMES = {"jsmith", "akumar"}
VALUES = [("jsmith", "Jane Smith"), ("AKumar", "Arun Kumar"), ("crew-a", "Crew A")]


class _Cur:
    def __init__(self):
        self.rows = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, sql, params):
        text = " ".join(str(sql).split())
        if text.startswith("SELECT name FROM platform.domains"):
            self.rows = [("Task people (tal_0a1b2c3d)",)]
        elif text.startswith("SELECT code, label FROM platform.domain_values"):
            assert "platform.users" in text and "lower(u.username) = lower(dv.code)" in text
            _domain, anon = params
            self.rows = [(c, lbl) for c, lbl in VALUES if not (anon and c.lower() in USERNAMES)]
        else:
            raise AssertionError("a read the stand-in does not know: " + text[:80])

    async def fetchone(self):
        return self.rows[0] if self.rows else None

    async def fetchall(self):
        return self.rows


class _Conn:
    def cursor(self):
        return _Cur()


@pytest.mark.parametrize("is_anon, codes", [
    (True, ["crew-a"]),                                   # sign-in names left out, in any case
    (False, ["jsmith", "AKumar", "crew-a"]),              # a signed-in caller sees the list whole
])
def test_a_pick_list_leaves_out_sign_in_names_for_an_anonymous_caller(is_anon, codes):
    doc = asyncio.run(geoservices._custom_domain_doc(_Conn(), "00000000-0000-0000-0000-000000000001", is_anon=is_anon))
    assert doc["type"] == "codedValue" and doc["name"] == "Task people (tal_0a1b2c3d)"
    assert [v["code"] for v in doc["codedValues"]] == codes


def test_the_field_document_passes_whether_the_caller_is_anonymous(monkeypatch):
    seen = []

    async def domain_doc(conn, domain_id, *, is_anon=False):
        seen.append(is_anon)
        return None

    async def columns(conn, layer_id):
        return {}

    async def field_rows(conn, layer_id):
        return [{"key": "assigned_to", "label": "Assigned to", "dtype": "coded", "subtype": None, "required": False,
                 "constraints": {}, "domain_id": "00000000-0000-0000-0000-000000000001", "calc_mode": None}]

    monkeypatch.setattr(geoservices, "_custom_domain_doc", domain_doc)
    monkeypatch.setattr(geoservices, "_columns", columns)
    monkeypatch.setattr(geoservices, "_custom_field_rows", field_rows)
    for anon in (True, False):
        try:
            asyncio.run(geoservices._esri_fields(_Conn(), "tal_0a1b2c3d", is_anon=anon))
        except Exception:  # noqa: BLE001 — only the flag handed to the pick-list read is under test here
            pass
    assert seen == [True, False]
