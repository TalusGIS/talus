"""An uploaded GeoPackage is read in a process of its own, with a time, CPU and memory limit.

These tests use ordinary files, and a stand-in for the reading process where a test needs one that is
slow, busy or misbehaving. What each test proves where:
- On a Mac and on Linux: the time limits, the CPU limit, SQLite's own memory limit, the bound on what
  the process may send, the row ceiling, the cap on reads at once, the event loop answering meanwhile,
  the environment, stopping the process, and the decoding of what it sends.
- On Linux only (the api's image): the address-space limit. Its test is skipped on a Mac.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sqlite3
import subprocess
import sys
import time

import pytest
from fastapi import HTTPException

import gpkg_files as files
from gpkg_async import run
from app import gpkg_guard, gpkg_process
from app import import_jobs_service as svc
from app.config import settings
from app.routers.layer_features import _geopackage_to_features
from app.routers.layer_fields import _geopackage_to_drafts

API_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def short_limits(monkeypatch):
    """Limits small enough for a test: three seconds for a read or a batch."""
    monkeypatch.setattr(settings, "gpkg_read_timeout_s", 3)
    monkeypatch.setattr(settings, "gpkg_import_batch_timeout_s", 3)
    return 3


def _timed(fn):
    t = time.monotonic()
    try:
        return fn(), time.monotonic() - t
    except BaseException as exc:  # noqa: BLE001 — returned for the test to look at
        return exc, time.monotonic() - t


async def _rows_until_stopped(path: str) -> tuple[int, BaseException | None]:
    n = 0
    try:
        async for _row in svc._iter_gpkg(path):
            n += 1
    except BaseException as exc:  # noqa: BLE001
        return n, exc
    return n, None





def test_sqlite_is_held_to_its_own_memory_limit(tmp_path, monkeypatch):
    """Half the process's memory limit, on every platform: a value larger than that is not read."""
    monkeypatch.setattr(settings, "gpkg_child_memory_mb", 64)
    monkeypatch.setattr(settings, "gpkg_row_max_mb", 512)
    p = str(tmp_path / "big.gpkg")
    files.ordinary(p, rows=1, value_bytes=48 * 1024 * 1024)
    (n, exc), _took = _timed(lambda: run(_rows_until_stopped(p)))
    assert isinstance(exc, gpkg_guard.UnsafeGeoPackage) and str(exc) == gpkg_guard.TOO_COSTLY


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the address-space limit holds on Linux only")


def test_the_reading_process_cannot_grow_past_its_memory_limit():
    script = (
        "from app import gpkg_child\n"
        "gpkg_child._limit_self({'cpu_s': 10, 'mem_bytes': 256 * 1024 * 1024})\n"
        "try:\n"
        "    b = bytearray(512 * 1024 * 1024)\n"
        "    print('grew')\n"
        "except MemoryError:\n"
        "    print('held')\n"
    )
    out = subprocess.run([sys.executable, "-E", "-s", "-c", script], cwd=API_ROOT, capture_output=True,
                         text=True, timeout=30)
    assert out.stdout.strip() == "held", out


def test_a_row_past_the_ceiling_is_refused_by_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "gpkg_row_max_mb", 1)
    p = str(tmp_path / "rows.gpkg")
    files.ordinary(p, rows=1, value_bytes=2 * 1024 * 1024)
    con = sqlite3.connect(p)
    con.execute("INSERT INTO feats (geom, name) VALUES (?, 'small')", (files.point(),))
    con.commit()
    con.close()
    rows = run(_collect(p))
    assert [r["error"] for r in rows] == ["this row is larger than 1 MB", None]
    assert rows[0]["props"] == {"name": None} and rows[1]["props"] == {"name": "small"}


async def _collect(path):
    return [r async for r in svc._iter_gpkg(path)]


def test_the_reading_process_loads_nothing_of_the_server():
    script = ("import sys, app.gpkg_child\n"
              "print(sorted(m for m in sys.modules if m.split('.')[0] in "
              "('app', 'fastapi', 'psycopg', 'pydantic', 'pydantic_settings', 'structlog', 'starlette')))")
    out = subprocess.run([sys.executable, "-E", "-s", "-c", script], cwd=API_ROOT, capture_output=True,
                         text=True, timeout=30, env={"PATH": os.defpath})
    assert json.loads(out.stdout.replace("'", '"')) == [
        "app", "app.gpkg_child", "app.gpkg_frames", "app.gpkg_geometry", "app.gpkg_guard", "app.gpkg_read",
        "app.gpkg_types"]


