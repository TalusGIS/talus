"""Removing a person whose history keeps their row also marks their access tokens revoked.

Deleting a departed person ends one of two ways. If nothing in the database points at them, the row
is deleted and their access tokens go with it (the foreign key cascades). If history points at them
(an edit they made, a record they created), the row stays as a removed record, and so would their
tokens. Every door already refuses a token whose owner is removed, but left unrevoked those tokens
read as live credentials to anyone looking at the token table. So the removal marks them revoked in
the same transaction.

Four sides, on a real database, inside one transaction that is rolled back at the end (the handler's
own commits are held back, so nothing it writes outlives the test):

- a removal marks every unrevoked token of that person revoked, and says how many in the admin log;
- a token that person revoked earlier keeps its own date;
- another person's token is untouched;
- a person with no history is deleted outright and their tokens go with the row, as before.

The identity service and the authorization service are stood in for; the database is not. Skips
when there is no database. Override the DSN with TEST_DATABASE_URL.

Run:   cd api && python -m pytest tests/test_removed_user_tokens.py -q -rs
"""
from __future__ import annotations

import asyncio
import os
import secrets
import time
import uuid
from datetime import datetime, timezone

import psycopg
import pytest

from app import ratelimit
from app.models.user import User
from app.routers import users

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")

_EARLIER = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class _HeldCommits:
    """The connection the handler is given: its commits are held back, so every write stays in the
    test's one transaction and the rollback at the end takes it all away."""

    def __init__(self, conn: psycopg.AsyncConnection):
        self._conn = conn

    def cursor(self, *args, **kwargs):
        return self._conn.cursor(*args, **kwargs)

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:  # admin_audit.record calls this only when its own insert fails
        raise AssertionError("the handler rolled back: an insert it made failed")


def _stand_in_for_the_services(monkeypatch) -> None:
    async def identity_deleted(_sub):
        return True

    async def no_admins(_role, strict=False):
        return set()

    async def owns_no_layers(_user, _relation, _kind):
        return []

    async def in_no_groups(_user):
        return []

    async def lines_deleted(_lines):
        return None

    monkeypatch.setattr(users.keycloak_admin, "delete_user", identity_deleted)
    monkeypatch.setattr(users.keycloak_admin, "subs_with_realm_role", no_admins)
    monkeypatch.setattr(users, "_openfga_list_objects", owns_no_layers)
    monkeypatch.setattr(users, "_openfga_read_user_groups", in_no_groups)
    monkeypatch.setattr(users, "_openfga_delete", lines_deleted)


async def _add_person(cur, *, disabled: bool) -> str:
    pid, tag = str(uuid.uuid4()), secrets.token_hex(4)
    await cur.execute(
        "INSERT INTO platform.users (id, username, email, display_name, principal_type, disabled_at) "
        "VALUES (%s, %s, %s, %s, 'human', CASE WHEN %s THEN now() END)",
        (pid, f"tvtest-{tag}", f"tvtest-{tag}@talus.invalid", f"Test person {tag}", disabled),
    )
    return pid


async def _add_token(cur, owner: str, label: str, *, revoked_at: datetime | None = None,
                     expires: bool = False) -> str:
    secret_hash = secrets.token_hex(32)
    await cur.execute(
        "INSERT INTO platform.personal_access_tokens (owner_id, label, secret_hash, scope, revoked_at, expires_at) "
        "VALUES (%s, %s, %s, 'read_only', %s::timestamptz, CASE WHEN %s THEN now() + interval '30 days' END)",
        (owner, label, secret_hash, revoked_at, expires),
    )
    return secret_hash


async def _tokens(cur, owner: str) -> dict[str, object]:
    await cur.execute(
        "SELECT secret_hash, revoked_at FROM platform.personal_access_tokens WHERE owner_id = %s", (owner,)
    )
    return {h: r for h, r in await cur.fetchall()}


async def _deleted_detail(cur, actor: str) -> dict:
    await cur.execute(
        "SELECT detail FROM platform.admin_audit WHERE action = 'user_deleted' AND actor_id = %s", (actor,)
    )
    rows = await cur.fetchall()
    assert len(rows) == 1, rows
    return rows[0][0]


def _admin() -> User:
    return User(id=uuid.uuid4(), username="tvtest-admin", email="tvtest-admin@talus.invalid",
                display_name="Test admin")


def _on_a_database(case) -> None:
    async def run():
        try:
            conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
            pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
        try:
            async with conn.cursor() as cur:
                await case(conn, cur)
        finally:
            await conn.rollback()
            await conn.close()

    asyncio.run(run())


def test_a_removal_marks_every_live_token_of_that_person_revoked_and_no_one_elses(monkeypatch):
    _stand_in_for_the_services(monkeypatch)
    admin = _admin()

    async def case(conn, cur):
        leaver = await _add_person(cur, disabled=True)
        colleague = await _add_person(cur, disabled=False)
        laptop = await _add_token(cur, leaver, "laptop, never expires")
        phone = await _add_token(cur, leaver, "phone, expires next month", expires=True)
        old = await _add_token(cur, leaver, "revoked by the leaver", revoked_at=_EARLIER)
        theirs = await _add_token(cur, colleague, "the colleague's own")
        # History that keeps the leaver's row: a domain the leaver set up, now owned by the colleague.
        await cur.execute(
            "INSERT INTO platform.domains (owner_id, name, created_by, updated_by) VALUES (%s, %s, %s, %s)",
            (colleague, f"tvtest-{secrets.token_hex(4)}", leaver, leaver),
        )
        for h in (laptop, phone, theirs):
            ratelimit.note_validated_pat(h)

        result = await users.delete_user(conn=_HeldCommits(conn), _admin=admin, user_id=leaver)

        assert result.outcome == "removed"
        mine = await _tokens(cur, leaver)
        assert mine[laptop] is not None and mine[phone] is not None, "a live token of the leaver was left unrevoked"
        assert mine[old] == _EARLIER, "a token revoked earlier lost its own date"
        assert (await _tokens(cur, colleague))[theirs] is None, "another person's token was revoked"
        assert (await _deleted_detail(cur, str(admin.id))).get("tokensRevoked") == 2
        now = time.monotonic()
        assert not ratelimit._is_validated(laptop, now) and not ratelimit._is_validated(phone, now)
        assert ratelimit._is_validated(theirs, now), "another person's token was dropped from the rate limiter"
        ratelimit.forget_validated_pat(theirs)

    _on_a_database(case)


def test_a_person_with_no_history_is_deleted_and_their_tokens_go_with_the_row(monkeypatch):
    _stand_in_for_the_services(monkeypatch)
    admin = _admin()

    async def case(conn, cur):
        leaver = await _add_person(cur, disabled=True)
        colleague = await _add_person(cur, disabled=False)
        await _add_token(cur, leaver, "laptop")
        theirs = await _add_token(cur, colleague, "the colleague's own")

        result = await users.delete_user(conn=_HeldCommits(conn), _admin=admin, user_id=leaver)

        assert result.outcome == "deleted"
        assert await _tokens(cur, leaver) == {}, "the leaver's tokens outlived a hard delete"
        assert (await _tokens(cur, colleague))[theirs] is None
        assert "tokensRevoked" not in await _deleted_detail(cur, str(admin.id))

    _on_a_database(case)
