"""Checked fetch — one GET of a web address a person chose, read by the server.

When the server itself fetches an address someone typed, the address has to be judged before any
connection is opened, and judged again wherever the other server sends the request next. This
module is the one place that does it, so every feature that reads a web document for a person
goes through the same rules.

The rules, in order, for the first address and for every redirect:

1. `parse_url`   — `https`, or `http` where rule 3 allows it; a real host name or a literal
                   address; the scheme's own port or one from 1024 up; no user name or password,
                   no whitespace, control characters or backslashes; a length limit.
2. `check`       — the name is resolved once and every address it resolves to is classified
                   (`app.netguard`). Loopback, link-local, reserved ranges and anything the
                   caller's policy names as part of this deployment are refused always. If any
                   address is on a private range the host counts as INSIDE the organization's
                   network and is refused unless the policy returns an approval for that host
                   and port. The refusal comes before a connection is opened.
3.               — plain `http` is accepted only for an approved inside host whose approval
                   says so, and then goes to an address on a private range: a machine can have a
                   public address beside its private one. A public address is always `https` with
                   the certificate verified.
4. `fetch`       — the connection goes to the address that was checked; the name travels in the
                   Host header and the TLS handshake, so the certificate is still verified
                   against the name. The name is not resolved a second time.
5.               — a redirect is a new address and starts again at rule 1. It may not go from
                   `https` to `http`. It may land inside the network only on the same approved
                   host and port the fetch started on, and only while every address so far has
                   been that one: once a fetch has gone to a public address it does not come
                   back inside. At most `Limits.max_redirects`.
6.               — the answer is read as it arrives and counted after decompression; past
                   `max_bytes` the fetch stops. One deadline covers the whole fetch, redirects
                   included. An answer that is not 2xx is an error and its body is not read.

Nothing here keeps state between fetches: no cookies, no credentials, no proxy settings from the
environment. The request carries a fixed User-Agent that names the product only. Error messages
name the host and never the path or query.

Imports: the standard library, httpx and `app.netguard`. Who may approve an inside host, and
which names belong to the deployment, are the caller's to supply through `Policy`.
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import ssl
import zlib
from dataclasses import dataclass
from typing import Awaitable, Callable
from urllib.parse import parse_qsl, urljoin, urlsplit

import httpx

from .netguard import (
    EgressRefused,
    Resolver,
    address_forms,
    default_resolver,
    is_denied_address,
    is_ip_literal,
    resolve_addresses,
)

USER_AGENT = "Talus-GIS (scheduled layer refresh)"
MAX_URL_LEN = 2048
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_INFLATE_STEP = 64 * 1024

# RFC 1123 host name labels: letters, digits, hyphen inside; 1–63 characters; whole name ≤ 253.
_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
# A last label made only of digits, or written like a hexadecimal number, is not a host name: some
# resolvers read such a name as an address in another notation. Only the dotted and colon forms
# `ipaddress` accepts count as literal addresses here.
_NUMERIC_LABEL_RE = re.compile(r"^(?:\d+|0x[0-9a-f]*)$")

# Query parameter names that usually carry a key or a signature. A source is public and holds no
# credential, so the address a person saves must not carry one either (`credential_param`).
_CREDENTIAL_PARAMS = frozenset({
    "token", "key", "apikey", "api_key", "api-key", "access_token", "auth", "authorization",
    "password", "passwd", "pwd", "secret", "client_secret", "sig", "signature", "subscription-key",
    "x-amz-signature", "x-amz-credential", "x-amz-security-token",
})


class FetchError(Exception):
    """The fetch was refused or failed. `reason` is a stable code for callers and tests; the
    message is safe to show the person who set the source: it names a host and never a path, a
    query, a resolved address or any part of an answer's body. `status` is set for `http_status`."""

    def __init__(self, reason: str, message: str, *, status: int | None = None):
        super().__init__(message)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Target:
    """A parsed address. `url` is the normalised form to store; `path_qs` never reaches a log.
    Only `parse_url` makes one."""
    url: str
    scheme: str      # "https" or "http"
    host: str        # lower-case, no trailing dot, no brackets
    port: int
    path_qs: str     # "/path?query" as typed (the HTTP client may still tidy dot segments and escapes)

    @property
    def default_port(self) -> int:
        return 443 if self.scheme == "https" else 80

    @property
    def host_port(self) -> str:
        """The Host header: the name, with the port only when it is not the scheme's own."""
        h = _bracket(self.host)
        return h if self.port == self.default_port else f"{h}:{self.port}"


@dataclass(frozen=True)
class InsideApproval:
    """What an administrator's approval of one inside host and port allows."""
    allow_http: bool = False
    ca_pem: str | None = None    # an extra certificate authority to trust for this host


async def _no_inside(host: str, port: int) -> InsideApproval | None:
    return None


