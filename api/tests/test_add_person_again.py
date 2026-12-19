"""A person who was removed can be added again, and an adding that fails leaves nothing behind.

Someone whose work is in the history keeps a row after they are removed, and the row keeps their
username. Adding them again used to fail on it after the new sign-in account had been made, and that
account then held the username and email against every further try, seen by nobody on the Users page.

The identity and authorization services are stood in for. The first half needs no database; the second
runs the same door against a real one, inside a transaction that is rolled back, and skips without one
(or on one without V130). Override the DSN with TEST_DATABASE_URL.
"""
from __future__ import annotations

import asyncio
import os
import uuid

import httpx
import psycopg
import pytest
from fastapi import HTTPException
from psycopg import errors as pg_errors

from app import keycloak_admin
from app.routers import users

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")


class Identity:
    """The sign-in service, who has an account, and the permission service, who is a member of what."""

    def __init__(self, monkeypatch, password_fails=False, role_fails=False, write_fails=None, away_for=0):
        self.accounts: dict[str, str] = {}
        self.roles: dict[str, str] = {}
        self.members: set[tuple[str, str, str]] = set()
        self.password_fails, self.role_fails, self.write_fails = password_fails, role_fails, write_fails
        self.away_for = away_for    # how many times it fails to take an account away, before it is back
        self.paused: list[float] = []
        for name in ("create_user", "set_user_temp_password", "delete_user", "assign_realm_role"):
            monkeypatch.setattr(users.keycloak_admin, name, getattr(self, name))
        monkeypatch.setattr(users, "_openfga_write", self.write)
        monkeypatch.setattr(users, "_openfga_delete", self.unwrite)

        async def sleep(seconds):
            self.paused.append(seconds)
        monkeypatch.setattr(asyncio, "sleep", sleep)

    async def write(self, tuples):
        if self.write_fails != "refused":
            self.members |= set(tuples)
        if self.write_fails:        # refused, or done and its answer lost
            raise HTTPException(503, "authorization service unavailable")

    async def unwrite(self, tuples):
        self.members -= set(tuples)

    async def create_user(self, username, email, display_name):
        if username in self.accounts.values():
            raise HTTPException(409, "a user with that username or email already exists")
        sub = str(uuid.uuid4())
        self.accounts[sub] = username
        return sub

    async def set_user_temp_password(self, sub, password):
        if self.password_fails:
            raise HTTPException(502, "identity provider admin call failed")

    async def delete_user(self, sub):
        if self.away_for:
            self.away_for -= 1
            raise HTTPException(502, "identity provider unreachable")
        self.roles.pop(sub, None)
        return self.accounts.pop(sub, None) is not None

    async def assign_realm_role(self, sub, role):
        if self.role_fails:
            raise HTTPException(502, "identity provider admin call failed")
        self.roles[sub] = role


class Rows:
    """A database that says whether the name is on the roster, and may refuse the insert."""

    def __init__(self, on_the_roster=False, insert_fails=None):
        self.on_the_roster, self.insert_fails, self.asked = on_the_roster, insert_fails, []

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, q, params=None):
        self.asked.append(q)
        if q.startswith("INSERT") and self.insert_fails:
            raise self.insert_fails

    async def fetchone(self):
        return (1,) if self.on_the_roster else None

    async def commit(self):
        self.asked.append("COMMIT")

    async def rollback(self):
        self.asked.append("ROLLBACK")
        if isinstance(self.insert_fails, pg_errors.OperationalError):
            raise self.insert_fails  # the connection itself is what was lost


def _add(conn, username="jsmith"):
    return users._provision_human(conn, username, "j@example.org", "J Smith", "talus-viewer", [])


