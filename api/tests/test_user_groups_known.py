"""The Users list says when a person's groups could not be read.

A read that fails leaves the person's groups empty, which looks like somebody in no groups. Setting groups
replaces them all, so a page that took the one for the other removed a person from every group but the one
ticked. `groups_known` tells the two apart. The services and the database are stood in for.
"""
from __future__ import annotations

import asyncio
import uuid

from fastapi import HTTPException

from app.routers import reports, users

READ, UNREAD, NONE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


class _Cursor:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, sql, _params=None):
        self.sql = sql

    async def fetchall(self):
        if "FROM platform.users" in self.sql:
            return [(u, n, f"{n}@example.org", n, None, None, None) for u, n in ((READ, "read"), (UNREAD, "unread"), (NONE, "none"))]
        return [("parks", "Parks")]


class _Conn:
    def cursor(self):
        return _Cursor()


def _stand_in(monkeypatch):
    async def groups(uid):
        if uid == UNREAD:
            raise HTTPException(status_code=503, detail="authorization service unavailable")
        return ["parks"] if uid == READ else []

    async def nobody(*_a, **_k):
        return set()

    monkeypatch.setattr(users, "_openfga_read_user_groups", groups)
    monkeypatch.setattr(users.keycloak_admin, "subs_with_realm_role", nobody)
    monkeypatch.setattr(users.keycloak_admin, "all_user_subs", nobody)


def test_groups_that_could_not_be_read_are_marked_and_the_list_still_comes(monkeypatch):
    _stand_in(monkeypatch)
    rows = {r.display_name: r for r in asyncio.run(users.gather_human_users(_Conn()))}
    assert [g.group_id for g in rows["read"].groups] == ["parks"] and rows["read"].groups_known is True
    assert rows["unread"].groups == [] and rows["unread"].groups_known is False
    assert rows["none"].groups == [] and rows["none"].groups_known is True


def test_the_member_report_carries_the_same_mark(monkeypatch):
    _stand_in(monkeypatch)
    report = asyncio.run(reports.member_report(format="json", conn=_Conn(), _admin=None))
    assert {r.display_name: r.groups_known for r in report.rows} == {"read": True, "unread": False, "none": True}
