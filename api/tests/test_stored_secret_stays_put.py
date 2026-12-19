"""A stored password or token is given only to the place it was entered for.

An edit may leave the password out, and then the stored one is kept. But a login hands over the password itself,
so an edit that points the connection at another server, or lets another server pass for the first, must bring the
password again: otherwise whoever can make the edit can have the stored one sent to a server of their own.
"""
import asyncio
import os
import uuid
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi import HTTPException

from app import geocoders
from app.geocoders import GeocoderWrite
from app.routers import geocoders as geocoders_router
from app.routers import sql_sources as sql_router
from app.sqlsource import service as svc
from app.sqlsource.dialects import SourceError

OWNER, CID = uuid.UUID(int=7), uuid.UUID(int=9)
NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)
CA = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"
OTHER_CA = CA.replace("MIIB", "MIIC")


class Conn:
    """Answers the read of the stored row, and writes down every UPDATE."""

    def __init__(self, stored):
        self.stored, self.updates, self._row = stored, [], None

    def cursor(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, q, params=None):
        text = " ".join(str(q).split())
        if text.startswith("UPDATE"):
            self.updates.append(text)
        self._row = self.stored

    async def fetchone(self):
        return self._row

    async def commit(self):
        pass

    async def rollback(self):
        pass


def connection(password=b"sealed", ca=None, tls="verify-full"):
    return (str(CID), "Work orders", "postgresql", "db.city.local", 5432, "wo", "talus_ro", password, tls, ca,
            "America/Chicago", str(OWNER), NOW, None, NOW, None, None, None)


def edit(stored, monkeypatch, **over):
    body = svc.ConnectionWrite(**{"name": "Work orders", "dialect": "postgresql", "host": "db.city.local", "port": 5432,
                                  "database": "wo", "username": "talus_ro", "tlsMode": "verify-full", **over})

    async def allowed(host, port, **k):
        return "10.0.0.5"

    async def quiet(*a, **k):
        return None

    monkeypatch.setattr(svc, "vet_host", allowed)
    monkeypatch.setattr(svc.admin_audit, "record", quiet)
    monkeypatch.setattr(svc, "encrypt_secret", lambda v: b"sealed again")
    conn = Conn(stored)
    asyncio.run(svc.update_connection(conn, CID, body, OWNER))
    return conn


@pytest.mark.parametrize("over", [
    {"host": "db.elsewhere.example"}, {"port": 5433}, {"dialect": "mysql"}, {"tlsMode": "disable"}, {"tlsMode": "require"},
    {"caPem": CA},
])
def test_a_connection_that_goes_elsewhere_needs_its_password_again(over, monkeypatch):
    with pytest.raises(SourceError) as refused:
        edit(connection(), monkeypatch, **over)
    assert refused.value.reason == "password_needed" and not svc.is_upstream_reason("password_needed")
    assert "password_ciphertext = %s" in edit(connection(), monkeypatch, password="typed again", **over).updates[0]
    assert "password_ciphertext = NULL" in edit(connection(), monkeypatch, clearPassword=True, **over).updates[0]
    assert len(edit(connection(password=None), monkeypatch, **over).updates) == 1   # nothing stored, nothing to guard


@pytest.mark.parametrize("over", [{"caPem": OTHER_CA}, {"clearCaBundle": True}])
def test_another_trusted_certificate_needs_the_password_again(over, monkeypatch):
    with pytest.raises(SourceError):
        edit(connection(ca=CA), monkeypatch, **over)


@pytest.mark.parametrize("over", [
    {}, {"name": "Renamed"}, {"timezone": "UTC"}, {"database": "other"}, {"username": "other"}, {"host": "DB.City.Local."},
])
def test_an_edit_that_stays_keeps_the_stored_password(over, monkeypatch):
    for ca, more in ((None, {}), (CA, {}), (CA, {"caPem": CA})):
        conn = edit(connection(ca=ca), monkeypatch, **over, **more)
        assert len(conn.updates) == 1 and "password_ciphertext =" not in conn.updates[0]