def test_the_reading_process_is_started_without_the_apis_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://talus:secret@db/talus")
    monkeypatch.setenv("TALUS_TEST_SECRET", "secret")
    seen: dict = {}
    real = asyncio.create_subprocess_exec

    async def spy(*args, **kw):
        seen.update(kw)
        return await real(*args, **kw)

    monkeypatch.setattr(gpkg_process.asyncio, "create_subprocess_exec", spy)
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)
    run(svc.sniff_gpkg(p))
    assert set(seen["env"]) == {"PATH", "LC_ALL"}
    assert "secret" not in json.dumps(seen["env"])


def test_an_ordinary_file_reads_the_same_through_every_door(tmp_path):
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p, rows=5)
    with open(p, "rb") as fh:
        data = fh.read()
    drafts, family, srid, table = run(svc.sniff_gpkg(p))
    assert (family, srid, table, [d["field_key"] for d in drafts]) == ("point", 4326, "feats", ["name"])
    rows = run(_collect(p))
    assert len(rows) == 5 and all(r["error"] is None and r["family"] == "point" for r in rows)
    assert rows[0]["geom"][:5] == b"\x01\x01\x00\x00\x00"
    srs, kind, feats = run(_geopackage_to_features(base64.b64encode(data).decode()))
    assert (srs, kind, len(feats)) == (4326, "wkb", 5) and feats[0]["geom"] == rows[0]["geom"]
    pdrafts, meta = run(_geopackage_to_drafts(data))
    assert meta == {"geometry": "point", "geometryCounts": {"point": 5}, "featureCount": 5, "detectedSrid": 4326}


def test_a_resumed_import_is_sent_only_the_rows_it_has_not_done(tmp_path):
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p, rows=5)

    async def after(skip):
        return [r async for r in svc._iter_gpkg(p, skip)]

    assert len(run(after(3))) == 2


_W = "import sys,struct,json\ndef j(d):\n    b=b'J'+json.dumps(d).encode(); sys.stdout.buffer.write(struct.pack('>I',len(b))+b)\n" \
     "def r(b):\n    b=b'R'+b; sys.stdout.buffer.write(struct.pack('>I',len(b))+b)\n"


_LAYER = "j({'t':'layer','gtype':'POINT','columns':['name']})\n"


@pytest.mark.parametrize("label,script", [
    ("a frame past the size limit", "import sys; sys.stdout.buffer.write(b'\\xff\\xff\\xff\\xff')"),
    ("a frame of no kind", _W + "b=b'X{}'; sys.stdout.buffer.write(struct.pack('>I',len(b))+b)"),
    ("not JSON", _W + "b=b'J{nope'; sys.stdout.buffer.write(struct.pack('>I',len(b))+b)"),
    ("not an object", _W + "b=b'J[1]'; sys.stdout.buffer.write(struct.pack('>I',len(b))+b)"),
    ("a code nobody wrote", _W + "j({'t':'refused','code':'pwned'})"),
    ("rows before the layer", _W + "r(struct.pack('>I',1)+bytes([1])+struct.pack('>II',0xFFFFFFFF,0xFFFFFFFF)+struct.pack('>I',1)+b'\\x00')"),
    ("an empty batch", _W + _LAYER + "r(struct.pack('>I',0))\nimport time; time.sleep(30)"),
    ("a family nobody has", _W + _LAYER + "r(struct.pack('>I',1)+bytes([9])+struct.pack('>II',0xFFFFFFFF,0xFFFFFFFF)+struct.pack('>I',1)+b'\\x00')"),
    ("a value of no type", _W + _LAYER + "r(struct.pack('>I',1)+bytes([1])+struct.pack('>II',0xFFFFFFFF,0xFFFFFFFF)+struct.pack('>I',1)+b'\\x09')"),
    ("too few values", _W + _LAYER + "r(struct.pack('>I',1)+bytes([1])+struct.pack('>II',0xFFFFFFFF,0xFFFFFFFF)+struct.pack('>I',0))"),
    ("a length past the end", _W + _LAYER + "r(struct.pack('>I',1)+bytes([1])+struct.pack('>II',0xFFFFFFFF,999999)+b'ab')"),
    ("text that is not text", _W + _LAYER + "r(struct.pack('>I',1)+bytes([1])+struct.pack('>II',0xFFFFFFFF,0xFFFFFFFF)+struct.pack('>I',1)+b'\\x03'+struct.pack('>I',2)+b'\\xff\\xfe')"),
    ("ending without a word", "pass"),
    ("dying", "import os; os.kill(os.getpid(), 9)"),
])


