"""The checked fetch (`app/netfetch.py`): one GET of an address a person chose, read by the server.

Every case runs through two seams and opens no socket: a stub resolver (what a name resolves to)
and `httpx.MockTransport` (what the other server answers). A refusal must come BEFORE the
transport is touched, so most refusal cases also assert that no request was made.

Run:   cd api && python -m pytest tests/test_netfetch.py -q
"""
from __future__ import annotations

import ast
import asyncio
import gzip
import ssl
from pathlib import Path

import httpx
import pytest

from app import netfetch
from app.netfetch import FetchError, InsideApproval, Limits, Policy

PUBLIC = "93.184.216.34"
PUBLIC_2 = "151.101.1.69"
INSIDE = "10.20.30.40"
INSIDE_2 = "192.168.7.7"
MB = 1024 * 1024


def _run(coro):
    return asyncio.run(coro)


def _resolver(table: dict[str, list[str]]):
    """The DNS seam: each name resolves to the listed addresses. A value may be a list of lists,
    one per lookup, for a name whose answer changes between lookups."""
    calls: dict[str, int] = {}

    async def resolve(host: str, port: int) -> list[str]:
        answer = table[host]
        if answer and isinstance(answer[0], list):
            n = calls.get(host, 0)
            calls[host] = n + 1
            return list(answer[min(n, len(answer) - 1)])
        return list(answer)
    return resolve


def _approvals(table: dict[tuple[str, int], InsideApproval]):
    async def inside(host: str, port: int):
        return table.get((host, port))
    return inside


class Server:
    """The other side: answers by Host header and path, and remembers every request it saw."""

    def __init__(self, routes: dict[tuple[str, str], httpx.Response | object]):
        self.routes = routes
        self.seen: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        answer = self.routes[(request.headers["host"], request.url.path)]
        if callable(answer):
            answer = await answer(request)
        return answer

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def _ok(body: bytes = b'{"type":"FeatureCollection","features":[]}', **headers):
    """A 200 whose body arrives as a stream, in pieces, as it does from a real server. (A response
    built from plain bytes is read, and decoded, before the code under test ever sees it.)"""
    async def pieces():
        for i in range(0, len(body), 4096):
            yield body[i:i + 4096]

    async def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=pieces(), headers={"content-type": "application/json", **headers})
    return answer


def _redirect(location: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": location})


def _fetch(url, *, table, server, approvals=None, never_hosts=frozenset(), never_addresses=frozenset(),
           max_bytes=MB, limits=Limits()):
    async def never():
        return frozenset(never_addresses)
    policy = Policy(inside=_approvals(approvals or {}), never_hosts=frozenset(never_hosts),
                    never_addresses=never, resolver=_resolver(table))
    return _run(netfetch.fetch(url, policy, max_bytes=max_bytes, limits=limits, transport=server.transport))


def _refused(reason: str, url, **kw) -> FetchError:
    server = kw.pop("server", None) or Server({})
    with pytest.raises(FetchError) as exc:
        _fetch(url, server=server, **kw)
    assert exc.value.reason == reason, (exc.value.reason, str(exc.value))
    return exc.value


# ---------------------------------------------------------------------------------------------
# 1. Parse
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url,reason", [
    ("ftp://gis.example.org/a.geojson", "bad_scheme"),
    ("file:///etc/hostname", "bad_scheme"),
    ("gopher://gis.example.org/", "bad_scheme"),
    ("//gis.example.org/a", "bad_scheme"),
    ("https://user:pw@gis.example.org/a", "bad_url"),
    ("https://user@gis.example.org/a", "bad_url"),
    ("https://gis.example.org/a b", "bad_url"),
    ("https://gis.example.org/a\tb", "bad_url"),
    ("https://gis.example.org/a\r\nHost: x", "bad_url"),
    ("https://gis.example.org\\@other.example/", "bad_url"),
    ("https://gis.example.org\\other.example/", "bad_url"),      # a backslash by itself
    ("https://gis.example.org/a\x00b", "bad_url"),               # control characters that are not spaces
    ("https://gis.example.org/a\x7fb", "bad_url"),
    ("https://[2606:2800:220:1::1%25eth0]/", "bad_host"),         # brackets hold a plain IPv6 address only
    ("https://[2606:2800:220:1::1%2]/", "bad_host"),
    ("https://[v1.fe]/", "bad_host"),
    ("https:///a", "bad_url"),
    ("https://gis.example.org:notaport/", "bad_url"),
    ("https://gis.example.org:99999/", "bad_url"),
    ("https://gis.example.org:22/", "bad_port"),
    ("https://gis.example.org:80/", "bad_port"),
    ("http://gis.example.org:443/", "bad_port"),
    ("https://gis_bad.example.org/", "bad_host"),
    ("https://-bad.example.org/", "bad_host"),
    ("https://gis.exämple.org/", "bad_host"),
    ("https://gis%2eexample.org/", "bad_host"),
    ("https://2130706433/", "bad_host"),          # one number is not a host name
    ("https://0x7f000001/", "bad_host"),
    ("https://127.1/", "bad_host"),               # short dotted forms are not literal addresses here
    ("https://gis.example.0x10/", "bad_host"),
    ("https://" + "a" * 2050, "bad_url"),
    ("", "bad_url"),
    (None, "bad_url"),
])
def test_parse_refuses(url, reason):
    with pytest.raises(FetchError) as exc:
        netfetch.parse_url(url)
    assert exc.value.reason == reason