async def _no_addresses() -> frozenset[str]:
    return frozenset()


@dataclass(frozen=True)
class Policy:
    """What the caller knows that this module does not.

    `inside(host, port)`   the approval for an inside host and port, or None when there is none;
    `never_hosts`          names that belong to this deployment, lower-case;
    `never_addresses()`    the addresses those names resolve to;
    `resolver`             the DNS seam (tests replace it).

    The default policy approves no inside host, so only public addresses can be fetched."""
    inside: Callable[[str, int], Awaitable[InsideApproval | None]] = _no_inside
    never_hosts: frozenset[str] = frozenset()
    never_addresses: Callable[[], Awaitable[frozenset[str]]] = _no_addresses
    resolver: Resolver = default_resolver


@dataclass(frozen=True)
class Limits:
    connect_timeout_s: float = 10.0
    total_timeout_s: float = 60.0    # the whole fetch, redirects included
    max_redirects: int = 3


@dataclass(frozen=True)
class Checked:
    addr: str                          # the address the connection is opened to
    inside: bool                       # any resolved address is on a private range
    approval: InsideApproval | None    # set when `inside`


@dataclass(frozen=True)
class Fetched:
    content: bytes            # the body, decompressed, at most `max_bytes`
    host: str                 # the host that finally answered (after redirects)
    redirects: int
    content_type: str | None
    wire_bytes: int           # bytes received for the final answer, before decompression


# ---------------------------------------------------------------------------------------------
# 1. Parse
# ---------------------------------------------------------------------------------------------
def _bracket(host: str) -> str:
    return f"[{host}]" if ":" in host else host


def parse_url(url: object) -> Target:
    if not isinstance(url, str):
        raise FetchError("bad_url", "the address must be text")
    if not url:
        raise FetchError("bad_url", "an address is required")
    if len(url) > MAX_URL_LEN:
        raise FetchError("bad_url", f"the address is longer than {MAX_URL_LEN} characters")
    if "\\" in url or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        raise FetchError("bad_url", "the address contains a space, a control character or a backslash")

    try:
        parts = urlsplit(url)
    except ValueError:
        raise FetchError("bad_url", "the address could not be read") from None
    scheme = parts.scheme.lower()
    if scheme not in ("https", "http"):
        raise FetchError("bad_scheme", "the address must start with https://")
    if "@" in parts.netloc:
        raise FetchError("bad_url", "a user name or password is not allowed in the address")
    try:
        hostname, port = parts.hostname, parts.port
    except ValueError:
        raise FetchError("bad_url", "the port in the address is not a number") from None
    host = (hostname or "").lower().rstrip(".")
    if not host:
        raise FetchError("bad_url", "the address has no host")
    # Brackets are for a plain IPv6 address only: no zone id, no other bracketed form.
    if "%" in host or (("[" in parts.netloc or "]" in parts.netloc) and ":" not in host):
        raise FetchError("bad_host", "the host name in the address is not valid")

    default = 443 if scheme == "https" else 80
    if port is None:
        port = default
    if not (port == default or 1024 <= port <= 65535):
        raise FetchError("bad_port", f"the port must be {default} or between 1024 and 65535")

    if is_ip_literal(host):
        # One spelling per address, so the same machine is always looked up under the same text.
        literal = ipaddress.ip_address(host)
        if isinstance(literal, ipaddress.IPv6Address) and literal.ipv4_mapped is not None:
            literal = literal.ipv4_mapped
        host = str(literal)
    else:
        labels = host.split(".")
        if len(host) > 253 or any(not _LABEL_RE.match(label) for label in labels):
            raise FetchError("bad_host", "the host name in the address is not valid")
        if _NUMERIC_LABEL_RE.match(labels[-1]):
            raise FetchError("bad_host", "the host name in the address is not valid")

    path_qs = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    normalised = f"{scheme}://{_bracket(host)}{'' if port == default else f':{port}'}{path_qs}"
    return Target(url=normalised, scheme=scheme, host=host, port=port, path_qs=path_qs)


def credential_param(target: Target) -> str | None:
    """The name of the first query parameter that looks like a key or a signature, or None. For
    the address a person saves; a redirect is not held to it, because a public download often
    redirects to a short-lived signed address."""
    query = target.path_qs.partition("?")[2]
    for name, _value in parse_qsl(query, keep_blank_values=True):
        if name.lower() in _CREDENTIAL_PARAMS:
            return name
    return None


