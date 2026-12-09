"""The api's side of reading an uploaded GeoPackage in a process of its own (see `gpkg_child`).

Each read starts one child, hands it the file, and reads its frames while keeping a time limit the
file cannot influence: a total for a short read (the look at upload, the schema preview, the
single-file import), and for a bulk import the wait for each next batch. Past the limit, or when the
child dies, the child is killed and the read is refused as having taken too much work.

What the child sends is treated as untrusted: a frame past a fixed size is refused, a small document
is parsed as JSON (never unpickled), a batch of rows is decoded by `gpkg_frames` away from the event
loop, the rows are weighed against the same bound the child keeps, and every value is checked by the
caller as any upload's are.

At most a few short reads run at once; one that cannot start within a few seconds is answered as
busy. The bulk import is one at a time already and does not take one of those places.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import signal
import struct
import sys
from typing import Any, AsyncIterator

import structlog

from . import gpkg_frames, gpkg_guard
from .config import settings

log = structlog.get_logger(__name__)

_API_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MAX_FRAME = 64 * 1024 * 1024
_MAX_JSON_FRAME = 16 * 1024 * 1024  # a look at a file, a refusal or the end: never large
_MAX_ROW_BYTES = 48 * 1024 * 1024   # a row must fit a frame, whatever the setting says
_BATCH_ROWS = 2500
_BATCH_BYTES = 16 * 1024 * 1024
_HEADROOM_S = 2.0  # the child stops itself this much before the api would kill it
_REAP_S = 5.0      # how long the api waits for a killed child to be gone


class Refused(Exception):
    """The read was refused. `code` is one of: too_costly, view, generated, not_a_table, unreadable,
    no_layer, no_feature_table, no_contents, no_tables, multiple_tables."""

    def __init__(self, code: str, names: list[str] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.names = names or []


class Busy(Exception):
    """No place for another short read came free in time."""


BUSY_SENTENCE = "the server is busy reading other files; try again in a minute."

_KNOWN_CODES = frozenset({"too_costly", "view", "generated", "not_a_table", "unreadable", "no_layer",
                          "no_feature_table", "no_contents", "no_tables", "multiple_tables"})


def sentence(code: str) -> str | None:
    """The guard's fixed sentence for a guard refusal; None for the codes each door words itself."""
    return {"too_costly": gpkg_guard.TOO_COSTLY, "view": gpkg_guard.REFUSED_VIEW,
            "generated": gpkg_guard.REFUSED_GENERATED, "not_a_table": gpkg_guard.REFUSED_NOT_A_TABLE}.get(code)


_places: dict[int, asyncio.Semaphore] = {}


def _place() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _places.get(id(loop))
    if sem is None:
        _places.clear()  # one event loop in the api; tests start a new one each time
        sem = _places[id(loop)] = asyncio.Semaphore(max(1, settings.gpkg_children_max))
    return sem


def _aliases() -> dict[str, Any]:
    # The field-list names a file may use besides the standard's, read in the api and handed to the
    # child, which loads no router.
    from .routers.layer_fields import _SUBTYPE_ALIASES, _TYPE_ALIASES
    return {"type_aliases": dict(_TYPE_ALIASES), "subtype_aliases": dict(_SUBTYPE_ALIASES)}


def _bound(input_bytes: int) -> int:
    """The most the rows of one read may weigh (see gpkg_frames): twice the file, and 64 MB; and
    `gpkg_frames.ROW_ALLOWANCE` more for each row, kept by both sides as the rows are counted."""
    return 2 * int(input_bytes) + 64 * 1024 * 1024


def _settings(*, timeout_s: float, cpu_s: int, budget_ops: int, input_bytes: int, **more: Any) -> dict[str, Any]:
    return {
        "clock_s": max(1.0, timeout_s - _HEADROOM_S),
        "cpu_s": max(1, int(cpu_s)),
        "mem_bytes": int(settings.gpkg_child_memory_mb) * 1024 * 1024,
        "budget_ops": int(budget_ops),
        "out_max_bytes": _bound(input_bytes),
        "row_max_bytes": min(int(settings.gpkg_row_max_mb) * 1024 * 1024, _MAX_ROW_BYTES),
        "batch_rows": _BATCH_ROWS,
        "batch_bytes": _BATCH_BYTES,
        **_aliases(),
        **more,
    }


