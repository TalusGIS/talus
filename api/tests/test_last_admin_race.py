"""Two administrators acting on each other at the same moment never leave none.

Each request counts the administrators before the other has changed anything, so without a lock both
pass. The first cases use a stand-in for the database; the last runs two real requests side by side. It
saves two accounts and takes them away again, so it runs only on a throwaway database:

    TEST_DATABASE_URL=postgresql://... TEST_DATABASE_DISPOSABLE=1 python -m pytest tests/test_last_admin_race.py -rs
"""
import asyncio
import os
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import HTTPException

from app import keycloak_admin
from app.routers import users

A, B, VIEWER = (str(uuid.uuid4()) for _ in range(3))


class _Conn:
    """Answers the two questions of the check: the lock, and who is active."""

    def __init__(self, *, lock=True, active=(A, B, VIEWER)):
        self.lock, self.active, self.asked = lock, active, []

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, query, params=None):
        self.asked.append("lock" if "advisory" in query else "active")

    async def fetchone(self):
        return (self.lock,)

    async def fetchall(self):
        return [(i,) for i in self.active]


def _admins(monkeypatch, *answers):
    """Each read of the administrators gives the next answer, the last one again after that."""
    left = [set(a) for a in answers]

    async def read(role, *, strict):
        assert role == "talus-admin" and strict is True
        return left.pop(0) if len(left) > 1 else left[0]
    monkeypatch.setattr(keycloak_admin, "subs_with_realm_role", read)


def _check(conn, target):
    try:
        asyncio.run(users._assert_not_last_admin(conn, target))
        return "ok"
    except HTTPException as exc:
        return exc.status_code, exc.detail


def test_whoever_comes_second_is_told_to_try_again(monkeypatch):
    _admins(monkeypatch, {A, B})
    status, said = _check(_Conn(lock=False), A)
    assert status == 409 and "try again" in said


def test_the_administrators_are_counted_again_under_the_lock(monkeypatch):
    _admins(monkeypatch, {A, B}, {A})  # the other was demoted between the first look and the lock
    status, said = _check(_Conn(), A)
    assert status == 409 and "last remaining administrator" in said


def test_someone_who_is_no_administrator_never_waits_for_this(monkeypatch):
    _admins(monkeypatch, {A, B})
    conn = _Conn(lock=False)
    assert _check(conn, VIEWER) == "ok" and conn.asked == []


def test_one_of_two_may_still_go(monkeypatch):
    _admins(monkeypatch, {A, B})
    assert _check(_Conn(), A) == "ok"
    assert _check(_Conn(active=(A, VIEWER)), A)[0] == 409  # B is disabled already


_DSN = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not (_DSN and os.environ.get("TEST_DATABASE_DISPOSABLE") == "1"),
                    reason="needs a throwaway database: TEST_DATABASE_URL with TEST_DATABASE_DISPOSABLE=1")
@pytest.mark.parametrize("act", ["disable", "demote"])
def test_two_requests_side_by_side_leave_one_administrator(monkeypatch, act):
    admins = {A, B}

    async def read(_role, *, strict):
        return set(admins)

    async def slowly(*_a):
        await asyncio.sleep(0.2)  # the identity provider takes its time, so the two overlap

    async def set_role(sub, _role, _all):
        await slowly()
        admins.discard(sub)

    async def disable(_sub, _on):
        await slowly()
    monkeypatch.setattr(keycloak_admin, "subs_with_realm_role", read)
    monkeypatch.setattr(keycloak_admin, "set_user_enabled", disable)
    monkeypatch.setattr(keycloak_admin, "set_user_realm_role", set_role)

    async def request(me, other):
        conn = await psycopg.AsyncConnection.connect(_DSN)
        try:
            who = SimpleNamespace(id=uuid.UUID(me))
            if act == "disable":
                await users.disable_user(conn=conn, _admin=who, user_id=other)
            else:
                await users.update_role(users.RoleUpdate(role="talus-publisher"), conn=conn, _admin=who, user_id=other)
            return 200
        except HTTPException as exc:
            return exc.status_code
        finally:
            await conn.close()

    async def case():
        conn = await psycopg.AsyncConnection.connect(_DSN, autocommit=True)
        try:
            for who in (A, B):
                await conn.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, %s, 'Pat')",
                                   (who, "race-" + who[:8], "race-" + who[:8] + "@example.org"))
            answers = await asyncio.gather(request(A, B), request(B, A))
            assert sorted(answers) == [200, 409]
            cur = await conn.execute("SELECT id::text FROM platform.users WHERE id = ANY(%s::uuid[]) AND disabled_at IS NULL", ([A, B],))
            still = {r[0] for r in await cur.fetchall()} & admins
            assert len(still) == 1
            # asked again, the second is judged by how things now stand
            (last,) = still
            assert await request(A if last == B else B, last) == 409
        finally:
            await conn.execute("DELETE FROM platform.admin_audit WHERE actor_id = ANY(%s::uuid[])", ([A, B],))
            await conn.execute("DELETE FROM platform.users WHERE id = ANY(%s::uuid[])", ([A, B],))
            await conn.close()
    asyncio.run(case())
