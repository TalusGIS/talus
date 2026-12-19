"""The client shared by every call to an internal server: what sharing it must not change.

Most cases talk to a small HTTP server on the loopback address, because what is being checked is how
real connections behave: which call went over which connection, and what a restart does to them."""
import asyncio
import inspect
import json
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException

from app import authz, main
from app.routers import tiles
from app.upstream_client import UpstreamClient, close_upstream_clients

_FIVE = httpx.Timeout(5.0)


def _run(case):
    """Run `case` with a time limit, so a call that never gets its place fails and does not hang."""
    return asyncio.run(asyncio.wait_for(case, 15))


async def _start_all(calls) -> list[asyncio.Task]:
    """Start every call, forty at a time: the system lets only so many connections wait to be taken
    up, and refuses the rest. All of them are still under way together."""
    started = []
    for n, call in enumerate(calls, 1):
        started.append(asyncio.create_task(call))
        if n % 40 == 0:
            await asyncio.sleep(0.02)
    return started


class _Server:
    """Answers each POST with what `answer(body)` returns. Records the connection and the headers of
    every call. `hold` keeps every answer back until that many calls are waiting."""

    def __init__(self, answer=lambda body: {"allowed": True}, *, hold: int = 0, headers: str = "") -> None:
        self.answer, self.hold, self.extra = answer, hold, headers
        self.calls: list[tuple[int, str]] = []
        self.port = 0
        self._open: set = set()
        self._waiting = 0
        self._all_here = asyncio.Event()
        self._made = 0

    async def start(self) -> "_Server":
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        self._server.close()
        for writer in list(self._open):
            writer.close()
        await asyncio.sleep(0.02)

    async def _serve(self, reader, writer) -> None:
        self._made += 1
        number = self._made
        self._open.add(writer)
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).decode()
                size = [int(h.split(":")[1]) for h in head.split("\r\n") if h.lower().startswith("content-length")]
                body = await reader.readexactly(size[0]) if size else b""
                self.calls.append((number, head))
                if self.hold:
                    self._waiting += 1
                    if self._waiting >= self.hold:
                        self._all_here.set()
                    await self._all_here.wait()
                out = json.dumps(self.answer(json.loads(body) if body else None)).encode()
                writer.write(f"HTTP/1.1 200 OK\r\n{self.extra}content-length: {len(out)}\r\n\r\n".encode() + out)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._open.discard(writer)
            writer.close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def test_one_client_serves_every_call_and_another_loop_gets_its_own():
    shared = UpstreamClient(timeout=_FIVE, keep_idle=5.0)

    async def twice():
        return shared.get(), shared.get()

    first, again = _run(twice())
    assert first is again
    other, _ = _run(twice())
    assert other is not first


def test_a_connection_is_kept_for_the_next_call_and_no_longer_than_it_is_told():
    async def run():
        server = await _Server().start()
        shared = UpstreamClient(timeout=_FIVE, keep_idle=0.2)
        for pause in (0, 0, 0.4, 0):
            await asyncio.sleep(pause)
            await shared.get().post(server.url, json={})
        await shared.close()
        await server.stop()
        return [number for number, _head in server.calls]

    assert _run(run()) == [1, 1, 2, 2]


def test_a_cookie_set_in_one_answer_is_not_sent_with_the_next_call():
    async def run():
        server = await _Server(headers="set-cookie: who=first; Path=/\r\n").start()
        shared = UpstreamClient(timeout=_FIVE, keep_idle=5.0)
        for _ in range(2):
            await shared.get().post(server.url, json={})
        kept = list(shared.get().cookies.jar)
        await shared.close()
        await server.stop()
        return kept, [head.lower() for _n, head in server.calls]

    kept, heads = _run(run())
    assert kept == [] and len(heads) == 2
    assert not any("cookie:" in head for head in heads)


def test_a_burst_is_not_held_to_a_number_of_places():
    """The server answers only when all 150 calls are with it: a ceiling below that never finishes."""

    async def run():
        server = await _Server(hold=150).start()
        shared = UpstreamClient(timeout=_FIVE, keep_idle=5.0)
        answers = await asyncio.gather(*await _start_all(shared.get().post(server.url, json={}) for _ in range(150)))
        await shared.close()
        await server.stop()
        return [a.status_code for a in answers]

    assert _run(run()) == [200] * 150


def test_calls_given_up_half_way_leave_the_client_working():
    async def run():
        server = await _Server(hold=10_000).start()
        shared = UpstreamClient(timeout=_FIVE, keep_idle=5.0)
        given_up = await _start_all(shared.get().post(server.url, json={}) for _ in range(120))
        while len(server.calls) < 120:
            await asyncio.sleep(0.01)
        for task in given_up:
            task.cancel()
        await asyncio.gather(*given_up, return_exceptions=True)
        server.hold = 0
        answers = await asyncio.gather(*await _start_all(shared.get().post(server.url, json={}) for _ in range(120)))
        await shared.close()
        await server.stop()
        return all(t.cancelled() for t in given_up), [a.status_code for a in answers]

    cancelled, after = _run(run())
    assert cancelled and after == [200] * 120


def test_closing_at_shutdown_closes_the_client_and_a_later_call_builds_another():
    async def run():
        shared = UpstreamClient(timeout=_FIVE, keep_idle=5.0)
        before = shared.get()
        await close_upstream_clients()
        return before.is_closed, shared.get() is before

    assert _run(run()) == (True, False)


