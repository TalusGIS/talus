"""The GeoPackage readers are async now (each reads in a process of its own); these helpers let the
existing sync tests call them unchanged in meaning."""
from __future__ import annotations

import asyncio

from app import import_jobs_service as svc


def run(coro):
    return asyncio.run(coro)


async def _first(path, skip=0):
    agen = svc._iter_gpkg(path, skip)
    try:
        return await agen.__anext__()
    finally:
        await agen.aclose()


async def _all(path, skip=0):
    return [r async for r in svc._iter_gpkg(path, skip)]


def first_row(path, skip=0):
    """`next(_iter_gpkg(path))` as it was."""
    return asyncio.run(_first(path, skip))


def all_rows(path, skip=0):
    """`list(_iter_gpkg(path))` as it was."""
    return asyncio.run(_all(path, skip))
