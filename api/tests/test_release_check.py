"""The release check (`app/release_check.py`, `app/routers/release_check.py`): what the one request
sends, what is accepted from the answer, and that nothing is built while the switch is off.

No network and no database: GitHub is replaced by httpx.MockTransport, and the stored state by stubs.

Run:   cd api && python -m pytest tests/test_release_check.py -q
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import ValidationError

from app import maintenance, release_check
from app.config import settings
from app.release_check import ReleaseCheckError, ReleaseCheckState
from app.routers import release_check as router_mod


def _run(coro):
    return asyncio.run(coro)


def _answer(**over) -> dict:
    base = {
        "tag_name": "v1.2.0",
        "name": "Talus GIS v1.2.0",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-15T18:00:00Z",
        "body": "Notes.\n\n### Fixed\n\n- something\n",
        "html_url": "https://evil.example/elsewhere",
    }
    base.update(over)
    return base


def _transport(handler, seen: list):
    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)
    return httpx.MockTransport(wrapped)


@pytest.fixture
def installed(monkeypatch):
    def set_version(v: str):
        monkeypatch.setattr(settings, "service_version", v)
    set_version("v1.1.4")
    return set_version


# ---------------------------------------------------------------------------------------------
# 1. Versions: only vMAJOR.MINOR.PATCH takes part.
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value,expected", [
    ("v1.1.4", (1, 1, 4)), ("v10.0.12", (10, 0, 12)),
    ("dev", None), ("1.1.4", None), ("v1.1", None), ("v1.2.0-rc1", None), ("v1.2.0\n", None),
    ("v1.2.0 ", None), ("v12345.0.0", None), ("v\u0661.2.0", None), ("<b>v1.2.0</b>", None), (None, None), (123, None),
])
def test_parse_version(value, expected):
    assert release_check.parse_version(value) == expected


@pytest.mark.parametrize("latest,mine,newer", [
    ("v1.1.5", "v1.1.4", True), ("v1.10.0", "v1.9.9", True), ("v2.0.0", "v1.99.99", True),
    ("v1.1.4", "v1.1.4", False), ("v1.1.3", "v1.1.4", False),   # same, or this install is newer
    ("v1.2.0", "dev", False), (None, "v1.1.4", False), ("garbage", "v1.1.4", False),
])
def test_is_newer(latest, mine, newer):
    assert release_check.is_newer(latest, mine) is newer


@pytest.mark.parametrize("version,ok", [("v1.1.4", True), ("dev", False), ("v1.2.0-rc1", False)])
def test_only_a_release_build_checks(installed, version, ok):
    installed(version)
    assert release_check.can_check() is ok


# ---------------------------------------------------------------------------------------------
# 2. The answer is untrusted.
# ---------------------------------------------------------------------------------------------
def test_parse_release_reads_only_what_it_needs():
    r = release_check.parse_release(json.dumps(_answer()).encode())
    assert r.tag == "v1.2.0"
    assert r.published_at == datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)
    assert r.security is False


@pytest.mark.parametrize("raw", [
    b"not json", b"[]", b'"v1.2.0"', b"\xff\xfe",
    json.dumps(_answer(tag_name="v1.2")).encode(),
    json.dumps(_answer(tag_name="v1.2.0-rc1")).encode(),
    json.dumps(_answer(tag_name="<script>alert(1)</script>")).encode(),
    json.dumps(_answer(tag_name=None)).encode(),
    json.dumps(_answer(draft=True)).encode(),
    json.dumps(_answer(prerelease=True)).encode(),
])
def test_parse_release_refuses_the_unexpected(raw):
    with pytest.raises(ReleaseCheckError):
        release_check.parse_release(raw)


@pytest.mark.parametrize("body,flag", [
    ("Notes.\n\n### Security\n\n- fixed\n", True),
    ("### Security  \r\n- fixed", True),                  # trailing whitespace / CRLF
    ("### Security fixes\n", False),                      # the heading must be exactly that
    ("#### Security\n", False),
    ("Not a ### Security heading\n", False),
    (None, False), (["### Security"], False),
])
def test_security_heading(body, flag):
    r = release_check.parse_release(json.dumps(_answer(body=body)).encode())
    assert r.security is flag


@pytest.mark.parametrize("published", ["yesterday", "2026-12-15T18:00:00", 12345, None])
def test_a_bad_date_is_dropped_not_fatal(published):
    r = release_check.parse_release(json.dumps(_answer(published_at=published)).encode())
    assert r.published_at is None and r.tag == "v1.2.0"


def test_links_are_built_from_fixed_addresses_never_the_answer():
    assert release_check.release_notes_url("v1.2.0") == "https://github.com/TalusGIS/talus/releases/tag/v1.2.0"
    assert release_check.upgrade_runbook_url("v1.2.0") == (
        "https://github.com/TalusGIS/talus/blob/v1.2.0/docs/upgrade-runbook.md")
    assert release_check.release_notes_url("v1.2.0/../../x") is None
    assert release_check.upgrade_runbook_url("https://evil.example") is None


# ---------------------------------------------------------------------------------------------
# 3. The one request: fixed address, nothing about the installation.
# ---------------------------------------------------------------------------------------------
def test_the_request_sends_nothing_about_the_installation(installed):
    installed("v1.1.4")
    seen: list[httpx.Request] = []
    t = _transport(lambda req: httpx.Response(200, json=_answer()), seen)
    r = _run(release_check.fetch_latest(t))
    assert r.tag == "v1.2.0"
    assert len(seen) == 1
    req = seen[0]
    assert req.method == "GET"
    assert str(req.url) == "https://api.github.com/repos/TalusGIS/talus/releases/latest"
    assert req.url.query == b""
    assert req.content == b""
    assert req.headers["user-agent"] == "Talus"
    for name in ("authorization", "cookie", "origin", "referer"):
        assert name not in req.headers
    everything = (str(req.url) + " " + " ".join(f"{k}:{v}" for k, v in req.headers.items())).lower()
    assert "1.1.4" not in everything


def test_a_redirect_is_not_followed():
    seen: list[httpx.Request] = []
    t = _transport(lambda req: httpx.Response(301, headers={"Location": "https://evil.example/x"}), seen)
    with pytest.raises(ReleaseCheckError, match="301"):
        _run(release_check.fetch_latest(t))
    assert len(seen) == 1 and seen[0].url.host == "api.github.com"


@pytest.mark.parametrize("code", [403, 404, 429, 500])
def test_a_non_200_is_a_failure(code):
    with pytest.raises(ReleaseCheckError, match=str(code)):
        _run(release_check.fetch_latest(_transport(lambda req: httpx.Response(code, text="x"), [])))


def test_an_oversized_answer_is_abandoned():
    big = b'{"tag_name":"v1.2.0","body":"' + b"a" * 1_100_000 + b'"}'
    with pytest.raises(ReleaseCheckError, match="cap"):
        _run(release_check.fetch_latest(_transport(lambda req: httpx.Response(200, content=big), [])))


def test_an_unreachable_github_is_a_failure_not_a_crash():
    def down(req):
        raise httpx.ConnectError("no route", request=req)
    with pytest.raises(ReleaseCheckError, match="ConnectError"):
        _run(release_check.fetch_latest(httpx.MockTransport(down)))


# ---------------------------------------------------------------------------------------------
# 4. While off, nothing is built; a failure changes nothing.
# ---------------------------------------------------------------------------------------------
class _NoClient:
    def __init__(self, *a, **k):
        raise AssertionError("an HTTP client was built while the check is off")


class _Conn:
    def __init__(self):
        self.rolled_back = False

    async def rollback(self):
        self.rolled_back = True


def test_switched_off_the_job_is_not_scheduled_and_no_client_is_built(installed, monkeypatch):
    installed("v1.1.4")
    monkeypatch.setattr(httpx, "AsyncClient", _NoClient)

    async def off(conn):
        return False
    monkeypatch.setattr(release_check, "is_enabled", off)
    assert _run(maintenance._release_check_jobs(_Conn())) == []
    result = _run(release_check.run_check(_Conn()))
    assert "not checked" in (result.detail or "")


def test_switched_on_the_job_is_scheduled_daily(installed, monkeypatch):
    installed("v1.1.4")

    async def on(conn):
        return True
    monkeypatch.setattr(release_check, "is_enabled", on)
    jobs = _run(maintenance._release_check_jobs(_Conn()))
    assert [(j.name, j.interval_seconds) for j in jobs] == [("release_check", 86_400)]


def test_a_development_build_never_schedules_it(installed, monkeypatch):
    installed("dev")

    async def on(conn):
        return True
    monkeypatch.setattr(release_check, "is_enabled", on)
    assert _run(maintenance._release_check_jobs(_Conn())) == []


def test_an_unreadable_switch_costs_nothing_else(installed, monkeypatch):
    """The table missing (code ahead of its migration) must not break the backup jobs' tick."""
    installed("v1.1.4")

    async def broken(conn):
        raise RuntimeError('relation "platform.release_check" does not exist')
    monkeypatch.setattr(release_check, "is_enabled", broken)
    conn = _Conn()
    assert _run(maintenance._release_check_jobs(conn)) == []
    assert conn.rolled_back