async def _start(mode: str, cfg: dict[str, Any], with_stdin: bool) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        sys.executable, "-E", "-s", "-X", "utf8", "-m", "app.gpkg_child", mode, json.dumps(cfg),
        cwd=_API_ROOT,
        # An environment of its own, with no secret and no database address: only what Python needs
        # to start. (It still runs as the api's user; see gpkg_child.)
        env={"PATH": os.defpath, "LC_ALL": "C.UTF-8"},
        stdin=asyncio.subprocess.PIPE if with_stdin else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,  # its own process group, so all of it can be stopped at once
    )


async def _stop(proc: asyncio.subprocess.Process) -> None:
    """Kill the child and everything in its process group, close the pipe without reading what is
    left in it, and wait a short while for it to be gone. Waiting for the pipe to drain instead
    would wait for ever on a child stopped mid-batch."""
    if proc.returncode is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass
    # Only the pipe is closed here: closing the whole transport would also reap the child, ahead of
    # the loop's own watcher.
    transport = getattr(proc, "_transport", None)
    pipe = transport.get_pipe_transport(1) if transport is not None else None
    if pipe is not None:
        pipe.close()
    try:
        await asyncio.wait_for(proc.wait(), timeout=_REAP_S)
    except TimeoutError:
        log.warning("gpkg_child_not_reaped", pid=proc.pid)


async def _frame(proc: asyncio.subprocess.Process) -> tuple[str, Any]:
    """The child's next frame: ("J", a JSON object) or ("R", the body of a batch of rows). A child
    that ends without a whole frame, or sends one that is too large or not what it should be, is
    refused as having taken too much work: only a file can make it do that."""
    assert proc.stdout is not None
    try:
        head = await proc.stdout.readexactly(4)
        (size,) = struct.unpack(">I", head)
        if size < 1 or size > _MAX_FRAME:
            raise Refused("too_costly")
        body = await proc.stdout.readexactly(size)
    except asyncio.IncompleteReadError:
        # Ended without a whole frame: stopped at a limit of its own, or killed by the kernel.
        log.info("gpkg_child_ended_early", returncode=proc.returncode)
        raise Refused("too_costly") from None
    kind, rest = body[:1], body[1:]
    if kind == b"R":
        return "R", rest
    if kind != b"J" or len(rest) > _MAX_JSON_FRAME:
        raise Refused("too_costly")
    try:
        doc = await asyncio.to_thread(json.loads, rest)
    except (ValueError, RecursionError):
        raise Refused("too_costly") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("t"), str):
        raise Refused("too_costly")
    if doc["t"] == "refused":
        code = doc.get("code")
        if code not in _KNOWN_CODES:
            raise Refused("too_costly")
        names = doc.get("names") if isinstance(doc.get("names"), list) else []
        raise Refused(code, [str(n)[:200] for n in names[:50]])
    return "J", doc


def _columns(doc: dict[str, Any]) -> list[str]:
    cols = doc.get("columns")
    if (not isinstance(cols, list) or len(cols) > gpkg_frames.MAX_COLUMNS
            or not all(isinstance(c, str) for c in cols)):
        raise Refused("too_costly")
    return cols


def _decode_to_dicts(body: bytes, columns: list[str]) -> tuple[list[list[Any]], int, int]:
    """In a worker thread: (rows as [attributes, family, WKB, error], their weight, their values)."""
    rows, weight = gpkg_frames.decode_rows(body, len(columns))
    return ([[dict(zip(columns, values)), fam, wkb, err] for values, fam, wkb, err in rows],
            weight, len(rows) * max(1, len(columns)))


