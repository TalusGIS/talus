"""A GeoPackage geometry value, reduced to plain WKB and its family.

Kept apart from the routers so that the process that reads an uploaded GeoPackage can use it while
loading nothing of the server's configuration, database or web framework. Standard library only.
"""
from __future__ import annotations

import struct

# GeoPackage Binary envelope sizes by the flags' envelope-indicator (bits 1-3): 0=none, 1=XY, 2=XYZ, 3=XYM, 4=XYZM.
_GPB_ENVELOPE_BYTES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}

# Geometry family by WKB base-type code (1..6). Multi* folds into its single-part family; anything else → None.
FAMILY_BY_WKB = {1: "point", 4: "point", 2: "line", 5: "line", 3: "polygon", 6: "polygon"}


def gpkg_geometry(blob: bytes) -> tuple[str | None, bytes | None]:
    """Strip a GeoPackage geometry blob's GPB header to the raw OGC/ISO WKB, returning (family, wkb_bytes) — or
    (None, None) if it isn't a usable GPB. GPB: 'GP' + version + flags + srs_id(+envelope) + WKB. We read past
    the header, then read ONLY the WKB base-type code to classify the family (point/line/polygon); the full
    parse (incl. Z/M, any structure) is left to PostGIS ST_GeomFromWKB at insert time."""
    if not blob or len(blob) < 8 or blob[0:2] != b"GP":
        return (None, None)
    flags = blob[3]
    env = (flags >> 1) & 0x07
    env_bytes = _GPB_ENVELOPE_BYTES.get(env)
    if env_bytes is None:
        return (None, None)
    wkb = blob[8 + env_bytes:]
    family = wkb_family(wkb)
    return (family, wkb) if family is not None else (None, None)


def wkb_family(wkb: bytes | None) -> str | None:
    """Classify raw OGC/ISO WKB by its base-type code alone (point/line/polygon, Multi* folded in;
    None ⇒ unusable). Only the FAMILY is read here; the full geometry parse stays PostGIS's job
    (ST_GeomFromWKB) at insert time."""
    if not wkb or len(wkb) < 5:
        return None
    endian = "<" if wkb[0] == 1 else ">"
    raw_type = struct.unpack(endian + "I", wkb[1:5])[0]
    base = raw_type & 0xFF            # extended-WKB (PostGIS Z/M high-bit flags) + plain 2D land here
    if base not in FAMILY_BY_WKB:
        base = raw_type % 1000        # ISO-WKB Z/M variants (e.g. 1002 = LineString Z) → base type
    return FAMILY_BY_WKB.get(base)
