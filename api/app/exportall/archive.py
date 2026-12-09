"""The archive itself: one zip, written a file at a time.

Each file is streamed in and its size and SHA-256 are taken on the way, in one pass, so the manifest
can list every file's checksum without reading anything twice. A finished GeoPackage is moved in and
its loose copy deleted at once, so the most disk an export ever needs is the archive so far plus the
one layer being written, never two copies of everything.

Every name that goes into the archive passes one check here. Names are built by the server, so a
name that fails can only be a bug; it is refused and never corrected.
"""
from __future__ import annotations

import hashlib
import os
import time
import zipfile
from dataclasses import dataclass
from typing import Iterable

_CHUNK = 1024 * 1024


class BadArchiveName(Exception):
    """A name for a file in the archive is not one the server could have made."""


@dataclass(frozen=True)
class ArchiveEntry:
    path: str
    size: int
    sha256: str


def check_name(name: str) -> str:
    """`name` when it is a plain relative path with forward slashes; raises otherwise."""
    if not name or len(name) > 400 or name.startswith("/") or "\\" in name or ":" in name:
        raise BadArchiveName(name)
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise BadArchiveName(name)
    for part in name.split("/"):
        if part in ("", ".", "..") or part.startswith("."):
            raise BadArchiveName(name)
    return name


class ArchiveWriter:
    """Blocking; the caller runs it off the event loop."""

    def __init__(self, path: str):
        self.path = path
        self.entries: list[ArchiveEntry] = []
        self._names: set[str] = set()
        # allowZip64: an archive, and any file in it, may pass 4 GB.
        self._zip = zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True)

    def _info(self, name: str, compress: bool) -> zipfile.ZipInfo:
        check_name(name)
        if name.lower() in self._names:  # some file systems fold case; never two names that would collide
            raise BadArchiveName(f"{name} (already in the archive)")
        self._names.add(name.lower())
        info = zipfile.ZipInfo(name, date_time=time.gmtime()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        info.external_attr = 0o644 << 16
        return info

    def add_stream(self, name: str, chunks: Iterable[bytes], *, compress: bool) -> ArchiveEntry:
        """Add a file from an iterator of bytes. Photos and imagery are stored as they are
        (`compress=False`): they are compressed already, and squeezing them again costs time for
        nothing."""
        info = self._info(name, compress)
        digest, size = hashlib.sha256(), 0
        with self._zip.open(info, "w", force_zip64=True) as dest:
            for chunk in chunks:
                if not chunk:
                    continue
                digest.update(chunk)
                size += len(chunk)
                dest.write(chunk)
        entry = ArchiveEntry(name, size, digest.hexdigest())
        self.entries.append(entry)
        return entry

    def add_file(self, name: str, src_path: str, *, compress: bool = True, delete: bool = False) -> ArchiveEntry:
        def chunks():
            with open(src_path, "rb") as src:
                while True:
                    block = src.read(_CHUNK)
                    if not block:
                        return
                    yield block
        entry = self.add_stream(name, chunks(), compress=compress)
        if delete:
            os.unlink(src_path)
        return entry

    def add_text(self, name: str, text: str) -> ArchiveEntry:
        return self.add_stream(name, [text.encode("utf-8")], compress=True)

    def close(self) -> None:
        self._zip.close()

    def abort(self) -> None:
        """Close whatever is open; the caller deletes the file."""
        try:
            self._zip.close()
        except Exception:  # noqa: BLE001 - nothing useful can be done with a half-written archive
            pass


def file_sha256(path: str) -> tuple[int, str]:
    """(size, SHA-256) of a file on disk, read in blocks."""
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as src:
        while True:
            block = src.read(_CHUNK)
            if not block:
                break
            digest.update(block)
            size += len(block)
    return size, digest.hexdigest()
