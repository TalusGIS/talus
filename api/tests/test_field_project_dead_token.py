"""A field project is not made again with a token that is refused, or that is not its owner's.

A generated project signs its crews in with a token of the person who generated it. When that person's account
is disabled every door refuses the token, though the token itself is not revoked. Regenerate looked only at the
token, so somebody who had taken the project over was handed a fresh file that opened and loaded nothing.

And while that person's account is active, making the project again decides which layers their token may write to.
A new owner would decide it for them, and could edit in their name a layer they themselves may only view.
"""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.routers import field_projects

ADMIN = {"realm_access": {"roles": ["talus-admin"]}}


class _Went(Exception):
    """The token was accepted: the next step was reached."""


class _Conn:
    def __init__(self, token):
        self.token = token

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, q, params=None):
        if "personal_access_tokens" in q:
            assert "disabled_at" in q and "removed_at" in q and "removed_at IS NOT NULL), t.owner_id " in q, "whose token it is was not asked"
            self.answer = self.token
        else:
            assert "owner_id" in q
            self.answer = ("map", "token", b"kept", "owner")

    async def fetchone(self):
        return self.answer


@pytest.mark.parametrize("revoked,expired,person_gone,whose,by,refused", [
    (None, False, False, "owner", "owner", None), (None, False, True, "owner", "owner", "whose account is disabled"),
    ("2026-01-02", False, False, "owner", "owner", "token is revoked"), (None, True, False, "owner", "owner", "token is revoked"),
    (None, False, False, "the one before", "owner", "who does not own it any more"),
    (None, False, False, "the one before", "admin", "who does not own it any more"),
    (None, False, False, "owner", "admin", None),
    # the authorization store lets them manage it, and the row still names the one before them
    (None, False, False, "owner", "a new owner, half given it", "who does not own it any more")])
def test_only_the_owners_own_working_token_is_used_again(monkeypatch, revoked, expired, person_gone, whose, by, refused):
    async def as_given(_conn, *rest):
        return rest[-1]

    async def a_map(*_a):
        return "map", "Hydrants", {}

    async def an_address(_conn):
        return "https://gis.example.org"

    def accepted(_kept):
        raise _Went

    for name, stand_in in (("_load_for_manage", as_given), ("_load_map_for_view", a_map), ("_advertised_base", an_address),
                           ("decrypt_secret", accepted)):
        monkeypatch.setattr(field_projects, name, stand_in)
    with pytest.raises(HTTPException if refused else _Went) as e:
        asyncio.run(field_projects.regenerate_field_project(
            conn=_Conn(("read_write", revoked, expired, person_gone, whose)), claims=ADMIN if by == "admin" else {},
            user=SimpleNamespace(id=by), project_id="p"))
    if refused:
        assert e.value.status_code == 409
        assert refused in e.value.detail and "generate a fresh field project" in e.value.detail
        # Deleting the item revokes the token, and an account may be disabled for a while only.
        assert ("delete this item" in e.value.detail) is (refused == "token is revoked")
