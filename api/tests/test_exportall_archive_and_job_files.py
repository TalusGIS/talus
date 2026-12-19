"""The export's archive, its folder on disk, the room check, and what its lists may read.

No database. Held here:

  * a name can enter the archive only if it is a plain relative path the server could have built;
  * each file's size and SHA-256 are taken as it goes in, and a moved-in file's loose copy is gone;
  * a job's folder is named by the job's id in one spelling, and nothing that is not such an id
    names a folder;
  * an export is refused unless the volume keeps its reserve;
  * the lists read named columns only, and no file of the export so much as mentions a column that
    holds a credential, or a table that holds nothing else;
  * a cell a spreadsheet would run as a formula is disarmed, and an address is cut to its host.
"""
import hashlib
import pathlib
import re
import zipfile

import pytest

from app.config import settings
from app.exportall import lists, service
from app.exportall.archive import ArchiveWriter, BadArchiveName, check_name, file_sha256

PACKAGE = pathlib.Path(lists.__file__).parent


# -- the archive ----------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "", "/etc/passwd", "../x", "a/../b", "a/./b", "a//b", "a\\b", "C:/x", "a/.hidden", ".env", "a/b\x00c",
    "a\nb", "x" * 401, "layers/",
])
def test_a_name_the_server_could_not_have_built_is_refused(name):
    with pytest.raises(BadArchiveName):
        check_name(name)


def test_a_plain_relative_path_is_accepted():
    assert check_name("attachments/signs__tal_0a1b2c3d/3f2504e0-4f89-11d3-9a0c-0305e82c3301/001_a.png")


def test_each_file_is_checksummed_on_the_way_in_and_a_moved_file_is_gone(tmp_path):
    loose = tmp_path / "layer.gpkg"
    loose.write_bytes(b"G" * 300_000)
    archive = ArchiveWriter(str(tmp_path / "archive.zip"))
    moved = archive.add_file("layers/layer.gpkg", str(loose), compress=True, delete=True)
    photo = archive.add_stream("attachments/a/b/001_p.jpg", iter([b"\xff\xd8", b"", b"photo"]), compress=False)
    text = archive.add_text("README.txt", "héllo")
    archive.close()

    assert not loose.exists()
    assert (moved.size, moved.sha256) == (300_000, hashlib.sha256(b"G" * 300_000).hexdigest())
    assert (photo.size, photo.sha256) == (7, hashlib.sha256(b"\xff\xd8photo").hexdigest())
    assert text.size == len("héllo".encode())
    with zipfile.ZipFile(tmp_path / "archive.zip") as z:
        assert z.testzip() is None
        assert z.read("attachments/a/b/001_p.jpg") == b"\xff\xd8photo"
        kinds = {i.filename: i.compress_type for i in z.infolist()}
    assert kinds["layers/layer.gpkg"] == zipfile.ZIP_DEFLATED       # data squeezes well
    assert kinds["attachments/a/b/001_p.jpg"] == zipfile.ZIP_STORED  # a photo is squeezed already
    size, digest = file_sha256(str(tmp_path / "archive.zip"))
    assert size == (tmp_path / "archive.zip").stat().st_size and len(digest) == 64
    assert [e.path for e in archive.entries] == ["layers/layer.gpkg", "attachments/a/b/001_p.jpg", "README.txt"]


def test_two_names_that_differ_only_in_case_cannot_both_go_in(tmp_path):
    archive = ArchiveWriter(str(tmp_path / "archive.zip"))
    archive.add_text("lists/items.csv", "a")
    with pytest.raises(BadArchiveName):
        archive.add_text("lists/Items.CSV", "b")
    archive.abort()


# -- the job's folder -----------------------------------------------------------------------------