def test_the_door_says_what_to_do(monkeypatch):
    class Person:
        id = OWNER

    body = svc.ConnectionWrite(name="Work orders", dialect="postgresql", host="db.elsewhere.example", port=5432, database="wo",
                               username="talus_ro")
    async def allowed(host, port, **k):
        return "10.0.0.5"

    monkeypatch.setattr(svc, "vet_host", allowed)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(sql_router.update_connection(str(CID), body, Conn(connection()), Person()))
    assert refused.value.status_code == 422
    assert refused.value.detail["reason"] == "password_needed" and "entered again" in refused.value.detail["message"]


def locator(**over):
    return GeocoderWrite(**{"name": "County", "type": "arcgis", "url": "https://gis.example.org/GeocodeServer", "outSR": 4326, **over})


STORED = ("arcgis", None, None, True, [], "https://gis.example.org/GeocodeServer")


def test_a_locator_at_another_address_needs_its_token_again(monkeypatch):
    class Person:
        id = OWNER

    conn = Conn(STORED)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(geocoders_router.edit_geocoder(str(CID), locator(url="https://gis.example.net/GeocodeServer"), conn, Person()))
    assert refused.value.status_code == 422 and "entered again" in refused.value.detail and conn.updates == []


@pytest.mark.parametrize("stored, over", [
    (STORED, {}), (STORED, {"name": "Renamed", "enabled": False}),
    (STORED, {"url": "https://gis.example.net/GeocodeServer", "token": "typed again"}),
    (STORED, {"url": "https://gis.example.net/GeocodeServer", "clearToken": True}),
    (STORED[:3] + (False,) + STORED[4:], {"url": "https://gis.example.net/GeocodeServer"}),
])
def test_every_other_edit_of_a_locator_goes_through(stored, over, monkeypatch):
    monkeypatch.setattr(geocoders, "encrypt_secret", lambda v: b"sealed again")
    monkeypatch.setattr(geocoders, "_row", lambda r: "saved")
    conn = Conn(stored)
    assert asyncio.run(geocoders.update_geocoder(conn, CID, locator(**over), OWNER)) == "saved"
    assert len(conn.updates) == 1


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs a database")
def test_a_password_typed_while_another_edit_waits_is_not_taken_along(monkeypatch):
    """The other edit's host is looked up for as long as its name server likes. Meanwhile the owner types the
    password again for the right host. The waiting edit is judged against what is stored when it writes."""
    url = os.environ["TEST_DATABASE_URL"]

    async def quiet(*a, **k):
        return None

    async def race():
        looked_up, go_on = asyncio.Event(), asyncio.Event()

        async def allowed(host, port, **k):
            if host == "db.elsewhere.example":
                looked_up.set()
                await go_on.wait()
            return "10.0.0.5"

        monkeypatch.setattr(svc, "vet_host", allowed)
        monkeypatch.setattr(svc.admin_audit, "record", quiet)
        monkeypatch.setattr(svc, "encrypt_secret", lambda v: v.encode())
        common = dict(name="Race", dialect="postgresql", port=5432, database="wo", username="ro")
        async with await psycopg.AsyncConnection.connect(url) as one, await psycopg.AsyncConnection.connect(url) as two:
            owner = (await (await one.execute(
                "INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, 'race@example.org', 'Race') RETURNING id",
                (uuid.uuid4(), f"race-{uuid.uuid4().hex[:8]}"))).fetchone())[0]
            await one.commit()
            try:
                # no password stored yet, so an edit that leaves it out may go anywhere
                made = await svc.create_connection(one, svc.ConnectionWrite(host="db.city.local", **common), owner)
                cid = uuid.UUID(made["id"])
                waiting = asyncio.create_task(svc.update_connection(two, cid, svc.ConnectionWrite(host="db.elsewhere.example", **common), owner))
                await looked_up.wait()
                await svc.update_connection(one, cid, svc.ConnectionWrite(host="db.city.local", password="typed", **common), owner)
                go_on.set()
                with pytest.raises(SourceError) as refused:
                    await waiting
                await two.rollback()
                row = await svc.get_connection_row(one, cid)
                return refused.value.reason, row.host, bytes(row.password_ciphertext)
            finally:
                await one.rollback()
                await one.execute("DELETE FROM platform.sql_connections WHERE created_by = %s", (owner,))
                await one.execute("DELETE FROM platform.users WHERE id = %s", (owner,))
                await one.commit()

    assert asyncio.run(race()) == ("password_needed", "db.city.local", b"typed")