# ---------------------------------------------------------------------------------------------
# 2–3. Check: resolve once, classify every address, ask for an approval when inside
# ---------------------------------------------------------------------------------------------
async def check(target: Target, policy: Policy, *, start: Target | None = None,
                start_inside: bool = False) -> Checked:
    """Judge one address. `start` is None for the address the fetch began with; for a redirect it
    is that first address, and `start_inside` says whether the fetch began on an approved inside
    host and has stayed on it."""
    host = target.host
    refused = FetchError("address_denied",
                         f"'{host}' is a local or reserved address, or part of this Talus deployment, and cannot be a source")
    if host == "localhost" or host.endswith(".localhost") or host in policy.never_hosts:
        raise refused
    try:
        addrs = await resolve_addresses(host, target.port, resolver=policy.resolver)
    except EgressRefused as exc:
        raise FetchError(exc.reason, str(exc)) from None

    never: set[str] = set()
    for own in await policy.never_addresses():
        never |= address_forms(own)
    inside_addr: str | None = None
    for addr in addrs:
        # Every address counts: one refused address refuses the name, whichever comes first.
        if is_denied_address(addr, allow_private=True) or address_forms(addr) & never:
            raise refused
        if inside_addr is None and is_denied_address(addr, allow_private=False):
            inside_addr = addr
    inside = inside_addr is not None

    approval: InsideApproval | None = None
    if inside:
        if start is not None and not (start_inside and (host, target.port) == (start.host, start.port)):
            raise FetchError("redirect_inside",
                             f"'{start.host}' sent the request on to an address inside your network; that is not followed")
        approval = await policy.inside(host, target.port)
        if approval is None:
            raise FetchError("inside_not_approved",
                             f"'{host}' is inside your network: an administrator must approve {host} on port {target.port} first")
    if target.scheme == "http" and not (approval is not None and approval.allow_http):
        raise FetchError("scheme_not_https", "the address must start with https://")
    # Unencrypted, it must not leave the network: the private address, wherever the name's answer lists it.
    addr = inside_addr if target.scheme == "http" and inside_addr is not None else addrs[0]
    return Checked(addr=addr, inside=inside, approval=approval)


# ---------------------------------------------------------------------------------------------
# 4–6. Fetch
# ---------------------------------------------------------------------------------------------
_DEFAULT_TLS: ssl.SSLContext | None = None


def tls_context(ca_pem: str | None = None) -> ssl.SSLContext:
    """Certificate verification is always on. `ca_pem` adds one more authority to trust (an
    organization's own, for an inside host); it never replaces verification."""
    global _DEFAULT_TLS
    if not ca_pem:
        if _DEFAULT_TLS is None:
            _DEFAULT_TLS = _new_tls_context()
        return _DEFAULT_TLS
    ctx = _new_tls_context()
    try:
        ctx.load_verify_locations(cadata=ca_pem)
    except (ssl.SSLError, ValueError, TypeError):
        raise FetchError("bad_certificate", "that certificate could not be read") from None
    return ctx


def _new_tls_context() -> ssl.SSLContext:
    ctx = httpx.create_ssl_context(trust_env=False)
    ctx.keylog_filename = None    # nothing in the environment makes this client write its session keys out
    return ctx


class _Body:
    """Collects the answer, inflating gzip in bounded steps, and stops at the ceiling."""

    def __init__(self, encoding: str, max_bytes: int, host: str):
        self._gzip = encoding == "gzip"
        self._inflater = zlib.decompressobj(16 + zlib.MAX_WBITS) if self._gzip else None
        self._max = max_bytes
        self._host = host
        self._midstream = False    # inside a gzip member that has not ended yet
        self.data = bytearray()
        self.wire = 0

    def _add(self, piece: bytes) -> None:
        self.data += piece
        if len(self.data) > self._max:
            raise FetchError("too_large", f"the answer from '{self._host}' is larger than the limit")

    def feed(self, chunk: bytes) -> None:
        self.wire += len(chunk)
        # Compressed bytes that inflate to little or nothing are held to the same ceiling.
        if self.wire > self._max + _INFLATE_STEP:
            raise FetchError("too_large", f"the answer from '{self._host}' is larger than the limit")
        if not self._gzip:
            self._add(chunk)
            return
        pending = chunk
        while True:
            try:
                piece = self._inflater.decompress(pending, _INFLATE_STEP)
            except zlib.error:
                raise FetchError("bad_encoding", f"the answer from '{self._host}' could not be decompressed") from None
            self._midstream = True
            self._add(piece)
            if self._inflater.eof:
                # A second gzip member may follow the first.
                pending = self._inflater.unused_data
                self._inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
                self._midstream = False
                if not pending:
                    return
                continue
            pending = self._inflater.unconsumed_tail
            # A full step with no input left may still have output waiting: ask again.
            if not pending and len(piece) < _INFLATE_STEP:
                return

    def finish(self) -> bytes:
        if self._midstream:
            raise FetchError("bad_encoding", f"the answer from '{self._host}' ended before it was complete")
        return bytes(self.data)


