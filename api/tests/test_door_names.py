"""The server's messages send a person to a door by its name. The Catalog's doors for bringing data in and
for making a layer are two, Import and New layer; the buttons that once shared that work are gone, and a
message that names one of them sends its reader looking for nothing. Read from the source, comments included,
so a new sentence that names a gone button fails here."""
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

# The buttons that are gone, as they read.
GONE = ("Import data", "Geocode addresses", "Batch geocode addresses", "New task layer",
        "New layer from an XLSForm", "Import an ArcGIS web map")


def named_in(root: Path) -> list[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            found += [f"{path.relative_to(root)}:{n} names “{name}”" for name in GONE if name in line]
    return found


def test_no_message_names_a_catalog_button_that_is_gone():
    assert named_in(APP) == []


def test_the_search_finds_a_gone_name_when_one_is_there(tmp_path):
    (tmp_path / "x.py").write_text('detail = "use Import data for large files"\n', encoding="utf-8")
    assert named_in(tmp_path) == ["x.py:1 names “Import data”"]
