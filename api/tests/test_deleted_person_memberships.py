"""Deleting a person takes their memberships out of the authorization store.

Adding a person writes that they belong to the organization, and to any groups chosen. Deleting them
used to leave both. Nobody could use what was left, since a deleted person has no account and no row, but
a group went on listing and counting them.

What this holds, for the outright delete and for the removal that keeps the row for its history:

- the organization line and every group line of that person go, and nobody else's;
- they go after the sign-in account and the person's stored database connections, and before the row, so
  that a failure keeps no credential waiting and leaves something a second try can finish;
- the door says 503, and touches no row, when the authorization service cannot be asked;
- a delete that is refused takes nothing away.

The services and the database are stood in for; no server is needed.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from psycopg import errors as pg_errors

from app.models.user import User
from app.routers import users

LEAVER, COLLEAGUE = str(uuid.uuid4()), str(uuid.uuid4())
ADMIN = User(id=uuid.uuid4(), username="admin", email="admin@example.org", display_name="Admin")
_SINCE = datetime(2026, 1, 2, tzinfo=timezone.utc)


def _lines(person: str, *groups: str) -> set[tuple[str, str, str]]:
    return {(f"user:{person}", "member", users._ORG_OBJECT)} | {
        (f"user:{person}", "member", f"group:{g}") for g in groups
    }


class _World:
    """The sign-in service, the authorization store and the database, and the order they were used in."""

    def __init__(self, monkeypatch, *, disabled=True, maps=0, history=False):
        self.did: list[str] = []
        self.disabled, self.maps, self.history = disabled, maps, history
        self.account = True
        self.store = _lines(LEAVER, "parks", "open_data") | _lines(COLLEAGUE, "parks")
        self.read_fails = self.delete_fails = False

        async def no_admins(_role, strict=False):
            return set()

        async def no_layers(_user, _relation, _kind):
            return []

        async def nothing(*_a, **_k):
            return None

        monkeypatch.setattr(users.keycloak_admin, "delete_user", self.delete_account)
        monkeypatch.setattr(users.keycloak_admin, "subs_with_realm_role", no_admins)
        monkeypatch.setattr(users, "_openfga_list_objects", no_layers)
        monkeypatch.setattr(users, "_openfga_read_user_groups", self.groups_of)
        monkeypatch.setattr(users, "_openfga_delete", self.delete_lines)
        monkeypatch.setattr(users.sql_pulls, "purge_owner_connections", self.purge)
        monkeypatch.setattr(users.admin_audit, "record", nothing)

    async def delete_account(self, sub):
        self.did.append("account")
        had, self.account = self.account, False
        return had

    async def purge(self, *_a, **_k):
        self.did.append("connections")

    async def groups_of(self, user_id):
        if self.read_fails:
            raise HTTPException(503, "authorization service unavailable")
        return [o[len("group:"):] for u, _r, o in self.store if u == f"user:{user_id}" and o.startswith("group:")]

    async def delete_lines(self, lines):
        if self.delete_fails:
            raise HTTPException(503, "authorization service unavailable")
        self.did.append("lines")
        self.store -= set(lines)

    # -- the database --

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, q, params=None):
        self.answer, self.rows = None, []
        if q.startswith("DELETE FROM platform.users"):
            if self.history:
                raise pg_errors.ForeignKeyViolation("still referred to")
            self.did.append("row deleted")
        elif q.startswith("UPDATE platform.users SET removed_at"):
            self.did.append("row removed")
        elif "platform.web_maps" in q:
            self.rows = [("a-map",)] * self.maps
        elif "SELECT disabled_at, COALESCE" in q:
            self.answer = (_SINCE if self.disabled else None, "Pat Example")

    async def fetchone(self):
        return self.answer

    async def fetchall(self):
        return self.rows

    async def commit(self):
        return None

    async def rollback(self):
        return None


@pytest.fixture
def world(monkeypatch):
    async def is_a_person(_conn, _user_id):
        return "Pat Example"
    monkeypatch.setattr(users, "_require_human", is_a_person)
    return lambda **how: _World(monkeypatch, **how)


def _delete(w):
    return asyncio.run(users.delete_user(conn=w, _admin=ADMIN, user_id=LEAVER))


@pytest.mark.parametrize("history,outcome,row", [(False, "deleted", "row deleted"), (True, "removed", "row removed")])
def test_the_leavers_lines_go_and_nobody_elses(world, history, outcome, row):
    w = world(history=history)
    assert _delete(w).outcome == outcome
    assert w.store == _lines(COLLEAGUE, "parks")
    assert w.did == ["account", "connections", "lines", row]


def test_somebody_in_no_group_loses_the_organization_line(world):
    w = world()
    w.store = _lines(LEAVER) | _lines(COLLEAGUE)
    _delete(w)
    assert w.store == _lines(COLLEAGUE)


@pytest.mark.parametrize("which", ["read_fails", "delete_fails"])
def test_with_the_authorization_service_away_the_row_stays_and_a_second_try_finishes(world, which):
    w = world()
    setattr(w, which, True)
    with pytest.raises(HTTPException) as e:
        _delete(w)
    assert e.value.status_code == 503 and w.did == ["account", "connections"], "a row that is gone could not be tried again"
    setattr(w, which, False)
    result = _delete(w)
    assert (result.outcome, result.identity_deleted) == ("deleted", False)
    assert w.store == _lines(COLLEAGUE, "parks")


@pytest.mark.parametrize("how", [{"disabled": False}, {"maps": 1}])
def test_a_refused_delete_takes_nothing_away(world, how):
    w = world(**how)
    before = set(w.store)
    with pytest.raises(HTTPException) as e:
        _delete(w)
    assert e.value.status_code == 409 and w.store == before and w.did == []