def test_a_failed_check_is_recorded_and_does_not_raise(installed, monkeypatch):
    installed("v1.1.4")
    recorded = []

    async def on(conn):
        return True

    async def fail(transport=None):
        raise ReleaseCheckError("GitHub not reached (ConnectError)")

    async def record(conn, latest):
        recorded.append(latest)
    monkeypatch.setattr(release_check, "is_enabled", on)
    monkeypatch.setattr(release_check, "fetch_latest", fail)
    monkeypatch.setattr(release_check, "_record_attempt", record)
    result = _run(release_check.run_check(_Conn()))
    assert recorded == [None]              # an attempt, no answer: the last good answer is kept
    assert "not reached" in (result.detail or "")


def test_a_good_check_is_recorded(installed, monkeypatch):
    installed("v1.1.4")
    recorded = []

    async def on(conn):
        return True

    async def record(conn, latest):
        recorded.append(latest)
    monkeypatch.setattr(release_check, "is_enabled", on)
    monkeypatch.setattr(release_check, "_record_attempt", record)
    t = httpx.MockTransport(lambda req: httpx.Response(200, json=_answer(body="### Security\n")))
    result = _run(release_check.run_check(_Conn(), t))
    assert recorded[0].tag == "v1.2.0" and recorded[0].security is True
    assert result.items_affected == 1


