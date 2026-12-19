"""One HTTP client for each internal server the api asks often, kept for the life of the process.

Building an httpx client loads the machine's whole list of trusted certificates: about 12 ms of
processor time, on the one thread that serves every request, and wasted here because these servers
are reached over plain HTTP on the internal network. A question to the authorization service takes
under a millisecond, so a client built for each question made the building nearly the whole cost: a
layer list asks four questions for each layer, and 37 layers took two seconds.

What sharing a client must not change, and how each is kept:

- No ceiling on connections, as when every call had a client of its own. With a ceiling, a burst
  would wait for a place and then be refused, and a connection lost to a cancelled request would use
  up a place for good.
- No cookies. A client remembers what a server sets and sends it with the next call, which is made
  for another person; this one never stores any.
- Nothing about a person is put on the client. Whoever asks names the person in the call itself.
"""
import asyncio
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx

_every_client: list["UpstreamClient"] = []


class UpstreamClient:
    """Hands out the one client for a server: `await server.get().post(url, json=body)`.

    The client is built on first use and belongs to the event loop it was built on, so code running
    on another loop gets a new one instead of a client whose connections are tied to the first.

    `keep_idle` is how many seconds a connection may wait unused for the next call. It must be well
    under the time after which the server hangs up on one: a server can hang up just as the next
    call is being sent, and that call fails. Keeping none is not the safe choice it looks: a closed
    connection holds its local port for a minute, there are about 28,000 of them, and once they are
    used up every call fails.

    A call cancelled part way can leave its connection open until the process ends, so put the time
    limit on the client and not around the call.
    """

    def __init__(self, *, timeout: httpx.Timeout, keep_idle: float) -> None:
        self._timeout = timeout
        self._limits = httpx.Limits(
            max_connections=None,
            max_keepalive_connections=20,
            keepalive_expiry=keep_idle,
        )
        self._held: tuple[asyncio.AbstractEventLoop, httpx.AsyncClient] | None = None
        _every_client.append(self)

    def get(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        held = self._held
        if held is not None and held[0] is loop:
            return held[1]
        client = httpx.AsyncClient(
            timeout=self._timeout,
            limits=self._limits,
            cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
        )
        self._held = (loop, client)
        return client

    async def close(self) -> None:
        """Close the client, if it belongs to the loop asking. One left by a loop that has ended
        cannot be closed from here: its connections went with that loop, so it is only let go."""
        held, self._held = self._held, None
        if held is not None and held[0] is asyncio.get_running_loop():
            await held[1].aclose()


async def close_upstream_clients() -> None:
    """Close every client at shutdown. A later call would build a new one."""
    for upstream in _every_client:
        await upstream.close()
