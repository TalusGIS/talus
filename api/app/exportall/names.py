"""Names for the files and tables of an export.

A layer's title, a web map's title and an attachment's file name are text a person typed. Inside an
archive that somebody will unpack on their own computer, such text must never decide where a file
lands: a name holding `../`, a drive letter, a control character or a name Windows reserves would.
So nothing a person typed is used as a path. Each name is rebuilt here from a small alphabet, cut to
a fixed length, and joined by the caller to an id the server made, which also keeps two items with
the same title apart.
"""
from __future__ import annotations

import re
import unicodedata

from ..item_ids import standard_uuid

_NOT_ALLOWED = re.compile(r"[^a-z0-9]+")
# The extensions an attachment may keep. The upload door accepts only these, each tied to a content
# type; anything else is saved without an extension the receiving computer would act on.
_KEPT_EXTENSIONS = frozenset({
    "jpg", "jpeg", "png", "gif", "webp", "tif", "tiff", "heic", "heif", "bmp", "pdf",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "csv",
})
# Table names a GeoPackage, SQLite or this export keeps for itself.
_RESERVED_TABLE_PREFIXES = ("gpkg_", "rtree_", "sqlite_", "talus_")


def safe_name(text: object, *, max_len: int = 48, fallback: str = "item") -> str:
    """`text` as lower-case letters, digits and underscores, at most `max_len` long, never empty.
    Accented letters keep their base letter; everything else outside the alphabet becomes one
    underscore."""
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    name = _NOT_ALLOWED.sub("_", plain.lower()).strip("_")[:max_len].strip("_")
    return name or fallback


def layer_file_name(display_name: object, layer_id: str) -> str:
    """The GeoPackage's file name: the layer's title made safe, then the layer's own id."""
    return f"{safe_name(display_name, fallback='layer')}__{safe_name(layer_id, fallback='layer')}.gpkg"


def layer_folder_name(display_name: object, layer_id: str) -> str:
    """The folder that holds a layer's attachments."""
    return f"{safe_name(display_name, fallback='layer')}__{safe_name(layer_id, fallback='layer')}"


def table_name(display_name: object) -> str:
    """The name of the layer's table inside its GeoPackage. Desktop software shows this as the
    layer's name, so it is the title made safe. It starts with a letter and never with a prefix
    that is kept for the file's own bookkeeping tables."""
    name = safe_name(display_name, fallback="layer")
    if not name[0].isalpha() or name.startswith(_RESERVED_TABLE_PREFIXES):
        name = f"layer_{name}"[:54]
    return name


def attachment_file_name(position: int, original: object) -> str:
    """One attachment's file name: its position among the feature's attachments, then the name it
    was uploaded under, made safe. The position keeps two uploads of the same name apart and means
    the result can never be a name Windows reserves."""
    text = str(original or "")
    stem, dot, ext = text.rpartition(".")
    ext = ext.lower()
    if not dot or ext not in _KEPT_EXTENSIONS:
        stem, ext = text, ""
    base = f"{int(position):03d}_{safe_name(stem, max_len=60, fallback='file')}"
    return f"{base}.{ext}" if ext else base


def attachment_path(display_name: object, layer_id: str, feature_id: object, position: int,
                    original: object) -> str:
    """Where an attachment sits inside the archive, with forward slashes as an archive needs. The
    feature's folder is the feature's id as the server writes it; anything that is not such an id is
    made safe like any other text."""
    return "/".join((
        "attachments",
        layer_folder_name(display_name, layer_id),
        standard_uuid(feature_id) or safe_name(feature_id, max_len=40, fallback="feature"),
        attachment_file_name(position, original),
    ))
