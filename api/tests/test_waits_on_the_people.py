"""Nobody's request waits for somebody else's large job.

Every signed-in request passes the "last seen" stamp, and making a layer's table holds the table of
people until its transaction ends. So: the stamp is written only when it is due, and then only for a
moment; a batch geocoding's layer is committed before its rows go in, and is taken away if they cannot;
and changing a locator does not queue behind whoever is reading its layer.
"""
import asyncio
import uuid

import pytest
from fastapi import HTTPException
from psycopg import errors as pg_errors

from app import auth, geocode_batch_service as svc, geocode_internal, unfinished_layer
from app.geocoders import GeocoderWrite
from app.routers import geocoders

PERSON = uuid.UUID(int=7)


class Conn:
    """Writes down what it is asked. `answers` gives the row for a statement that starts with its key;
    `fails` raises at one."""

    def __init__(self, answers=None, fails=None):
        self.said: list[str] = []
        self.answers, self.fails, self._row = answers or {}, fails or {}, None
        self.rowcount = 1

    def cursor(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, q, params=None):
        text = " ".join((q if isinstance(q, str) else q.as_string(None)).split())
        self.said.append(text)
        for start, error in self.fails.items():
            if text.startswith(start):
                raise error
        self._row = next((row for start, row in self.answers.items() if text.startswith(start)), None)

    async def executemany(self, q, rows):
        await self.execute(q)

    async def fetchone(self):
        return self._row

    async def commit(self):
        self.said.append("COMMIT")

    async def rollback(self):
        self.said.append("ROLLBACK")


def _run(coro):
    return asyncio.run(coro)


def test_a_stamp_that_is_not_due_only_reads():
    conn = Conn({"SELECT last_seen_at": (False,)})
    _run(auth._touch_last_seen(conn, PERSON))
    assert len(conn.said) == 2 and conn.said[0].startswith("SELECT last_seen_at") and conn.said[1] == "COMMIT"


def test_a_stamp_that_is_due_waits_only_a_moment_and_never_fails_the_request():
    conn = Conn({"SELECT last_seen_at": (True,)})
    _run(auth._touch_last_seen(conn, PERSON))
    assert [s.split(" SET")[0] for s in conn.said[1:3]] == ["SET LOCAL lock_timeout = '200ms'", "UPDATE platform.users"]
    held = Conn({"SELECT last_seen_at": (True,)}, {"UPDATE platform.users": pg_errors.LockNotAvailable("held")})
    _run(auth._touch_last_seen(held, PERSON))
    assert held.said[-1] == "ROLLBACK"


async def _none(*a, **k):
    return None


def _batch(conn, monkeypatch):
    monkeypatch.setattr(svc, "_openfga_write", _none)
    monkeypatch.setattr(unfinished_layer, "_openfga_delete", _none)
    rows = [{"Address": "1 Main St"}, {"Address": ""}]
    return _run(svc.create_batch_job(conn, PERSON, "Geocoded", "own", 80.0, False, ["Address"], rows, ["Address"]))


def test_a_batchs_layer_is_committed_before_its_rows_go_in(monkeypatch):
    conn = Conn({"INSERT INTO platform.geocode_batch_jobs": ("job-1",)})
    out = _batch(conn, monkeypatch)
    made = next(i for i, s in enumerate(conn.said) if s.startswith("SELECT platform.provision_spatial_layer"))
    first_commit = conn.said.index("COMMIT")
    rows = next(i for i, s in enumerate(conn.said) if s.startswith('INSERT INTO "assets"'))
    assert made < first_commit < rows and conn.said[-1] == "COMMIT"
    assert out["jobId"] == "job-1" and out["totalRows"] == 2


def test_a_batch_whose_rows_cannot_go_in_leaves_no_empty_layer(monkeypatch):
    conn = Conn(fails={'INSERT INTO "assets"': pg_errors.UntranslatableCharacter("bad")})
    with pytest.raises(pg_errors.UntranslatableCharacter):
        _batch(conn, monkeypatch)
    after = conn.said[conn.said.index("ROLLBACK"):]
    undone = after[after.index("SET LOCAL lock_timeout = '1s'") + 1:]
    assert [s.split()[0] for s in undone] == ["DROP", "DROP", "DELETE", "DELETE", "DELETE", "COMMIT"]


def test_the_locators_index_is_changed_with_a_short_wait():
    conn = Conn()
    _run(geocode_internal.drop_locator_index(conn, str(PERSON)))
    assert conn.said[0] == "SET LOCAL lock_timeout = '5s'" and conn.said[1].startswith("DROP INDEX IF EXISTS")


@pytest.mark.parametrize("door", ["remove", "edit", "add"])
def test_a_locator_whose_layer_is_in_use_is_refused_in_words(door, monkeypatch):
    async def busy(*a, **k):
        raise pg_errors.LockNotAvailable("held")
    for name in ("delete_geocoder", "update_geocoder", "create_geocoder"):
        monkeypatch.setattr(geocoders, name, busy)
    conn, admin = Conn(), type("A", (), {"id": PERSON})()
    body = GeocoderWrite(name="Own", type="nominatim", url="https://geo.example.org", order=1, enabled=True)
    calls = {"remove": lambda: geocoders.remove_geocoder(str(PERSON), conn, admin),
             "edit": lambda: geocoders.edit_geocoder(str(PERSON), body, conn, admin),
             "add": lambda: geocoders.add_geocoder(body, conn, admin)}
    with pytest.raises(HTTPException) as e:
        _run(calls[door]())
    assert e.value.status_code == 409 and "Nothing was changed" in e.value.detail and conn.said == ["ROLLBACK"]
