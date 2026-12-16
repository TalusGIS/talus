"""The rate limiter passes an answer through untouched, and its rules, table by table.

The limiter was built on the framework's convenience base class, which re-sends an answer's body through a stream
of its own. When the code behind it failed after the first bytes had gone, that stream still closed cleanly, and
only then was the fault raised. An answer that gives its length was caught anyway (the server saw it end short and
cut the connection); an answer sent in pieces with no length reached the client with a proper end, a cut-short body
that looked whole. Now the limiter is a plain layer: it either answers 429 itself or hands the request on and gets
out of the way, so a fault mid-answer ends the connection without the end mark, as it does with no limiter in front.

The second half pins the rules: which budget each kind of request is charged to, what is never charged, and that
every refusal says when to try again. The Bearer rules have their own file (test_bearer_rate_limit_and_key_refetch).
"""
import asyncio
import base64
import hashlib

import pytest
from starlette.requests import Request
from fastapi.testclient import TestClient

from app import ratelimit
from app.config import settings
from app.main import app
from app.ratelimit import AnonRateLimitMiddleware

PLANTED = "planted fault after the first bytes"


def _scope(path="/api/v1/me/layers", method="GET", ip="203.0.113.41", headers=None):
    return {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
        "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"",
        "headers": headers or [], "client": (ip, 40000), "server": ("testserver", 80),
    }


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_trust_forwarded_for", False)
    monkeypatch.setattr(settings, "anon_read_rate_per_min", 3)
    monkeypatch.setattr(ratelimit, "_validated_bearer", {})


def _drive(inner, scope, body_parts=(b"",)):
    """Run the limiter alone around `inner`. Returns (messages sent, the fault raised or None)."""
    sent = []
    parts = list(body_parts)

    async def receive():
        if parts:
            chunk = parts.pop(0)
            return {"type": "http.request", "body": chunk, "more_body": bool(parts)}
        return {"type": "http.disconnect"}  # what a server says once the body is read and the client goes

    async def send(message):
        sent.append(message)

    async def run():
        try:
            await AnonRateLimitMiddleware(inner)(scope, receive, send)
        except Exception as exc:  # noqa: BLE001 — the test reads what came out
            return exc
        return None

    return sent, asyncio.run(run())


def test_a_fault_after_the_first_bytes_is_not_ended_as_if_complete(limits):
    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/zip")]})
        await send({"type": "http.response.body", "body": b"PK" + b"x" * 30, "more_body": True})
        raise RuntimeError(PLANTED)

    sent, fault = _drive(inner, _scope("/api/v1/field-projects/x/package"))
    assert isinstance(fault, RuntimeError) and PLANTED in str(fault), "the fault must reach the server"
    ends = [m for m in sent if m["type"] == "http.response.body" and not m.get("more_body", False)]
    assert ends == [], "the limiter closed a failed answer as if it were whole"


def test_an_answer_passes_through_exactly_as_the_app_sent_it(limits):
    messages = [
        {"type": "http.response.start", "status": 206, "headers": [(b"content-range", b"bytes 0-5/12")]},
        {"type": "http.response.body", "body": b"abc", "more_body": True},
        {"type": "http.response.body", "body": b"def", "more_body": False},
    ]

    async def inner(scope, receive, send):
        for m in messages:
            await send(dict(m))

    sent, fault = _drive(inner, _scope())
    assert fault is None
    assert sent == messages


def test_the_request_body_reaches_the_app_whole(limits):
    got = []

    async def inner(scope, receive, send):
        while True:
            m = await receive()
            got.append(m["body"])
            if not m.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    sent, fault = _drive(inner, _scope(method="POST"), body_parts=(b"first,", b"second,", b"last"))
    assert fault is None
    assert b"".join(got) == b"first,second,last"
    assert sent[0]["status"] == 201