def test_parse_normalises_and_keeps_the_query_as_typed():
    t = netfetch.parse_url("HTTPS://GIS.Example.ORG.:8443/Arc/rest?where=1%3D1&f=geojson#frag")
    assert (t.scheme, t.host, t.port) == ("https", "gis.example.org", 8443)
    assert t.path_qs == "/Arc/rest?where=1%3D1&f=geojson"
    assert t.url == "https://gis.example.org:8443/Arc/rest?where=1%3D1&f=geojson"
    assert t.host_port == "gis.example.org:8443"
    assert netfetch.parse_url("https://gis.example.org").url == "https://gis.example.org/"
    assert netfetch.parse_url("https://gis.example.org").host_port == "gis.example.org"
    v6 = netfetch.parse_url("https://[2606:2800:220:1::1]:6443/x")
    assert (v6.host, v6.host_port) == ("2606:2800:220:1::1", "[2606:2800:220:1::1]:6443")


@pytest.mark.parametrize("typed,host", [
    ("https://[2606:2800:220:1:0:0:0:1]/", "2606:2800:220:1::1"),
    ("https://[2606:2800:0220:0001::0001]/", "2606:2800:220:1::1"),
    ("https://[FD00:0:0:0:0:0:0:10]:6443/", "fd00::10"),
    ("https://[::ffff:10.0.0.5]/", "10.0.0.5"),
    ("https://[::ffff:a00:5]/", "10.0.0.5"),
    ("https://10.0.0.5/", "10.0.0.5"),
])
def test_a_literal_address_has_one_spelling(typed, host):
    """Whatever way an address is written, it is looked up, approved and compared as the same text."""
    assert netfetch.parse_url(typed).host == host


@pytest.mark.parametrize("pem", ["\ufeff-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
                                 "# Montr\u00e9al\n-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"])
def test_a_certificate_that_is_not_plain_text_is_refused_not_an_error(pem):
    with pytest.raises(FetchError) as exc:
        netfetch.tls_context(pem)
    assert exc.value.reason == "bad_certificate"


@pytest.mark.parametrize("url,name", [
    ("https://gis.example.org/q?f=json&token=abc", "token"),
    ("https://gis.example.org/q?API_KEY=abc", "API_KEY"),
    ("https://gis.example.org/q?sig=abc&se=2027", "sig"),
    ("https://gis.example.org/q?X-Amz-Signature=abc", "X-Amz-Signature"),
    ("https://gis.example.org/q?f=geojson&where=1%3D1", None),
    ("https://gis.example.org/monkey?keyword=a", None),
    ("https://gis.example.org/q", None),
])
def test_credential_param(url, name):
    assert netfetch.credential_param(netfetch.parse_url(url)) == name


# ---------------------------------------------------------------------------------------------
# 2. A public address: checked, then fetched from the checked address
# ---------------------------------------------------------------------------------------------
def test_public_fetch_goes_to_the_checked_address_under_the_name():
    server = Server({("gis.example.org", "/data/parcels.geojson"): _ok(b'{"ok":true}')})
    got = _fetch("https://gis.example.org/data/parcels.geojson?v=2", table={"gis.example.org": [PUBLIC]}, server=server)
    assert got.content == b'{"ok":true}' and got.host == "gis.example.org" and got.redirects == 0
    assert got.content_type == "application/json" and got.wire_bytes == len(b'{"ok":true}')
    (req,) = server.seen
    assert str(req.url) == f"https://{PUBLIC}/data/parcels.geojson?v=2"    # the socket: the checked address
    assert req.headers["host"] == "gis.example.org"                            # the name: Host…
    assert req.extensions["sni_hostname"] == "gis.example.org"                 # …and the TLS handshake
    assert req.method == "GET" and req.content == b""
    assert req.headers["user-agent"] == netfetch.USER_AGENT
    assert "cookie" not in req.headers and "authorization" not in req.headers


def test_public_ip_literal_is_fetched_without_dns():
    server = Server({(PUBLIC, "/a"): _ok()})
    _fetch(f"https://{PUBLIC}/a", table={}, server=server)        # an empty table: any lookup would raise
    assert "sni_hostname" not in server.seen[0].extensions


