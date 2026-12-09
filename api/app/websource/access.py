"""Who and what a web source may reach: the administrator's switch and the approved inside hosts.

Two things only an administrator sets, and one thing no one sets:

- the switch (`platform.web_source_settings`): while off, no source is accepted and no run fires;
- approvals (`platform.web_source_hosts`): an address inside the organization's network is fetched
  only when its host AND port have been approved. A public address needs no approval. An approval
  says "this name may resolve inside our network", so it should be given only to names the
  organization controls;
- this deployment's own services are never a source, approved or not.

`policy()` hands those three to `app.netfetch`, which applies them at every fetch and every redirect.
"""
from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import structlog
from psycopg import AsyncConnection
from psycopg import errors as pg_errors
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from .. import admin_audit, netfetch
from ..config import settings
from ..netguard import address_forms, is_denied_address, is_ip_literal
# One list of this deployment's own names and addresses, shared with the database pull.
from ..sqlsource.service import NEVER_HOSTNAMES, stack_addresses, stack_hostnames

log = structlog.get_logger(__name__)

MAX_APPROVED_HOSTS = 200
MAX_CA_PEM = 64 * 1024
MAX_NOTE = 200
_NOTE_RE = re.compile(r"^[^\x00-\x1f\x7f]*$")


class AccessError(Exception):
    """A refusal with a stable `reason` and a sentence safe to show an administrator. `status` is
    the HTTP status the door answers with."""

    def __init__(self, status: int, reason: str, message: str):
        super().__init__(message)
        self.status = status
        self.reason = reason


def never_hosts() -> frozenset[str]:
    return frozenset(NEVER_HOSTNAMES | stack_hostnames())


# ---------------------------------------------------------------------------------------------
# The switch
# ---------------------------------------------------------------------------------------------
async def is_enabled(conn: AsyncConnection) -> bool:
    """True when the deployment offers the feature AND the administrator's switch is on."""
    if not settings.web_sources_available:
        return False
    async with conn.cursor() as cur:
        await cur.execute("SELECT enabled FROM platform.web_source_settings WHERE id = true")
        row = await cur.fetchone()
    return bool(row and row[0])


async def read_settings(conn: AsyncConnection) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT s.enabled, (SELECT count(*) FROM platform.web_sources), "
            "(SELECT count(*) FROM platform.web_source_hosts) FROM platform.web_source_settings s WHERE s.id = true")
        row = await cur.fetchone()
    enabled, sources, hosts = row if row else (False, 0, 0)
    return {
        "available": settings.web_sources_available,
        "enabled": bool(enabled) and settings.web_sources_available,
        "insideHostsAllowed": settings.web_sources_allow_inside_hosts,
        "sources": int(sources),
        "approvedHosts": int(hosts),
    }


async def set_enabled(conn: AsyncConnection, enabled: bool, actor: UUID) -> dict[str, Any]:
    if not settings.web_sources_available:
        raise AccessError(409, "not_available", "scheduled web sources are turned off for this deployment")
    async with conn.cursor() as cur:
        await cur.execute("SELECT enabled FROM platform.web_source_settings WHERE id = true FOR UPDATE")
        row = await cur.fetchone()
        if row is None:
            await conn.rollback()
            raise AccessError(500, "settings_missing", "the web sources setting could not be read")
        before = bool(row[0])
        await cur.execute("UPDATE platform.web_source_settings SET enabled = %s, updated_by = %s, updated_at = now() "
                          "WHERE id = true", (enabled, actor))
    await conn.commit()
    if before != enabled:
        action = "web_sources.enabled" if enabled else "web_sources.disabled"
        log.info(action.replace(".", "_"), actor=str(actor))
        await admin_audit.record(conn, actor_id=actor, action=action, target_type="web_source_settings",
                                 detail={"enabled": enabled})
    return await read_settings(conn)


