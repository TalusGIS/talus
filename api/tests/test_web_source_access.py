"""Scheduled web sources — the administrator's switch and the approved inside hosts
(`app/websource/access.py`, `app/routers/web_sources.py`).

No database here: the shapes, the refusals that need none, the service's handling of what the
database answers (through a scripted stand-in), and the doors' answers through a small app of their
own. That only an administrator reaches these doors is asserted by `test_route_inventory.py`.

Run:   cd api && python -m pytest tests/test_web_source_access.py -q
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import structlog
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors as pg_errors
from pydantic import ValidationError

from app import netfetch
from app.config import settings
from app.db import get_db
from app.deps import _require_admin
from app.routers import web_sources as router_mod
from app.websource import access
from app.websource.access import AccessError, HostApprovalWrite

ADMIN = UUID("00000000-0000-0000-0000-0000000000ad")
OWN_ADDRESS = "172.18.0.5"          # stands for one of the deployment's own containers


def _make_certificate() -> tuple[str, str]:
    """A throwaway self-signed certificate authority and its private key, both in PEM form."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Example City CA")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    return cert.public_bytes(serialization.Encoding.PEM).decode(), key_pem


CA_PEM, KEY_PEM = _make_certificate()


def _run(coro):
    return asyncio.run(coro)


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, query, params=None):
        self.conn.executed.append((" ".join(str(query).split()), params))
        answer = self.conn.script.pop(0) if self.conn.script else None
        if isinstance(answer, Exception):
            raise answer
        self.conn.last = answer

    async def fetchone(self):
        return self.conn.last

    async def fetchall(self):
        return self.conn.last or []


class FakeConn:
    """Answers each statement, in order, from `script`: a row, a list of rows, None, or an
    exception to raise. Records every statement and whether it committed or rolled back."""

    def __init__(self, *script):
        self.script = list(script)
        self.executed: list[tuple[str, object]] = []
        self.last = None
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return FakeCursor(self)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


@pytest.fixture(autouse=True)
def _no_audit(monkeypatch):
    """The audit write is its own module with its own tests; here it is recorded, not performed."""
    recorded: list[dict] = []

    async def record(conn, **kw):
        recorded.append(kw)
    monkeypatch.setattr(access.admin_audit, "record", record)
    return recorded


@pytest.fixture(autouse=True)
def _own_addresses(monkeypatch):
    """The addresses of the deployment's own services, fixed here so no test asks a resolver."""
    async def own():
        return frozenset({OWN_ADDRESS})
    monkeypatch.setattr(access, "stack_addresses", own)


# ---------------------------------------------------------------------------------------------
# An approval's shape
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("given,host", [
    ("gis.cityhall.example", "gis.cityhall.example"),
    ("  GIS.CityHall.Example.  ", "gis.cityhall.example"),
    ("10.20.30.40", "10.20.30.40"),
    ("[fd00::10]", "fd00::10"),
    ("FD00::10", "fd00::10"),
])
def test_an_approvals_host_is_stored_in_one_spelling(given, host):
    assert HostApprovalWrite(host=given, port=6443).host == host


@pytest.mark.parametrize("body", [
    {"host": ""},
    {"host": "https://gis.cityhall.example"},
    {"host": "gis.cityhall.example/arcgis"},
    {"host": "user@gis.cityhall.example"},
    {"host": "gis cityhall example"},
    {"host": "gis_cityhall.example"},
    {"host": "2130706433"},
    {"host": "fe80::1%eth0"},
    {"host": "gis.cityhall.example", "port": 22},
    {"host": "gis.cityhall.example", "port": 0},
    {"host": "gis.cityhall.example", "port": 70000},
    {"host": "gis.cityhall.example", "port": 80},                       # port 80 is plain http: not without the tick
    {"host": "gis.cityhall.example", "caPem": "-----BEGIN CERTIFICATE-----\nnope\n-----END CERTIFICATE-----"},
    {"host": "gis.cityhall.example", "caPem": "x" * (access.MAX_CA_PEM + 1)},
    {"host": "gis.cityhall.example", "caPem": CA_PEM + "#" * access.MAX_CA_PEM},          # readable, and too long
    {"host": "gis.cityhall.example", "caPem": CA_PEM.rstrip() + "#" * (access.MAX_CA_PEM - len(CA_PEM.rstrip()))},  # the limit counts the stored form
    {"host": "gis.cityhall.example", "caPem": "# Ville de Montr\u00e9al\n" + CA_PEM},      # not plain text
    {"host": "gis.cityhall.example", "caPem": CA_PEM + "x\x00y\n"},
    {"host": "gis.cityhall.example", "caPem": CA_PEM + KEY_PEM},                           # never a private key
    {"host": "gis.cityhall.example?x", "port": 22},                                       # the port is checked for the host given
    {"host": "gis.cityhall.example#x", "port": 22},
    {"host": "gis.cityhall.example", "note": "x" * (access.MAX_NOTE + 1)},
    {"host": "gis.cityhall.example", "note": "two\nlines"},
    {"host": "gis.cityhall.example", "verify": False},                  # no field switches verification off
    {"host": "gis.cityhall.example", "allowUnverified": True},
])
def test_an_approval_that_is_refused_by_its_shape(body):
    with pytest.raises(ValidationError):
        HostApprovalWrite(**body)