def test_public_http_is_refused_before_any_request():
    server = Server({})
    _refused("scheme_not_https", "http://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server)
    assert server.seen == []


def test_the_user_agent_names_the_product_and_no_version():
    assert "Talus" in netfetch.USER_AGENT and not any(ch.isdigit() for ch in netfetch.USER_AGENT)


# ---------------------------------------------------------------------------------------------
# 3. Refused always — with or without an approval, and before any request
# ---------------------------------------------------------------------------------------------
ANY_APPROVAL = InsideApproval(allow_http=True)


@pytest.mark.parametrize("url,table", [
    ("https://localhost/a", {}),
    ("https://db.localhost/a", {}),
    ("https://127.0.0.1/a", {}),
    ("https://[::1]/a", {}),
    ("https://[::ffff:127.0.0.1]/a", {}),
    ("https://169.254.169.254/latest/meta-data", {}),
    ("https://[fe80::1]/a", {}),
    ("https://0.0.0.0/a", {}),
    ("https://224.0.0.1/a", {}),
    ("https://192.0.2.10/a", {}),
    ("https://[64:ff9b::7f00:1]/a", {}),
    ("https://looks-public.example.org/a", {"looks-public.example.org": ["127.0.0.1"]}),
    ("https://looks-public.example.org/a", {"looks-public.example.org": ["169.254.169.254"]}),
    ("https://looks-public.example.org/a", {"looks-public.example.org": [PUBLIC, "127.0.0.1"]}),
    ("https://looks-public.example.org/a", {"looks-public.example.org": [INSIDE, "::1"]}),
])
def test_refused_always_even_when_approved(url, table):
    server = Server({})
    target = netfetch.parse_url(url)
    _refused("address_denied", url, table=table, server=server,
             approvals={(target.host, target.port): ANY_APPROVAL})
    assert server.seen == []


def test_the_deployments_own_services_are_refused_by_name_and_by_address():
    server = Server({})
    # by name, whatever it resolves to
    _refused("address_denied", "https://postgres:5432/", table={"postgres": [PUBLIC]}, server=server,
             never_hosts={"postgres"})
    # by address: another name, or a literal, for the same machine — in every notation, on either side
    for never in ({"172.18.0.5"}, {"::ffff:172.18.0.5"}, {"::FFFF:AC12:5"}):
        for url, table in [("https://alias.example.org/", {"alias.example.org": ["172.18.0.5"]}),
                           ("https://alias.example.org/", {"alias.example.org": ["64:ff9b::ac12:5"]}),
                           ("https://172.18.0.5/", {}),
                           ("https://[::ffff:172.18.0.5]/", {}),
                           ("https://[64:ff9b::ac12:5]/", {}),
                           ("https://[2002:ac12:5::]/", {})]:
            target = netfetch.parse_url(url)
            _refused("address_denied", url, table=table, server=server, never_addresses=never,
                     approvals={(target.host, target.port): ANY_APPROVAL})
    # a public v6 address of the deployment's own, written two ways
    _refused("address_denied", "https://[2606:2800:220:1:0:0:0:1]/", table={}, server=server,
             never_addresses={"2606:2800:220:1::1"})
    assert server.seen == []


def test_a_name_that_does_not_resolve():
    _refused("dns_failed", "https://nowhere.example.org/", table={"nowhere.example.org": []})


# ---------------------------------------------------------------------------------------------
# 4. Inside the network: only with an approval for that host AND port
# ---------------------------------------------------------------------------------------------
def test_inside_is_refused_without_an_approval_and_before_any_request():
    server = Server({})
    for url, table in [(f"https://{INSIDE}/a", {}),
                       ("https://gis.cityhall.example/a", {"gis.cityhall.example": [INSIDE]}),
                       ("https://[fd00::10]/a", {}),
                       ("https://100.64.1.1/a", {})]:
        err = _refused("inside_not_approved", url, table=table, server=server)
        assert "administrator" in str(err)
    assert server.seen == []


def test_a_name_with_one_inside_address_is_an_inside_host():
    """Decided by the addresses, not by how the name looks: one private address among public ones
    makes the host an inside host, so it needs an approval."""
    _refused("inside_not_approved", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC, INSIDE]})


def test_inside_works_once_that_host_and_port_are_approved():
    server = Server({("gis.cityhall.example:6443", "/arcgis/rest"): _ok(b"{}")})
    table = {"gis.cityhall.example": [INSIDE]}
    approvals = {("gis.cityhall.example", 6443): InsideApproval()}
    got = _fetch("https://gis.cityhall.example:6443/arcgis/rest", table=table, server=server, approvals=approvals)
    assert got.content == b"{}"
    assert str(server.seen[0].url) == f"https://{INSIDE}:6443/arcgis/rest"
    assert server.seen[0].extensions["sni_hostname"] == "gis.cityhall.example"
    # the approval is for that port only
    _refused("inside_not_approved", "https://gis.cityhall.example:8443/arcgis/rest", table=table, approvals=approvals)
    _refused("inside_not_approved", "https://gis.cityhall.example/arcgis/rest", table=table, approvals=approvals)
    # and for that host only
    _refused("inside_not_approved", "https://other.cityhall.example:6443/", approvals=approvals,
             table={"other.cityhall.example": [INSIDE]})


