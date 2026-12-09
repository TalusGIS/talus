"""One read of an uploaded GeoPackage, in a process of its own.

A GeoPackage is a SQLite file the uploader wrote, and the time and memory a database file costs to
read are not fixed by its size. So the api never opens one itself. It starts this module, `python -m
app.gpkg_child <mode> <settings>`, once per read, and reads its answer from a pipe while keeping a
time limit of its own; past it the api kills the process. Before it touches the file, this process
also limits itself:

- its CPU time (the kernel stops it past the limit, even if the api has gone away);
- its memory: the address space on Linux, which the api's image is, and SQLite's own allocations on
  every platform;
- how much it may send back in all: a value in an ordinary file is stored on the file's pages once,
  so what is read out of an honest file cannot much exceed the file's size;
- the size of one row: a larger row is answered as a refused row, without its values;
- no process of its own.

Modes: `sniff` and `rows` read the file at the path given; `features` and `schema` read the file's
bytes from standard input. The answer is a sequence of frames (`gpkg_frames`): small JSON documents,
in which a binary value is carried as {"$b": base64}, and batches of rows in a compact binary form.
The last frame is {"t": "end"} or {"t": "refused", "code": ...}.

This module and the four it reads with load nothing of the server's configuration, database or web
framework, and the api starts it with an environment of its own that holds no secret. It runs as the
api's own user, so it is not a sandbox against code running inside it: it bounds what a file costs.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import sys
from typing import Any

from . import gpkg_frames, gpkg_guard, gpkg_read, gpkg_types

MODES = ("sniff", "rows", "features", "schema")

_CODE_BY_SENTENCE = {
    gpkg_guard.REFUSED_VIEW: "view",
    gpkg_guard.REFUSED_GENERATED: "generated",
    gpkg_guard.REFUSED_NOT_A_TABLE: "not_a_table",
    gpkg_guard.TOO_COSTLY: "too_costly",
}


class _Out:
    """Frames to standard output. The rows sent are weighed against the bound on everything sent."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.weight = self.sent = 0
        self.fh = sys.stdout.buffer

    def json(self, doc: dict[str, Any]) -> None:
        self.fh.write(gpkg_frames.json_frame(_jsonable(doc)))
        self.fh.flush()

    def rows(self, encoded: list[bytes], weight: int) -> None:
        self.weight += weight
        self.sent += len(encoded)
        if self.weight > self.limit + gpkg_frames.ROW_ALLOWANCE * self.sent:
            raise gpkg_guard.UnsafeGeoPackage(gpkg_guard.TOO_COSTLY)
        self.fh.write(gpkg_frames.rows_frame(encoded))
        self.fh.flush()


def _value(v: Any) -> Any:
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"$b": base64.b64encode(bytes(v)).decode("ascii")}
    return v


def _limit_self(cfg: dict[str, Any]) -> None:
    """Set the CPU and memory limits before anything is read. A limit that cannot be set where it
    should hold stops the read: closed, not open."""
    import resource

    cpu = int(cfg["cpu_s"])
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 2))
    # No process of its own: one would outlive the read and escape its limits.
    try:
        resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
    except (ValueError, OSError):
        if sys.platform.startswith("linux"):
            raise
    mem = int(cfg["mem_bytes"])
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    # SQLite's own allocations, on every platform: half the memory limit.
    probe = sqlite3.connect(":memory:")
    probe.execute(f"PRAGMA hard_heap_limit = {mem // 2}")
    probe.close()


