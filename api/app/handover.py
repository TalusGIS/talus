"""What changes about a report or a picklist when it is given a new owner, beyond who that is.

Two doors give an item a new owner: Transfer on the Users page, for everything a person owns, and the item's
own. Both come here for the two kinds where the owner is more than who may manage it: a report runs with its
owner's access, and a person's picklists all have different names.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection, errors as pg_errors
from pydantic import BaseModel

from .authz import _openfga_check
from .config import settings

# How the pause of a report's schedule begins when it is the owner's account that stopped it.
REPORT_OWNER_GONE = "last scheduled run failed: owner_unavailable"
# How it begins once such a report has a new owner who cannot view everything it reads. The words above
# are about an owner who has left; kept, the new owner would read them as being about their own account.
REPORT_OWNER_CANNOT_VIEW = "its owner cannot view every layer it reads"
_PICKLIST_NAME_LEN = 120  # what the table allows


class BlockedReport(BaseModel):
    id: str
    title: str
    layers: list[str]  # those the new owner cannot view, by name
    deleted_layers: int  # those it reads that are gone, whoever owns it


class RenamedPicklist(BaseModel):
    old: str
    new: str


def report_layers(definition: Any) -> list[str]:
    """Every layer a report's definition names, wherever in it, once each."""
    found: list[str] = []
    waiting = [definition]
    while waiting:
        part = waiting.pop(0)
        if isinstance(part, dict):
            if isinstance(part.get("layerId"), str) and part["layerId"] not in found:
                found.append(part["layerId"])
            waiting.extend(part.values())
        elif isinstance(part, list):
            waiting.extend(part)
    return found


def _cannot_view_said(not_shared: int, deleted: int) -> str:
    """The whole reason: what is in the way and what mends it. A layer that has been deleted cannot be shared."""
    edit = "edit the report: " + ("a layer it reads has" if deleted == 1 else "layers it reads have") + " been deleted"
    if not deleted:
        return f"{REPORT_OWNER_CANNOT_VIEW}: share those layers with the owner, then run the report"
    if not not_shared:
        return f"{REPORT_OWNER_CANNOT_VIEW}: {edit}"
    return f"{REPORT_OWNER_CANNOT_VIEW}: share those layers with the owner, and {edit}"


async def _not_viewable(person: str, layer_ids: list[str]) -> list[str]:
    """Those of these layers this person cannot view in their own right. A report runs with exactly that, so
    being an administrator does not count."""
    if settings.auth_mode == "stub":
        return []
    return [lid for lid in layer_ids if not await _openfga_check(UUID(person), "can_view", lid)]


async def hand_over_report(conn: AsyncConnection, report_id: str, successor: str) -> BlockedReport | None:
    """What a report's new owner means for its runs. One that stopped because the last owner's account was
    disabled goes back on its schedule, but only if the successor can view all it reads; otherwise what they
    cannot view is returned, and the pause stays, saying so: its reason no longer names a departed owner, and a
    later hand-over to somebody who can view it all lifts that one too. A pause for any other reason is not
    this door's to lift or to reword, and a report that was running is not paused here.
    It starts again at its next time, as after an edit: a run that was missed is not made up, or the transfer
    would send a document to everybody it is delivered to within seconds of being pressed.
    Asked before the report moves, so an authorization service that is away leaves it to be tried again."""
    async with conn.cursor() as cur:
        await cur.execute("SELECT title, definition FROM platform.reports WHERE id = %s", (report_id,))
        row = await cur.fetchone()
    blocked = await _not_viewable(successor, report_layers(row[1])) if row else []
    if not blocked:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE platform.reports SET schedule_paused_reason = NULL, updated_at = now() "
                "WHERE id = %s AND (starts_with(schedule_paused_reason, %s) OR starts_with(schedule_paused_reason, %s))",
                (report_id, REPORT_OWNER_GONE, REPORT_OWNER_CANNOT_VIEW),
            )
        return None
    async with conn.cursor() as cur:
        await cur.execute("SELECT layer_id, display_name FROM platform.layers WHERE layer_id = ANY(%s)", (blocked,))
        names = dict(await cur.fetchall())
    deleted = sum(lid not in names for lid in blocked)
    # Also over what an earlier hand-over said: what was in that owner's way need not be in this one's.
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE platform.reports SET schedule_paused_reason = %s "
            "WHERE id = %s AND (starts_with(schedule_paused_reason, %s) OR starts_with(schedule_paused_reason, %s))",
            (_cannot_view_said(len(names), deleted), report_id, REPORT_OWNER_GONE, REPORT_OWNER_CANNOT_VIEW),
        )
    return BlockedReport(id=report_id, title=row[0], layers=[names[lid] or lid for lid in blocked if lid in names],
                         deleted_layers=deleted)


async def hand_over_picklist(conn: AsyncConnection, picklist_id: str, successor: str) -> RenamedPicklist | None:
    """Give a picklist its new owner. A person's picklists all have different names, so one the successor has
    the name of already gets a number after it. Not the leaver's name: a public layer shows its picklists'
    names to anybody. Fields are bound to the picklist itself, so a new name breaks none of them."""
    async with conn.cursor() as cur:
        await cur.execute("SELECT name FROM platform.domains WHERE id = %s", (picklist_id,))
        row = await cur.fetchone()
    if row is None:
        return None
    for n in range(1, 100):
        after = f" ({n})" if n > 1 else ""
        name = row[0][: _PICKLIST_NAME_LEN - len(after)] + after
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE platform.domains SET owner_id = %s, name = %s WHERE id = %s", (successor, name, picklist_id)
                )
            await conn.commit()
            return RenamedPicklist(old=row[0], new=name) if n > 1 else None
        except pg_errors.UniqueViolation:
            await conn.rollback()
    raise RuntimeError("no free name for this picklist among the new owner's")