def test_a_jobs_folder_is_its_id_in_one_spelling(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    root = tmp_path / settings.export_bucket
    for spelling in ("3F2504E0-4F89-11D3-9A0C-0305E82C3301", "3f2504e04f8911d39a0c0305e82c3301",
                     "{3f2504e0-4f89-11d3-9a0c-0305e82c3301}"):
        assert service.job_dir(spelling) == root / "3f2504e0-4f89-11d3-9a0c-0305e82c3301"
    assert service.archive_path("3f2504e0-4f89-11d3-9a0c-0305e82c3301").parent.parent == root


@pytest.mark.parametrize("not_an_id", ["", "..", "../..", "/etc", "a/b", "talus-media", None, 7,
                                      "3f2504e0-4f89-11d3-9a0c-0305e82c3301/../x"])
def test_what_is_not_a_job_id_names_no_folder(not_an_id, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    with pytest.raises(ValueError):
        service.job_dir(not_an_id)
    with pytest.raises(ValueError):
        service.remove_job_files(not_an_id)


def test_a_jobs_folders_are_open_to_the_apis_account_only(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    job = "3f2504e0-4f89-11d3-9a0c-0305e82c3301"
    (tmp_path / settings.export_bucket).mkdir(mode=0o755)  # a root made earlier with looser access is closed too
    work = service.make_job_dirs(job)
    assert work == service.work_dir(job) and work.is_dir()
    for path in (service.exports_root(), service.job_dir(job), work):
        assert path.stat().st_mode & 0o777 == 0o700
    assert service.make_job_dirs(job) == work  # making them twice is harmless


def test_removing_a_jobs_files_removes_only_that_job(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    mine, other = "3f2504e0-4f89-11d3-9a0c-0305e82c3301", "11111111-2222-3333-4444-555555555555"
    for job in (mine, other):
        service.work_dir(job).mkdir(parents=True)
        service.archive_path(job).write_bytes(b"zip")
    assert service.remove_job_files(mine) is True
    assert not service.job_dir(mine).exists() and service.archive_path(other).exists()
    assert service.remove_job_files(mine) is False


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "/abs", "Talus", "talus exports", "talus-media",
                                  "talus-rasters", "talus-backups", None])
def test_the_exports_folder_must_be_a_plain_name_of_its_own(name, tmp_path, monkeypatch):
    """The sweep removes what no job is owed from this folder. A setting that named the storage
    root itself, or the media, imagery or backup folder, must be refused before anything is removed."""
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    monkeypatch.setattr(settings, "export_bucket", name)
    for use in (service.exports_root, lambda: service.job_dir("3f2504e0-4f89-11d3-9a0c-0305e82c3301"),
                service.volume_space):
        with pytest.raises(RuntimeError, match="EXPORT_BUCKET"):
            use()


def test_the_default_exports_folder_is_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    assert service.exports_root() == tmp_path / "talus-exports"


def test_a_link_is_never_written_to_the_rate_limiters_log():
    from app.ratelimit import loggable_path
    ticket = "A" * 43
    assert loggable_path(f"/api/v1/export-download/{ticket}") == "/api/v1/export-download/<link>"
    assert loggable_path(f"/export-download/{ticket}") == "/export-download/<link>"
    assert ticket not in loggable_path(f"/api/v1/export-download/{ticket}/extra")
    assert loggable_path("/api/v1/layers/tal_0a1b2c3d/export") == "/api/v1/layers/tal_0a1b2c3d/export"


# -- room -----------------------------------------------------------------------------------------

def test_the_reserve_is_the_larger_of_a_share_of_the_volume_and_a_floor(monkeypatch):
    monkeypatch.setattr(settings, "export_reserve_fraction", 0.10)
    monkeypatch.setattr(settings, "export_reserve_min_bytes", 2_000)
    assert service.reserve_bytes(100_000) == 10_000
    assert service.reserve_bytes(5_000) == 2_000


def test_an_export_is_refused_unless_the_volume_keeps_its_reserve(monkeypatch):
    monkeypatch.setattr(settings, "export_reserve_fraction", 0.10)
    monkeypatch.setattr(settings, "export_reserve_min_bytes", 0)
    monkeypatch.setattr(service, "volume_space", lambda: (1_000_000, 300_000))
    assert service.check_space(200_000) == (300_000, 300_000)  # estimate plus reserve fits exactly
    with pytest.raises(service.NotEnoughSpace) as refused:
        service.check_space(200_001)
    assert (refused.value.needed, refused.value.free) == (300_001, 300_000)


# -- what the lists may read ----------------------------------------------------------------------

# Columns that hold a credential, a secret, or the hash of one; and tables that hold nothing an
# export has any business reading.
SECRET_COLUMNS = (
    "s3_secret_key", "secret_ciphertext", "embedded_pat_ciphertext", "embedded_pat_id", "token_ciphertext",
    "token_hint", "secret_hash", "password_ciphertext", "token_ct", "token_fingerprint", "ca_pem",
)
FORBIDDEN_TABLES = (
    "personal_access_tokens", "backup_settings", "delivery_targets", "report_delivery_targets", "geocoders",
    "ai_settings", "ai_calls", "admin_audit", "backups", "applied_op_keys",
)
_LOOKS_SECRET = re.compile(r"secret|password|passwd|token|cipher|credential|private|_key$|hash", re.IGNORECASE)


def test_the_lists_read_no_column_that_could_hold_a_secret():
    for table, columns in lists.READS.items():
        assert table.split(".")[1] not in FORBIDDEN_TABLES, table
        for column in columns:
            assert column not in SECRET_COLUMNS, f"{table}.{column}"
            assert not _LOOKS_SECRET.search(column), f"{table}.{column} looks like a secret"
    # A connection is listed by what kind it is and its host. Never its user name or database.
    assert lists.READS["platform.sql_connections"] == ("id", "dialect", "host")
    # A source is listed by kind and host. Never its address.
    assert "url" not in lists.READS["platform.web_sources"]
    # A field project is listed. Where its file is kept is not read at all.
    assert "object_key" not in lists.READS["platform.field_projects"]


def test_no_file_of_the_export_mentions_a_secret_column_or_a_table_it_must_not_read():
    for path in sorted(PACKAGE.glob("*.py")):
        source = path.read_text()
        for column in SECRET_COLUMNS:
            assert column not in source, f"{path.name} mentions {column}"
        for table in FORBIDDEN_TABLES:
            assert not re.search(rf"\b(platform|media)\.{table}\b", source), f"{path.name} reads {table}"
        assert not re.search(r"SELECT\s+\*", source, re.IGNORECASE), f"{path.name} selects every column"
        assert not re.search(r"\b[a-z]\.\*", source), f"{path.name} selects every column of a table"


def test_the_lists_module_asks_for_its_tables_only_through_the_allow_list():
    source = (PACKAGE / "lists.py").read_text()
    # The one place a platform table is named for reading is the READS mapping (and to_regclass).
    for line in source.splitlines():
        if re.search(r"\bFROM\s+(platform|media|assets)\.", line, re.IGNORECASE):
            pytest.fail(f"lists.py reads a table outside the allow-list: {line.strip()}")


@pytest.mark.parametrize("value, expected", [
    ("=HYPERLINK(\"http://x\")", "'=HYPERLINK(\"http://x\")"), ("+1+1", "'+1+1"), ("-2", "'-2"),
    ("@SUM(A1)", "'@SUM(A1)"), ("\tx", "'\tx"), ("Main St", "Main St"), (None, ""), (True, "yes"),
    (False, "no"), (12, "12"), ({"a": 1}, '{"a":1}'),
])
def test_a_cell_a_spreadsheet_would_run_is_disarmed(value, expected):
    assert lists.csv_cell(value) == expected


def test_a_csv_is_marked_as_utf8_and_quotes_what_needs_it():
    text = lists.to_csv(("a", "b"), [("x, y", "=1"), ("línea\nnueva", None)])
    assert text.startswith("\ufeff")
    assert text.splitlines()[0] == "\ufeffa,b" and '"x, y",\'=1' in text


@pytest.mark.parametrize("address, host", [
    ("https://services.example.gov/arcgis/rest/services/X/FeatureServer/0?token=SECRET", "services.example.gov"),
    ("https://user:pass@Host.Example.org:6443/path", "host.example.org"),
    ("not an address", ""), (None, ""), ("http://[::1", ""),
])
def test_an_address_is_cut_to_its_host(address, host):
    assert lists.host_only(address) == host
    assert "SECRET" not in lists.host_only(address) and "pass" not in lists.host_only(address)


def test_a_value_that_is_an_address_keeps_its_host_and_path_and_loses_the_rest():
    definition = {
        "layers": [
            {"kind": "external", "url": "https://gis.example.gov/arcgis/rest/services/Roads/FeatureServer/0?token=SECRET1"},
            {"kind": "external", "url": "https://user:SECRET2@tiles.example.org/wms?SERVICE=WMS&LAYERS=parcels#frag"},
            {"kind": "hosted", "layerId": "tal_0a1b2c3d", "title": "Signs?"},
        ],
        # nothing but addresses, with separators between them: still what an item points at
        "tiles": " https://a.example.org/{z}/{x}/{y}.png?key=SECRET3, HTTP://B.EXAMPLE/{z}/{x}/{y}?key=SECRET4 ;\n",
        "plain": "https://ok.example.org/path/only",
        "zoom": 12, "visible": True, "nothing": None,
    }
    cut, changed = lists.cut_addresses(definition)
    assert changed == 4
    assert cut["layers"][0]["url"] == "https://gis.example.gov/arcgis/rest/services/Roads/FeatureServer/0"
    assert cut["layers"][1]["url"] == "https://tiles.example.org/wms"
    assert cut["layers"][2] == {"kind": "hosted", "layerId": "tal_0a1b2c3d", "title": "Signs?"}  # not an address
    # the comma that followed the first address's key went with the key: it reads as part of the address
    assert cut["tiles"] == " https://a.example.org/{z}/{x}/{y}.png HTTP://B.EXAMPLE/{z}/{x}/{y} ;\n"
    assert (cut["plain"], cut["zoom"], cut["visible"], cut["nothing"]) == ("https://ok.example.org/path/only", 12, True, None)
    import json
    assert "SECRET" not in json.dumps(cut)
    assert definition["layers"][0]["url"].endswith("SECRET1")  # the stored definition is not touched


@pytest.mark.parametrize("written", [
    "Watch the meeting at https://video.example.org/watch?v=abc123 before Tuesday.",
    "See <a href='https://docs.example.org/page?id=7#part-2'>the page</a>",
    "[Agenda](https://city.example.org/agenda?meeting=42)",
    "https://city.example.org/agenda?meeting=42 (the agenda)",
    "Two links: https://a.example.org/x?y=1 and https://b.example.org/z#top",
])
def test_an_address_inside_text_a_person_wrote_is_left_as_written(written):
    definition = {"widgets": [{"kind": "text", "body": written}], "steps": [{"heading": "Start", "body": written}]}
    assert lists.cut_addresses(definition) == (definition, 0)


def test_the_two_kinds_of_value_are_told_apart_in_one_definition():
    definition = {"url": "https://gis.example.gov/FeatureServer/0?token=SECRET",
                  "note": "Source: https://gis.example.gov/FeatureServer/0?f=json"}
    cut, changed = lists.cut_addresses(definition)
    assert changed == 1
    assert cut == {"url": "https://gis.example.gov/FeatureServer/0",
                   "note": "Source: https://gis.example.gov/FeatureServer/0?f=json"}


@pytest.mark.parametrize("value, expected", [
    # an address whose query holds a space or a quote no longer reads as one whole value
    ("https://gis.example.com/ows?CQL_FILTER=status='active'&authkey=SECRET",
     "https://gis.example.com/ows?CQL_FILTER=status='active'&authkey="),
    ("https://gis.example.com/wms?LAYERS=My Layer&apikey=SECRET",
     "https://gis.example.com/wms?LAYERS=My Layer&apikey="),
    ('https://gis.example.com/ows?FILTER="x y"&token=SECRET#top', 'https://gis.example.com/ows?FILTER="x y"&token=#top'),
    ("https://gis.example.com/wms?a=<b>&ACCESS_TOKEN=SECRET&x=1", "https://gis.example.com/wms?a=<b>&ACCESS_TOKEN=&x=1"),
    ("https://gis.example.com/wms?a=b\\c&api_key=SECRET", "https://gis.example.com/wms?a=b\\c&api_key="),
    ("https://gis.example.com/wms?q=a b&password=SECRET&sig=SECRET", "https://gis.example.com/wms?q=a b&password=&sig="),
    ("https://s3.example.com/f?X-Amz-Credential=SECRET&X-Amz-Signature=SECRET&q=a b",
     "https://s3.example.com/f?X-Amz-Credential=&X-Amz-Signature=&q=a b"),
    # in text a person wrote, the key goes and the words stay
    ("Watch at https://video.example.org/watch?v=abc&key=SECRET before Tuesday.",
     "Watch at https://video.example.org/watch?v=abc&key= before Tuesday."),
    ("https://city.example.org/agenda?meeting=42&token=SECRET (the agenda)",
     "https://city.example.org/agenda?meeting=42&token= (the agenda)"),
    # a key handed back after a `#`, a name percent-encoded in part, a sign-in written into an address
    ("Back to https://app.example.org/cb#access_token=SECRET&state=x after signing in",
     "Back to https://app.example.org/cb#access_token=&state=x after signing in"),
    ("See https://gis.example.com/wms?api%5Fkey=SECRET&x=1 for the layer",
     "See https://gis.example.com/wms?api%5Fkey=&x=1 for the layer"),
    ("Sign in at https://bob:SECRET@gis.example.com/admin?x=1 before Friday",
     "Sign in at https://gis.example.com/admin?x=1 before Friday"),
    ("Sign in at https://SECRET@gis.example.com before Friday", "Sign in at https://gis.example.com before Friday"),
    ("The database is postgresql://gis:SECRET@db.example.org:5432/gis for now",
     "The database is postgresql://db.example.org:5432/gis for now"),
    # a user name that is itself an email address, and a password with an @ in it: up to the last @
    ("Sign in at https://bob@example.org:SECRET@gis.example.com/admin before Friday",
     "Sign in at https://gis.example.com/admin before Friday"),
    ("Use postgresql://gis:p@SECRET@db.example.org/gis today", "Use postgresql://db.example.org/gis today"),
])
def test_a_key_is_removed_where_the_value_does_not_read_as_an_address(value, expected):
    cut, changed = lists.cut_addresses({"url": value})
    assert cut == {"url": expected}
    assert changed == value.count("SECRET")
    assert "SECRET" not in cut["url"]


@pytest.mark.parametrize("value", [
    "https://gis.example.com/wms?LAYERS=My Layer&monkeys=3",  # a name that only contains "key" in the middle
    "See https://a.example.org/x?id=7 and the token=abc note",  # "token=" not after ? or &
    "https://gis.example.com/wms?LAYERS=My Layer&k=SECRET",  # an unusual name: not caught, as ruled
    "Write to bob@example.org about https://gis.example.com/maps/@main/x today",  # an @ outside the host part
    "See https://gis.example.com/page#section-2 for more",  # a fragment that carries no key
    "In C#key=value pairs are typed; press #hotkey=F5 to refresh",  # a # outside an address is ordinary text
])
def test_a_parameter_not_named_as_a_key_is_left_as_written(value):
    assert lists.cut_addresses({"note": value}) == ({"note": value}, 0)


@pytest.mark.parametrize("pasted", ["﻿https://gis.example.com/x?t=SECRET", "​https://gis.example.com/x?t=SECRET",
                                    "https://gis.example.com/x?t=SECRET "])
def test_an_address_pasted_with_invisible_characters_is_still_an_address(pasted):
    cut, changed = lists.cut_addresses({"url": pasted})
    assert changed == 1 and "SECRET" not in cut["url"] and "gis.example.com/x" in cut["url"]


def test_a_list_of_addresses_keeps_every_address():
    tiles = "https://a.example.org/{z}/{x}/{y}.png?key=S1, https://b.example.org/{z}/{x}/{y}?q=a&token=S2"
    cut, changed = lists.cut_addresses({"tiles": tiles})
    assert cut == {"tiles": "https://a.example.org/{z}/{x}/{y}.png https://b.example.org/{z}/{x}/{y}"}
    assert changed == 2


def test_a_definition_with_no_address_to_cut_comes_back_equal():
    definition = {"a": ["text with a ? in it", {"b": "https://example.org/x"}], "c": 3}
    assert lists.cut_addresses(definition) == (definition, 0)


# ---------------------------------------------------------------------------------------------
# The runner, driven whole with stand-ins for the database: what it does when a layer on its list
# has gone by the time it is read.
# ---------------------------------------------------------------------------------------------
import asyncio
import contextlib
import os
import uuid

from psycopg import errors as pg_errors

from app import admin_audit
from app.exportall import runner
from app.exportall import service as svc
from app.exportall.layer_export import LayerNotExportable


class _GoneCursor:
    """Answers every question with nothing: the layer's row is no longer there."""
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, *_a, **_k):
        pass

    async def fetchone(self):
        return None

    async def fetchall(self):
        return []


class _GoneConn:
    async def rollback(self):
        pass

    async def execute(self, *_a, **_k):
        pass

    def cursor(self, **_k):
        return _GoneCursor()


class _Pool:
    @contextlib.asynccontextmanager
    async def connection(self):
        yield _GoneConn()


def _drive(monkeypatch, tmp_path, ready, *, still_ready=None, export_layer=None, asked_to_stop=lambda: False,
           older=None):
    """Run one job to its end and return (job id, how it was finished, the warnings it carried).
    `asked_to_stop` answers for the job's row when a finished export is recorded; `older` collects the
    jobs whose completion was used to remove an older archive."""
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    monkeypatch.setattr(svc, "volume_space", lambda: (10**12, 10**12))
    ended: list[dict] = []

    async def nothing(*_a, **_k):
        return None

    async def not_asked(*_a, **_k):
        return False

    async def finish(_c, _job_id, **k):
        if k["status"] == "completed" and asked_to_stop():
            return False  # as the database's own statement answers
        ended.append(k)
        return True

    async def ready_layers(_conn):
        return ready, []

    async def no_lists(_conn, _archive, _warn):
        return None

    async def none_older(_c, job_id):
        if older is not None:
            older.append(job_id)
        return []

    monkeypatch.setattr(svc, "update_progress", nothing)
    monkeypatch.setattr(svc, "cancel_requested", not_asked)
    monkeypatch.setattr(svc, "finish_job", finish)
    monkeypatch.setattr(svc, "superseded_by", none_older)
    monkeypatch.setattr(admin_audit, "record", nothing)
    monkeypatch.setattr(runner, "_ready_layers", ready_layers)
    monkeypatch.setattr(runner.lists, "write_lists", no_lists)
    if still_ready is not None:
        async def answer(_conn, _layer_id):
            return still_ready
        monkeypatch.setattr(runner, "_still_ready", answer)
    if export_layer is not None:
        monkeypatch.setattr(runner, "_export_layer", export_layer)

    job_id = str(uuid.uuid4())
    asyncio.run(runner.run_job(_GoneConn(), {"id": job_id, "include_rasters": False, "created_by": str(uuid.uuid4())}, _Pool()))
    assert len(ended) == 1
    return job_id, ended[0]


_HYDRANTS = {"layer_id": "tal_aaaaaaaa", "display_name": "Hydrants", "status": "ready", "geom_type": "point"}


def test_a_layer_deleted_after_the_export_started_is_left_out_and_named(monkeypatch, tmp_path):
    job_id, end = _drive(monkeypatch, tmp_path, [_HYDRANTS])
    assert end["status"] == "completed"
    assert end["warnings"] == ["Hydrants was deleted while the export was running and was left out."]
    assert svc.archive_path(job_id).is_file()
    assert not svc.work_dir(job_id).exists()  # nothing of the layer was left behind


def test_a_layer_whose_table_went_while_it_was_being_read_is_left_out_too(monkeypatch, tmp_path):
    async def table_gone(_conn, job, _archive, work, layer):
        job.rows_written += 4000  # some rows had been counted before the table went
        open(os.path.join(work, runner.layer_file_name(layer["display_name"], layer["layer_id"])), "wb").close()
        raise pg_errors.UndefinedTable('relation "assets.tal_aaaaaaaa" does not exist')

    job_id, end = _drive(monkeypatch, tmp_path, [_HYDRANTS], still_ready=False, export_layer=table_gone)
    assert end["status"] == "completed" and "Hydrants was deleted" in end["warnings"][0]
    assert not svc.work_dir(job_id).exists()  # the half-written file was removed, so the folder could be


def test_a_layer_that_is_still_there_and_cannot_be_exported_fails_the_export_and_says_why(monkeypatch, tmp_path):
    job_id, end = _drive(monkeypatch, tmp_path, [_HYDRANTS], still_ready=True)
    assert end["status"] == "failed"
    assert end["error"] == ("The layer tal_aaaaaaaa could not be exported: it is not a hosted layer or table "
                            "that is ready.")
    assert not svc.job_dir(job_id).exists()


def test_a_stop_asked_for_while_the_archive_is_checksummed_is_kept_and_the_older_archive_too(monkeypatch, tmp_path):
    asked, older = [], []
    real = runner.file_sha256

    def checksum(path):
        asked.append(path)  # the administrator presses Cancel here, after the last look at the request
        return real(path)
    monkeypatch.setattr(runner, "file_sha256", checksum)
    job_id, end = _drive(monkeypatch, tmp_path, [], asked_to_stop=lambda: bool(asked), older=older)
    assert (end["status"], end["error"]) == ("canceled", None)
    assert older == []                              # no older archive was removed for it
    assert not svc.job_dir(job_id).exists()         # and nothing of this one is left

    older.clear()
    monkeypatch.setattr(runner, "file_sha256", real)
    job_id, end = _drive(monkeypatch, tmp_path, [], older=older)
    assert end["status"] == "completed" and older == [job_id] and svc.archive_path(job_id).is_file()


def test_a_missing_attachment_is_named_and_the_warnings_name_the_real_columns(monkeypatch, tmp_path):
    from app.exportall.gpkg_writer import WriteStats
    from app.exportall.layer_export import LayerResult
    from datetime import datetime, timezone
    stats = WriteStats(rows=1, not_as_typed={"fid": 2}, text_columns={"fid": "fid___as_stored"},
                       other_values=1, other_values_column="talus_other_values_")

    class _Writer:
        def close(self):
            return stats

        def write_attachments(self, _rows):
            pass

        def abort(self):
            pass

    async def one_layer(_conn, layer_id, dest, *, should_stop, on_progress, in_snapshot):
        open(dest, "wb").close()
        await in_snapshot(_Attachments(), _Writer(), ["id", "objectid"])
        return LayerResult(layer_id=layer_id, display_name="Hydrants", table="hydrants", rows=1,
                           snapshot_at=datetime(2026, 12, 18, tzinfo=timezone.utc), stats=stats, spatial=True), _Writer()

    def stored(key):
        if key == "gone":
            raise runner.MediaObjectMissing(key)
        return iter([b"photo"])
    monkeypatch.setattr(runner, "export_layer", one_layer)
    monkeypatch.setattr(runner, "iter_object", stored)
    job_id, end = _drive(monkeypatch, tmp_path, [_HYDRANTS])
    assert end["status"] == "completed", end
    import json
    with zipfile.ZipFile(svc.archive_path(job_id)) as z:
        layer = json.loads(z.read("manifest.json"))["layers"][0]
        names = set(z.namelist())
        readme = z.read("README.txt").decode()
    feature = "3f2504e0-4f89-11d3-9a0c-0305e82c3301"
    there, gone = (f"attachments/hydrants__tal_aaaaaaaa/{feature}/{n}" for n in ("001_a.jpg", "002_b.jpg"))
    assert (layer["attachments"], layer["attachments_missing"]) == (1, 1)
    assert layer["attachments_missing_files"] == [gone]
    assert there in names and gone not in names
    said = " ".join(end["warnings"])
    assert "attachments_missing_files" in said
    assert "in the column fid___as_stored." in said and "in the column talus_other_values_." in said
    assert "in the column fid___as_stored." in readme


class _Attachments:
    """Two attachments of one feature; the first answer is the rows, the last is the count of orphans."""
    def __init__(self):
        self._rows = [
            {"feature_id": "3f2504e0-4f89-11d3-9a0c-0305e82c3301", "feature_fid": 1, "object_key": key,
             "filename": name, "content_type": "image/jpeg", "byte_size": 5, "created_at": None,
             "captured_at": None, "added_by": None}
            for key, name in (("there", "a.jpg"), ("gone", "b.jpg"))]

    def cursor(self, **_k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def execute(self, *_a, **_k):
        pass

    async def fetchmany(self, _n):
        rows, self._rows = self._rows, []
        return rows

    async def fetchone(self):
        return (0,)


def test_the_readme_names_every_part_of_the_archive_and_what_is_left_out():
    from datetime import datetime, timezone
    text = " ".join(runner._readme(datetime(2026, 12, 18, tzinfo=timezone.utc), [], False, []).split())
    for part in ("layers/", "attachments/", "web-maps/", "story-maps/", "dashboards/", "reports/", "metadata/",
                 "lists/", "rasters/", "manifest.json"):
        assert part in text, part
    left_out = text[text.index("WHAT IS NOT HERE"):]
    for thing in ("colours and symbols", "its form", "rules, defaults and calculations", "links to related tables",
                  "schedules", "field packs", "field project files", "history of edits", "basemap", "backups",
                  "view's columns, its filter and any table joined to it"):
        assert thing in left_out, thing


def test_the_refusal_of_a_layer_names_it():
    assert "tal_0a1b2c3d" in str(LayerNotExportable("tal_0a1b2c3d"))
    assert LayerNotExportable("tal_0a1b2c3d").layer_id == "tal_0a1b2c3d"


def test_a_long_run_of_words_that_could_start_an_address_is_read_in_one_pass():
    """Written text is a person's: it can be long and odd. Each pattern looks at each place a bounded number of times."""
    import time
    odd = "a." * 50_000 + "://" + "b" * 50_000 + " " + "?a" * 50_000 + " https://h/x#" + "%41" * 50_000
    started = time.monotonic()
    lists.cut_addresses({"note": "word " + odd})
    assert time.monotonic() - started < 2


@pytest.mark.parametrize(("value", "expected"), [
    ("https://a.example.org,https://u:SECRET@b.example.org", "https://a.example.org,https://b.example.org"),
    ("https://u1:SECRET@a.example.org,https://u2:SECRET@b.example.org", "https://a.example.org,https://b.example.org"),
    ("https://a.example.org|postgresql://u:SECRET@db.example.org/x", "https://a.example.org|postgresql://db.example.org/x"),
    ("https://a.example.org/x;token=SECRET", "https://a.example.org/x;token="),
    # a key in a path ends at the next / or at what stands between two addresses
    ("https://h.example.org/maps;apikey=SECRET/tiles/0.png", "https://h.example.org/maps;apikey=/tiles/0.png"),
    ("https://a.example.org/x;token=SECRET,https://b.example.org/t.png", "https://a.example.org/x;token=,https://b.example.org/t.png"),
    # the first address ends in a digit, an underscore word or a long segment, with the second joined straight on
    ("https://gis.example.com/rest/services/Water/FeatureServer/0https://u:SECRET@b.example.org/x",
     "https://gis.example.com/rest/services/Water/FeatureServer/0https://b.example.org/x"),
    ("https://gis.example.com/Water_Mainshttps://u:SECRET@b.example.org/x",
     "https://gis.example.com/Water_Mainshttps://b.example.org/x"),
    ("https://gis.example.com/" + "a" * 40 + "https://u:SECRET@b.example.org/x",
     "https://gis.example.com/" + "a" * 40 + "https://b.example.org/x"),
    # an invisible character pasted between two addresses ends a key's value too
    ("https://a.example.org/x;token=SECRET\u200bhttps://b.example.org/y", "https://a.example.org/x;token=\u200bhttps://b.example.org/y"),
])
def test_two_addresses_joined_without_a_space_keep_no_sign_in(value, expected):
    cut, changed = lists.cut_addresses({"url": value})
    assert cut == {"url": expected} and "SECRET" not in cut["url"] and changed >= 1