def test_plain_http_only_for_an_approved_inside_host_that_allows_it():
    table = {"gis.cityhall.example": [INSIDE]}
    _refused("scheme_not_https", "http://gis.cityhall.example:6080/a", table=table,
             approvals={("gis.cityhall.example", 6080): InsideApproval(allow_http=False)})
    server = Server({("gis.cityhall.example:6080", "/a"): _ok(b"{}")})
    _fetch("http://gis.cityhall.example:6080/a", table=table, server=server,
           approvals={("gis.cityhall.example", 6080): InsideApproval(allow_http=True)})
    assert str(server.seen[0].url) == f"http://{INSIDE}:6080/a"
    assert "sni_hostname" not in server.seen[0].extensions


@pytest.mark.parametrize("answer", [[PUBLIC, INSIDE], [INSIDE, PUBLIC], ["2606:4700::1111", INSIDE]])
def test_plain_http_goes_to_the_private_address_of_a_machine_that_also_has_a_public_one(answer):
    table = {"gis.cityhall.example": answer}
    server = Server({("gis.cityhall.example:6080", "/a"): _ok(b"{}")})
    _fetch("http://gis.cityhall.example:6080/a", table=table, server=server,
           approvals={("gis.cityhall.example", 6080): InsideApproval(allow_http=True)})
    assert [str(r.url) for r in server.seen] == [f"http://{INSIDE}:6080/a"]


def test_over_https_the_first_address_is_used_as_before():
    server = Server({("gis.cityhall.example:6443", "/a"): _ok(b"{}")})
    _fetch("https://gis.cityhall.example:6443/a", table={"gis.cityhall.example": [PUBLIC, INSIDE]}, server=server,
           approvals={("gis.cityhall.example", 6443): InsideApproval(allow_http=True)})
    assert [str(r.url) for r in server.seen] == [f"https://{PUBLIC}:6443/a"]


def test_an_approval_does_not_make_a_public_host_fetchable_over_http():
    _refused("scheme_not_https", "http://gis.example.org:8080/a", table={"gis.example.org": [PUBLIC]},
             approvals={("gis.example.org", 8080): InsideApproval(allow_http=True)})


def test_the_check_runs_at_every_fetch_not_once():
    """A name that was public when the source was saved and resolves inside later is refused
    later: each fetch resolves and judges the name again."""
    table = {"gis.example.org": [[PUBLIC], [INSIDE]]}
    server = Server({("gis.example.org", "/a"): _ok()})
    async def never():
        return frozenset()
    policy = Policy(resolver=_resolver(table), never_addresses=never)
    _run(netfetch.fetch("https://gis.example.org/a", policy, max_bytes=MB, transport=server.transport))
    with pytest.raises(FetchError) as exc:
        _run(netfetch.fetch("https://gis.example.org/a", policy, max_bytes=MB, transport=server.transport))
    assert exc.value.reason == "inside_not_approved"
    assert len(server.seen) == 1


def test_each_fetch_resolves_the_name_exactly_once():
    lookups = []

    async def resolve(host, port):
        lookups.append(host)
        return [PUBLIC]
    server = Server({("gis.example.org", "/a"): _ok()})
    _run(netfetch.fetch("https://gis.example.org/a", Policy(resolver=resolve), max_bytes=MB, transport=server.transport))
    assert lookups == ["gis.example.org"]


def test_a_bad_certificate_authority_is_refused_and_none_is_the_default():
    with pytest.raises(FetchError) as exc:
        netfetch.tls_context("-----BEGIN CERTIFICATE-----\nnot a certificate\n-----END CERTIFICATE-----\n")
    assert exc.value.reason == "bad_certificate"
    ctx = netfetch.tls_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True


def test_the_tls_context_writes_no_session_keys_whatever_the_environment_says(monkeypatch, tmp_path):
    keylog = tmp_path / "keys.txt"
    monkeypatch.setenv("SSLKEYLOGFILE", str(keylog))
    monkeypatch.setattr(netfetch, "_DEFAULT_TLS", None)
    assert netfetch.tls_context().keylog_filename is None


class _ClientSpy(httpx.AsyncClient):
    """Records how the client was built. The mock transport never opens a socket, so whether
    the certificate is verified can only be seen in what the client was given."""
    built: list[dict] = []

    def __init__(self, **kwargs):
        _ClientSpy.built.append(kwargs)
        super().__init__(**kwargs)


