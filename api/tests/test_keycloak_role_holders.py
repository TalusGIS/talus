"""Every holder of a role is asked for, not the sign-in service's first page.

The sign-in service answers a list of a role's holders with its first hundred unless the request
says how many it wants. A server with more holders than that would show the rest with no role, and
the export's list of people would give them a blank one. No network: the two calls that reach the
sign-in service are replaced.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from app import keycloak_admin


class _Answer:
    def __init__(self, users):
        self._users = users

    def json(self):
        return self._users


def _stand_in(monkeypatch, users):
    asked: list[dict] = []

    async def token(_client):
        return "t"

    async def kc(_client, _token, method, path, *, json=None, params=None):
        asked.append({"method": method, "path": path, "params": params})
        return _Answer(users)

    monkeypatch.setattr(keycloak_admin, "_admin_token", token)
    monkeypatch.setattr(keycloak_admin, "_kc", kc)
    return asked


def test_the_request_says_how_many_holders_it_wants(monkeypatch):
    users = [{"id": f"u{i}"} for i in range(250)]
    asked = _stand_in(monkeypatch, users)
    got = asyncio.run(keycloak_admin.subs_with_realm_role("talus-viewer", strict=True))
    assert len(got) == 250
    assert asked == [{"method": "GET", "path": "/roles/talus-viewer/users",
                      "params": {"max": keycloak_admin._ROLE_HOLDERS_CAP, "briefRepresentation": True}}]
    assert keycloak_admin._ROLE_HOLDERS_CAP > 100


def test_an_answer_as_long_as_the_cap_is_a_failure_when_the_caller_must_be_sure(monkeypatch):
    monkeypatch.setattr(keycloak_admin, "_ROLE_HOLDERS_CAP", 3)
    _stand_in(monkeypatch, [{"id": "a"}, {"id": "b"}, {"id": "c"}])
    with pytest.raises(HTTPException):
        asyncio.run(keycloak_admin.subs_with_realm_role("talus-admin", strict=True))


def test_a_list_view_still_gets_what_came_back(monkeypatch):
    monkeypatch.setattr(keycloak_admin, "_ROLE_HOLDERS_CAP", 3)
    _stand_in(monkeypatch, [{"id": "a"}, {"id": "b"}, {"id": "c"}])
    assert asyncio.run(keycloak_admin.subs_with_realm_role("talus-viewer")) == {"a", "b", "c"}


def test_a_short_answer_is_the_whole_answer(monkeypatch):
    _stand_in(monkeypatch, [{"id": "a"}, {"id": None}, {}])
    assert asyncio.run(keycloak_admin.subs_with_realm_role("talus-admin", strict=True)) == {"a"}