def test_a_refused_request_is_answered_429_and_never_reaches_the_app(limits):
    reached = []

    async def inner(scope, receive, send):
        reached.append(scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    mw = AnonRateLimitMiddleware(inner)
    statuses = []

    async def run():
        for _ in range(5):
            sent = []

            async def send(m, sent=sent):
                sent.append(m)

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            await mw(_scope(ip="203.0.113.42"), receive, send)
            statuses.append((sent[0]["status"], dict(sent[0]["headers"]), b"".join(m.get("body", b"") for m in sent[1:])))

    asyncio.run(run())
    assert [s for s, _, _ in statuses] == [200, 200, 200, 429, 429]
    assert len(reached) == 3, "a refused request reached the app"
    _, headers, body = statuses[3]
    assert headers[b"retry-after"] == b"60"
    assert headers[b"content-type"] == b"application/json"
    assert b"rate limit exceeded" in body


@pytest.mark.parametrize("kind", ["lifespan", "websocket"])
def test_other_kinds_of_connection_pass_straight_through(limits, kind):
    seen = []

    async def inner(scope, receive, send):
        seen.append(scope["type"])

    async def nothing():
        return {}

    async def drop(_m):
        return None

    mw = AnonRateLimitMiddleware(inner)
    scope = {**_scope(), "type": kind}                                      # past the read budget of 3
    for _ in range(5):
        asyncio.run(mw(dict(scope), nothing, drop))
    assert seen == [kind] * 5


def test_in_the_real_app_a_refusal_still_carries_the_outer_layers_headers(limits):
    origin = settings.cors_allow_origins_list[0]
    client = TestClient(app, client=("203.0.113.43", 50000))
    # A door that does not exist: the three let through are 404s, so nothing needs the database.
    codes = [client.get("/api/v1/no-such-door", headers={"Origin": origin}) for _ in range(5)]
    assert [r.status_code for r in codes[:3]] == [404, 404, 404]
    assert [r.status_code for r in codes].count(429) == 2
    refused = codes[-1]
    assert refused.status_code == 429
    assert refused.headers["retry-after"] == "60"
    assert refused.headers["x-content-type-options"] == "nosniff"
    assert refused.headers["access-control-allow-origin"] == origin
    assert refused.json() == {"detail": "rate limit exceeded — slow down"}


# --- the rules -----------------------------------------------------------------------------------

PAT = "tpat_" + "A1b2C3d4" * 4          # the shape of a personal access token; never issued
TABLE_IP = "203.0.113.50"


@pytest.fixture
def rules(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_trust_forwarded_for", False)
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    for name, per_min in (("anon_read_rate_per_min", 3), ("anon_tile_rate_per_min", 5), ("anon_download_rate_per_min", 2),
                          ("pat_bootstrap_rate_per_min", 4), ("auth_rate_per_min", 6), ("bearer_bootstrap_rate_per_min", 7)):
        monkeypatch.setattr(settings, name, per_min)
    monkeypatch.setattr(ratelimit, "_validated", {})
    monkeypatch.setattr(ratelimit, "_validated_bearer", {})
    return AnonRateLimitMiddleware(app=None)


def _basic(secret):
    return "Basic " + base64.b64encode(f"talus:{secret}".encode()).decode()


def _ask(mw, path, n, method="GET", authorization=None, ip=TABLE_IP, xff=None):
    """The status each of n requests gets (200 where it is handed on), and the refusals themselves."""
    headers = []
    if authorization:
        headers.append((b"authorization", authorization.encode()))
    if xff:
        headers.append((b"x-forwarded-for", xff.encode()))
    codes, refusals = [], []
    for _ in range(n):
        refusal = mw._refusal(Request(_scope(path, method=method, ip=ip, headers=headers)))
        codes.append(200 if refusal is None else refusal.status_code)
        if refusal is not None:
            refusals.append(refusal)
    return codes, refusals


@pytest.mark.parametrize("path, budget", [
    ("/api/v1/layers/x/tiles/3/2/1.pbf", 5),
    ("/api/v1/layers/x/tiles-dyn/3/2/1.pbf", 5),
    ("/api/v1/basemap/archive", 5),
    ("/api/v1/layers/x/export", 2),
    ("/api/v1/export-download/some-link", 2),
    ("/api/v1/me/layers", 3),
])
def test_an_anonymous_request_is_charged_to_its_class(rules, path, budget):
    codes, _ = _ask(rules, path, budget + 3)
    assert codes == [200] * budget + [429] * 3


def test_the_classes_are_separate_budgets(rules):
    _ask(rules, "/api/v1/me/layers", 10)                                   # reads spent
    assert _ask(rules, "/api/v1/layers/x/tiles/3/2/1.pbf", 1)[0] == [200]
    assert _ask(rules, "/api/v1/layers/x/export", 1)[0] == [200]


@pytest.mark.parametrize("method, path", [("OPTIONS", "/api/v1/me/layers"), ("GET", "/health")])
def test_a_preflight_and_the_health_probe_are_never_charged(rules, method, path):
    assert _ask(rules, path, 50, method=method)[0] == [200] * 50


def test_nothing_is_charged_with_the_limiter_off(rules, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    assert _ask(rules, "/api/v1/layers/x/export", 50)[0] == [200] * 50


def test_an_unproven_token_shaped_credential_has_its_own_small_budget(rules):
    _ask(rules, "/api/v1/me/layers", 10)                                   # reads spent
    codes, _ = _ask(rules, "/api/v1/me/layers", 6, authorization=_basic(PAT))
    assert codes == [200] * 4 + [429] * 2


def test_every_guessed_token_from_one_address_shares_that_address_budget(rules):
    # charged by address, not by the secret: a new guess each time buys nothing
    guesses = [f"tpat_{i:024d}" for i in range(7)]
    codes = [_ask(rules, "/api/v1/me/layers", 1, authorization=_basic(g))[0][0] for g in guesses]
    assert codes == [200] * 4 + [429] * 3


def test_a_basic_credential_that_is_not_token_shaped_is_anonymous(rules):
    codes, _ = _ask(rules, "/api/v1/layers/x/export", 4, authorization=_basic("not-a-token"))
    assert codes == [200] * 2 + [429] * 2


def test_a_proven_token_has_one_budget_of_its_own_wherever_it_comes_from(rules):
    ratelimit.note_validated_pat(hashlib.sha256(PAT.encode()).hexdigest())
    _ask(rules, "/api/v1/me/layers", 10)                                   # the address's reads spent
    first, _ = _ask(rules, "/api/v1/me/layers", 4, authorization=_basic(PAT), ip="203.0.113.51")
    second, _ = _ask(rules, "/api/v1/me/layers", 4, authorization=_basic(PAT), ip="203.0.113.52")
    assert first + second == [200] * 6 + [429] * 2


def test_a_forwarded_address_is_believed_only_when_set_to_be(rules, monkeypatch):
    _ask(rules, "/api/v1/me/layers", 10, xff="198.51.100.9")               # charged to the connection, not the header
    assert _ask(rules, "/api/v1/me/layers", 1, xff="198.51.100.10")[0] == [429]
    monkeypatch.setattr(settings, "rate_limit_trust_forwarded_for", True)
    assert _ask(rules, "/api/v1/me/layers", 1, xff="198.51.100.10")[0] == [200]
    # the first address in the header is the one charged (the edge replaces the header with one address)
    _ask(rules, "/api/v1/me/layers", 3, xff="198.51.100.20")               # that address spent
    assert _ask(rules, "/api/v1/me/layers", 1, xff="198.51.100.20, 10.0.0.1")[0] == [429]
    assert _ask(rules, "/api/v1/me/layers", 1, xff="10.0.0.2, 198.51.100.20")[0] == [200]


@pytest.mark.parametrize("authorization, path, n", [
    (None, "/api/v1/me/layers", 4),
    (_basic(PAT), "/api/v1/me/layers", 5),
    ("Bearer not-yet-proven", "/api/v1/me/layers", 8),
    ("proven-token", "/api/v1/me/layers", 7),
])
def test_every_refusal_says_when_to_try_again(rules, authorization, path, n):
    if authorization == "proven-token":
        ratelimit.note_validated_pat(hashlib.sha256(PAT.encode()).hexdigest())
        authorization = _basic(PAT)
    _, refusals = _ask(rules, path, n, authorization=authorization)
    assert refusals, "the budget was not spent"
    for r in refusals:
        assert r.headers["retry-after"] == "60"
        assert r.body.decode() == '{"detail":"rate limit exceeded — slow down"}'