# ---------------------------------------------------------------------------------------------
# 5. What an administrator is shown.
# ---------------------------------------------------------------------------------------------
_NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def _state(**over) -> ReleaseCheckState:
    base = dict(enabled=True, decided_at=_NOW, not_now_version=None, attempted_at=_NOW, succeeded_at=_NOW,
                latest_tag="v1.2.0", latest_published_at=_NOW - timedelta(days=1), latest_security=True)
    base.update(over)
    return ReleaseCheckState(**base)


def _status_for(monkeypatch, state: ReleaseCheckState):
    async def read(conn):
        return state
    monkeypatch.setattr(release_check, "read_state", read)
    return _run(router_mod._status(None))


def test_status_newer_release(installed, monkeypatch):
    installed("v1.1.4")
    s = _status_for(monkeypatch, _state())
    assert s.updateAvailable and s.security and not s.askToEnable
    assert s.releaseNotesUrl == "https://github.com/TalusGIS/talus/releases/tag/v1.2.0"
    assert s.upgradeUrl == "https://github.com/TalusGIS/talus/blob/v1.2.0/docs/upgrade-runbook.md"


def test_status_up_to_date(installed, monkeypatch):
    installed("v1.2.0")
    s = _status_for(monkeypatch, _state())
    assert not s.updateAvailable and not s.security and s.releaseNotesUrl is None and s.upgradeUrl is None


def test_status_off_shows_nothing_found(installed, monkeypatch):
    installed("v1.1.4")
    s = _status_for(monkeypatch, _state(enabled=False))
    assert not s.updateAvailable and s.latest is None and s.releaseNotesUrl is None


@pytest.mark.parametrize("version,over,ask", [
    ("v1.1.4", dict(enabled=False, decided_at=None), True),                              # never asked
    ("v1.1.4", dict(enabled=False, decided_at=None, not_now_version="v1.1.4"), False),   # "Not now"
    ("v1.1.5", dict(enabled=False, decided_at=None, not_now_version="v1.1.4"), True),    # upgraded since
    ("v1.1.4", dict(enabled=False), False),                                              # turned off on purpose
    ("v1.1.4", dict(), False),                                                           # on
    ("dev", dict(enabled=False, decided_at=None), False),                                # cannot check
])
def test_when_to_ask(installed, monkeypatch, version, over, ask):
    installed(version)
    assert _status_for(monkeypatch, _state(**over)).askToEnable is ask


@pytest.mark.parametrize("body,ok", [
    ({"enabled": True}, True), ({"enabled": False}, True), ({"notNow": True}, True),
    ({}, False), ({"enabled": True, "notNow": True}, False), ({"notNow": False}, False),
    ({"enabled": True, "url": "https://evil.example"}, False),       # nothing else is accepted
])
def test_update_body(body, ok):
    if ok:
        router_mod.ReleaseCheckUpdate(**body)
    else:
        with pytest.raises(ValidationError):
            router_mod.ReleaseCheckUpdate(**body)


# ---------------------------------------------------------------------------------------------
# 6. From the pre-release security review (2026-12-01).
# ---------------------------------------------------------------------------------------------
def test_an_answer_that_trickles_in_hits_the_deadline(monkeypatch):
    """The per-read timeout does not bound a slow trickle; the whole check has a deadline."""
    monkeypatch.setattr(release_check, "_DEADLINE_SECONDS", 0.2)

    async def slow(req):
        await asyncio.sleep(2)
        return httpx.Response(200, json=_answer())
    with pytest.raises(ReleaseCheckError, match="deadline"):
        _run(release_check.fetch_latest(httpx.MockTransport(slow)))


