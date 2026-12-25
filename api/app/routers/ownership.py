"""Talus 26 — catalog ownership transfer (decision-catalog-ownership.md).

Item-type-generic owner transfer + the transfer-target picker:

  - **`GET /me/transfer-targets`** — the human users an item may be transferred to (the picker).
    Open to any authenticated caller (a member directory isn't sensitive; the real gate is the PUT).
  - **`POST /catalog/{item_type}/{item_id}/transfer`** — reassign an item's owner. **Admin always**
    (the offboarding path). A **non-admin OWNER** may transfer their OWN item only when the org
    policy `nonadmin_can_transfer_ownership` is ON (fail-SAFE read: any error denies). The item must
    already HAVE an owner — ownerless system layers are admin-managed, not transferable (F3). The
    target must be an existing **human** user (never a service account). Owner-only: the item's
    org/group/public shares are untouched. Loudly audited (`object_owner_transferred`).
  - **A report is transferred by an administrator only**, whatever the policy says. It runs with its
    owner's access and shows the result to everybody it is shared with, so an owner who has lost sight of
    a layer could otherwise hand the report to somebody who has not, and go on reading the layer through it.

Storage: ownership is the OpenFGA `owner` tuple (moved via `authz.transfer_object_owner`); most kinds
ALSO carry a mutable `owner_id` column (V030 for web maps, which drives the cheap "Owned" list) so that is
updated in the same request. A picklist has the column alone. `created_by` is never touched.
"""
from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import AsyncConnection
from pydantic import BaseModel

from .. import admin_audit
from ..sqlsource import service as sql_pulls
from ..websource import service as web_sources
from ..auth import _validated_claims, get_current_user
from ..authz import (
    _has_admin_role,
    get_object_shares_and_owner,
    transfer_object_owner,
)
from ..db import get_db
from ..handover import BlockedReport, hand_over_picklist, hand_over_report
from ..item_ids import UuidText, kind_path_id, require_uuid
from ..models.user import User
from ..org_settings import read_org_settings

log = structlog.get_logger(__name__)

router = APIRouter(tags=["ownership"])

# (item_type -> (table, id_column)) — the registry tables the transfer authorizes over.
_ITEM_TABLES: dict[str, tuple[str, str]] = {
    "layer": ("platform.layers", "layer_id"),
    "web_map": ("platform.web_maps", "id"),
    "raster": ("platform.rasters", "id"),
    "external": ("platform.external_refs", "id"),
    "field_project": ("platform.field_projects", "id"),
    "dashboard": ("platform.dashboards", "id"),
    "story_map": ("platform.story_maps", "id"),
    "report": ("platform.reports", "id"),
    "picklist": ("platform.domains", "id"),
}
_ITEM_NOUN = {
    "layer": "layer", "web_map": "map", "raster": "raster", "external": "reference",
    "field_project": "field project", "dashboard": "dashboard", "story_map": "story", "report": "report",
    "picklist": "picklist",
}
# Item types carrying a mutable owner_id column (V030 web_maps, V045 rasters, V060 external_refs,
# V085 field_projects, V097-V100 the rest) — the Owned list keys on it, so transfer updates it with the
# OpenFGA owner tuple. Layers have no DB owner column (FGA-only); a picklist has nothing else, and is
# handed over on its own.
_OWNER_ID_TABLES = {
    "web_map": "platform.web_maps",
    "raster": "platform.rasters",
    "external": "platform.external_refs",
    "field_project": "platform.field_projects",
    "dashboard": "platform.dashboards",
    "story_map": "platform.story_maps",
    "report": "platform.reports",
}
# item_type -> OpenFGA object TYPE, where they differ: external refs ride the existing `layer`
# object type (decision-external-catalog-items.md §3.4 — ids are prefix-disjoint, so the share/
# authz/transfer seams apply verbatim with no model reload).
_FGA_OBJECT_TYPE = {"external": "layer"}


class TransferTarget(BaseModel):
    id: str
    display_name: str