def test_a_reading_process_that_misbehaves_is_refused(tmp_path, monkeypatch, short_limits, label, script):
    async def fake(mode, cfg, with_stdin):
        return await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)

    monkeypatch.setattr(gpkg_process, "_start", fake)
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)
    (n, exc), _took = _timed(lambda: run(_rows_until_stopped(p)))
    assert isinstance(exc, gpkg_guard.UnsafeGeoPackage) and str(exc) == gpkg_guard.TOO_COSTLY, (label, exc)


def test_a_value_tag_is_read_only_where_a_value_is():
    assert gpkg_process._v({"$b": base64.b64encode(b"ab").decode()}) == b"ab"
    for bad in ({"$b": "!!"}, {"$b": 1}, {"$b": "YQ==", "x": 1}, [1], {"x": 1}):
        with pytest.raises(gpkg_process.Refused):
            gpkg_process._v(bad)
    # a column named "$b" is a column, not a binary value
    assert gpkg_process._vmap({"$b": "text"}) == {"$b": "text"}


def test_closing_a_large_import_early_does_not_wait_for_the_pipe(tmp_path):
    """A job canceled at a batch boundary, or stopped at the feature cap, closes the reader with
    much of the file still to come. Stopping must not wait for the pipe to drain."""
    p = str(tmp_path / "wide.gpkg")
    files.wide(p, rows=120_000, columns=40, value=7)

    async def stop_after(n):
        source = svc._iter_gpkg(p)
        got = 0
        async for _row in source:
            got += 1
            if got == n:
                await asyncio.sleep(0.3)   # the batch's round trips to the database
                break
        t = time.monotonic()
        await source.aclose()
        return got, time.monotonic() - t

    got, took = asyncio.run(asyncio.wait_for(stop_after(2500), timeout=30))
    assert got == 2500 and took < 2, took


@pytest.mark.parametrize("label,kw", [
    ("40 empty columns", {"columns": 40, "value": None}),
    ("40 small whole numbers", {"columns": 40, "value": 7}),
])


def test_an_honest_file_of_many_small_values_reads_whole(tmp_path, label, kw):
    p = str(tmp_path / "wide.gpkg")
    files.wide(p, rows=300_000, **kw)
    n, exc = run(_rows_until_stopped(p))
    assert (n, exc) == (300_000, None), label


def test_an_honest_file_of_text_beyond_ascii_reads_whole(tmp_path):
    p = str(tmp_path / "cyr.gpkg")
    files.wide(p, rows=2_500, columns=1, text="Ж" * 5_400)
    n, exc = run(_rows_until_stopped(p))
    assert (n, exc) == (2_500, None)
    with open(p, "rb") as fh:
        srs, _kind, feats = run(_geopackage_to_features(base64.b64encode(fh.read()).decode()))
    assert len(feats) == 2_500 and feats[0]["props"]["c0"] == "Ж" * 5_400


def test_the_small_import_reads_one_past_its_cap_and_no_further(tmp_path):
    from app.file_ingest import INGEST_FEATURE_CAP
    p = str(tmp_path / "many.gpkg")
    files.wide(p, rows=INGEST_FEATURE_CAP + 5_000, columns=1, value=1)
    with open(p, "rb") as fh:
        _srs, _kind, feats = run(_geopackage_to_features(base64.b64encode(fh.read()).decode()))
    assert len(feats) == INGEST_FEATURE_CAP + 1


def test_the_reading_process_cannot_start_one_of_its_own():
    script = ("import os\nfrom app import gpkg_child\n"
              "gpkg_child._limit_self({'cpu_s': 5, 'mem_bytes': 512 * 1024 * 1024})\n"
              "try:\n    pid = os.fork()\n    if pid == 0:\n        os._exit(0)\n    print('forked')\n"
              "except OSError:\n    print('refused')\n")
    out = subprocess.run([sys.executable, "-E", "-s", "-c", script], cwd=API_ROOT, capture_output=True,
                         text=True, timeout=30)
    assert out.stdout.strip() == "refused", out


