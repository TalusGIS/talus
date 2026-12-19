"""A route that takes an id refuses another person's, asked on a thing that really exists.

Each route here is listed by a role or as "sign-in", and answers only for the caller's own: the
database pulls and their runs, a connection's tables, a map made into a field project, an access token.
A made-up id proves nothing about any of them, since everyone is told "not found" about that. So one
person's real things are put in a real database, a second person with the same role asks for every one
and must be refused, and then the owner asks the very same and must be served.

The routes run as the server runs them, with the sign-in and the authorization service stood in for.
Everything happens inside one transaction that is rolled back; skips with no database.

    TEST_DATABASE_URL=postgresql://talus:...@localhost:5432/talusgis python -m pytest tests/test_another_persons_things_live.py -rs
"""
import asyncio
import json
import os
import secrets
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi import FastAPI

from app.auth import get_current_user
from app.db import get_db
from app.models.user import User
from app.routers import field_projects, pats, sql_sources

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")


class _Uncommitted:
    """One real connection on which commit and rollback move a savepoint instead: the routes behave as
    they do in the product, and the outer transaction is never saved."""

    def __init__(self, conn):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    async def commit(self):
        await self._c.execute("RELEASE SAVEPOINT t; SAVEPOINT t")

    async def rollback(self):
        await self._c.execute("ROLLBACK TO SAVEPOINT t")


async def _things(conn, owner: str, layer: str) -> dict[str, str]:
    """A connection, a pull into `layer` with a run under way, a private map and a live access token, all
    the owner's."""
    ids = {k: str(uuid.uuid4()) for k in ("cid", "pid", "rid", "map", "token")}
    await conn.execute(
        "INSERT INTO platform.sql_connections (id, name, dialect, host, port, database, username, password_ciphertext, tls_mode, "
        "timezone, created_by) VALUES (%s, %s, 'postgresql', 'db.example.org', 5432, 'd', 'u', %s, 'verify-full', 'UTC', %s)",
        (ids["cid"], "own-" + ids["cid"][:8], b"x", owner))
    await conn.execute("INSERT INTO platform.sql_pulls (id, connection_id, target_layer_id, source_schema, source_table, columns, "
                       "created_by) VALUES (%s, %s, %s, 's', 't', '[]', %s)", (ids["pid"], ids["cid"], layer, owner))
    await conn.execute("INSERT INTO platform.sql_pull_runs (id, pull_id, status, created_by) VALUES (%s, %s, 'running', %s)",
                       (ids["rid"], ids["pid"], owner))
    definition = {"version": 1, "basemap": "light", "operationalLayers": [], "initialView": {"center": [0, 0], "zoom": 3}}
    await conn.execute("INSERT INTO platform.web_maps (id, title, definition, created_by, updated_by, owner_id) "
                       "VALUES (%s, 'Private', %s, %s, %s, %s)", (ids["map"], json.dumps(definition), owner, owner, owner))
    await conn.execute("INSERT INTO platform.personal_access_tokens (id, owner_id, label, secret_hash) VALUES (%s, %s, 'mine', %s)",
                       (ids["token"], owner, secrets.token_hex(32)))
    return ids


# method, path, body, what another person must get, what the owner must get; in an order in which the
# owner can be served each in turn. A map that holds no layer is refused to its owner too, for that
# reason or for want of a server address, which is past the question of whose map it is.
_ROUTES = [
    ("GET", "/sql-connections/{cid}/catalog/{schema}/{table}", None, {404}, {200}),
    ("GET", "/sql-pulls/{pid}", None, {404}, {200}),
    ("GET", "/sql-pull-runs/{rid}", None, {404}, {200}),
    ("POST", "/sql-pull-runs/{rid}/cancel", None, {404}, {200}),
    ("POST", "/sql-pulls/{pid}/run", None, {404}, {202}),
    ("PUT", "/sql-pulls/{pid}/schedule", {"kind": "manual"}, {404}, {200}),
    ("DELETE", "/sql-pulls/{pid}", None, {404}, {204}),
    ("POST", "/web-maps/{map_id}/field-project", {}, {403}, {400, 409}),
    ("DELETE", "/me/tokens/{token_id}", None, {404}, {204}),
]