class TransferRequest(BaseModel):
    newOwnerId: UuidText  # an account's id, kept in its standard spelling


class TransferResult(BaseModel):
    itemType: str
    itemId: str
    newOwnerId: str
    newOwnerName: str | None
    previousOwnerId: str | None
    # What came with it: a picklist's new name, if the new owner had one of its name already; and what a
    # report reads that its new owner cannot view, so that it will not run.
    renamedTo: str | None = None
    blockedReport: BlockedReport | None = None


@router.get("/me/transfer-targets", summary="Human users an item may be transferred to")
async def my_transfer_targets(
    conn: AsyncConnection = Depends(get_db, scope="function"),
    _user: User = Depends(get_current_user),
) -> dict[str, list[TransferTarget]]:
    """The ownership-transfer picker. Lists every HUMAN principal (never service accounts) — all
    humans are org members (Talus 21 backfill; the user-admin slice enforces it at creation), so
    principal_type='human' is the org-member criterion. Open to any authenticated caller; the real
    gate is POST .../transfer. The dialog excludes the item's current owner."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT id, COALESCE(display_name, username, email) FROM platform.users "
            "WHERE principal_type = 'human' AND removed_at IS NULL "
            "ORDER BY COALESCE(display_name, username, email)"
        )
        rows = await cur.fetchall()
    return {"users": [TransferTarget(id=str(r[0]), display_name=r[1]) for r in rows]}


# The item's id in its standard spelling when its kind is identified by a UUID.
_item_id = kind_path_id(kinds=_ITEM_TABLES)


async def _require_item(conn: AsyncConnection, item_type: str, item_id: str) -> None:
    """400 for an unknown item_type, 404 if the item isn't registered (binds item_id as a param)."""
    if item_type not in _ITEM_TABLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"unknown item type {item_type!r}"
        )
    table, id_col = _ITEM_TABLES[item_type]
    async with conn.cursor() as cur:
        await cur.execute(f"SELECT 1 FROM {table} WHERE {id_col} = %s", (item_id,))  # noqa: S608 — table/col from a fixed allowlist
        if await cur.fetchone() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="item not found")


