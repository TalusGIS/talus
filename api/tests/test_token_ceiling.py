"""The per-person token ceiling counts only tokens that can still be used.

A phone's device token is replaced by giving the old one a short expiry, never by revoking it, so a
person who works from packs leaves a trail of expired tokens that are not revoked. Counted against
the ceiling, those refuse the next mint ("token limit reached") although none of them can sign in.

Three sides:

- the count `mint_pat` runs is the ceiling's own test, and the ceiling still bites at 25;
- that test is the exact opposite of what the sign-in path refuses a token for, read from the
  sign-in path's own query, so the two cannot drift apart unnoticed;
- on a real database the test gives the answers expected for each kind of token. This part reads
  only (`SELECT` over literal rows) and skips when there is no database. Override the DSN with
  TEST_DATABASE_URL.

Run:   cd api && python -m pytest tests/test_token_ceiling.py -q
"""
from __future__ import annotations

import asyncio
import inspect
import os

import psycopg
import pytest

from app import auth, pat_service
from app.pat_service import MAX_LIVE_TOKENS, USABLE_TOKEN_SQL, TokenCapReached, mint_pat

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")

# What the sign-in path selects to decide a token is dead (auth._pat_user).
_REVOKED = "revoked_at IS NOT NULL"
_EXPIRED = "expires_at IS NOT NULL AND expires_at < now()"


class Cursor:
    """Answers the count with a fixed number and the insert with one row; keeps what it was asked."""

    def __init__(self, held: int):
        self.held, self.asked, self._last = held, [], None

    async def execute(self, query, params=None):
        self.asked.append((" ".join(str(query).split()), params))
        self._last = "count" if "count(*)" in str(query) else "insert"

    async def fetchone(self):
        if self._last == "count":
            return (self.held,)
        return ("id", "label", "read_write", "created", "expires", None, None)


def _mint(held: int):
    cur = Cursor(held)
    return cur, asyncio.run(mint_pat(cur, "owner", "a phone", "read_write", 30))


def test_the_count_is_of_tokens_that_can_still_be_used():
    cur, _ = _mint(0)
    count_sql, params = cur.asked[0]
    assert count_sql.endswith(f"WHERE owner_id = %s AND {USABLE_TOKEN_SQL}")
    assert params == ("owner",)
    # the fault this replaces: every unrevoked token counted, the expired ones too
    assert not count_sql.endswith("AND revoked_at IS NULL")


def test_the_ceiling_still_refuses_at_its_number_and_not_below_it():
    cur, (token, _row) = _mint(MAX_LIVE_TOKENS - 1)
    assert token.startswith("tpat_") and len(cur.asked) == 2  # counted, then inserted
    with pytest.raises(TokenCapReached):
        _mint(MAX_LIVE_TOKENS)


def test_the_sign_in_path_still_refuses_on_the_two_things_the_ceiling_leaves_out():
    src = " ".join(inspect.getsource(auth._pat_user).split())
    assert _REVOKED in src.replace('" "', "")
    assert _EXPIRED in src.replace('" "', "")
    assert "revoked_at IS NULL" in USABLE_TOKEN_SQL and "expires_at >= now()" in USABLE_TOKEN_SQL


_KINDS = [
    # label, revoked_at, expires_at, counted
    ("never expires", "NULL", "NULL", True),
    ("expires next month", "NULL", "now() + interval '30 days'", True),
    ("replaced by a renewal, inside its day", "NULL", "now() + interval '23 hours'", True),
    ("replaced by a renewal, a day ago", "NULL", "now() - interval '1 second'", False),
    ("ran out last year", "NULL", "now() - interval '300 days'", False),
    ("revoked", "now()", "NULL", False),
    ("revoked before it ran out", "now()", "now() + interval '30 days'", False),
    ("revoked and ran out", "now()", "now() - interval '1 day'", False),
]


def test_on_a_database_each_kind_of_token_is_counted_only_while_it_can_sign_in():
    rows = ", ".join(
        f"({i}, ({revoked})::timestamptz, ({expires})::timestamptz)" for i, (_l, revoked, expires, _c) in enumerate(_KINDS)
    )
    query = (
        f"SELECT i, ({USABLE_TOKEN_SQL}) AS counted, (({_REVOKED}) OR ({_EXPIRED})) AS refused "
        f"FROM (VALUES {rows}) AS t(i, revoked_at, expires_at) ORDER BY i"
    )
    try:
        with psycopg.connect(_DSN, connect_timeout=3) as conn:
            got = conn.execute(query).fetchall()
            conn.rollback()
    except psycopg.OperationalError:
        pytest.skip("no database to ask")
    for (label, _r, _e, counted), (_i, got_counted, refused) in zip(_KINDS, got):
        assert got_counted is counted, label
        assert got_counted is (not refused), f"{label}: counted and refused at sign-in must be opposites"


def test_nothing_else_in_the_module_counts_tokens_another_way():
    src = inspect.getsource(pat_service)
    assert src.count("count(*)") == 1