def test_an_approvals_defaults_and_its_plain_http_case():
    a = HostApprovalWrite(host="gis.cityhall.example")
    assert (a.port, a.allowHttp, a.caPem, a.note) == (443, False, None, None)
    assert HostApprovalWrite(host="gis.cityhall.example", port=80, allowHttp=True).port == 80
    assert HostApprovalWrite(host="gis.cityhall.example", port=6080, allowHttp=True).allowHttp is True
    assert HostApprovalWrite(host="gis.cityhall.example", caPem="   ", note="  ").caPem is None


def test_a_readable_certificate_is_kept_in_one_form():
    assert HostApprovalWrite(host="gis.cityhall.example", caPem="\n  " + CA_PEM + "  \n\n").caPem == CA_PEM.strip() + "\n"
    # saved by an editor that puts a byte-order mark first
    assert HostApprovalWrite(host="gis.cityhall.example", caPem="\ufeff" + CA_PEM).caPem == CA_PEM.strip() + "\n"


@pytest.mark.parametrize("given", ["FD00:0:0:0:0:0:0:10", "fd00:0000::0010", "[fd00::0:10]", "fd00::10"])
def test_one_address_is_one_approval_however_it_is_written(given):
    """The stored host is the spelling a source's own address is looked up under."""
    stored = HostApprovalWrite(host=given, port=6443).host
    assert stored == "fd00::10" == netfetch.parse_url("https://[FD00:0::10]:6443/").host
    assert HostApprovalWrite(host="::ffff:10.0.0.5").host == "10.0.0.5" == netfetch.parse_url("https://[::ffff:a00:5]/").host


# ---------------------------------------------------------------------------------------------
# What can never be approved
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("host", ["localhost", "db.localhost", "postgres", "keycloak", "openfga", "api", "caddy",
                                  "127.0.0.1", "::1", "169.254.169.254", "0.0.0.0", "224.0.0.1", "::ffff:127.0.0.1"])
def test_the_deployments_own_services_and_local_addresses_cannot_be_approved(host):
    with pytest.raises(AccessError) as exc:
        _run(access.refuse_if_never(host))
    assert exc.value.status == 422 and exc.value.reason == "address_denied"


@pytest.mark.parametrize("host", [OWN_ADDRESS, "64:ff9b::ac12:5", "2002:ac12:5::"])
def test_one_of_the_deployments_own_addresses_cannot_be_approved_in_any_spelling(host):
    with pytest.raises(AccessError) as exc:
        _run(access.refuse_if_never(host))
    assert exc.value.reason == "address_denied"


def test_a_host_named_in_the_deployments_own_settings_cannot_be_approved(monkeypatch):
    monkeypatch.setattr(settings, "openfga_api_url", "http://authz.internal.example:8080")
    with pytest.raises(AccessError):
        _run(access.refuse_if_never("authz.internal.example"))
    assert "authz.internal.example" in access.never_hosts() and "postgres" in access.never_hosts()


@pytest.mark.parametrize("host", ["gis.cityhall.example", "10.20.30.40", "192.168.1.9", "fd00::10", "93.184.216.34"])
def test_an_ordinary_host_or_inside_address_can_be_approved(host):
    _run(access.refuse_if_never(host))