def test_a_process_that_leaves_a_child_holding_the_pipe_is_still_stopped(tmp_path, monkeypatch, short_limits):
    script = _W + _LAYER + ("import os, time\nif os.fork() == 0:\n    time.sleep(60)\n    os._exit(0)\n"
                            "time.sleep(60)\n")

    async def fake(mode, cfg, with_stdin):
        return await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            start_new_session=True)

    monkeypatch.setattr(gpkg_process, "_start", fake)
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)
    (n, exc), took = _timed(lambda: run(asyncio.wait_for(_rows_until_stopped(p), timeout=30)))
    assert isinstance(exc, gpkg_guard.UnsafeGeoPackage) and str(exc) == gpkg_guard.TOO_COSTLY
    assert took < short_limits + 3, took


def test_a_column_type_that_is_not_text_is_read_as_no_type(tmp_path, monkeypatch, short_limits):
    script = _W + ("j({'t':'sniff','table':'feats','gtype':'POINT','srs_id':4326,"
                   "'cols':[[1,'name',7,0,None,0]],'wide':[]})\nj({'t':'end'})\n")

    async def fake(mode, cfg, with_stdin):
        return await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)

    monkeypatch.setattr(gpkg_process, "_start", fake)
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)
    drafts, _family, _srid, _table = run(svc.sniff_gpkg(p))
    assert [(d["field_key"], d["data_type"]) for d in drafts] == [("name", "text")]


def _fake(monkeypatch, script):
    async def fake(mode, cfg, with_stdin):
        return await asyncio.create_subprocess_exec(
            sys.executable, "-c", script,
            stdin=asyncio.subprocess.PIPE if with_stdin else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE)
    monkeypatch.setattr(gpkg_process, "_start", fake)


_EMPTY_ROW = "bytes([1])+struct.pack('>II',0xFFFFFFFF,0xFFFFFFFF)+struct.pack('>I',0)"


@pytest.mark.parametrize("label,script", [
    ("rows in a look at upload", _W + "j({'t':'layer','columns':[]})\n"
                                      f"r(struct.pack('>I',1)+{_EMPTY_ROW})\nj({{'t':'end'}})"),
    ("more rows in a frame than a batch", _W + "j({'t':'layer','srs_id':4326,'columns':[]})\n"
                                               f"r(struct.pack('>I',2501)+({_EMPTY_ROW})*2501)\nj({{'t':'end'}})"),
    ("more columns than SQLite allows", _W + "j({'t':'layer','srs_id':4326,'columns':['c%d'%i for i in range(2001)]})\n"
                                             "j({'t':'end'})"),
    ("more values than the file could hold", _W + "j({'t':'layer','srs_id':4326,'columns':['c%d'%i for i in range(2000)]})\n"
                                                  "row=bytes([1])+struct.pack('>II',0xFFFFFFFF,0xFFFFFFFF)+struct.pack('>I',2000)+b'\\x00'*2000\n"
                                                  "for _ in range(10):\n    r(struct.pack('>I',2500)+row*2500)\nj({'t':'end'})"),
])


def test_a_short_read_is_not_handed_more_than_it_can_hold(tmp_path, monkeypatch, short_limits, label, script):
    _fake(monkeypatch, script)
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)
    with open(p, "rb") as fh:
        data = fh.read()
    call = (lambda: run(svc.sniff_gpkg(p))) if label.startswith("rows in") else \
        (lambda: run(_geopackage_to_features(base64.b64encode(data).decode())))
    exc, _took = _timed(call)
    assert isinstance(exc, HTTPException) and exc.detail == gpkg_guard.TOO_COSTLY, (label, exc)


def test_a_json_answer_past_its_size_is_refused(tmp_path, monkeypatch, short_limits):
    _fake(monkeypatch, _W + "j({'t':'sniff','pad':'x'*(17*1024*1024)})")
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)
    exc, _took = _timed(lambda: run(svc.sniff_gpkg(p)))
    assert isinstance(exc, HTTPException) and exc.detail == gpkg_guard.TOO_COSTLY


def test_a_column_added_later_with_a_default_still_reads(tmp_path):
    """SQLite does not rewrite old rows for a column added with a default: they read it back from no
    bytes of the file. A short default is inside each row's allowance."""
    p = str(tmp_path / "added.gpkg")
    files.ordinary(p, rows=300_000)
    con = sqlite3.connect(p)
    con.execute("ALTER TABLE feats ADD COLUMN status TEXT DEFAULT 'active, inspected'")
    con.commit()
    con.close()
    assert run(_rows_until_stopped(p)) == (300_000, None)