def test_a_client_left_by_an_ended_loop_does_not_stop_the_shutdown():
    left_behind = UpstreamClient(timeout=_FIVE, keep_idle=5.0)

    async def use_once():
        server = await _Server().start()
        await left_behind.get().post(server.url, json={})
        await server.stop()

    async def shut_down():
        here = UpstreamClient(timeout=_FIVE, keep_idle=5.0)
        client = here.get()
        await close_upstream_clients()
        return client.is_closed

    _run(use_once())
    assert _run(shut_down())


def test_the_api_closes_its_clients_at_shutdown_after_the_database_pool(monkeypatch):
    """The start is refused, which is the short way through: what closes is the same either way."""
    closed: list[str] = []

    async def nothing():
        return None

    async def refuse():
        raise authz.OpenFGABootError("not live")

    def note(name):
        async def close():
            closed.append(name)
        return close

    monkeypatch.setattr(main, "open_pool", nothing)
    monkeypatch.setattr(main, "assert_openfga_store_live", refuse)
    monkeypatch.setattr(main, "close_pool", note("pool"))
    monkeypatch.setattr(main, "close_upstream_clients", note("clients"))

    async def start():
        async with main.lifespan(main.app):
            pass

    with pytest.raises(authz.OpenFGABootError):
        _run(start())
    assert closed == ["pool", "clients"]


# ---- the questions put to the authorization service -----------------------------------------------


def _ask_at(monkeypatch, url: str) -> None:
    monkeypatch.setattr(authz.settings, "openfga_api_url", url)
    monkeypatch.setattr(authz.settings, "openfga_store_id", "store")
    monkeypatch.setattr(authz.settings, "openfga_model_id", "model")


def test_many_people_asking_at_once_each_get_their_own_answer(monkeypatch):
    allowed = {f"user:{UUID(int=n)}" for n in range(0, 200, 3)}

    async def run():
        server = await _Server(lambda b: {"allowed": b["tuple_key"]["user"] in allowed}).start()
        _ask_at(monkeypatch, server.url)
        answers = await asyncio.gather(*await _start_all(
            authz._openfga_check(UUID(int=n), "can_view", "tal_00000000") for n in range(200)))
        await server.stop()
        return answers

    assert _run(run()) == [n % 3 == 0 for n in range(200)]


def test_a_stopped_service_refuses_and_a_restarted_one_answers_at_once(monkeypatch):
    async def ask():
        return await authz._openfga_check(UUID(int=1), "can_view", "tal_00000000")

    async def run():
        server = await _Server().start()
        _ask_at(monkeypatch, server.url)
        seen = []
        for _ in range(5):
            seen.append(await ask())
            await server.stop()
            with pytest.raises(HTTPException) as refused:
                await ask()
            seen.append(refused.value.status_code)
            await server.start()
            seen.append(await ask())
        await server.stop()
        return seen

    assert _run(run()) == [True, 503, True] * 5


def test_permission_questions_share_a_connection(monkeypatch):
    """A connection closed after each question would hold a port for a minute, and a busy server
    would run out of them."""

    async def run():
        server = await _Server().start()
        _ask_at(monkeypatch, server.url)
        for n in range(5):
            await authz._openfga_check(UUID(int=n), "can_view", "tal_00000000")
        await server.stop()
        return {number for number, _head in server.calls}

    assert _run(run()) == {1}


def test_no_permission_call_builds_a_client_of_its_own():
    assert "AsyncClient(" not in inspect.getsource(authz)


# ---- map tiles -----------------------------------------------------------------------------------


async def _tile(x: int) -> bytes:
    return bytes((await tiles._proxy_tile("assets.slot_mvt", 4, x, 5, params={"layer": "tal_00000000"})).body)


def test_a_tile_connection_is_let_go_before_the_tile_server_would_hang_up(monkeypatch):
    """The tile server hangs up after one idle second. Kept to the last moment, a connection could be
    closed just as the next tile is asked for; not kept at all, a busy map would use up the ports."""

    async def run():
        server = await _Server(lambda _b: "a tile").start()
        monkeypatch.setattr(tiles.settings, "tileserv_url", server.url)
        bodies = []
        for x, pause in enumerate((0, 0, 0, 0.7)):
            await asyncio.sleep(pause)
            bodies.append(await _tile(x))
        await server.stop()
        return bodies, [(number, head.split(" ")[1]) for number, head in server.calls]

    bodies, asked = _run(run())
    assert bodies == [b'"a tile"'] * 4
    assert asked == [(number, f"/assets.slot_mvt/4/{x}/5.pbf?layer=tal_00000000")
                     for x, number in enumerate((1, 1, 1, 2))]


def test_a_stopped_tile_server_is_a_502_and_a_restarted_one_answers_at_once(monkeypatch):
    async def run():
        server = await _Server(lambda _b: "a tile").start()
        monkeypatch.setattr(tiles.settings, "tileserv_url", server.url)
        before = await _tile(0)
        await server.stop()
        with pytest.raises(HTTPException) as refused:
            await _tile(1)
        await server.start()
        after = await _tile(2)
        await server.stop()
        return before, refused.value.status_code, after

    assert _run(run()) == (b'"a tile"', 502, b'"a tile"')


def test_no_tile_builds_a_client_of_its_own():
    assert "AsyncClient(" not in inspect.getsource(tiles)