async def _get_once(target: Target, checked: Checked, *, max_bytes: int, limits: Limits, accept: str,
                    transport: httpx.AsyncBaseTransport | None) -> tuple[str | None, Fetched | None]:
    """One request to the checked address. Returns (location, None) for a redirect and
    (None, Fetched) for a 2xx answer."""
    host = target.host
    pinned = f"{target.scheme}://{_bracket(checked.addr)}:{target.port}{target.path_qs}"
    headers = {"host": target.host_port, "user-agent": USER_AGENT, "accept": accept, "accept-encoding": "gzip"}
    timeout = httpx.Timeout(limits.total_timeout_s, connect=limits.connect_timeout_s)
    extensions: dict[str, object] = {"timeout": timeout.as_dict()}
    verify: ssl.SSLContext | bool = True
    if target.scheme == "https":
        verify = tls_context(checked.approval.ca_pem if checked.approval else None)
        if not is_ip_literal(host):
            extensions["sni_hostname"] = host
    try:
        async with httpx.AsyncClient(transport=transport, verify=verify, timeout=timeout,
                                     follow_redirects=False, trust_env=False) as client:
            request = client.build_request("GET", pinned, headers=headers, extensions=extensions)
            response = await client.send(request, stream=True)
            try:
                status = response.status_code
                if status in _REDIRECT_STATUSES:
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError("bad_redirect", f"'{host}' sent the request on without saying where")
                    return location, None
                if not 200 <= status < 300:
                    raise FetchError("http_status", f"'{host}' answered HTTP {status}", status=status)
                encoding = response.headers.get("content-encoding", "identity").strip().lower() or "identity"
                if encoding not in ("identity", "gzip"):
                    raise FetchError("bad_encoding", f"the answer from '{host}' is compressed in a way that is not read")
                declared = response.headers.get("content-length", "")
                if encoding == "identity" and declared.isdigit() and int(declared) > max_bytes:
                    raise FetchError("too_large", f"the answer from '{host}' is larger than the limit")
                body = _Body(encoding, max_bytes, host)
                async for chunk in response.aiter_raw():
                    body.feed(chunk)
                return None, Fetched(content=body.finish(), host=host, redirects=0,
                                     content_type=response.headers.get("content-type"), wire_bytes=body.wire)
            finally:
                await response.aclose()
    except FetchError:
        raise
    except httpx.TimeoutException:
        raise FetchError("timeout", f"'{host}' did not answer in time") from None
    except Exception as exc:  # noqa: BLE001 — whatever the other server provokes, the caller gets a FetchError
        # The exception's text can repeat the whole address; only its kind is passed on.
        raise FetchError("fetch_failed", f"'{host}' could not be fetched ({type(exc).__name__})") from None


async def _fetch(target: Target, policy: Policy, *, max_bytes: int, limits: Limits, accept: str,
                 transport: httpx.AsyncBaseTransport | None) -> Fetched:
    start, stayed_inside, redirects = target, False, 0
    while True:
        checked = await check(target, policy, start=None if redirects == 0 else start, start_inside=stayed_inside)
        # True only while the fetch began on an approved inside host and every hop has been inside.
        stayed_inside = checked.inside and (redirects == 0 or stayed_inside)
        location, fetched = await _get_once(target, checked, max_bytes=max_bytes, limits=limits,
                                            accept=accept, transport=transport)
        if fetched is not None:
            return Fetched(content=fetched.content, host=fetched.host, redirects=redirects,
                           content_type=fetched.content_type, wire_bytes=fetched.wire_bytes)
        redirects += 1
        if redirects > limits.max_redirects:
            raise FetchError("too_many_redirects", f"'{start.host}' sent the request on more than {limits.max_redirects} times")
        try:
            following = parse_url(urljoin(target.url, location))
        except (FetchError, ValueError):
            raise FetchError("bad_redirect", f"'{target.host}' sent the request on to an address that is not accepted") from None
        if target.scheme == "https" and following.scheme == "http":
            raise FetchError("redirect_downgrade", f"'{target.host}' sent the request on to an address without https")
        target = following


async def fetch(url: str, policy: Policy, *, max_bytes: int, limits: Limits = Limits(),
                accept: str = "application/json",
                transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    """GET `url` under the rules in the module docstring and return the body, or raise
    `FetchError`. The address is always parsed here, from text. `transport` is the test seam;
    production passes none. An error raised by the policy's own callbacks is not turned into a
    `FetchError`: it is the caller's, and passes through."""
    target = parse_url(url)
    try:
        async with asyncio.timeout(limits.total_timeout_s) as deadline:
            return await _fetch(target, policy, max_bytes=max_bytes, limits=limits, accept=accept, transport=transport)
    except TimeoutError:
        if not deadline.expired():
            raise
        raise FetchError("timeout", f"'{target.host}' did not answer in time") from None