@router.post(
    "/catalog/{item_type}/{item_id}/transfer",
    summary="Transfer an item's ownership (admin always; owner when org policy allows)",
)
async def transfer_ownership(
    item_type: str,
    payload: TransferRequest,
    conn: AsyncConnection = Depends(get_db, scope="function"),
    claims: dict[str, Any] | None = Depends(_validated_claims),
    user: User = Depends(get_current_user),
    item_id: str = Depends(_item_id),
) -> TransferResult:
    if item_type == "picklist":  # not one of the authorization store's kinds, so its id comes as typed
        item_id = require_uuid(item_id, "item not found")
    await _require_item(conn, item_type, item_id)
    object_ref = f"{_FGA_OBJECT_TYPE.get(item_type, item_type)}:{item_id}"
    noun = _ITEM_NOUN[item_type]

    # Current owner from OpenFGA (fail-closed 503). An ownerless item (system layer) is admin-managed
    # and NOT transferable — transfer is REASSIGNMENT of an owned item, not first-assignment (F3).
    if item_type == "picklist":
        async with conn.cursor() as cur:
            await cur.execute("SELECT owner_id::text FROM platform.domains WHERE id = %s", (item_id,))
            row = await cur.fetchone()
        current_owner = row[0] if row else None
    else:
        _shares, current_owner = await get_object_shares_and_owner(object_ref)
    if current_owner is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"this {noun} has no owner to transfer (system items are administrator-managed)",
        )

    # Authority: admin ALWAYS (offboarding); else the caller must BE the current owner AND the org
    # policy must allow non-admin transfer (fail-SAFE — any policy-read error denies).
    if not _has_admin_role(claims):
        if item_type == "report":
            log.info(
                "authz_rejected", capability="catalog:transfer", reason="report_not_admin",
                user_id=str(user.id), object=object_ref,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="only an administrator can transfer a report",
            )
        if str(user.id) != current_owner:
            log.info(
                "authz_rejected", capability="catalog:transfer", reason="not_owner_not_admin",
                user_id=str(user.id), object=object_ref,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"only the owner or an administrator can transfer this {noun}",
            )
        try:
            allowed = (await read_org_settings(conn)).nonadminCanTransferOwnership
        except Exception as exc:  # noqa: BLE001 — fail-safe: ANY failure denies
            log.warning("transfer_policy_read_failed", detail=str(exc))
            allowed = False
        if not allowed:
            log.info(
                "authz_rejected", capability="catalog:transfer", reason="org_policy_forbids_nonadmin",
                user_id=str(user.id), object=object_ref,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="organization policy does not allow non-admins to transfer ownership",
            )

    # Validate the target: a well-formed uuid that names an existing HUMAN user (no service accounts).
    try:
        UUID(payload.newOwnerId)
    except (ValueError, AttributeError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid newOwnerId")
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT principal_type, COALESCE(display_name, username, email), disabled_at "
            "FROM platform.users WHERE id = %s AND removed_at IS NULL",
            (payload.newOwnerId,),
        )
        target = await cur.fetchone()
    if target is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="unknown target user")
    if target[0] != "human":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="can only transfer ownership to a human user",
        )
    if item_type == "report" and target[2] is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="a report runs as its owner, and this person's account is disabled",
        )
    new_owner_name = target[1]

    # Move the OpenFGA owner tuple (fail-safe: new owner written before the old is dropped). For a
    # web_map, also update the mutable owner_id column (drives the Owned list). created_by untouched.
    # A report is asked about before it moves, so that nothing has changed if that cannot be answered.
    blocked = await hand_over_report(conn, item_id, payload.newOwnerId) if item_type == "report" else None
    renamed = None
    if item_type == "picklist":
        previous_owner = current_owner
        renamed = await hand_over_picklist(conn, item_id, payload.newOwnerId)
    else:
        previous_owner = await transfer_object_owner(object_ref, payload.newOwnerId)
    if item_type == "layer":
        # decision-sql-source-pull.md §11.2 L4: a layer kept up to date from a database pull is DETACHED when it
        # changes hands — the pull ran under the previous owner's personal connection, which cannot follow the
        # layer. The successor receives an ordinary, editable copy (audited as sql_pull.deactivated_by_lifecycle).
        await sql_pulls.detach_layer_pull(conn, item_id, actor=user.id, previous_owner=previous_owner,
                                          new_owner=payload.newOwnerId)
        # A layer kept up to date from a web address keeps its source, which holds no credential: the
        # source is paused and becomes the new owner's, who sets its schedule again.
        await web_sources.follow_layer_owner(conn, item_id, actor=user.id, previous_owner=previous_owner,
                                             new_owner=payload.newOwnerId)
    if item_type in _OWNER_ID_TABLES:
        async with conn.cursor() as cur:
            await cur.execute(
                f"UPDATE {_OWNER_ID_TABLES[item_type]} SET owner_id = %s WHERE id = %s",
                (payload.newOwnerId, item_id),
            )
        await conn.commit()

    # Loud, distinct audit line for the ownership change (decision §7).
    log.info(
        "object_owner_transferred", object=object_ref, actor=str(user.id),
        previous_owner=previous_owner, new_owner=payload.newOwnerId,
        by_admin=_has_admin_role(claims),
    )
    await admin_audit.record(
        conn, actor_id=user.id, action="object_owner_transferred",
        target_type=item_type, target_id=item_id,
        detail={"previousOwner": previous_owner, "newOwner": payload.newOwnerId,
                "byAdmin": _has_admin_role(claims)},
    )
    return TransferResult(
        itemType=item_type, itemId=item_id, newOwnerId=payload.newOwnerId,
        newOwnerName=new_owner_name, previousOwnerId=previous_owner,
        renamedTo=renamed.new if renamed else None, blockedReport=blocked,
    )
