"""A server fault that nothing handled still answers with its error code.

The portal shows the first 8 characters of a 5xx answer's X-Request-ID as an "error code", which a
person can paste into the Helper and an administrator can find in the log. A fault no handler caught
used to be answered by the framework's last-resort layer, which sits outside every layer of ours: no
X-Request-ID, no security headers, no CORS headers (so a browser on another origin could not read it
at all), a plain-text "Internal Server Error", and a log line with no request id. The request-id layer
now logs the fault while the id is bound and answers it itself, then raises it again as before.

Pinned here: through the real app (its own middleware, nothing stood in but the database), and the
layer alone: a refusal on purpose passes through untouched (the body ceiling's 413 is raised from
inside and answered outside), a fault is answered and raised again, a fault after the answer has begun
is raised with no second answer, and a download link in the path stays out of the record.
"""
import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from app.config import settings
from app.db import get_db
from app.logging_config import RequestIDMiddleware
from app.main import app
from app.recent_warnings_store import memory_records_for_request

PLANTED = "planted fault: the pool went away"


async def _no_database():
    raise RuntimeError(PLANTED)


@pytest.fixture
def broken_database():
    """/health with a database dependency that fails as nothing expects: an unhandled fault."""
    before = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _no_database
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        if before is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = before


def test_a_fault_nothing_handled_answers_with_its_error_code(broken_database):
    r = broken_database.get("/health")
    assert r.status_code == 500
    rid = r.headers.get("x-request-id")
    assert rid and len(rid) >= 8, "the answer carries the code the portal shows"
    assert r.headers["content-type"].startswith("application/json")
    detail = r.json()["detail"]
    assert isinstance(detail, str) and detail
    assert PLANTED not in r.text, "the fault's own words stay in the log"


def test_the_answer_passes_through_the_layers_outside(broken_database):
    origin = settings.cors_allow_origins_list[0]
    r = broken_database.get("/health", headers={"Origin": origin})
    assert r.status_code == 500
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("access-control-allow-origin") == origin, \
        "a browser on an allowed origin can read it (the dev portal is on another origin)"


def test_the_fault_is_logged_under_the_same_code(broken_database):
    r = broken_database.get("/health")
    code = r.headers["x-request-id"][:8]
    hits = [h for h in memory_records_for_request(code) if h["event"] == "unhandled_fault"]
    assert len(hits) == 1, "found by the code a person reads"
    fields = hits[0]["fields"]
    assert hits[0]["level"] == "error"
    assert fields["error"] == "RuntimeError" and fields["path"] == "/health"
    assert PLANTED not in str(hits[0]), "the ring (which the Helper can read) gets the kind, not the words"


def test_the_fault_still_reaches_a_test_client_and_nothing_answers_twice():
    """Raised again, as the framework's own layer does, so a test that expects the fault still gets it;
    the test client refuses an answer started twice, so this also pins that the framework's layer,
    outside, sends nothing once ours has answered."""
    before = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _no_database
    try:
        with pytest.raises(RuntimeError, match=PLANTED):
            TestClient(app).get("/health")
    finally:
        if before is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = before


def test_an_inbound_request_id_is_the_one_answered(broken_database):
    rid = "0ddba11e-0000-4000-8000-00000000f417"
    r = broken_database.get("/health", headers={"X-Request-ID": rid})
    assert r.status_code == 500 and r.headers["x-request-id"] == rid
    assert [h["event"] for h in memory_records_for_request(rid)] == ["unhandled_fault"]


# --- the layer alone ------------------------------------------------------------------------------


def _drive(inner, sent: list[dict]) -> None:
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/x", "headers": []}
    asyncio.run(RequestIDMiddleware(inner)(scope, receive, send))


def test_a_refusal_on_purpose_goes_to_the_layer_that_answers_it():
    """The body ceiling raises its 413 from inside the app and answers it in its own layer, outside
    this one; that must not become a 500."""
    async def refuses(scope, receive, send):
        raise HTTPException(status_code=413, detail="request body too large")

    sent: list[dict] = []
    with pytest.raises(HTTPException):
        _drive(refuses, sent)
    assert sent == []


def test_the_fault_is_answered_and_still_reaches_the_server():
    """Answered with its code, then raised again, as the framework's own layer does: the server and a
    test client see the fault exactly as before, and the framework's layer sends nothing more."""
    async def fails(scope, receive, send):
        raise RuntimeError("before any answer")

    sent: list[dict] = []
    with pytest.raises(RuntimeError):
        _drive(fails, sent)
    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    assert sent[0]["status"] == 500 and b"x-request-id" in dict(sent[0]["headers"])


def test_a_fault_after_the_answer_began_is_not_hidden():
    """Nothing honest is left to send: no second answer, and the fault goes on to the server."""
    async def starts_then_fails(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("mid-stream")

    sent: list[dict] = []
    with pytest.raises(RuntimeError):
        _drive(starts_then_fails, sent)
    assert [m["type"] for m in sent] == ["http.response.start"], "no second answer"
    rid = dict(sent[0]["headers"])[b"x-request-id"].decode()
    assert [h["event"] for h in memory_records_for_request(rid)] == ["unhandled_fault"], "logged under its id"


def test_a_download_link_in_the_path_stays_out_of_the_record():
    """The last part of an export download's path is the one-use link itself; a fault before it is
    used leaves it open for the rest of its minute, and the record goes to the ring, which is kept in
    the database and can be read by the Helper."""
    link = "Zq3" * 14 + "x"

    async def fails(scope, receive, send):
        raise RuntimeError("the database went away")

    sent: list[dict] = []
    scope = {"type": "http", "method": "GET", "path": f"/api/v1/export-download/{link}", "headers": []}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    with pytest.raises(RuntimeError):
        asyncio.run(RequestIDMiddleware(fails)(scope, receive, send))
    rid = dict(sent[0]["headers"])[b"x-request-id"].decode()
    [hit] = memory_records_for_request(rid)
    assert hit["fields"]["path"] == "/api/v1/export-download/<link>"
    assert link not in str(hit)