def test_every_https_fetch_verifies_the_certificate(monkeypatch):
    _ClientSpy.built = []
    monkeypatch.setattr(netfetch.httpx, "AsyncClient", _ClientSpy)
    server = Server({("hub.example.org", "/a"): _redirect("https://files.example.net/x"),
                     ("files.example.net", "/x"): _ok()})
    _fetch("https://hub.example.org/a", server=server, limits=Limits(connect_timeout_s=7.0),
           table={"hub.example.org": [PUBLIC], "files.example.net": [PUBLIC_2]})
    assert len(_ClientSpy.built) == 2
    for kwargs in _ClientSpy.built:
        ctx = kwargs["verify"]
        assert isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        assert kwargs["timeout"].connect == 7.0


def test_an_approvals_certificate_authority_is_the_one_used_for_that_host(monkeypatch):
    _ClientSpy.built = []
    asked: list[str | None] = []
    marker = ssl.create_default_context()

    def spy(ca_pem=None):
        asked.append(ca_pem)
        return marker
    monkeypatch.setattr(netfetch.httpx, "AsyncClient", _ClientSpy)
    monkeypatch.setattr(netfetch, "tls_context", spy)
    server = Server({("gis.cityhall.example:6443", "/a"): _ok()})
    _fetch("https://gis.cityhall.example:6443/a", table={"gis.cityhall.example": [INSIDE]}, server=server,
           approvals={("gis.cityhall.example", 6443): InsideApproval(ca_pem="THE-CITY-CA")})
    assert asked == ["THE-CITY-CA"] and _ClientSpy.built[0]["verify"] is marker


def test_the_connection_goes_to_the_first_checked_address():
    server = Server({("gis.example.org", "/a"): _ok()})
    _fetch("https://gis.example.org/a", table={"gis.example.org": [PUBLIC, PUBLIC_2]}, server=server)
    assert server.seen[0].url.host == PUBLIC


def test_the_address_is_always_parsed_from_text():
    """A ready-made Target is not accepted: nothing reaches the fetch without going through the parser."""
    made = netfetch.Target(url="x", scheme="https", host="gis.example.org", port=22, path_qs="@files.example.net/x")
    _refused("bad_url", made, table={"gis.example.org": [PUBLIC]})


def test_an_error_from_the_policy_itself_is_not_blamed_on_the_other_server():
    async def inside(host, port):
        raise TimeoutError("the approvals lookup timed out")

    async def resolve(host, port):
        return [INSIDE]
    with pytest.raises(TimeoutError) as exc:
        _run(netfetch.fetch("https://gis.cityhall.example/a", Policy(inside=inside, resolver=resolve), max_bytes=MB,
                            transport=Server({}).transport))
    assert not isinstance(exc.value, FetchError) and "approvals lookup" in str(exc.value)


# ---------------------------------------------------------------------------------------------
# 5. Redirects: every hop is a new address under the same rules
# ---------------------------------------------------------------------------------------------
def test_a_public_redirect_is_followed_and_each_hop_is_checked_and_pinned():
    server = Server({
        ("hub.example.org", "/datasets/zoning.geojson"): _redirect("https://files.example.net/blob/zoning?X-Amz-Signature=s"),
        ("files.example.net", "/blob/zoning"): _ok(b"[1]"),
    })
    got = _fetch("https://hub.example.org/datasets/zoning.geojson", server=server,
                 table={"hub.example.org": [PUBLIC], "files.example.net": [PUBLIC_2]})
    assert got.content == b"[1]" and got.redirects == 1 and got.host == "files.example.net"
    assert [str(r.url) for r in server.seen] == [f"https://{PUBLIC}/datasets/zoning.geojson",
                                                f"https://{PUBLIC_2}/blob/zoning?X-Amz-Signature=s"]
    assert server.seen[1].extensions["sni_hostname"] == "files.example.net"


