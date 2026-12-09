"""GeoPackage files for the reader's tests: ordinary ones, and ones with many columns or rows."""
from __future__ import annotations

import os
import sqlite3
import struct


def skeleton(path: str, *, page_size: int = 4096, value_bytes: int = 4) -> sqlite3.Connection:
    """A minimal GeoPackage with one layer `feats` holding one row, left open for more."""
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute(f"PRAGMA page_size = {page_size}")
    con.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, identifier TEXT)")
    con.execute("INSERT INTO gpkg_contents VALUES ('feats', 'features', 'feats')")
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, "
                "geometry_type_name TEXT, srs_id INTEGER)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('feats', 'geom', 'POINT', 4326)")
    con.execute("CREATE TABLE feats (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT)")
    con.execute("INSERT INTO feats (geom, name) VALUES (?, ?)", (point(), "x" * value_bytes))
    return con


def point() -> bytes:
    """A GeoPackage point geometry: header with no envelope, then WKB POINT(1 2)."""
    return b"GP\x00\x01" + struct.pack("<i", 4326) + b"\x01" + struct.pack("<I", 1) + struct.pack("<dd", 1.0, 2.0)


def ordinary(path: str, *, rows: int = 3, value_bytes: int = 4) -> None:
    """The control: an ordinary GeoPackage of point rows."""
    con = skeleton(path, value_bytes=value_bytes)
    con.executemany("INSERT INTO feats (geom, name) VALUES (?, ?)",
                    ((point(), "y" * value_bytes) for _ in range(rows - 1)))
    con.commit()
    con.close()


def wide(path: str, *, rows: int, columns: int, value: object = None, text: str | None = None) -> None:
    """An honest layer of point rows with many attribute columns, each holding `value` (or `text`).
    Many small or empty values: SQLite stores each in a byte or two."""
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, identifier TEXT)")
    con.execute("INSERT INTO gpkg_contents VALUES ('feats', 'features', 'feats')")
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, "
                "geometry_type_name TEXT, srs_id INTEGER)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('feats', 'geom', 'POINT', 4326)")
    names = [f"c{i}" for i in range(columns)]
    decl = "TEXT" if text is not None else "MEDIUMINT"
    con.execute("CREATE TABLE feats (fid INTEGER PRIMARY KEY, geom BLOB, "
                + ", ".join(f"{n} {decl}" for n in names) + ")")
    v = text if text is not None else value
    shape = point()
    con.executemany(f"INSERT INTO feats (geom, {', '.join(names)}) VALUES (?{', ?' * columns})",
                    ((shape, *([v] * columns)) for _ in range(rows)))
    con.commit()
    con.close()
