"""The lists that go with the layers: every item, every account, the groups, who shares what, the
pick-lists, each web map's definition and each item's metadata.

What may be read is written down once, in READS: for each table, the columns this module is allowed
to ask for. Every query here is built from that table by `_rows`, so the list of what an export can
take from the server's own tables is this one mapping and nothing else. No column that holds a
credential, a secret or the hash of one appears in it, and a test keeps it so.

Ownership, sharing and group membership are held by the authorization service, and an account's role
by the sign-in service. If either cannot be asked, the list says so in a row of its own and the
export carries a warning. It never writes an empty answer that would read as "shared with no one".

A source's address is never written in full. A layer kept up to date from a web address or a
database, and an item that points at an outside service, are listed with the kind of source and its
host name only: an address can carry a key in its query string, and a connection has a user name.
For the same reason, a value in the definition of a web map or another item that is a web address,
something the item points at, is written with its host and path and nothing after a `?` or `#`. An
address inside text a person wrote, such as a link in a dashboard's text, is left as it was written:
it is that person's words, like a value in a layer's row, and the export does not edit those. Two
things are taken out of any value, written text included: the value of a parameter whose name says
it is a key (`token=`, `apikey=` and the like), after a `?` or, inside an address, after a `#`; and a
user name or password written into an address before its host. An address with a space or a quote
in its query does not read as one whole value, and a key is not part of what anyone meant to write.
An item's description, its metadata and a group's summary are text a person wrote, and the same two
things are taken out of them.

Text a person typed goes into CSV files that are likely to be opened in a spreadsheet. A cell that
begins with a character a spreadsheet would run as a formula is written with a leading apostrophe.
"""
from __future__ import annotations

import csv
import io
import json
import re
from typing import Any, Awaitable, Callable, Iterable
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row

from .. import keycloak_admin
from ..authz import _openfga_read_object_tuples, get_object_shares_and_owner
from ..config import settings
from ..metadata_serializers import to_iso19139
from .archive import ArchiveWriter
from .names import safe_name

# Every column this module may read, by table. Nothing else is asked of these tables.
READS: dict[str, tuple[str, ...]] = {
    "platform.layers": ("layer_id", "display_name", "status", "geom_type", "created_at", "updated_at"),
    "platform.layer_views": ("view_layer_id", "source_layer_id", "allowed_columns", "filter_def", "join_table_id",
                             "join_spec"),
    "platform.web_maps": ("id", "title", "description", "definition", "owner_id", "created_at", "updated_at"),
    "platform.rasters": ("id", "title", "description", "status", "owner_id", "size_bytes", "created_at", "updated_at"),
    "platform.field_projects": ("id", "title", "description", "owner_id", "source_web_map_id", "created_at", "updated_at"),
    "platform.external_refs": ("id", "title", "description", "external_kind", "url", "owner_id", "created_at", "updated_at"),
    "platform.story_maps": ("id", "title", "description", "definition", "owner_id", "created_at", "updated_at"),
    "platform.dashboards": ("id", "title", "description", "definition", "owner_id", "created_at", "updated_at"),
    "platform.reports": ("id", "title", "description", "definition", "owner_id", "created_at", "updated_at"),
    "platform.users": ("id", "username", "email", "display_name", "principal_type", "created_at", "last_seen_at",
                       "disabled_at", "removed_at"),
    "platform.groups": ("group_id", "display_name", "summary", "system", "created_at"),
    "platform.domains": ("id", "name", "description"),
    "platform.domain_values": ("domain_id", "code", "label", "active", "sort_order"),
    "platform.item_metadata": ("item_type", "item_id", "doc", "updated_at"),
    "platform.web_sources": ("target_layer_id", "kind", "host"),
    "platform.sql_pulls": ("target_layer_id", "connection_id"),
    "platform.sql_connections": ("id", "dialect", "host"),
}

# The roles an account can hold, weakest first, so the strongest one found is the one written.
_ROLES = ("talus-viewer", settings.keycloak_data_editor_role, "talus-publisher", "talus-admin")
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
_UNREADABLE = "could not be read"