class _Weigher:
    """Decodes batches of rows away from the event loop and keeps the bound the child keeps. With
    `max_values`, a read also may not hand the api more values than that in all: a short read
    holds every row it is sent."""

    def __init__(self, columns: list[str], bound: int, max_rows: int | None = None,
                 max_values: int | None = None) -> None:
        self.columns, self.bound, self.max_rows, self.max_values = columns, bound, max_rows, max_values
        self.weight = self.rows = self.values = 0

    async def decode(self, body: bytes) -> list[list[Any]]:
        try:
            rows, weight, values = await asyncio.to_thread(_decode_to_dicts, body, self.columns)
        except ValueError:  # BadFrame, or text that is not UTF-8
            raise Refused("too_costly") from None
        self.weight += weight
        self.rows += len(rows)
        self.values += values
        if (self.weight > self.bound + gpkg_frames.ROW_ALLOWANCE * self.rows
                or (self.max_rows is not None and self.rows > self.max_rows)
                or (self.max_values is not None and self.values > self.max_values)):
            raise Refused("too_costly")
        return rows


async def _short(mode: str, *, budget_ops: int, path: str | None = None, data: bytes | None = None,
                 max_rows: int | None = None) -> tuple[list[dict[str, Any]], list[list[Any]]]:
    """Run one short read to its end, within the total time limit: (its JSON frames before "end",
    every row it sent)."""
    timeout = float(settings.gpkg_read_timeout_s)
    if path is not None:
        path = os.path.abspath(path)
    size = len(data) if data is not None else os.path.getsize(path or "")
    cfg = _settings(timeout_s=timeout, cpu_s=settings.gpkg_read_cpu_s, budget_ops=budget_ops,
                    input_bytes=size, max_input_bytes=size, path=path, max_rows=max_rows)
    place = _place()
    try:
        await asyncio.wait_for(place.acquire(), timeout=float(settings.gpkg_wait_for_place_s))
    except TimeoutError:
        raise Busy() from None
    try:
        proc = await _start(mode, cfg, with_stdin=data is not None)
        try:
            async def _all() -> tuple[list[dict[str, Any]], list[list[Any]]]:
                if data is not None:
                    assert proc.stdin is not None
                    proc.stdin.write(data)
                    try:
                        await proc.stdin.drain()
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    proc.stdin.close()
                docs: list[dict[str, Any]] = []
                rows: list[list[Any]] = []
                weigher: _Weigher | None = None
                while True:
                    kind, item = await _frame(proc)
                    if kind == "R":
                        if weigher is None:  # rows before the layer, or in a mode that sends none
                            raise Refused("too_costly")
                        rows.extend(await weigher.decode(item))
                        continue
                    if item["t"] == "end":
                        return docs, rows
                    if item["t"] == "layer":
                        if mode != "features" or weigher is not None:
                            raise Refused("too_costly")
                        # Every value of an ordinary file takes at least a byte of it.
                        weigher = _Weigher(_columns(item), _bound(size), max_rows,
                                           max_values=2 * size + 1_000_000)
                    docs.append(item)
            try:
                return await asyncio.wait_for(_all(), timeout=timeout)
            except TimeoutError:
                raise Refused("too_costly") from None
        finally:
            await _stop(proc)
    finally:
        place.release()


def _v(x: Any) -> Any:
    """One value from a JSON frame: a scalar, or a binary value carried as {"$b": base64}."""
    if isinstance(x, dict):
        if set(x) == {"$b"} and isinstance(x["$b"], str):
            try:
                return base64.b64decode(x["$b"], validate=True)
            except ValueError:
                raise Refused("too_costly") from None
        raise Refused("too_costly")
    if isinstance(x, list):
        raise Refused("too_costly")
    return x


def _vlist(x: Any) -> list[Any]:
    if not isinstance(x, list):
        raise Refused("too_costly")
    return [_v(i) for i in x]


def _vmap(x: Any) -> dict[str, Any]:
    if not isinstance(x, dict) or not all(isinstance(k, str) for k in x):
        raise Refused("too_costly")
    return {k: _v(i) for k, i in x.items()}


def _table_info_row(x: Any) -> list[Any]:
    """A `PRAGMA table_info` row: (cid, name, declared type, notnull, default, pk), the name and the
    type as text."""
    row = _vlist(x)
    if len(row) < 6 or not isinstance(row[1], str):
        raise Refused("too_costly")
    if not isinstance(row[2], str):
        row[2] = ""
    return row[:6]