def test_absurdly_deep_nesting_is_refused_not_raised():
    with pytest.raises(ReleaseCheckError, match="not JSON"):
        release_check.parse_release(b"[" * 200_000 + b"]" * 200_000)


def test_an_unexpected_failure_still_waits_for_tomorrow(installed, monkeypatch):
    installed("v1.1.4")
    recorded = []

    async def on(conn):
        return True

    async def boom(transport=None):
        raise RuntimeError("something nobody planned for")

    async def record(conn, latest):
        recorded.append(latest)
    monkeypatch.setattr(release_check, "is_enabled", on)
    monkeypatch.setattr(release_check, "fetch_latest", boom)
    monkeypatch.setattr(release_check, "_record_attempt", record)
    result = _run(release_check.run_check(_Conn()))     # must not raise: a raise would retry hourly
    assert recorded == [None] and "unexpected RuntimeError" in (result.detail or "")


class _Cur:
    def __init__(self, log):
        self.log = log

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, sql, params=None):
        self.log.append((sql, params))


class _WriteConn:
    def __init__(self):
        self.sql = []

    def cursor(self):
        return _Cur(self.sql)

    async def commit(self):
        pass


class _Admin:
    id = "00000000-0000-0000-0000-0000000000ad"


def _put(monkeypatch, before: ReleaseCheckState, body: dict):
    """Drive the PUT handler with the stored state `before`; return (conn, audit rows, immediate checks)."""
    audits, checks = [], []

    async def read(conn):
        return before

    async def audit(conn, **kw):
        audits.append(kw)

    async def run_once(job):
        checks.append(job.name)
        return True
    monkeypatch.setattr(release_check, "read_state", read)
    monkeypatch.setattr(router_mod.admin_audit, "record", audit)
    monkeypatch.setattr(router_mod, "run_job_once_locked", run_once)
    conn = _WriteConn()
    _run(router_mod.update_release_check(router_mod.ReleaseCheckUpdate(**body), conn, _Admin()))
    return conn, audits, checks


def test_switching_on_is_audited_and_runs_one_check(installed, monkeypatch):
    installed("v1.1.4")
    conn, audits, checks = _put(monkeypatch, _state(enabled=False, attempted_at=None), {"enabled": True})
    assert [a["action"] for a in audits] == ["release_check_enabled"]
    assert audits[0]["actor_id"] == _Admin.id and audits[0]["detail"] == {"enabled": True}
    assert checks == ["release_check"]
    assert "enabled = true" in conn.sql[0][0]


def test_switching_on_again_within_a_minute_does_not_check_again(installed, monkeypatch):
    installed("v1.1.4")
    just_now = datetime.now(timezone.utc) - timedelta(seconds=10)
    _, audits, checks = _put(monkeypatch, _state(enabled=False, attempted_at=just_now), {"enabled": True})
    assert [a["action"] for a in audits] == ["release_check_enabled"] and checks == []


def test_a_development_build_switched_on_makes_no_request(installed, monkeypatch):
    installed("dev")
    _, _, checks = _put(monkeypatch, _state(enabled=False, attempted_at=None), {"enabled": True})
    assert checks == []


def test_already_on_is_not_audited_again(installed, monkeypatch):
    installed("v1.1.4")
    _, audits, checks = _put(monkeypatch, _state(enabled=True), {"enabled": True})
    assert audits == [] and checks == []


def test_switching_off_is_audited_and_forgets_what_was_found(installed, monkeypatch):
    installed("v1.1.4")
    conn, audits, checks = _put(monkeypatch, _state(enabled=True), {"enabled": False})
    assert [a["action"] for a in audits] == ["release_check_disabled"] and checks == []
    sql = conn.sql[0][0]
    assert "enabled = false" in sql and "latest_tag = NULL" in sql and "latest_security = false" in sql


def test_not_now_is_not_audited_and_records_the_running_release(installed, monkeypatch):
    installed("v1.1.4")
    conn, audits, checks = _put(monkeypatch, _state(enabled=False, decided_at=None), {"notNow": True})
    assert audits == [] and checks == []
    assert "not_now_version" in conn.sql[0][0] and conn.sql[0][1][0] == "v1.1.4"


def test_a_good_answer_is_only_stored_while_still_switched_on():
    """If the switch went off during the check, the off-write already forgot the result; the success
    write is conditioned on the switch so it cannot put it back."""
    conn = _WriteConn()
    latest = release_check.LatestRelease(tag="v1.2.0", published_at=None, security=False)
    _run(release_check._record_attempt(conn, latest))
    assert conn.sql[0][0].rstrip().endswith("WHERE id = true AND enabled")
