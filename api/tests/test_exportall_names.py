"""Names inside an export are made by the server, never taken from what a person typed.

A title or an uploaded file's name must not be able to place a file outside its folder when the
archive is unpacked, or produce a name the receiving computer treats specially.
"""
import pytest

from app.exportall.names import (
    attachment_file_name, attachment_path, layer_file_name, safe_name, table_name,
)

HOSTILE = [
    "../../etc/passwd", "..\\..\\Windows\\System32\\config", "/absolute/path", "C:\\boot.ini",
    "name\x00with\x00nulls", "line\nbreak", "CON", "nul.txt", "a" * 500, "", "   ", "....", "~/.ssh/id_rsa",
    "caf\u00e9 \u2014 \u043f\u0430\u0440\u043a", "evil.gpkg/../../x", "%2e%2e%2f", "a/b", "a\\b", "a:b",
]


@pytest.mark.parametrize("text", HOSTILE)
def test_a_safe_name_is_only_letters_digits_and_underscores(text):
    name = safe_name(text)
    assert name and len(name) <= 48
    assert all(c.isascii() and (c.isalnum() or c == "_") for c in name)
    assert not name.startswith("_") and not name.endswith("_")


@pytest.mark.parametrize("text", HOSTILE)
def test_no_name_a_person_typed_can_leave_its_folder(text):
    path = attachment_path(text, "tal_0a1b2c3d", text, 1, text)
    parts = path.split("/")
    assert len(parts) == 4 and parts[0] == "attachments"
    assert "\\" not in path and ":" not in path and "\x00" not in path
    assert all(p and p not in (".", "..") and not p.startswith(".") for p in parts)
    assert parts[1].endswith("__tal_0a1b2c3d")  # always joined to the server's own id
    assert layer_file_name(text, "tal_0a1b2c3d").endswith("__tal_0a1b2c3d.gpkg")
    assert "/" not in layer_file_name(text, "tal_0a1b2c3d")


def test_accents_keep_their_letter_and_a_title_reads_as_itself():
    assert safe_name("Café Señales — Zone 4") == "cafe_senales_zone_4"
    assert layer_file_name("Street Signs", "tal_0a1b2c3d") == "street_signs__tal_0a1b2c3d.gpkg"


def test_an_attachment_keeps_only_an_extension_the_upload_door_allows():
    assert attachment_file_name(1, "IMG 0042.JPG") == "001_img_0042.jpg"
    assert attachment_file_name(12, "report.final.pdf") == "012_report_final.pdf"
    assert attachment_file_name(2, "setup.exe") == "002_setup_exe"
    assert attachment_file_name(3, "photo.jpg.lnk") == "003_photo_jpg_lnk"
    assert attachment_file_name(4, "no extension") == "004_no_extension"
    assert attachment_file_name(5, "") == "005_file"
    assert attachment_file_name(6, "CON.txt") == "006_con.txt"  # the number means it is never a reserved name


def test_a_features_folder_is_its_id_as_the_server_writes_it():
    path = attachment_path("Signs", "tal_0a1b2c3d", "3F2504E0-4F89-11D3-9A0C-0305E82C3301", 1, "a.png")
    assert path == "attachments/signs__tal_0a1b2c3d/3f2504e0-4f89-11d3-9a0c-0305e82c3301/001_a.png"


@pytest.mark.parametrize("title, expected", [
    ("Street Signs", "street_signs"),
    ("2024 Parcels", "layer_2024_parcels"),       # a table's name starts with a letter
    ("gpkg_contents", "layer_gpkg_contents"),     # never one of the file's own bookkeeping names
    ("rtree stuff", "layer_rtree_stuff"),
    ("Talus attachments", "layer_talus_attachments"),
    ("sqlite_master", "layer_sqlite_master"),
    ("", "layer"),
])
def test_a_tables_name_inside_the_file(title, expected):
    assert table_name(title) == expected
