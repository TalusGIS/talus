"""What crosses the pipe between the api and the process that reads an uploaded GeoPackage.

A frame is a 4-byte big-endian length, one byte for its kind, and a body. Kind `J` is a small JSON
document (a look at the file, a refusal, the end). Kind `R` is a batch of rows in a compact binary
form: each value carried as its own bytes, with no column names (those are sent once, before the
rows), so what is sent stays close to what the file holds.

Both sides measure a batch the same way here: the bytes of each text, binary and geometry value, and
one for every other value and every row. In an ordinary file each value is stored once, so this weight
cannot much exceed the file's size; the reading process stops past a bound on it (with a small
allowance for each row), and the api checks the same bound as the frames arrive.

The api decodes what it receives as untrusted: any length, count or tag that does not fit is an error,
never a guess. Standard library only.
"""
from __future__ import annotations

import json
import struct
from typing import Any

FAMILIES = (None, "point", "line", "polygon")
_FAMILY_CODE = {f: i for i, f in enumerate(FAMILIES)}
_NONE = 0xFFFFFFFF
MAX_ROWS_PER_FRAME = 2500   # the child's batch
MAX_COLUMNS = 2000          # SQLite's own default most columns a table may have
# Each row may also weigh this much beyond the bound: a column added to a table after its rows reads
# back its default from no bytes of the file. The row count is capped by the import itself.
ROW_ALLOWANCE = 64
_U32 = struct.Struct(">I")
_I64 = struct.Struct(">q")
_F64 = struct.Struct(">d")


class BadFrame(ValueError):
    """A frame that does not decode. The api answers it as a read that took too much work."""


def json_frame(doc: dict[str, Any]) -> bytes:
    body = b"J" + json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return _U32.pack(len(body)) + body


def encode_value(v: Any) -> tuple[bytes, int]:
    """(the value's bytes, its weight)."""
    if v is None:
        return b"\x00", 1
    if v is True:
        return b"\x05", 1
    if v is False:
        return b"\x06", 1
    if isinstance(v, int):
        if -(1 << 63) <= v < (1 << 63):
            return b"\x01" + _I64.pack(v), 1
        v = str(v)
    if isinstance(v, float):
        return b"\x02" + _F64.pack(v), 1
    if isinstance(v, str):
        raw = v.encode("utf-8")
        return b"\x03" + _U32.pack(len(raw)) + raw, len(raw) or 1
    if isinstance(v, (bytes, bytearray, memoryview)):
        raw = bytes(v)
        return b"\x04" + _U32.pack(len(raw)) + raw, len(raw) or 1
    raw = str(v).encode("utf-8")
    return b"\x03" + _U32.pack(len(raw)) + raw, len(raw) or 1


def encode_row(values: list[Any], family: str | None, wkb: bytes | None, error: str | None) -> tuple[bytes, int]:
    """(one row's bytes, its weight)."""
    parts = [bytes([_FAMILY_CODE.get(family, 0)])]
    weight = 1
    if error is None:
        parts.append(_U32.pack(_NONE))
    else:
        e = error.encode("utf-8", "replace")[:300].decode("utf-8", "ignore").encode("utf-8")
        parts.append(_U32.pack(len(e)) + e)
    if wkb is None:
        parts.append(_U32.pack(_NONE))
    else:
        parts.append(_U32.pack(len(wkb)) + wkb)
        weight += len(wkb)
    parts.append(_U32.pack(len(values)))
    for v in values:
        b, w = encode_value(v)
        parts.append(b)
        weight += w
    return b"".join(parts), weight


def rows_frame(encoded_rows: list[bytes]) -> bytes:
    body = b"R" + _U32.pack(len(encoded_rows)) + b"".join(encoded_rows)
    return _U32.pack(len(body)) + body


def decode_rows(body: bytes, ncols: int) -> tuple[list[tuple[list[Any], str | None, bytes | None, str | None]], int]:
    """(rows, their total weight) from the body of an `R` frame after its kind byte. Each row must
    carry exactly `ncols` values. Raises BadFrame on anything that does not fit."""
    mv = memoryview(body)
    end = len(mv)
    pos = 0

    def take(n: int) -> memoryview:
        nonlocal pos
        if n < 0 or pos + n > end:
            raise BadFrame("short")
        out = mv[pos:pos + n]
        pos += n
        return out

    def u32() -> int:
        return _U32.unpack(take(4))[0]

    if ncols > MAX_COLUMNS:
        raise BadFrame("columns")
    count = u32()
    if count == 0 or count > MAX_ROWS_PER_FRAME:
        raise BadFrame("batch size")
    rows: list[tuple[list[Any], str | None, bytes | None, str | None]] = []
    weight = 0
    for _ in range(count):
        fcode = take(1)[0]
        if fcode >= len(FAMILIES):
            raise BadFrame("family")
        n = u32()
        if n != _NONE and n > 300:
            raise BadFrame("error too long")
        error = None if n == _NONE else bytes(take(n)).decode("utf-8")
        n = u32()
        wkb = None if n == _NONE else bytes(take(n))
        nvals = u32()
        if nvals != ncols:
            raise BadFrame("columns")
        w = 1 + (len(wkb) if wkb is not None else 0)
        values: list[Any] = []
        for _ in range(nvals):
            tag = take(1)[0]
            if tag == 0:
                values.append(None)
                w += 1
            elif tag == 1:
                values.append(_I64.unpack(take(8))[0])
                w += 1
            elif tag == 2:
                values.append(_F64.unpack(take(8))[0])
                w += 1
            elif tag == 3:
                raw = bytes(take(u32()))
                values.append(raw.decode("utf-8"))
                w += len(raw) or 1
            elif tag == 4:
                raw = bytes(take(u32()))
                values.append(raw)
                w += len(raw) or 1
            elif tag == 5:
                values.append(True)
                w += 1
            elif tag == 6:
                values.append(False)
                w += 1
            else:
                raise BadFrame("tag")
        rows.append((values, FAMILIES[fcode], wkb, error))
        weight += w
    if pos != end:
        raise BadFrame("trailing bytes")
    return rows, weight