def _one(docs: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    if len(docs) != 1 or docs[0].get("t") != kind:
        raise Refused("too_costly")
    return docs[0]


async def sniff(path: str) -> dict[str, Any]:
    """What the bulk door's look at upload needs: table, gtype, srs_id, cols (table_info rows less
    the key and the shape), wide."""
    docs, rows = await _short("sniff", budget_ops=gpkg_guard.PREVIEW_BUDGET_OPS, path=path)
    d = _one(docs, "sniff")
    cols = d.get("cols")
    if rows or not isinstance(cols, list):
        raise Refused("too_costly")
    return {"table": _v(d.get("table")), "gtype": _v(d.get("gtype")), "srs_id": _v(d.get("srs_id")),
            "cols": [_table_info_row(c) for c in cols], "wide": set(_vlist(d.get("wide")))}


async def schema(data: bytes) -> dict[str, Any]:
    """What the schema preview needs; see `gpkg_read.schema`."""
    docs, rows = await _short("schema", budget_ops=gpkg_guard.PREVIEW_BUDGET_OPS, data=data)
    d = _one(docs, "schema")
    defs = d.get("constraint_defs")
    info = d.get("table_info")
    if rows or not isinstance(defs, dict) or not isinstance(info, list):
        raise Refused("too_costly")
    return {"table": _v(d.get("table")), "geomcols": set(_vlist(d.get("geomcols"))),
            "gtype_name": _v(d.get("gtype_name")), "srs_id": _v(d.get("srs_id")),
            "labels": _vmap(d.get("labels")), "col_constraint": _vmap(d.get("col_constraint")),
            "constraint_defs": {str(k): _vlist(v) for k, v in defs.items()},
            "table_info": [_table_info_row(i) for i in info], "wide": set(_vlist(d.get("wide"))),
            "count": _v(d.get("count"))}


async def features(data: bytes, max_rows: int) -> tuple[Any, list[list[Any]]]:
    """(the layer's CRS, its rows as [attributes, family, WKB, error]). The child sends at most
    `max_rows` rows, so a caller that refuses more than `max_rows - 1` learns it without the rest."""
    docs, rows = await _short("features", budget_ops=gpkg_guard.PREVIEW_BUDGET_OPS, data=data,
                              max_rows=max_rows)
    d = _one(docs, "layer")
    return _v(d.get("srs_id")), rows


class Rows:
    """A bulk import's rows, read in batches from one child. `async with Rows(path, skip) as rows`
    then `rows.gtype` and `async for row in rows`. The child is killed when the block is left,
    however it is left."""

    def __init__(self, path: str, skip: int) -> None:
        self.path, self.skip = os.path.abspath(path), int(skip)
        self.proc: asyncio.subprocess.Process | None = None
        self.gtype: Any = None
        self.timeout = float(settings.gpkg_import_batch_timeout_s)
        self._weigher: _Weigher | None = None

    async def __aenter__(self) -> "Rows":
        size = os.path.getsize(self.path)
        cfg = _settings(timeout_s=self.timeout, cpu_s=settings.gpkg_import_cpu_s,
                        budget_ops=gpkg_guard.WORKER_BUDGET_OPS, input_bytes=size,
                        path=self.path, skip=self.skip)
        self.proc = await _start("rows", cfg, with_stdin=False)
        try:
            kind, first = await self._next()
            if kind != "J" or first["t"] != "layer":
                raise Refused("too_costly")
            self.gtype = first.get("gtype")
            self._weigher = _Weigher(_columns(first), _bound(size))
        except BaseException:
            await _stop(self.proc)
            raise
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self.proc is not None:
            await _stop(self.proc)

    async def _next(self) -> tuple[str, Any]:
        assert self.proc is not None
        try:
            return await asyncio.wait_for(_frame(self.proc), timeout=self.timeout)
        except TimeoutError:
            raise Refused("too_costly") from None

    async def __aiter__(self) -> AsyncIterator[list[Any]]:
        assert self._weigher is not None
        while True:
            kind, item = await self._next()
            if kind == "J":
                if item["t"] == "end":
                    return
                raise Refused("too_costly")
            for row in await self._weigher.decode(item):
                yield row