def test_a_name_on_the_roster_is_refused_before_any_account_is_made(monkeypatch):
    who, conn = Identity(monkeypatch), Rows(on_the_roster=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(_add(conn))
    assert e.value.status_code == 409 and who.accounts == {} and "removed_at IS NULL" in conn.asked[0]


@pytest.mark.parametrize("password_fails,insert_fails,status", [
    (True, None, 502),                                              # the first password could not be set
    (False, pg_errors.UniqueViolation("taken meanwhile"), 409),     # two administrators, the same name, at once
])
def test_an_adding_that_fails_takes_its_account_away_again(monkeypatch, password_fails, insert_fails, status):
    who = Identity(monkeypatch, password_fails)
    with pytest.raises(HTTPException) as e:
        asyncio.run(_add(Rows(insert_fails=insert_fails)))
    assert e.value.status_code == status and who.accounts == {}


@pytest.mark.parametrize("fails,status", [
    ({"role_fails": True}, 502),
    ({"write_fails": "refused"}, 503),
    ({"write_fails": "answer lost"}, 503),
])
def test_a_failure_after_the_account_is_made_leaves_nobody_and_a_second_try_works(monkeypatch, fails, status):
    """Half added, they would look ordinary on the Users page and find nothing that is shared with everybody."""
    who, conn = Identity(monkeypatch, **fails), Rows()
    with pytest.raises(HTTPException) as e:
        asyncio.run(_add(conn))
    assert e.value.status_code == status
    assert who.accounts == {} and who.members == set() and not any(q.startswith("INSERT") for q in conn.asked)
    who.role_fails = who.write_fails = False
    sub, _ = asyncio.run(_add(conn))
    assert who.accounts == {sub: "jsmith"} and who.roles == {sub: "talus-viewer"}
    assert who.members == {(f"user:{sub}", "member", users._ORG_OBJECT)}


def test_a_row_that_fails_takes_the_memberships_back_too(monkeypatch):
    who = Identity(monkeypatch)
    with pytest.raises(HTTPException):
        asyncio.run(_add(Rows(insert_fails=pg_errors.UniqueViolation("taken meanwhile"))))
    assert who.accounts == {} and who.members == set()


def test_the_row_is_the_last_thing_written(monkeypatch):
    """The row is what lets them in and what the Users page lists."""
    who = Identity(monkeypatch)

    class Looking(Rows):
        async def execute(self, q, params=None):
            if q.startswith("INSERT"):
                assert list(who.roles.values()) == ["talus-viewer"] and len(who.members) == 1
            await super().execute(q, params)
    conn = Looking()
    asyncio.run(_add(conn))
    assert [q.split()[0] for q in conn.asked] == ["SELECT", "INSERT", "COMMIT"]


def test_the_account_is_taken_back_once_the_sign_in_service_is_there_again(monkeypatch):
    who = Identity(monkeypatch, password_fails=True, away_for=2)
    with pytest.raises(HTTPException) as e:
        asyncio.run(_add(Rows()))
    assert (e.value.status_code, e.value.detail) == (502, "identity provider admin call failed")
    assert who.accounts == {} and 0 < sum(who.paused) < 10


@pytest.mark.parametrize("insert_fails", [None, pg_errors.UniqueViolation("taken"), pg_errors.OperationalError("gone")])
def test_an_account_that_stays_behind_is_said_to_and_what_to_do(monkeypatch, insert_fails):
    who = Identity(monkeypatch, password_fails=insert_fails is None, away_for=99)
    with pytest.raises(HTTPException) as e:
        asyncio.run(_add(Rows(insert_fails=insert_fails)))
    # not a 409: the import would then list them as already there
    assert e.value.status_code == 502 and list(who.accounts.values()) == ["jsmith"]
    for words in ('"jsmith" was not added', "left behind", "Nobody can use it", "Delete it in the Keycloak admin console"):
        assert words in e.value.detail


def test_a_lost_answer_to_making_the_account_says_it_may_be_there(monkeypatch):
    monkeypatch.setattr(keycloak_admin.settings, "keycloak_provisioner_client_secret", "not-a-secret")
    asked = []

    async def post(self, url, **k):
        return httpx.Response(200, json={"access_token": "t"}, request=httpx.Request("POST", url))

    async def request(self, method, url, **k):
        asked.append((method, url.rsplit("/", 1)[-1]))
        raise httpx.ReadTimeout("no answer")
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    with pytest.raises(HTTPException) as e:
        asyncio.run(keycloak_admin.create_user("jsmith", "j@example.org", "J Smith"))
    assert e.value.status_code == 502 and asked == [("POST", "users")]      # nothing is looked up or deleted by name
    assert '"jsmith" was not added' in e.value.detail and "may have made the account" in e.value.detail
    # another administrator may have added them meanwhile: that account is a good one
    assert 'and "jsmith" is not on the Users page, delete the account' in e.value.detail


def test_a_fault_of_the_database_is_still_raised_as_it_was(monkeypatch):
    who = Identity(monkeypatch)
    with pytest.raises(pg_errors.OperationalError):
        asyncio.run(_add(Rows(insert_fails=pg_errors.OperationalError("gone"))))
    assert who.accounts == {}


class _Held:
    """The real connection, its commits held back so that the rollback at the end takes everything away."""

    def __init__(self, conn):
        self._conn = conn

    def cursor(self, *a, **k):
        return self._conn.cursor(*a, **k)

    async def commit(self):
        return None

    async def rollback(self):
        raise AssertionError("the door rolled back")


def test_a_removed_person_is_added_again_under_the_same_name(monkeypatch):
    async def go():
        try:
            conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except psycopg.OperationalError:
            pytest.skip("no database")
        try:
            row = await (await conn.execute("SELECT to_regclass('platform.users_username_live_key')")).fetchone()
            if row[0] is None:
                pytest.skip("this database is without V130")
            name, old = f"zz-again-{uuid.uuid4().hex[:8]}", uuid.uuid4()
            await conn.execute("INSERT INTO platform.users (id, username, email, display_name, disabled_at, removed_at) "
                               "VALUES (%s, %s, 'j@example.org', 'J Smith', now(), now())", (old, name))
            sub, password = await _add(_Held(conn), name)
            assert password and sub != str(old)
            rows = await (await conn.execute("SELECT id::text, removed_at IS NULL FROM platform.users WHERE username = %s",
                                             (name,))).fetchall()
            assert sorted(rows) == sorted([(str(old), False), (sub, True)])     # the history keeps its own row
            with pytest.raises(HTTPException) as e:                             # and the name is taken again
                await _add(_Held(conn), name)
            assert e.value.status_code == 409
        finally:
            await conn.rollback()
            await conn.close()
    Identity(monkeypatch)
    asyncio.run(go())