def test_a_relative_redirect_stays_on_the_host():
    server = Server({("gis.example.org", "/a"): _redirect("/b?x=1", 307), ("gis.example.org", "/b"): _ok(b"[2]")})
    got = _fetch("https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server)
    assert got.content == b"[2]" and str(server.seen[1].url) == f"https://{PUBLIC}/b?x=1"


@pytest.mark.parametrize("location,table,reason", [
    ("https://127.0.0.1/a", {}, "address_denied"),
    ("https://169.254.169.254/latest/meta-data", {}, "address_denied"),
    ("https://localhost/a", {}, "address_denied"),
    (f"https://{INSIDE}/a", {}, "redirect_inside"),
    ("https://gis.cityhall.example:6443/a", {"gis.cityhall.example": [INSIDE]}, "redirect_inside"),   # approved, and still not followed
    ("http://files.example.net/a", {"files.example.net": [PUBLIC_2]}, "redirect_downgrade"),
    ("ftp://files.example.net/a", {}, "bad_redirect"),
    ("https://user:pw@files.example.net/a", {}, "bad_redirect"),
    ("https://files.example.net:22/a", {}, "bad_redirect"),
])
def test_a_public_address_cannot_redirect_to_these(location, table, reason):
    server = Server({("hub.example.org", "/a"): _redirect(location)})
    _refused(reason, "https://hub.example.org/a", server=server,
             table={"hub.example.org": [PUBLIC], **table},
             approvals={("gis.cityhall.example", 6443): InsideApproval(), (INSIDE, 443): InsideApproval()})
    assert len(server.seen) == 1          # the first answer only: nothing was sent to the second address


def test_an_inside_host_may_redirect_to_itself_or_out_but_not_to_another_inside_host():
    table = {"gis.cityhall.example": [INSIDE], "other.cityhall.example": [INSIDE_2], "files.example.net": [PUBLIC_2]}
    approvals = {("gis.cityhall.example", 6443): InsideApproval(), ("other.cityhall.example", 6443): InsideApproval()}
    host = "gis.cityhall.example:6443"
    # to itself, same port
    server = Server({(host, "/a"): _redirect("/a/"), (host, "/a/"): _ok(b"[3]")})
    assert _fetch(f"https://{host}/a", table=table, server=server, approvals=approvals).content == b"[3]"
    # out to a public address: judged as any public address
    server = Server({(host, "/a"): _redirect("https://files.example.net/x"), ("files.example.net", "/x"): _ok(b"[4]")})
    assert _fetch(f"https://{host}/a", table=table, server=server, approvals=approvals).content == b"[4]"
    # to another inside host, though that one is approved too
    server = Server({(host, "/a"): _redirect("https://other.cityhall.example:6443/a")})
    _refused("redirect_inside", f"https://{host}/a", table=table, server=server, approvals=approvals)
    # to another port on itself
    server = Server({(host, "/a"): _redirect("https://gis.cityhall.example:8443/a")})
    _refused("redirect_inside", f"https://{host}/a", table=table, server=server,
             approvals={**approvals, ("gis.cityhall.example", 8443): InsideApproval()})
    assert len(server.seen) == 1


def test_once_a_fetch_has_left_the_network_it_does_not_come_back_in():
    """The approval covers what was typed. After a public hop, the next address is the public
    server's choice, so an inside landing is refused even on the approved host and port."""
    table = {"gis.cityhall.example": [INSIDE], "files.example.net": [PUBLIC_2]}
    host = "gis.cityhall.example:6443"
    server = Server({(host, "/a"): _redirect("https://files.example.net/x"),
                     ("files.example.net", "/x"): _redirect(f"https://{host}/another/path")})
    _refused("redirect_inside", f"https://{host}/a", table=table, server=server,
             approvals={("gis.cityhall.example", 6443): InsideApproval()})
    assert len(server.seen) == 2


def test_a_public_start_cannot_redirect_to_its_own_name_once_that_name_resolves_inside():
    table = {"gis.example.org": [[PUBLIC], [INSIDE]]}
    server = Server({("gis.example.org", "/a"): _redirect("/b")})
    _refused("redirect_inside", "https://gis.example.org/a", table=table, server=server,
             approvals={("gis.example.org", 443): InsideApproval()})
    assert len(server.seen) == 1


def test_an_inside_host_that_allows_http_still_cannot_be_sent_from_https_to_http():
    table = {"gis.cityhall.example": [INSIDE]}
    host = "gis.cityhall.example:6443"
    server = Server({(host, "/a"): _redirect(f"http://{host}/a")})
    _refused("redirect_downgrade", f"https://{host}/a", table=table, server=server,
             approvals={("gis.cityhall.example", 6443): InsideApproval(allow_http=True)})
    assert len(server.seen) == 1


@pytest.mark.parametrize("location", ["https:foo", "mailto:someone@example.org", "data:,x",
                                      "https://xn--a.example/", "https://[::1"])
def test_a_redirect_that_is_not_an_address_is_an_ordinary_failure(location):
    server = Server({("gis.example.org", "/a"): _redirect(location)})
    with pytest.raises(FetchError) as exc:
        _fetch("https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server)
    assert exc.value.reason in ("bad_redirect", "fetch_failed", "bad_host", "dns_failed"), exc.value.reason
    assert len(server.seen) == 1


def test_no_more_redirects_than_the_limit():
    routes = {("gis.example.org", f"/{n}"): _redirect(f"/{n + 1}") for n in range(6)}
    server = Server(routes)
    _refused("too_many_redirects", "https://gis.example.org/0", table={"gis.example.org": [PUBLIC]}, server=server)
    assert len(server.seen) == Limits().max_redirects + 1
    server = Server({**routes, ("gis.example.org", "/3"): _ok(b"[5]")})
    assert _fetch("https://gis.example.org/0", table={"gis.example.org": [PUBLIC]}, server=server).redirects == 3


def test_a_redirect_without_a_location():
    server = Server({("gis.example.org", "/a"): httpx.Response(302)})
    _refused("bad_redirect", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server)


def test_a_redirect_target_is_resolved_and_judged_when_it_is_followed():
    """The second host is looked up only when the redirect names it, and judged then."""
    table = {"hub.example.org": [PUBLIC], "files.example.net": ["127.0.0.1"]}
    server = Server({("hub.example.org", "/a"): _redirect("https://files.example.net/x")})
    _refused("address_denied", "https://hub.example.org/a", table=table, server=server)
    assert len(server.seen) == 1


# ---------------------------------------------------------------------------------------------
# 6. Ceilings: size after decompression, time, and answers that are not 2xx
# ---------------------------------------------------------------------------------------------
def test_an_answer_over_the_limit_is_refused():
    server = Server({("gis.example.org", "/a"): _ok(b"x" * 5000)})
    _refused("too_large", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server, max_bytes=4999)
    server = Server({("gis.example.org", "/a"): _ok(b"x" * 5000)})
    assert len(_fetch("https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server, max_bytes=5000).content) == 5000


def test_a_declared_length_over_the_limit_is_refused_without_reading():
    produced = 0

    async def pieces():
        nonlocal produced
        produced += 1
        yield b"x"

    async def answer(request):
        return httpx.Response(200, content=pieces(), headers={"content-length": str(50 * MB)})
    server = Server({("gis.example.org", "/a"): answer})
    _refused("too_large", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server, max_bytes=MB)
    assert produced == 0


def test_inflating_never_holds_much_more_than_the_limit():
    """All of a small compressed piece is not inflated at once: the ceiling is met in steps."""
    body = netfetch._Body("gzip", MB, "gis.example.org")
    with pytest.raises(FetchError) as exc:
        body.feed(gzip.compress(b"\0" * (64 * MB)))
    assert exc.value.reason == "too_large"
    assert len(body.data) <= MB + netfetch._INFLATE_STEP


def test_compressed_bytes_that_inflate_to_nothing_are_held_to_the_limit_too():
    empty_member = gzip.compress(b"")
    sent = 0

    async def endless():
        nonlocal sent
        while True:
            sent += 1
            await asyncio.sleep(0)       # as a real connection does between reads
            yield empty_member * 1024

    async def answer(request):
        return httpx.Response(200, content=endless(), headers={"content-encoding": "gzip"})
    server = Server({("gis.example.org", "/a"): answer})
    # The deadline is short so that, without the ceiling, this fails as a timeout instead of running on.
    _refused("too_large", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server,
             max_bytes=64 * 1024, limits=Limits(total_timeout_s=2.0))
    assert sent < 20


@pytest.mark.parametrize("error", [ssl.SSLError("bad record mac"), OSError("connection reset"), RuntimeError("anything")])
def test_any_error_while_reading_the_answer_is_a_fetch_error(error):
    async def pieces():
        yield b"["
        raise error

    async def answer(request):
        return httpx.Response(200, content=pieces())
    server = Server({("gis.example.org", "/private/path"): answer})
    err = _refused("fetch_failed", "https://gis.example.org/private/path", table={"gis.example.org": [PUBLIC]}, server=server)
    assert "gis.example.org" in str(err) and "private/path" not in str(err)


def test_an_answer_that_never_ends_stops_at_the_limit():
    produced = 0

    async def endless():
        nonlocal produced
        while True:
            produced += 1
            yield b"x" * 1024

    async def answer(request):
        return httpx.Response(200, content=endless())
    server = Server({("gis.example.org", "/a"): answer})
    _refused("too_large", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server, max_bytes=10 * 1024)
    assert produced <= 12            # it stopped reading; it did not drain the stream


def test_the_limit_counts_bytes_after_decompression():
    small_on_the_wire = gzip.compress(b"\0" * (8 * MB))
    assert len(small_on_the_wire) < 16 * 1024
    server = Server({("gis.example.org", "/a"): _ok(small_on_the_wire, **{"content-encoding": "gzip"})})
    _refused("too_large", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server, max_bytes=MB)


def test_a_compressed_answer_under_the_limit_arrives_whole():
    body = b"".join(b'{"n":%d}' % n for n in range(200000))
    packed = gzip.compress(body)
    server = Server({("gis.example.org", "/a"): _ok(packed, **{"content-encoding": "gzip"})})
    got = _fetch("https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server, max_bytes=4 * MB)
    assert got.content == body and got.wire_bytes == len(packed)
    assert server.seen[0].headers["accept-encoding"] == "gzip"
    # all zeros, in one piece: output far larger than one inflate step for almost no input
    zeros = b"\0" * (3 * MB)
    server = Server({("gis.example.org", "/a"): _ok(gzip.compress(zeros), **{"content-encoding": "gzip"})})
    assert _fetch("https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server, max_bytes=4 * MB).content == zeros
    # two gzip members back to back
    server = Server({("gis.example.org", "/a"): _ok(gzip.compress(b"[1,") + gzip.compress(b"2]"), **{"content-encoding": "gzip"})})
    assert _fetch("https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server).content == b"[1,2]"


@pytest.mark.parametrize("body,encoding", [
    (gzip.compress(b"x" * 100000)[:-20], "gzip"),     # cut short
    (b"this is not gzip", "gzip"),
    (b"anything", "br"),
    (b"anything", "deflate"),
])
def test_an_answer_that_cannot_be_decompressed(body, encoding):
    server = Server({("gis.example.org", "/a"): _ok(body, **{"content-encoding": encoding})})
    _refused("bad_encoding", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server)


def test_an_answer_that_does_not_come_in_time():
    async def slow(request):
        await asyncio.sleep(5)
        return _ok()
    server = Server({("gis.example.org", "/a"): slow})
    err = _refused("timeout", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server,
                   limits=Limits(total_timeout_s=0.05))
    assert "gis.example.org" in str(err)


def test_the_deadline_covers_an_answer_that_trickles():
    async def trickle():
        while True:
            await asyncio.sleep(0.02)
            yield b"x"

    async def answer(request):
        return httpx.Response(200, content=trickle())
    server = Server({("gis.example.org", "/a"): answer})
    _refused("timeout", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server,
             limits=Limits(total_timeout_s=0.2))


def test_the_deadline_covers_the_redirects_too():
    async def slow_redirect(request):
        await asyncio.sleep(0.08)
        return _redirect(request.url.path + "x")
    server = Server({("gis.example.org", "/a" + "x" * n): slow_redirect for n in range(5)})
    _refused("timeout", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server,
             limits=Limits(total_timeout_s=0.2, max_redirects=10))


@pytest.mark.parametrize("status", [300, 304, 400, 401, 403, 404, 500, 503])
def test_an_answer_that_is_not_2xx_is_an_error_and_its_body_is_not_kept(status):
    server = Server({("gis.example.org", "/a"): httpx.Response(status, content=b"SECRET-BODY from the other server")})
    err = _refused("http_status", "https://gis.example.org/a", table={"gis.example.org": [PUBLIC]}, server=server)
    assert err.status == status and "SECRET-BODY" not in str(err)


def test_a_connection_failure_names_the_host_only():
    async def broken(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")
    server = Server({("gis.example.org", "/private/path"): broken})
    err = _refused("fetch_failed", "https://gis.example.org/private/path?q=private-query",
                   table={"gis.example.org": [PUBLIC]}, server=server)
    assert "gis.example.org" in str(err)
    for leaked in ("private/path", "private-query", PUBLIC):
        assert leaked not in str(err)


# ---------------------------------------------------------------------------------------------
# 7. No error message carries the path, the query or the resolved address
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url,table,kw", [
    ("https://gis.cityhall.example/private/path?q=private-query", {"gis.cityhall.example": [INSIDE]}, {}),
    ("https://gis.example.org/private/path?q=private-query", {"gis.example.org": ["127.0.0.1"]}, {}),
    ("http://gis.example.org/private/path?q=private-query", {"gis.example.org": [PUBLIC]}, {}),
    ("https://gis.example.org/private/path?q=private-query", {"gis.example.org": []}, {}),
])
def test_refusals_name_the_host_only(url, table, kw):
    with pytest.raises(FetchError) as exc:
        _fetch(url, table=table, server=Server({}), **kw)
    text = str(exc.value)
    for leaked in ("private/path", "private-query", INSIDE, "127.0.0.1", PUBLIC):
        assert leaked not in text, text


# ---------------------------------------------------------------------------------------------
# 8. The module's own shape
# ---------------------------------------------------------------------------------------------
def test_the_default_policy_approves_no_inside_host():
    async def resolve(host, port):
        return [INSIDE]
    with pytest.raises(FetchError) as exc:
        _run(netfetch.fetch("https://gis.cityhall.example/a", Policy(resolver=resolve), max_bytes=MB,
                            transport=Server({}).transport))
    assert exc.value.reason == "inside_not_approved"


def test_netfetch_imports_only_the_standard_library_httpx_and_the_address_guard():
    tree = ast.parse(Path(netfetch.__file__).read_text())
    stdlib = {"__future__", "asyncio", "dataclasses", "ipaddress", "re", "ssl", "typing", "urllib", "zlib"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in stdlib | {"httpx"}, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level == 1:
                assert node.module == "netguard", node.module
            else:
                assert node.level == 0 and node.module.split(".")[0] in stdlib, node.module


def test_the_client_follows_no_redirect_by_itself_and_reads_no_proxy_from_the_environment():
    """Both are set where the client is built; a change there should be a deliberate one."""
    source = Path(netfetch.__file__).read_text()
    assert source.count("follow_redirects=False") == 1 and "follow_redirects=True" not in source
    assert source.count("trust_env=False") == 2 and "trust_env=True" not in source