def test_each_of_these_routes_is_on_the_list_as_one_that_asks():
    ns: dict = {}
    exec(Path(__file__).with_name("route_inventory.py").read_text(encoding="utf-8"), ns)  # noqa: S102 - the list is plain data
    assert {f"{m} {p}" for m, p, *_ in _ROUTES} <= ns["ASKS_WHOSE_IT_IS"]


def test_another_person_is_refused_each_of_them_and_its_owner_is_served(monkeypatch):
    people = {k: User(id=uuid.uuid4(), username=f"own-{k}", email=f"own-{k}@example.org", display_name=k, principal_type="human")
              for k in ("owner", "other")}
    asking = {"who": people["other"]}
    reached: list[str] = []

    async def may(user_id, relation, object_id, *, object_type):
        assert (relation, object_type) == ("can_view", "web_map")
        return str(user_id) == str(people["owner"].id)  # a private map: its owner's alone

    async def columns(_conn, cid, _schema, _table):
        reached.append(str(asking["who"].id))           # past the question, and about to open the owner's connection
        return {"columns": []}
    monkeypatch.setattr(field_projects, "_openfga_check", may)
    monkeypatch.setattr(sql_sources.svc, "catalog_columns", columns)

    async def case():
        try:
            real = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except Exception as exc:  # noqa: BLE001 - any connect failure skips
            pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")
        try:
            # The table first: making one locks the table of people, and a run beside this one that had added
            # a person before asking for that lock would wait for this one while this one waited for it.
            layer = "tal_" + secrets.token_hex(4)
            await real.execute("INSERT INTO platform.layers (layer_id, status, geom_type) VALUES (%s, 'ready', 'none')", (layer,))
            await real.execute("SELECT platform.provision_hosted_table(%s)", (layer,))
            for p in people.values():
                await real.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, %s, %s)",
                                   (str(p.id), f"{p.username}-{str(p.id)[:8]}", f"{p.id}@example.org", p.display_name))
            ids = await _things(real, str(people["owner"].id), layer)
            await real.execute("SAVEPOINT t")
            conn = _Uncommitted(real)

            app = FastAPI()
            for router in (sql_sources.router, field_projects.router, pats.router):
                app.include_router(router)

            async def db():
                yield conn

            async def someone():
                return asking["who"]

            async def no():
                return False
            app.dependency_overrides.update({
                get_db: db, get_current_user: someone, sql_sources._require_publisher: someone,
                field_projects._require_publisher: someone, sql_sources._is_admin: no,
            })

            async def ask(client, method, path, body):
                url = path.format(cid=ids["cid"], pid=ids["pid"], rid=ids["rid"], map_id=ids["map"], token_id=ids["token"],
                                  schema="public", table="t")
                return await client.request(method, url, json=body)

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
                for method, path, body, refused, _served in _ROUTES:
                    got = await ask(client, method, path, body)
                    assert got.status_code in refused, f"another person, {method} {path}: {got.status_code} {got.text[:200]}"
                    if (method, path) == ("POST", "/sql-pull-runs/{rid}/cancel"):
                        # its owner is told "not found or already finished" about a run that has ended; another
                        # person is told only that there is none
                        assert got.json()["detail"] == "run not found"
                assert reached == []
                cur = await conn.execute(
                    "SELECT (SELECT count(*) FROM platform.sql_pulls WHERE id = %(pid)s), "
                    "       (SELECT string_agg(status, ',') FROM platform.sql_pull_runs WHERE pull_id = %(pid)s), "
                    "       (SELECT revoked_at IS NULL FROM platform.personal_access_tokens WHERE id = %(token)s)", ids)
                assert await cur.fetchone() == (1, "running", True)     # and nothing of the owner's was touched

                asking["who"] = people["owner"]
                for method, path, body, _refused, served in _ROUTES:
                    got = await ask(client, method, path, body)
                    assert got.status_code in served, f"its owner, {method} {path}: {got.status_code} {got.text[:200]}"
        finally:
            await real.rollback()
            await real.close()
    asyncio.run(case())