# ---------------------------------------------------------------------------------------------
# Approved inside hosts
# ---------------------------------------------------------------------------------------------
class HostApprovalWrite(BaseModel):
    """One approval: a host (a name or a literal address) and a port. `allowHttp` lets a source on
    that host and port use an unencrypted address; `caPem` is one more certificate authority to
    trust for it. Neither switches certificate verification off."""
    model_config = ConfigDict(extra="forbid")

    host: str
    port: int = 443
    allowHttp: bool = False
    caPem: str | None = None
    note: str | None = None

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        h = (v or "").strip().lower().rstrip(".")
        if h.startswith("[") and h.endswith("]"):
            h = h[1:-1]
        if not h:
            raise ValueError("a host is required")
        if "/" in h or "@" in h or "?" in h or "#" in h:
            raise ValueError("give the host only: no https://, no path")
        return h

    @field_validator("caPem")
    @classmethod
    def _ca(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().lstrip("\ufeff").strip() + "\n"
        if len(v) > MAX_CA_PEM:
            raise ValueError(f"the certificate is longer than {MAX_CA_PEM} characters")
        if not v.isascii() or any(ord(ch) < 0x20 and ch not in "\n\r\t" for ch in v) or "\x7f" in v:
            raise ValueError("the certificate must be plain text in PEM form")
        # A certificate authority is public. A private key is not, and has no business here.
        if "PRIVATE KEY-----" in v:
            raise ValueError("paste the certificate only, never a private key")
        return v

    @field_validator("note")
    @classmethod
    def _note(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip()
        if len(v) > MAX_NOTE or not _NOTE_RE.match(v):
            raise ValueError(f"the note is at most {MAX_NOTE} characters, on one line")
        return v

    @model_validator(mode="after")
    def _whole(self) -> "HostApprovalWrite":
        # Held to the same rules as the address a source is saved with, so an approval can never
        # name a host or port that no source could use.
        scheme = "http" if (self.allowHttp and self.port == 80) else "https"
        bracketed = f"[{self.host}]" if ":" in self.host else self.host
        try:
            target = netfetch.parse_url(f"{scheme}://{bracketed}:{self.port}/")
        except netfetch.FetchError as exc:
            if exc.reason == "bad_port":
                raise ValueError("the port must be 443, or between 1024 and 65535; port 80 only with plain http allowed") from None
            raise ValueError("that is not a host name or an address") from None
        if target.port != self.port:
            raise ValueError("that is not a host name or an address")
        self.host = target.host
        if self.caPem is not None:
            try:
                netfetch.tls_context(self.caPem)
            except netfetch.FetchError:
                raise ValueError("that certificate could not be read; paste it in PEM form") from None
        return self


async def refuse_if_never(host: str) -> None:
    """An approval for one of this deployment's own services, or for an address that is refused
    whatever is approved, would only mislead: say so when it is asked for. (The fetch refuses these
    regardless, and judges every address a name resolves to; this is the early, plain answer.)"""
    if host == "localhost" or host.endswith(".localhost") or host in never_hosts():
        raise AccessError(422, "address_denied", f"'{host}' is part of this Talus deployment and can never be a source")
    if is_ip_literal(host):
        if is_denied_address(host, allow_private=True):
            raise AccessError(422, "address_denied", f"'{host}' is a local or reserved address and can never be a source")
        own: set[str] = set()
        for addr in await stack_addresses():
            own |= address_forms(addr)
        if address_forms(host) & own:
            raise AccessError(422, "address_denied", f"'{host}' is part of this Talus deployment and can never be a source")


def _host_dict(r: tuple) -> dict[str, Any]:
    hid, host, port, allow_http, has_ca, note, by, by_name, at, used = r
    return {"id": str(hid), "host": host, "port": port, "allowHttp": bool(allow_http), "hasCertificate": bool(has_ca),
            "note": note, "approvedBy": str(by), "approvedByName": by_name,
            "approvedAt": at.isoformat() if at else None, "sources": int(used)}


_HOST_SELECT = (
    "SELECT h.id, h.host, h.port, h.allow_http, h.ca_pem IS NOT NULL, h.note, h.approved_by, u.display_name, h.approved_at, "
    "(SELECT count(*) FROM platform.web_sources s WHERE s.host = h.host AND s.port = h.port) "
    "FROM platform.web_source_hosts h JOIN platform.users u ON u.id = h.approved_by ")


async def list_hosts(conn: AsyncConnection) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(_HOST_SELECT + "ORDER BY h.host, h.port")
        return [_host_dict(r) for r in await cur.fetchall()]


async def approve_host(conn: AsyncConnection, body: HostApprovalWrite, actor: UUID) -> dict[str, Any]:
    if not settings.web_sources_available:
        raise AccessError(409, "not_available", "scheduled web sources are turned off for this deployment")
    if not settings.web_sources_allow_inside_hosts:
        raise AccessError(409, "inside_hosts_off", "this deployment does not fetch addresses inside the network")
    await refuse_if_never(body.host)
    async with conn.cursor() as cur:
        await cur.execute("SELECT count(*) FROM platform.web_source_hosts")
        (n,) = await cur.fetchone()
        if int(n) >= MAX_APPROVED_HOSTS:
            raise AccessError(409, "too_many", f"at most {MAX_APPROVED_HOSTS} hosts can be approved; remove one first")
        try:
            await cur.execute(
                "INSERT INTO platform.web_source_hosts (host, port, allow_http, ca_pem, note, approved_by) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (body.host, body.port, body.allowHttp, body.caPem, body.note, actor))
        except pg_errors.UniqueViolation:
            await conn.rollback()
            raise AccessError(409, "already_approved", f"'{body.host}' on port {body.port} is already approved; "
                                                       "remove it first to change it") from None
        (hid,) = await cur.fetchone()
    await conn.commit()
    log.info("web_source_host_approved", host=body.host, port=body.port, allow_http=body.allowHttp,
             has_certificate=body.caPem is not None, actor=str(actor))
    await admin_audit.record(conn, actor_id=actor, action="web_source_host.approved", target_type="web_source_host",
                             target_id=str(hid), detail={"host": body.host, "port": body.port,
                                                         "allowHttp": body.allowHttp, "hasCertificate": body.caPem is not None})
    async with conn.cursor() as cur:
        await cur.execute(_HOST_SELECT + "WHERE h.id = %s", (hid,))
        row = await cur.fetchone()
    if row is None:      # removed by another administrator in the same instant
        raise AccessError(409, "removed", f"'{body.host}' on port {body.port} was removed again; approve it once more")
    return _host_dict(row)


async def remove_host(conn: AsyncConnection, hid: UUID, actor: UUID) -> bool:
    """Remove an approval. Sources that need it are not touched: their next run is refused, and
    says why, until the host is approved again."""
    async with conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM platform.web_source_hosts h WHERE h.id = %s RETURNING h.host, h.port, "
            "(SELECT count(*) FROM platform.web_sources s WHERE s.host = h.host AND s.port = h.port)", (hid,))
        row = await cur.fetchone()
    await conn.commit()
    if row is None:
        return False
    host, port, used = row
    log.info("web_source_host_removed", host=host, port=port, sources=int(used), actor=str(actor))
    await admin_audit.record(conn, actor_id=actor, action="web_source_host.removed", target_type="web_source_host",
                             target_id=str(hid), detail={"host": host, "port": port, "sources": int(used)})
    return True


async def lookup_approval(conn: AsyncConnection, host: str, port: int) -> netfetch.InsideApproval | None:
    """The approval for an inside host and port, read at the moment of the fetch; None when there
    is none, when the deployment does not fetch inside addresses at all, or when it does not
    offer web sources."""
    if not (settings.web_sources_available and settings.web_sources_allow_inside_hosts):
        return None
    async with conn.cursor() as cur:
        await cur.execute("SELECT allow_http, ca_pem FROM platform.web_source_hosts WHERE host = %s AND port = %s",
                          (host, port))
        row = await cur.fetchone()
    return None if row is None else netfetch.InsideApproval(allow_http=bool(row[0]), ca_pem=row[1])


def policy(conn: AsyncConnection) -> netfetch.Policy:
    """What `app.netfetch` is given for every fetch a web source makes."""
    async def inside(host: str, port: int) -> netfetch.InsideApproval | None:
        return await lookup_approval(conn, host, port)
    return netfetch.Policy(inside=inside, never_hosts=never_hosts(), never_addresses=stack_addresses)