@pytest.mark.parametrize("stored,expected", [(4326, 4326), ("4326", 4326), (4326.0, 4326),
                                             (float("inf"), None), (1e300, None), (-5, None)])


def test_a_crs_number_out_of_range_is_no_crs(tmp_path, stored, expected):
    p = str(tmp_path / "crs.gpkg")
    files.ordinary(p)
    con = sqlite3.connect(p)
    con.execute("UPDATE gpkg_geometry_columns SET srs_id = ?", (stored,))
    con.commit()
    con.close()
    _drafts, _family, srid, _table = run(svc.sniff_gpkg(p))
    assert srid == expected


# --- slow or busy readers, with a stand-in for the reading process ------------------------------------


def _stand_in(monkeypatch, script, *, first_only=False):
    """Start `script` in place of the reading process (with the api's folder as its working folder, so
    it may import the child's own module); with `first_only`, only for the first read."""
    real = gpkg_process._start
    calls = {"n": 0}

    async def start(mode, cfg, with_stdin):
        calls["n"] += 1
        if first_only and calls["n"] > 1:
            return await real(mode, cfg, with_stdin)
        return await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, cwd=API_ROOT,
            stdin=asyncio.subprocess.PIPE if with_stdin else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, start_new_session=True)

    monkeypatch.setattr(gpkg_process, "_start", start)


def test_the_cpu_limit_stops_a_read_the_clock_would_still_allow(tmp_path, monkeypatch):
    """The child's own CPU limit, held by the kernel: a stand-in that sets it as the child does and
    then only computes is stopped at one second, though the clock allows thirty."""
    monkeypatch.setattr(settings, "gpkg_read_timeout_s", 30)
    _stand_in(monkeypatch, "from app import gpkg_child\n"
                           "gpkg_child._limit_self({'cpu_s': 1, 'mem_bytes': 512 * 1024 * 1024})\n"
                           "while True:\n    pass\n")
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)
    exc, took = _timed(lambda: run(svc.sniff_gpkg(p)))
    assert isinstance(exc, HTTPException) and exc.detail == gpkg_guard.TOO_COSTLY
    assert took < 6, took


def test_the_event_loop_keeps_answering_while_a_slow_file_is_read(tmp_path, monkeypatch, short_limits):
    _stand_in(monkeypatch, "import time\ntime.sleep(60)\n")
    p = str(tmp_path / "fine.gpkg")
    files.ordinary(p)

    async def scenario():
        gaps: list[float] = []
        done = asyncio.Event()

        async def tick():
            last = time.monotonic()
            while not done.is_set():
                await asyncio.sleep(0.02)
                now = time.monotonic()
                gaps.append(now - last)
                last = now

        ticker = asyncio.create_task(tick())
        try:
            n, exc = await _rows_until_stopped(p)        # the bulk import's reader, on this loop
        finally:
            done.set()
            await ticker
        return exc, max(gaps)

    exc, worst = asyncio.run(scenario())
    assert isinstance(exc, gpkg_guard.UnsafeGeoPackage) and str(exc) == gpkg_guard.TOO_COSTLY
    assert worst < 0.5, worst


def test_reads_past_the_cap_wait_then_are_told_the_server_is_busy(tmp_path, monkeypatch, short_limits):
    monkeypatch.setattr(settings, "gpkg_children_max", 1)
    monkeypatch.setattr(settings, "gpkg_wait_for_place_s", 0.5)
    _stand_in(monkeypatch, "import sys, time\nsys.stdin.buffer.read()\ntime.sleep(60)\n", first_only=True)
    fine = str(tmp_path / "fine.gpkg")
    files.ordinary(fine)
    with open(fine, "rb") as fh:
        fine_bytes = fh.read()

    async def scenario():
        first = asyncio.create_task(_geopackage_to_drafts(fine_bytes))
        await asyncio.sleep(0.3)
        try:
            await _geopackage_to_drafts(fine_bytes)
            second = None
        except HTTPException as exc:
            second = exc
        with pytest.raises(HTTPException):
            await first
        again, _meta = await _geopackage_to_drafts(fine_bytes)   # the place is free again
        return second, again

    second, again = asyncio.run(scenario())
    assert second is not None and second.status_code == 503 and second.detail == gpkg_process.BUSY_SENTENCE
    assert [d["field_key"] for d in again] == ["name"]