async def _rows(conn: AsyncConnection, table: str, order_by: str | None = None) -> list[dict[str, Any]]:
    """Every row of `table`, with exactly the columns READS allows. A table this server does not
    have (a module that was never installed) is an empty list."""
    schema, name = table.split(".")
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT to_regclass(%s) IS NOT NULL AS there", (table,))
        if not (await cur.fetchone())["there"]:
            return []
        query = sql.SQL("SELECT {cols} FROM {t}").format(
            cols=sql.SQL(", ").join(sql.Identifier(c) for c in READS[table]), t=sql.Identifier(schema, name))
        if order_by is not None:
            query += sql.SQL(" ORDER BY {o}").format(o=sql.Identifier(order_by))
        await cur.execute(query)
        return await cur.fetchall()


def csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (dict, list)):
        value = json.dumps(value, separators=(",", ":"), default=str)
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


def to_csv(header: Iterable[str], rows: Iterable[Iterable[Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(list(header))
    for row in rows:
        writer.writerow([csv_cell(v) for v in row])
    return "﻿" + out.getvalue()  # the mark that makes a spreadsheet read the file as UTF-8


# One web address: http or https, up to the first space, quote, angle bracket or backslash.
_ADDRESS = re.compile(r"https?://[^\s\"'<>\\]+", re.IGNORECASE)


def _cut_address(match: "re.Match[str]") -> str:
    address = match.group(0)
    for mark in ("?", "#"):
        address = address.split(mark, 1)[0]
    scheme, _, rest = address.partition("://")
    host, slash, path = rest.partition("/")
    return f"{scheme}://{host.rsplit('@', 1)[-1]}{slash}{path}"


# What may stand between two addresses in a value that holds nothing but addresses. The invisible
# characters come with a value pasted from a web page.
_BETWEEN_ADDRESSES = " \t\r\n,;| ​‌‍⁠﻿"

# A parameter whose name says it carries a key, and its value. A name may be percent-encoded in part
# (`api%5Fkey`). The value ends where the next parameter, a fragment, a space, a quote or an angle
# bracket begins. After a `?`, `&` or `;` anywhere; after a `#` only inside a web address (a sign-in
# service hands its key back there), so that `C#key=` in a sentence is left alone.
# An address can be the value of a parameter of another one, as in a link that opens a service in a map
# viewer. Its own `?`, `&`, `;`, `#` and `=` are then percent-encoded, once for each address around it
# (`%3F`, `%253F`), and what follows the key in it goes with the key. A name stops at such a mark, so a long
# run of them costs one short look each.
_ENCODED_MARK = r"%(?:25)*(?:3f|26|3b|23|3d)"
_KEY_NAME = (rf"(?:(?:[a-z0-9_.\-]|(?!{_ENCODED_MARK})%[0-9a-f]{{2}})*"
             r"(?:token|key|secret|password|passwd|pwd|signature|credential)|sig|auth)(?:=|%(?:25)*3d)")
_KEY_VALUE = r"[^&#;\s\"'<>\\]+"
_KEY_PARAMETER = re.compile(rf"((?:[?&;]|%(?:25)*(?:3f|26|3b)){_KEY_NAME}){_KEY_VALUE}", re.IGNORECASE)
_FRAGMENT_KEY = re.compile(rf"((?:#|%(?:25)*23){_KEY_NAME}){_KEY_VALUE}", re.IGNORECASE)
# In a value made only of addresses, already cut before any `?`, a key can sit only in a path (`;apikey=`, or
# another address written into the path of a proxy's): its value ends at the next `/` or at what may stand
# between two addresses.
_PATH_KEY = re.compile(rf"((?:[&;]|{_ENCODED_MARK}){_KEY_NAME})[^&#;/,|\s\"'<>\\\u200b\u200c\u200d\u2060\ufeff]+", re.IGNORECASE)

# A user name or password written into an address of any kind (`https://`, `postgresql://`, ...)
# before its host: everything between `://` and the LAST `@` before the first `/`, `?` or `#`, as a
# browser reads it (a user name may itself be an email address). The scheme's length is bounded so
# that a long run of dotted words costs one short look each.
_SIGN_IN = re.compile(r"([a-z][a-z0-9+.\-]{0,31}://)[^\s/?#\"'<>\\]+@", re.IGNORECASE)


def _drop_key_values(s: str) -> tuple[str, int]:
    """`s` with the value of every parameter named as a key removed, the name and `=` kept, and any
    user name or password written into an address removed, and how many were removed. This holds
    for text a person wrote too: an address that does not read as one whole value, because a space or
    a quote sits in its query, still keeps its key out of the archive, and a key is not part of what a
    person meant to say."""
    s, signed_in = _SIGN_IN.subn(r"\1", s)
    s, keys = _KEY_PARAMETER.subn(r"\1", s)
    after_hash = 0

    def drop(match: "re.Match[str]") -> str:
        nonlocal after_hash
        out, n = _FRAGMENT_KEY.subn(r"\1", match.group(0))
        after_hash += n
        return out
    return _ADDRESS.sub(drop, s), signed_in + keys + after_hash


def cut_addresses(value: Any) -> tuple[Any, int]:
    """`value` (a definition, as the JSON it is) with every value in it that IS a web address cut down
    to its host and path, and how many addresses were changed. Whatever follows a `?` or a `#` is
    dropped, and so is a user name or password written before the host: those are the places an
    address carries a key. The host and path stay, so the definition still records what it pointed at.

    A value is an address when it holds nothing else: one address, or several with only spaces,
    commas, semicolons or bars between them. That is the shape of a field an item points at, whatever
    the field is called and whichever kind of item holds it. A value that holds other words as well is
    text a person wrote, and it is returned as it is, addresses and all, except that the value of a
    parameter named as a key, and a user name or password written into an address, are removed from it.
    The count is of addresses cut, keys removed and sign-ins removed."""
    changed = 0

    def text(s: str) -> str:
        nonlocal changed
        if not _ADDRESS.search(s) or _ADDRESS.sub("", s).strip(_BETWEEN_ADDRESSES):
            s, dropped = _drop_key_values(s)
            changed += dropped
            return s

        def swap(match: "re.Match[str]") -> str:
            nonlocal changed
            cut = _cut_address(match)
            changed += cut != match.group(0)
            return cut
        # Two addresses written with no space between them read as one, cut at the first's host only, and
        # a key can sit in a path after a `;`: a user name or password, and a key's value, are taken out here.
        s, signed_in = _SIGN_IN.subn(r"\1", _ADDRESS.sub(swap, s))
        s, keys = _PATH_KEY.subn(r"\1", s)
        changed += signed_in + keys
        return s

    def walk(v: Any) -> Any:
        if isinstance(v, str):
            return text(v)
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v

    return walk(value), changed


def cut_written(value: Any) -> tuple[Any, int]:
    """`value` (an item's description, or its metadata record) with the value of every parameter named
    as a key, and every user name or password written into an address, removed, and how many were. All
    of it is text a person wrote, so a link in it keeps its path and the rest of its query even where
    the link is the whole text."""
    removed = 0

    def walk(v: Any) -> Any:
        nonlocal removed
        if isinstance(v, str):
            v, n = _drop_key_values(v)
            removed += n
            return v
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v

    return walk(value), removed


def host_only(address: Any) -> str:
    """The host name of an address, and nothing else of it."""
    try:
        return (urlsplit(str(address or "")).hostname or "").lower()
    except ValueError:
        return ""


def view_note(view: dict[str, Any], titles: dict[str, str]) -> str:
    """What a view is, for someone who has only this list: the layer it shows, the columns it shows
    and no others, the table joined to it when there is one, and its filter. A view often exists for the
    columns it leaves out, so a description that named the filter alone would read as 'everything'."""
    def named(layer_id: str) -> str:
        return f"{titles.get(layer_id, layer_id)} ({layer_id})"

    def as_json(value: Any) -> str:
        return json.dumps(value, separators=(",", ":"), default=str)

    note = (f"A view of {named(view['source_layer_id'])}. Its rows are that layer's rows and are not written again. "
            f"It shows only these columns of that layer: {', '.join(view['allowed_columns'])}. ")
    if view["join_table_id"]:
        note += (f"It also shows columns of the table {named(view['join_table_id'])}, joined to each row: "
                 f"{as_json(view['join_spec'])}. ")
    return note + f"Filter: {as_json(view['filter_def'])}"


async def write_lists(conn: AsyncConnection, archive: ArchiveWriter, warn: Callable[[str], None]) -> None:
    await conn.rollback()
    try:
        await _write(conn, archive, warn)
    finally:
        await conn.rollback()


async def _write(conn: AsyncConnection, archive: ArchiveWriter, warn: Callable[[str], None]) -> None:
    async def put(name: str, text: str) -> None:
        await run_in_threadpool(archive.add_text, name, text)

    addresses_cut = 0

    def written(value: Any) -> Any:
        """Text a person wrote about an item, as it goes into the archive."""
        nonlocal addresses_cut
        cut, removed = cut_written(value)
        addresses_cut += removed
        return cut

    users = await _rows(conn, "platform.users", "username")
    names = {str(u["id"]): (u["display_name"] or u["username"] or u["email"] or str(u["id"])) for u in users}

    def who(user_id: Any) -> str:
        return "" if user_id is None else names.get(str(user_id), str(user_id))

    # -- people -------------------------------------------------------------------------------
    roles: dict[str, str] = {}
    roles_read = True
    for role in _ROLES:
        try:
            for sub in await keycloak_admin.subs_with_realm_role(role, strict=True):
                roles[sub] = role
        except HTTPException:
            roles_read = False
    if not roles_read:
        warn("The sign-in service could not be asked for every role, so some roles in lists/people.csv "
             f"read '{_UNREADABLE}'.")
    await put("lists/people.csv", to_csv(
        ("id", "user_name", "name", "email", "kind", "role", "state", "created", "last_seen"),
        ((u["id"], u["username"], u["display_name"], u["email"], u["principal_type"],
          roles.get(str(u["id"])) or ("" if roles_read else _UNREADABLE),
          "removed" if u["removed_at"] else "disabled" if u["disabled_at"] else "active",
          u["created_at"], u["last_seen_at"]) for u in users),
    ))

    # -- groups -------------------------------------------------------------------------------
    groups = await _rows(conn, "platform.groups", "group_id")
    group_names = {g["group_id"]: g["display_name"] for g in groups}
    group_rows, member_rows, groups_unread = [], [], 0
    for g in groups:
        owner, members = "", None
        try:
            tuples = await _openfga_read_object_tuples(f"group:{g['group_id']}")
            owners = sorted(s[len("user:"):] for s, rel, _o in tuples if rel == "owner" and s.startswith("user:"))
            owner = who(owners[0]) if owners else ""
            members = sorted({s[len("user:"):] for s, rel, _o in tuples
                              if rel in ("member", "owner") and s.startswith("user:") and "*" not in s})
        except HTTPException:
            groups_unread += 1
            owner = _UNREADABLE
        group_rows.append((g["group_id"], g["display_name"], written(g["summary"]), owner, g["system"], g["created_at"]))
        if members is None:
            member_rows.append((g["group_id"], g["display_name"], "", _UNREADABLE))
        else:
            member_rows += [(g["group_id"], g["display_name"], m, who(m)) for m in members]
    if groups_unread:
        warn(f"The authorization service could not be asked about {groups_unread} group(s); their owner and "
             f"members read '{_UNREADABLE}' in lists/groups.csv and lists/group-members.csv.")
    await put("lists/groups.csv", to_csv(("group_id", "name", "summary", "owner", "built_in", "created"), group_rows))
    await put("lists/group-members.csv", to_csv(("group_id", "group_name", "user_id", "name"), member_rows))

    # -- items and sharing --------------------------------------------------------------------
    web_sources = {r["target_layer_id"]: r for r in await _rows(conn, "platform.web_sources")}
    connections = {str(r["id"]): r for r in await _rows(conn, "platform.sql_connections")}
    pulls = {r["target_layer_id"]: connections.get(str(r["connection_id"]))
             for r in await _rows(conn, "platform.sql_pulls")}
    views = {r["view_layer_id"]: r for r in await _rows(conn, "platform.layer_views")}
    layer_titles: dict[str, str] = {}

    items: list[dict[str, Any]] = []
    layers = await _rows(conn, "platform.layers", "layer_id")
    for l in layers:
        layer_titles[l["layer_id"]] = l["display_name"] or l["layer_id"]
    for l in layers:
        lid = l["layer_id"]
        item = {"kind": "table" if l["geom_type"] == "none" else "layer", "id": lid,
                "title": l["display_name"] or lid, "ref": f"layer:{lid}", "owner_id": None,
                "created": l["created_at"], "updated": l["updated_at"], "note": ""}
        if lid in views:
            item["kind"], item["note"] = "view", view_note(views[lid], layer_titles)
        elif l["status"] != "ready":
            item["note"] = f"Not ready ({l['status']}); not in this export."
        if lid in web_sources:
            item["source_kind"], item["source_host"] = web_sources[lid]["kind"], web_sources[lid]["host"]
        elif pulls.get(lid):
            item["source_kind"], item["source_host"] = f"database ({pulls[lid]['dialect']})", pulls[lid]["host"]
        items.append(item)

    def plain(kind: str, ref_type: str, rows: list[dict[str, Any]], note: Callable[[dict], str] = lambda r: "") -> None:
        for r in rows:
            items.append({"kind": kind, "id": str(r["id"]), "title": r["title"], "ref": f"{ref_type}:{r['id']}",
                          "owner_id": r.get("owner_id"), "created": r["created_at"], "updated": r["updated_at"],
                          "description": written(r["description"]), "note": note(r)})

    web_maps = await _rows(conn, "platform.web_maps", "title")
    plain("web map", "web_map", web_maps)
    plain("imagery", "raster", [r for r in await _rows(conn, "platform.rasters", "title") if r["status"] == "ready"])
    plain("field project", "field_project", await _rows(conn, "platform.field_projects", "title"),
          lambda r: "Listed only. The project file is not in this export: it carries a working access token."
          + (f" Made from web map {r['source_web_map_id']}." if r["source_web_map_id"] else ""))
    for r in await _rows(conn, "platform.external_refs", "title"):
        items.append({"kind": "outside service", "id": str(r["id"]), "title": r["title"], "ref": f"layer:{r['id']}",
                      "owner_id": r["owner_id"], "created": r["created_at"], "updated": r["updated_at"],
                      "description": written(r["description"]), "note": "",
                      "source_kind": r["external_kind"], "source_host": host_only(r["url"])})
    extras = {"story map": ("story_map", "story-maps"), "dashboard": ("dashboard", "dashboards"),
              "report": ("report", "reports")}
    extra_rows: dict[str, list[dict[str, Any]]] = {}
    for kind, (ref_type, _folder) in extras.items():
        extra_rows[kind] = await _rows(conn, f"platform.{ref_type}s", "title")
        plain(kind, ref_type, extra_rows[kind])

    await conn.rollback()  # everything from the database is in hand; the next calls go to another service
    sharing_rows, unread = [], 0
    for item in items:
        try:
            shares, owner = await get_object_shares_and_owner(item["ref"])
        except HTTPException:
            unread += 1
            item["owner"], item["public"] = who(item["owner_id"]) or _UNREADABLE, _UNREADABLE
            sharing_rows.append((item["kind"], item["id"], item["title"], "unknown", _UNREADABLE, ""))
            continue
        item["owner"] = who(owner or item["owner_id"])
        item["public"] = bool(shares["publicAccess"])
        if owner or item["owner_id"]:
            sharing_rows.append((item["kind"], item["id"], item["title"], "person", item["owner"], "owner"))
        if shares["organizationOnly"]:
            sharing_rows.append((item["kind"], item["id"], item["title"], "organization", "everyone signed in", "view"))
        for slug in shares["groups"]:
            sharing_rows.append((item["kind"], item["id"], item["title"], "group", group_names.get(slug, slug), "view"))
        if shares["publicAccess"]:
            sharing_rows.append((item["kind"], item["id"], item["title"], "public", "anyone", "view"))
    if unread:
        warn(f"The authorization service could not be asked about {unread} item(s); their sharing reads "
             f"'{_UNREADABLE}' in lists/sharing.csv and lists/items.csv.")
    await put("lists/items.csv", to_csv(
        ("kind", "id", "title", "owner", "public", "created", "updated", "source_kind", "source_host", "note",
         "description"),
        ((i["kind"], i["id"], i["title"], i.get("owner", ""), i.get("public", ""), i["created"], i["updated"],
          i.get("source_kind", ""), i.get("source_host", ""), i["note"], i.get("description")) for i in items),
    ))
    await put("lists/sharing.csv", to_csv(
        ("item_kind", "item_id", "item_title", "shared_with_kind", "shared_with", "level"), sharing_rows))

    # -- pick-lists ---------------------------------------------------------------------------
    domains = await _rows(conn, "platform.domains", "name")
    domain_names = {str(d["id"]): d["name"] for d in domains}
    domain_descriptions = {str(d["id"]): written(d["description"]) for d in domains}
    values = await _rows(conn, "platform.domain_values", "sort_order")
    values.sort(key=lambda v: (domain_names.get(str(v["domain_id"]), ""), v["sort_order"], v["code"]))
    await put("lists/pick-lists.csv", to_csv(
        ("list_id", "list_name", "code", "words", "in_use", "order", "list_description"),
        ((v["domain_id"], domain_names.get(str(v["domain_id"]), ""), v["code"], v["label"], v["active"],
          v["sort_order"], domain_descriptions.get(str(v["domain_id"]))) for v in values),
    ))

    # -- definitions, as a record -------------------------------------------------------------
    def definition(folder: str, r: dict[str, Any]) -> tuple[str, str]:
        nonlocal addresses_cut
        cut, changed = cut_addresses(r["definition"])
        addresses_cut += changed
        # The description is in items.csv as well; what was taken out of it was counted there.
        body = {"id": str(r["id"]), "title": r["title"], "description": cut_written(r["description"])[0],
                "owner": who(r["owner_id"]), "created": r["created_at"], "updated": r["updated_at"],
                "definition": cut}
        return (f"{folder}/{safe_name(r['title'], fallback='untitled')}__{r['id']}.json",
                json.dumps(body, indent=1, default=str))

    for r in web_maps:
        await put(*definition("web-maps", r))
    for kind, (_ref_type, folder) in extras.items():
        for r in extra_rows[kind]:
            await put(*definition(folder, r))

    # -- metadata -----------------------------------------------------------------------------
    for m in await _rows(conn, "platform.item_metadata", "item_id"):
        stamp = m["updated_at"].date().isoformat() if m["updated_at"] else ""
        try:
            body = to_iso19139(written(m["doc"] or {}), str(m["item_id"]), stamp)
        except Exception:  # noqa: BLE001 - one unreadable record must not cost the whole export
            warn(f"The metadata of {m['item_type']} {m['item_id']} could not be written as XML and was left out.")
            continue
        await put(f"metadata/{safe_name(m['item_type'])}__{safe_name(m['item_id'], max_len=60)}.xml", body)

    if addresses_cut:
        warn(f"{addresses_cut} web address(es) in maps, other items, descriptions and metadata were written "
             "without what followed a '?' or '#', or without the value of a part named as a key "
             "(such as 'token=' or 'apikey='), where an address can carry a key. The host and path are kept. "
             "A link inside text a person wrote is left as written, apart from such a key and a user name or "
             "password written into it.")