# ---------------------------------------------------------------------------------------------
# The deployment's own switches come before the database
# ---------------------------------------------------------------------------------------------
def test_a_deployment_without_the_feature_answers_without_reading_anything(monkeypatch):
    monkeypatch.setattr(settings, "web_sources_available", False)
    conn = FakeConn()
    assert _run(access.is_enabled(conn)) is False
    for call in (access.set_enabled(conn, True, ADMIN),
                 access.approve_host(conn, HostApprovalWrite(host="gis.cityhall.example"), ADMIN)):
        with pytest.raises(AccessError) as exc:
            _run(call)
        assert (exc.value.status, exc.value.reason) == (409, "not_available")
    assert conn.executed == []


def test_a_deployment_that_fetches_nothing_inside_approves_nothing_and_honours_nothing(monkeypatch):
    monkeypatch.setattr(settings, "web_sources_allow_inside_hosts", False)
    conn = FakeConn()
    with pytest.raises(AccessError) as exc:
        _run(access.approve_host(conn, HostApprovalWrite(host="gis.cityhall.example"), ADMIN))
    assert (exc.value.status, exc.value.reason) == (409, "inside_hosts_off")
    # an approval already in the table is not honoured either
    assert _run(access.lookup_approval(conn, "gis.cityhall.example", 6443)) is None
    assert conn.executed == []


def test_a_deployment_without_the_feature_honours_no_approval(monkeypatch):
    monkeypatch.setattr(settings, "web_sources_available", False)
    conn = FakeConn((True, None))
    assert _run(access.lookup_approval(conn, "gis.cityhall.example", 6443)) is None
    assert conn.executed == []


def test_the_switch_reads_off_when_the_deployment_has_no_feature_whatever_the_row_says(monkeypatch):
    monkeypatch.setattr(settings, "web_sources_available", False)
    got = _run(access.read_settings(FakeConn((True, 3, 2))))
    assert got == {"available": False, "enabled": False, "insideHostsAllowed": True, "sources": 3, "approvedHosts": 2}


# ---------------------------------------------------------------------------------------------
# The switch
# ---------------------------------------------------------------------------------------------
def test_the_switch_is_on_only_when_its_row_says_so():
    assert _run(access.is_enabled(FakeConn((True,)))) is True
    assert _run(access.is_enabled(FakeConn((False,)))) is False
    assert _run(access.is_enabled(FakeConn(None))) is False


def test_turning_the_switch_off_is_audited_once_and_only_when_it_changes(_no_audit):
    conn = FakeConn((True,), None, (False, 0, 0))            # read for update · update · read back
    got = _run(access.set_enabled(conn, False, ADMIN))
    assert got["enabled"] is False and conn.commits == 1
    assert [a["action"] for a in _no_audit] == ["web_sources.disabled"]
    assert conn.executed[1][1] == (False, ADMIN)
    _no_audit.clear()
    conn = FakeConn((False,), None, (False, 0, 0))           # already off: nothing changed
    _run(access.set_enabled(conn, False, ADMIN))
    assert _no_audit == []


def test_a_missing_settings_row_is_an_error_not_a_change(_no_audit):
    conn = FakeConn(None)
    with pytest.raises(AccessError) as exc:
        _run(access.set_enabled(conn, True, ADMIN))
    assert exc.value.reason == "settings_missing" and _no_audit == [] and conn.commits == 0
    assert len(conn.executed) == 1                            # read, and nothing was written


# ---------------------------------------------------------------------------------------------
# Approving and removing
# ---------------------------------------------------------------------------------------------
def _row(hid, host="gis.cityhall.example", port=6443, allow_http=False, has_ca=False, used=0):
    return (hid, host, port, allow_http, has_ca, None, ADMIN, "Ada Admin", datetime(2026, 12, 2, tzinfo=timezone.utc), used)


