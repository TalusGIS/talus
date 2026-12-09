"""Read one layer from the database and write it to a GeoPackage.

The whole layer is read inside one read-only snapshot, so the file shows the layer as it stood at a
single moment even while people go on editing it. The row count is taken inside the same snapshot,
and a file that does not hold exactly that many rows is an error, never a quiet shortfall.

Only a hosted layer or table is written (an id of the one shape the server gives them, present in
the registry, and ready). A view is a saved filter over another layer; its rows are that layer's
rows and are not written a second time.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable

from fastapi.concurrency import run_in_threadpool
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row

from .gpkg_writer import (
    FieldSpec, GeoPackageLayerWriter, LayerSpec, PickList, WriteStats, split_geometry_type,
)

_HOSTED_ID = re.compile(r"^tal_[0-9a-f]{8}$")
BATCH_ROWS = 2000

# The columns every hosted table carries that the writer knows how to place. `props` holds the
# owner's fields; `geom` is read as binary; `row_version` is the server's own bookkeeping for
# concurrent edits and means nothing outside it.
_PLACED = frozenset({
    "id", "geom", "created_at", "created_by", "updated_at", "updated_by", "ai_provenance", "notes",
    "row_version", "props", "objectid",
})


class LayerNotExportable(Exception):
    """The id does not name a hosted layer or table that is ready."""

    def __init__(self, layer_id: str):
        super().__init__(f"The layer {layer_id} could not be exported: it is not a hosted layer or table that is ready.")
        self.layer_id = layer_id


class LayerExportIncomplete(Exception):
    """The file does not hold the number of rows the snapshot counted."""


@dataclass
class LayerResult:
    layer_id: str
    display_name: str
    table: str
    rows: int
    snapshot_at: datetime
    stats: WriteStats
    spatial: bool


async def _begin_snapshot(conn: AsyncConnection) -> None:
    """Start a read-only transaction whose every query sees one moment. Set for this transaction
    alone, so nothing about the connection is left changed for whoever uses it next."""
    await conn.rollback()
    await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")


async def load_layer_spec(conn: AsyncConnection, layer_id: str) -> tuple[LayerSpec, list[str]]:
    """The layer's description for the writer, and the names of the table's columns."""
    if not _HOSTED_ID.fullmatch(layer_id):
        raise LayerNotExportable(layer_id)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT layer_id, display_name, status FROM platform.layers WHERE layer_id = %s", (layer_id,)
        )
        layer = await cur.fetchone()
        if layer is None or layer["status"] != "ready":
            raise LayerNotExportable(layer_id)

        await cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'assets' AND table_name = %s ORDER BY ordinal_position",
            (layer_id,),
        )
        columns = [r["column_name"] for r in await cur.fetchall()]
        if not columns:
            raise LayerNotExportable(layer_id)

        await cur.execute(
            "SELECT field_key, label, data_type, numeric_subtype, domain_id::text AS domain_id "
            "FROM platform.layer_fields WHERE layer_id = %s AND active ORDER BY sort_order, field_key",
            (layer_id,),
        )
        fields = tuple(
            FieldSpec(key=r["field_key"], label=r["label"], data_type=r["data_type"],
                      numeric_subtype=r["numeric_subtype"], pick_list=r["domain_id"])
            for r in await cur.fetchall()
        )

        pick_lists: dict[str, PickList] = {}
        wanted = sorted({f.pick_list for f in fields if f.pick_list})
        if wanted:
            await cur.execute(
                "SELECT d.id::text AS id, d.name, v.code, v.label "
                "FROM platform.domains d LEFT JOIN platform.domain_values v ON v.domain_id = d.id "
                "WHERE d.id::text = ANY(%s) ORDER BY d.id, v.sort_order, v.code",
                (wanted,),
            )
            grouped: dict[str, tuple[str, list[tuple[str, str]]]] = {}
            for r in await cur.fetchall():
                name, values = grouped.setdefault(r["id"], (r["name"], []))
                if r["code"] is not None:
                    values.append((r["code"], r["label"]))
            pick_lists = {k: PickList(name=n, values=tuple(v)) for k, (n, v) in grouped.items()}

        geometry_type = srid = srs_code = srs_definition = None
        srs_organization, has_z, has_m = "EPSG", False, False
        if "geom" in columns:
            await cur.execute(
                "SELECT g.type, g.coord_dimension, g.srid, s.auth_name, s.auth_srid, s.srtext "
                "FROM geometry_columns g LEFT JOIN public.spatial_ref_sys s ON s.srid = g.srid "
                "WHERE g.f_table_schema = 'assets' AND g.f_table_name = %s AND g.f_geometry_column = 'geom'",
                (layer_id,),
            )
            g = await cur.fetchone()
            if g is not None and g["srid"]:
                geometry_type, has_z, has_m = split_geometry_type(g["type"], g["coord_dimension"])
                srid = int(g["srid"])
                srs_organization = g["auth_name"] or "NONE"
                srs_code = int(g["auth_srid"] or srid)
                srs_definition = g["srtext"]

    spec = LayerSpec(
        layer_id=layer_id, display_name=layer["display_name"] or layer_id, fields=fields,
        pick_lists=pick_lists, geometry_type=geometry_type, srid=srid, srs_organization=srs_organization,
        srs_code=srs_code, srs_definition=srs_definition, has_z=has_z, has_m=has_m,
    )
    return spec, columns


def _rows_query(layer_id: str, columns: list[str], spatial: bool) -> sql.Composed:
    """Every row of the table. The table's name is the layer's id, already proven to be of the one
    shape the server gives a hosted table and to be in the registry."""
    have = set(columns)
    select: list[sql.Composable] = []
    joins: list[sql.Composable] = []
    if "id" in have:
        select.append(sql.SQL("t.id::text AS id"))
    for name in ("objectid", "notes", "created_at", "updated_at", "ai_provenance", "props"):
        if name in have:
            select.append(sql.SQL("t.{c} AS {c}").format(c=sql.Identifier(name)))
    for name, alias in (("created_by", "cu"), ("updated_by", "uu")):
        if name in have:
            joins.append(sql.SQL("LEFT JOIN platform.users {a} ON t.{c} = {a}.id").format(
                a=sql.Identifier(alias), c=sql.Identifier(name)))
            select.append(sql.SQL("COALESCE({a}.display_name, {a}.username, {a}.email) AS {c}").format(
                a=sql.Identifier(alias), c=sql.Identifier(name)))
    if spatial:
        select.append(sql.SQL(
            "ST_AsBinary(t.geom, 'NDR') AS _wkb, ST_XMin(t.geom) AS _minx, ST_XMax(t.geom) AS _maxx, "
            "ST_YMin(t.geom) AS _miny, ST_YMax(t.geom) AS _maxy"
        ))
    # A column this module has never heard of is still the customer's data: it is read as text and
    # travels with the row's other unplaced values.
    for name in columns:
        if name not in _PLACED:
            select.append(sql.SQL("t.{c}::text AS {a}").format(
                c=sql.Identifier(name), a=sql.Identifier(f"_extra_{name}")))
    return sql.SQL("SELECT {sel} FROM {tbl} AS t {joins}").format(
        sel=sql.SQL(", ").join(select),
        tbl=sql.Identifier("assets", layer_id),
        joins=sql.SQL(" ").join(joins),
    )


def _fold_extras(row: dict[str, Any]) -> dict[str, Any]:
    """Move any unplaced column's value in with the owner's fields under its own name, where the
    writer keeps what belongs to no field."""
    extras = {k[len("_extra_"):]: v for k, v in row.items() if k.startswith("_extra_") and v is not None}
    if extras:
        props = dict(row.get("props") or {})
        for name, value in extras.items():
            props.setdefault(f"column:{name}", value)
        row["props"] = props
    return row


async def export_layer(
    conn: AsyncConnection,
    layer_id: str,
    dest_path: str,
    *,
    should_stop: Callable[[], Awaitable[bool]] | None = None,
    on_progress: Callable[[int], Awaitable[None]] | None = None,
    in_snapshot: Callable[[AsyncConnection, GeoPackageLayerWriter, list[str]], Awaitable[None]] | None = None,
) -> tuple[LayerResult, GeoPackageLayerWriter] | None:
    """Write `layer_id` to a new GeoPackage at `dest_path` and return what was written together
    with the still-open writer, which the caller closes. Returns None, with nothing left open, when
    `should_stop` said to stop. `in_snapshot` runs once every row is written and before the
    snapshot ends, so that what it reads (the layer's attachments) is of the same moment as the rows;
    it is given the connection, the writer and the names of the table's columns.

    The caller owns `conn` for the length of the call and closes or aborts the writer. On an error
    the writer is aborted here and the caller deletes the file."""
    await _begin_snapshot(conn)
    writer: GeoPackageLayerWriter | None = None
    try:
        spec, columns = await load_layer_spec(conn, layer_id)
        spatial = spec.geometry_type is not None
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                sql.SQL("SELECT count(*) AS n, now() AS at FROM {t}").format(t=sql.Identifier("assets", layer_id))
            )
            head = await cur.fetchone()
        expected, snapshot_at = int(head["n"]), head["at"]

        writer = GeoPackageLayerWriter(dest_path, spec)
        await run_in_threadpool(writer.open)
        async with conn.cursor(name="talus_export_layer", row_factory=dict_row) as cur:
            await cur.execute(_rows_query(layer_id, columns, spatial))
            while True:
                batch = await cur.fetchmany(BATCH_ROWS)
                if not batch:
                    break
                await run_in_threadpool(writer.write_rows, [_fold_extras(r) for r in batch])
                if on_progress is not None:
                    await on_progress(writer.stats.rows)
                if should_stop is not None and await should_stop():
                    writer.abort()
                    return None
        if writer.stats.rows != expected:
            raise LayerExportIncomplete(
                f"{layer_id}: the snapshot counted {expected} rows and {writer.stats.rows} were written"
            )
        if in_snapshot is not None:
            await in_snapshot(conn, writer, columns)
        return LayerResult(
            layer_id=layer_id, display_name=spec.display_name, table=writer.table, rows=writer.stats.rows,
            snapshot_at=snapshot_at, stats=writer.stats, spatial=spatial,
        ), writer
    except BaseException:
        if writer is not None:
            writer.abort()
        raise
    finally:
        await conn.rollback()
