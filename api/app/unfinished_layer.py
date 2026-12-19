"""Taking away a layer that was made and could not be finished.

An XLSForm import, the task template and a batch geocoding each make a layer, commit it, and fill it after: making
a layer's table holds the table of people until the commit, so the filling is not done while it is held. When the
filling fails, the layer goes again, here.
"""
from __future__ import annotations

from typing import Any

import structlog
from fastapi import HTTPException
from psycopg import AsyncConnection, sql

from .authz import _openfga_delete

log = structlog.get_logger(__name__)


async def take_away(conn: AsyncConnection, layer_ids: list[str], actor_id: Any, client: str) -> bool:
    """Remove layers just made, all of them or none, and say whether they are gone. It never raises: the failure
    being reported is the one that came first.

    The wait is short. Dropping a table whose rows refer to the people takes the table of people as well; while a
    backup or an export reads them the drop waits, and everyone who signs in waits behind the drop. Layers that
    cannot be removed stay, empty, with their owner, who can delete them: so their owner records go only after the
    drop is committed. Left behind, they would count as layers the person still owns, and nobody could delete the
    person."""
    try:
        async with conn.cursor() as cur:
            await cur.execute("SELECT set_config('app.current_user_id', %s, true)", (str(actor_id),))
            await cur.execute("SELECT set_config('app.current_client', %s, true)", (client,))
            await cur.execute("SET LOCAL lock_timeout = '1s'")
            for layer_id in layer_ids:
                await cur.execute(sql.SQL("DROP TABLE {t}").format(t=sql.Identifier("assets", layer_id)))
                await cur.execute(sql.SQL("DROP TABLE {t}").format(t=sql.Identifier("audit", f"{layer_id}_audit")))
                await cur.execute("DELETE FROM platform.item_metadata WHERE item_type = 'layer' AND item_id = %s", (layer_id,))
                await cur.execute("DELETE FROM platform.layer_fields WHERE layer_id = %s", (layer_id,))
                await cur.execute("DELETE FROM platform.layers WHERE layer_id = %s", (layer_id,))
        await conn.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("unfinished_layers_left", layer_ids=layer_ids, error=str(exc)[:200])
        try:
            await conn.rollback()
        except Exception:  # noqa: BLE001 — the connection itself is what was lost
            pass
        return False
    try:
        await _openfga_delete([(f"user:{actor_id}", "owner", f"layer:{layer_id}") for layer_id in layer_ids])
    except HTTPException:
        log.warning("unfinished_layers_owner_left", layer_ids=layer_ids, actor=str(actor_id))
    return True


def left_behind(titles: list[str]) -> str:
    """What to tell the person whose layers could not be taken away again."""
    names = ", ".join(f'"{t}"' for t in titles)
    if len(titles) == 1:
        return f"An empty layer named {names} was made and could not be removed again just now: delete it from the Catalog."
    return f"Empty layers named {names} were made and could not be removed again just now: delete them from the Catalog."