def test_approving_stores_the_host_and_port_and_audits_without_the_certificate(_no_audit):
    hid = uuid4()
    conn = FakeConn((0,), (hid,), _row(hid))                 # count · insert returning id · read back
    got = _run(access.approve_host(conn, HostApprovalWrite(host="GIS.CityHall.example", port=6443, note="the GIS server"), ADMIN))
    assert got["host"] == "gis.cityhall.example" and got["port"] == 6443 and got["allowHttp"] is False
    assert got["hasCertificate"] is False and "caPem" not in got and got["approvedByName"] == "Ada Admin"
    insert_sql, params = conn.executed[1]
    assert insert_sql.startswith("INSERT INTO platform.web_source_hosts")
    assert params == ("gis.cityhall.example", 6443, False, None, "the GIS server", ADMIN)
    assert conn.commits == 1
    (audit,) = _no_audit
    assert audit["action"] == "web_source_host.approved" and audit["target_id"] == str(hid)
    assert audit["detail"] == {"host": "gis.cityhall.example", "port": 6443, "allowHttp": False, "hasCertificate": False}


def test_a_certificate_is_stored_and_never_sent_back_logged_or_audited(_no_audit):
    hid = uuid4()
    conn = FakeConn((0,), (hid,), _row(hid, has_ca=True))
    with structlog.testing.capture_logs() as logs:
        got = _run(access.approve_host(conn, HostApprovalWrite(host="gis.cityhall.example", port=6443, caPem=CA_PEM), ADMIN))
    assert conn.executed[1][1][3] == CA_PEM.strip() + "\n"                 # stored
    assert got["hasCertificate"] is True
    for place in (got, logs, _no_audit, conn.executed[2]):                  # the answer, the log, the audit, the read-back
        assert "BEGIN CERTIFICATE" not in repr(place)
    assert "ca_pem IS NOT NULL" in conn.executed[2][0] and "h.ca_pem," not in conn.executed[2][0]


def test_an_approval_removed_in_the_same_instant_is_a_conflict_not_a_crash():
    conn = FakeConn((0,), (uuid4(),), None)
    with pytest.raises(AccessError) as exc:
        _run(access.approve_host(conn, HostApprovalWrite(host="gis.cityhall.example"), ADMIN))
    assert (exc.value.status, exc.value.reason) == (409, "removed")


def test_the_same_host_and_port_twice_is_a_conflict_not_a_crash(_no_audit):
    conn = FakeConn((1,), pg_errors.UniqueViolation("duplicate"))
    with pytest.raises(AccessError) as exc:
        _run(access.approve_host(conn, HostApprovalWrite(host="gis.cityhall.example", port=6443), ADMIN))
    assert (exc.value.status, exc.value.reason) == (409, "already_approved")
    assert conn.rollbacks == 1 and conn.commits == 0 and _no_audit == []


def test_there_is_a_ceiling_on_approvals():
    conn = FakeConn((access.MAX_APPROVED_HOSTS,))
    with pytest.raises(AccessError) as exc:
        _run(access.approve_host(conn, HostApprovalWrite(host="gis.cityhall.example"), ADMIN))
    assert (exc.value.status, exc.value.reason) == (409, "too_many")
    assert len(conn.executed) == 1                            # counted, and nothing was inserted


def test_one_of_the_deployments_own_services_is_refused_before_the_database(_no_audit):
    conn = FakeConn()
    with pytest.raises(AccessError) as exc:
        _run(access.approve_host(conn, HostApprovalWrite(host="postgres", port=5432), ADMIN))
    assert exc.value.reason == "address_denied" and conn.executed == [] and _no_audit == []


def test_removing_an_approval_is_audited_with_how_many_sources_used_it(_no_audit):
    hid = uuid4()
    conn = FakeConn(("gis.cityhall.example", 6443, 4))
    assert _run(access.remove_host(conn, hid, ADMIN)) is True
    assert conn.commits == 1
    (audit,) = _no_audit
    assert audit["action"] == "web_source_host.removed"
    assert audit["detail"] == {"host": "gis.cityhall.example", "port": 6443, "sources": 4}
    # sources are not deleted or changed by it: one statement, on the approvals table only
    assert len(conn.executed) == 1 and conn.executed[0][0].startswith("DELETE FROM platform.web_source_hosts")
    _no_audit.clear()
    assert _run(access.remove_host(FakeConn(None), uuid4(), ADMIN)) is False and _no_audit == []