def _rows_out(out: _Out, it, *, row_max: int, batch_rows: int, batch_bytes: int, max_rows: int | None,
              clock: gpkg_guard.Clock | None) -> None:
    """Send the rows in batches of at most `batch_rows` rows and about `batch_bytes` bytes. A row
    larger than `row_max` is sent as a refused row without its values. With `max_rows`, no more
    than that many rows are sent."""
    batch: list[bytes] = []
    held = weight = sent = 0

    def flush() -> None:
        nonlocal batch, held, weight
        if batch:
            out.rows(batch, weight)
            batch, held, weight = [], 0, 0
            if clock is not None:
                clock.reset()  # an import's time limit counts from the last batch sent

    for values, fam, wkb, err in it:
        if max_rows is not None and sent >= max_rows:
            break
        enc, w = gpkg_frames.encode_row(values, fam, wkb, err)
        if len(enc) > row_max:
            enc, w = gpkg_frames.encode_row([None] * len(values), None, None,
                                            f"this row is larger than {row_max // (1024 * 1024)} MB")
        if batch and held + len(enc) > batch_bytes:
            flush()
        batch.append(enc)
        held += len(enc)
        weight += w
        sent += 1
        if len(batch) >= batch_rows:
            flush()
    flush()


def run(mode: str, cfg: dict[str, Any], out: _Out) -> None:
    gpkg_types.use_aliases(cfg.get("type_aliases") or {}, cfg.get("subtype_aliases") or {})
    clock = gpkg_guard.Clock(float(cfg["clock_s"]))
    budget = int(cfg["budget_ops"])
    if mode in ("sniff", "rows"):
        con = gpkg_read.open_path(cfg["path"], budget, clock)
    else:
        cap = int(cfg["max_input_bytes"])
        data = sys.stdin.buffer.read(cap + 1)
        if len(data) > cap:
            raise gpkg_read.Refused("unreadable")
        con = gpkg_read.open_bytes(data, budget, clock)
        del data
    sizes = {"row_max": int(cfg["row_max_bytes"]), "batch_rows": int(cfg["batch_rows"]),
             "batch_bytes": int(cfg["batch_bytes"])}
    try:
        if mode == "sniff":
            out.json({"t": "sniff", **gpkg_read.sniff(con)})
        elif mode == "schema":
            out.json({"t": "schema", **gpkg_read.schema(con)})
        elif mode == "rows":
            gtype, columns, it = gpkg_read.rows(con, int(cfg.get("skip") or 0))
            out.json({"t": "layer", "gtype": gtype, "columns": columns})
            _rows_out(out, it, max_rows=None, clock=clock, **sizes)
        else:  # features: a short read, whose time limit is for the whole read
            srs_id, columns, it = gpkg_read.features(con)
            out.json({"t": "layer", "srs_id": srs_id, "columns": columns})
            max_rows = cfg.get("max_rows")
            _rows_out(out, it, max_rows=int(max_rows) if max_rows is not None else None, clock=None, **sizes)
    finally:
        con.close()


def _jsonable(doc: Any) -> Any:
    if isinstance(doc, dict):  # a key that is not text names no column; it is left out
        return {k: _jsonable(v) for k, v in doc.items() if isinstance(k, str)}
    if isinstance(doc, (list, tuple)):
        return [_jsonable(v) for v in doc]
    return _value(doc)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in MODES:
        return 2
    mode, cfg = argv[0], json.loads(argv[1])
    out = _Out(int(cfg["out_max_bytes"]))
    try:
        _limit_self(cfg)
        run(mode, cfg, out)
    except gpkg_read.Refused as exc:
        out.json({"t": "refused", "code": exc.code, "names": exc.names})
        return 0
    except gpkg_guard.UnsafeGeoPackage as exc:
        out.json({"t": "refused", "code": _CODE_BY_SENTENCE.get(str(exc), "too_costly")})
        return 0
    except MemoryError:
        out.json({"t": "refused", "code": "too_costly"})
        return 0
    except sqlite3.Error as exc:
        if gpkg_guard.is_budget_stop(exc) or (isinstance(exc, sqlite3.OperationalError) and "out of memory" in str(exc).lower()):
            code = "too_costly"
        elif gpkg_guard.is_view_stop(exc):
            code = "view"
        else:
            code = "unreadable"
        out.json({"t": "refused", "code": code})
        return 0
    except Exception:  # noqa: BLE001 — anything else a file makes go wrong: it is not readable here
        out.json({"t": "refused", "code": "unreadable"})
        return 0
    out.json({"t": "end"})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