# ---------------------------------------------------------------------------------------------
# What the fetch is given
# ---------------------------------------------------------------------------------------------
def test_an_approval_is_looked_up_by_host_and_port_together():
    conn = FakeConn((True, "PEM"))
    got = _run(access.lookup_approval(conn, "gis.cityhall.example", 6080))
    assert got == netfetch.InsideApproval(allow_http=True, ca_pem="PEM")
    assert conn.executed[0][1] == ("gis.cityhall.example", 6080)
    assert "WHERE host = %s AND port = %s" in conn.executed[0][0]
    assert _run(access.lookup_approval(FakeConn(None), "gis.cityhall.example", 6443)) is None


def test_the_policy_names_the_deployments_own_hosts_and_asks_the_table_for_approvals():
    conn = FakeConn((False, None))
    policy = access.policy(conn)
    assert {"postgres", "keycloak", "openfga"} <= policy.never_hosts
    assert _run(policy.inside("gis.cityhall.example", 6443)) == netfetch.InsideApproval()
    assert policy.never_addresses is access.stack_addresses


# ---------------------------------------------------------------------------------------------
# The doors' own answers
# ---------------------------------------------------------------------------------------------
def _client(conn: FakeConn) -> TestClient:
    app = FastAPI()
    app.include_router(router_mod.router)

    async def db():
        yield conn
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[_require_admin] = lambda: SimpleNamespace(id=ADMIN)
    return TestClient(app)


@pytest.mark.parametrize("body", [
    {"host": "gis.cityhall.example", "port": 22, "caPem": CA_PEM},
    {"host": "not a host", "caPem": CA_PEM},
    {"host": "gis.cityhall.example", "caPem": CA_PEM + KEY_PEM},
    {"host": "gis.cityhall.example", "caPem": "x" * 70000},
    {"host": "gis.cityhall.example", "note": "SENT-NOTE\nsecond line"},
])
def test_a_refused_approval_names_the_field_and_never_repeats_what_was_sent(body):
    conn = FakeConn()
    resp = _client(conn).post("/admin/web-source-hosts", json=body)
    assert resp.status_code == 422 and conn.executed == []
    for sent in ("BEGIN CERTIFICATE", "PRIVATE KEY", "xxxxxxxx", "SENT-NOTE"):
        assert sent not in resp.text
    assert len(resp.text) < 600
    assert all(set(item) == {"field", "message"} for item in resp.json()["detail"])


def test_a_body_that_is_not_an_object_is_refused():
    assert _client(FakeConn()).post("/admin/web-source-hosts", json=["gis.cityhall.example"]).status_code == 422


def test_approving_answers_201_and_a_conflict_answers_409_with_its_reason():
    hid = uuid4()
    resp = _client(FakeConn((0,), (hid,), _row(hid))).post("/admin/web-source-hosts", json={"host": "GIS.CityHall.example", "port": 6443})
    assert resp.status_code == 201 and resp.json()["host"] == "gis.cityhall.example" and resp.json()["id"] == str(hid)
    resp = _client(FakeConn((1,), pg_errors.UniqueViolation("duplicate"))).post(
        "/admin/web-source-hosts", json={"host": "gis.cityhall.example", "port": 6443})
    assert resp.status_code == 409 and resp.json()["detail"]["reason"] == "already_approved"
    resp = _client(FakeConn()).post("/admin/web-source-hosts", json={"host": "postgres", "port": 5432})
    assert resp.status_code == 422 and resp.json()["detail"]["reason"] == "address_denied"


def test_removing_answers_204_and_an_unknown_or_malformed_id_answers_404():
    assert _client(FakeConn(("gis.cityhall.example", 6443, 0))).delete(f"/admin/web-source-hosts/{uuid4()}").status_code == 204
    assert _client(FakeConn(None)).delete(f"/admin/web-source-hosts/{uuid4()}").status_code == 404
    conn = FakeConn()
    assert _client(conn).delete("/admin/web-source-hosts/not-an-id").status_code == 404 and conn.executed == []


def test_the_switch_door_takes_enabled_and_nothing_else():
    client = _client(FakeConn((True,), None, (False, 0, 0)))
    assert client.put("/admin/web-sources/settings", json={"enabled": False}).json()["enabled"] is False
    assert _client(FakeConn()).put("/admin/web-sources/settings", json={"enabled": False, "insideHostsAllowed": True}).status_code == 422
    assert _client(FakeConn((True, 2, 1))).get("/admin/web-sources/settings").json() == {
        "available": True, "enabled": True, "insideHostsAllowed": True, "sources": 2, "approvedHosts": 1}
