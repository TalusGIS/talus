"""What a backup run that fails leaves at the target.

The three database dumps are stored first, then the `.env` copy, then the media. A run that failed used to leave all it
had stored: no catalog row names those files, so retention never sees them, and a job that fails is tried again at
every tick. On the default target that is the server's own disk.

The rule: a PART of a set goes at once. A set stored WHOLE, by a run that failed afterwards, may be the newest copy of
the databases there is, so it stays until a later run has stored one whole. So there is one such set at most.

The real `run_backup` against a real folder as the target. Stood in for: the database connection, `pg_dump`,
`pg_restore --list` and `age`. No live database, no dev stack.
"""
import asyncio
import os
import shutil
import signal
import tempfile
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import backup
from app.backup_settings import EffectiveBackupSettings
from app.config import settings
from app.storage import FilesystemStorage, MediaStoreUnavailable

LABEL = "file:///test/talus-backups (same-host — not DR)"
STAMP = "20260301-040000"
PHOTO = "attachments/tal_x/1/0000-aaaa"


class _Cursor:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, params=None):
        if "INSERT INTO platform.backups" in sql:
            status = "error" if "'error'" in sql else "ok"
            if status == "ok" and self.conn.insert_fails:
                raise RuntimeError("could not extend file: No space left on device")
            self.conn.pending.append((status, params))

    async def fetchone(self):
        return ("16.4",)


class _Conn:
    """Rows count once they are committed, as in the database."""

    def __init__(self):
        self.pending, self.rows = [], []
        self.insert_fails = self.commit_fails = False

    def cursor(self):
        return _Cursor(self)

    async def rollback(self):
        self.pending.clear()

    async def commit(self):
        if self.commit_fails and any(s == "ok" for s, _ in self.pending):
            raise RuntimeError("the connection was lost during the commit")
        self.rows += self.pending
        self.pending = []

    def errors(self):
        return [p for s, p in self.rows if s == "error"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A server with one photo and a readable `.env`, backing up to a folder, with the clock standing still."""
    live = tmp_path / "storage"
    photo = live / "talus-media" / PHOTO
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"photo")
    env = tmp_path / "secrets.env"
    env.write_text("X=1\n")
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(settings, "storage_root", str(live))
    monkeypatch.setattr(settings, "backup_env_path", str(env))
    monkeypatch.setattr(settings, "backup_object_buckets", "talus-media")
    monkeypatch.setattr(settings, "backup_keycloak_db_url", "postgresql://kc")
    monkeypatch.setattr(settings, "backup_openfga_db_url", "postgresql://fga")

    w = SimpleNamespace(conn=_Conn(), store=FilesystemStorage(tmp_path / "target"), env=env, dumped=[],
                        scratch=scratch, now=datetime(2026, 3, 1, 4, 0, 0, tzinfo=timezone.utc), endpoint="")
    monkeypatch.setattr(backup, "_kept", {}, raising=False)      # as after a start of the api

    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return w.now

    async def _destination(conn, with_secret=False):
        return SimpleNamespace(label=LABEL, endpoint=w.endpoint, bucket="talus-backups")

    async def _pg_dump(dsn):
        w.dumped.append(dsn)
        fd, path = tempfile.mkstemp(prefix="talus-backup-", suffix=".dump")
        os.write(fd, b"dump of " + dsn.encode())
        os.close(fd)
        return path

    async def _listed(path):
        return None

    async def _age(src, recipients):
        return shutil.copyfile(src, src + ".age")

    async def _age_to(src, dst, recipients):
        shutil.copyfile(src, dst)

    monkeypatch.setattr(backup, "datetime", _Clock)
    monkeypatch.setattr(backup, "get_effective_backup_destination", _destination)
    monkeypatch.setattr(backup, "_store_for", lambda dest: w.store)
    monkeypatch.setattr(backup, "_pg_dump_to_tempfile", _pg_dump)
    monkeypatch.setattr(backup, "_verify_archive", _listed)
    monkeypatch.setattr(backup, "_age_encrypt_file", _age)
    monkeypatch.setattr(backup, "_age_encrypt_file_to", _age_to)
    w.at_target = lambda: sorted(o.key for o in w.store.list())
    w.sets = lambda store=None: sorted(o.key for o in (store or w.store).list() if not o.key.startswith("media/"))
    return w


def _eff(include_env=True, encrypted=True):
    return EffectiveBackupSettings(
        interval_seconds=86400, retention_days=30, retention_min_keep=1,
        age_recipients=("age1test",) if encrypted else (), scheduled_enabled=True, overrides=frozenset(),
        include_env=include_env,
    )


def _run(w, eff=None, kind="scheduled"):
    return asyncio.run(backup.run_backup(w.conn, kind, eff or _eff()))


def _run_at(w, hour, **kw):
    w.now = w.now.replace(hour=hour)
    return _run(w, **kw)


def _own(stamp=STAMP):
    """The set of one run: the three databases and the `.env` copy. A bare number is the hour it ran."""
    stamp = f"20260301-{stamp:02d}0000" if isinstance(stamp, int) else stamp
    return [f"db/keycloak-{stamp}.dump.age", f"db/openfga-{stamp}.dump.age", f"db/talusgis-{stamp}.dump.age",
            f"env/.env-{stamp}.age"]


def _a_new_photo_that_cannot_be_read(w, monkeypatch):
    """From here on every run fails in the media step, until the photo it gives back is told to be readable."""
    photo = w.store.root.parent / "storage" / "talus-media" / "attachments/tal_x/9/0000-ffff"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"a photo")
    state = SimpleNamespace(readable=False)
    copy = backup._copy_media_object

    async def _copy(store, bucket, key, dest_key, recipients):
        if key.endswith("0000-ffff") and not state.readable:
            raise MediaStoreUnavailable(PHOTO_FAULT)
        await copy(store, bucket, key, dest_key, recipients)

    monkeypatch.setattr(backup, "_copy_media_object", _copy)
    return state


def _third_dump_fails(w, monkeypatch):
    """From here on every run fails with two of the three databases stored, until told to stop."""
    state = SimpleNamespace(on=True)
    dump = backup._pg_dump_to_tempfile

    async def _dump(dsn):
        if state.on and dsn.endswith("//fga"):
            raise RuntimeError(DUMP_FAULT)
        return await dump(dsn)

    monkeypatch.setattr(backup, "_pg_dump_to_tempfile", _dump)
    return state


PHOTO_FAULT, DUMP_FAULT = "the photo could not be read", "pg_dump exited 1: out of memory"
MEDIA = [f"media/talus-media/{PHOTO}.age"]


# ---- the run that works, so that the others mean something ----------------------------------------------------

def test_a_run_that_works_keeps_everything_it_stored(world):
    _run(world)
    assert world.at_target() == sorted(_own() + MEDIA)
    assert [s for s, _ in world.conn.rows] == ["ok"]


# ---- `.env` first ----------------------------------------------------------------------------------------------

def test_an_unreadable_env_fails_the_run_before_anything_is_dumped(world):
    world.env.unlink()
    with pytest.raises(RuntimeError, match="include_env is on but the .env file at .* is unreadable"):
        _run(world)
    assert world.dumped == []
    assert world.at_target() == []
    (_, kind, label, message), = world.conn.errors()
    assert (kind, label) == ("scheduled", LABEL)
    assert message == (f"include_env is on but the .env file at {world.env} is unreadable — "
                       "mount it read-only (./.env:/secrets/.env:ro) or clear the include-env toggle")


def test_env_is_not_asked_for_when_it_is_not_part_of_the_backup(world):
    world.env.unlink()
    _run(world, _eff(include_env=False))
    world.now = world.now.replace(hour=5)
    _run(world, _eff(encrypted=False))              # the option without encryption: never read, never stored
    assert [s for s, _ in world.conn.rows] == ["ok", "ok"]


def test_an_env_that_goes_while_the_databases_are_dumped_still_fails_the_run_and_leaves_nothing(world, monkeypatch):
    dump = backup._pg_dump_to_tempfile

    async def _dump_and_lose_env(dsn):
        world.env.unlink(missing_ok=True)
        return await dump(dsn)

    monkeypatch.setattr(backup, "_pg_dump_to_tempfile", _dump_and_lose_env)
    with pytest.raises(RuntimeError, match="is unreadable"):
        _run(world)
    assert world.at_target() == []


# ---- a part of a set goes at once -----------------------------------------------------------------------------

def test_a_part_of_a_set_goes_at_once(world, monkeypatch):
    _third_dump_fails(world, monkeypatch)
    for hour in (4, 5, 6):                          # as the scheduler tries again, hour after hour
        with pytest.raises(RuntimeError, match=DUMP_FAULT):
            _run_at(world, hour)
    assert len(world.dumped) == 6
    assert world.at_target() == []
    assert [e[3] for e in world.conn.errors()] == [DUMP_FAULT] * 3


def test_an_upload_that_breaks_off_leaves_nothing_under_its_key(world, monkeypatch):
    # A store can hold the object although the upload reported a fault (an answer lost on the way back).
    put = backup._put_backup_file

    def _stored_but_reported_as_failed(store, key, path):
        put(store, key, path)
        if "keycloak" in key:
            raise MediaStoreUnavailable("no answer from the store")

    monkeypatch.setattr(backup, "_put_backup_file", _stored_but_reported_as_failed)
    with pytest.raises(MediaStoreUnavailable, match="no answer"):
        _run(world)
    assert world.at_target() == []


# ---- a whole set stays until a newer one is there ---------------------------------------------------------------

def test_the_newest_whole_set_stays_and_never_more_than_one(world, monkeypatch):
    _run_at(world, 1)                               # a good one
    good = _own(1)
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    for hour in (2, 3, 4):
        with pytest.raises(MediaStoreUnavailable, match=PHOTO_FAULT):
            _run_at(world, hour)
        assert world.sets() == sorted(good + _own(hour))
    part = _third_dump_fails(world, monkeypatch)    # a run that does not get that far takes nothing of it
    with pytest.raises(RuntimeError, match=DUMP_FAULT):
        _run_at(world, 5)
    assert world.sets() == sorted(good + _own(4))
    photo.readable, part.on = True, False
    _run_at(world, 6)                               # mended: listed, so the unlisted one has done its work
    assert world.sets() == sorted(good + _own(6))
    assert [s for s, _ in world.conn.rows] == ["ok"] + ["error"] * 4 + ["ok"]
    assert [e[3] for e in world.conn.errors()] == [PHOTO_FAULT] * 3 + [DUMP_FAULT]


def test_a_set_whose_row_could_not_be_written_stays_until_the_next(world):
    world.conn.insert_fails = True
    with pytest.raises(RuntimeError, match="No space left"):
        _run_at(world, 4)
    assert world.at_target() == sorted(_own(4) + MEDIA)
    assert len(world.conn.errors()) == 1
    world.conn.insert_fails = False
    _run_at(world, 5, kind="manual")                # "Back up now" counts as well as the scheduled one
    assert world.at_target() == sorted(_own(5) + MEDIA)


def test_a_commit_that_reports_a_fault_leaves_a_set_no_later_run_removes(world):
    # The row may be there all the same, and a backup the portal lists must have its files.
    world.conn.commit_fails = True
    with pytest.raises(RuntimeError, match="during the commit"):
        _run_at(world, 4)
    world.conn.commit_fails = False
    _run_at(world, 5)
    assert world.at_target() == sorted(_own(4) + _own(5) + MEDIA)


def test_a_commit_that_reports_a_fault_still_takes_the_place_of_an_older_set(world, monkeypatch):
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 3)
    photo.readable, world.conn.commit_fails = True, True
    with pytest.raises(RuntimeError, match="during the commit"):
        _run_at(world, 4)
    assert world.sets() == _own(4)


def test_stopped_between_the_commit_and_the_removal_the_listed_backup_is_whole(world, monkeypatch):
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 4)
    photo.readable = True
    remove = backup._remove_failed_run

    async def _stopped(store, keys):
        raise asyncio.CancelledError

    monkeypatch.setattr(backup, "_remove_failed_run", _stopped)
    with pytest.raises(asyncio.CancelledError):
        _run_at(world, 5)
    monkeypatch.setattr(backup, "_remove_failed_run", remove)
    assert [s for s, _ in world.conn.rows] == ["error", "ok"]
    _run_at(world, 6)
    assert world.sets() == sorted(_own(4) + _own(5) + _own(6))       # the older one is forgotten, and stays


def test_after_a_restart_of_the_api_nothing_is_taken_for_its_own(world, monkeypatch):
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 4)
    monkeypatch.setattr(backup, "_kept", {})
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 5)
    assert world.sets() == sorted(_own(4) + _own(5))
    photo.readable = True
    _run_at(world, 6)
    assert world.sets() == sorted(_own(4) + _own(6))


# ---- what it never touches ------------------------------------------------------------------------------------

def test_a_failed_run_touches_no_other_run_and_no_media(world, monkeypatch):
    _run_at(world, 3)                               # an earlier one, whole
    kept = world.at_target()
    for key in ("db/talusgis-20260301-040001.dump.age", "db/notes.txt", "env/.env-20260301-040001.age"):
        world.store.write_bytes(key, b"not this run's")
        kept.append(key)
    first = world.store.root.parent / "storage" / "talus-media" / "attachments/tal_x/2/0000-bbbb"
    first.parent.mkdir(parents=True)
    first.write_bytes(b"copied by the run that fails")
    _a_new_photo_that_cannot_be_read(world, monkeypatch)
    monkeypatch.setattr(backup, "_list_source_objects",
                        lambda bucket: sorted(backup._source_store(bucket).list(), key=lambda o: o.key))
    # The photo it did copy stays: that archive only grows, and the next run counts on it.
    kept.append("media/talus-media/attachments/tal_x/2/0000-bbbb.age")
    for hour in (4, 5):
        with pytest.raises(MediaStoreUnavailable, match=PHOTO_FAULT):
            _run_at(world, hour)
        assert world.at_target() == sorted(kept + _own(hour))
    _third_dump_fails(world, monkeypatch)
    with pytest.raises(RuntimeError, match=DUMP_FAULT):
        _run_at(world, 6)
    assert world.at_target() == sorted(kept + _own(5))


def test_a_destination_that_was_left_is_not_touched(world, monkeypatch):
    # As with every other backup there: what was written to a destination before it was changed stays.
    old, new = world.store, FilesystemStorage(world.store.root.parent / "new-target")
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 3)
    world.store, world.endpoint = new, "https://new.example"
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 4)
    photo.readable = True
    _run_at(world, 5)
    assert (world.sets(old), world.sets(new)) == (_own(3), _own(5))
    world.store, world.endpoint = old, ""           # and back: now a newer set is there
    _run_at(world, 6)
    assert (world.sets(old), world.sets(new)) == (_own(6), _own(5))


def test_a_destination_changed_during_the_run_the_part_is_removed_where_it_was_put(world, monkeypatch):
    old, new = world.store, FilesystemStorage(world.store.root.parent / "new-target")
    new.write_bytes(f"db/talusgis-{STAMP}.dump.age", b"somebody else's")
    dump = backup._pg_dump_to_tempfile

    async def _changed_then_fails(dsn):
        if dsn.endswith("//fga"):
            world.store, world.endpoint = new, "https://new.example"
            raise RuntimeError(DUMP_FAULT)
        return await dump(dsn)

    monkeypatch.setattr(backup, "_pg_dump_to_tempfile", _changed_then_fails)
    with pytest.raises(RuntimeError, match=DUMP_FAULT):
        _run(world)
    assert old.list() == []
    assert world.sets(new) == [f"db/talusgis-{STAMP}.dump.age"]


def test_the_same_stamp_as_a_listed_backup(world, monkeypatch):
    _run_at(world, 4)                               # done within the second in which the next ones start
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    with pytest.raises(MediaStoreUnavailable):
        _run(world)
    part = _third_dump_fails(world, monkeypatch)
    with pytest.raises(RuntimeError):
        _run(world)
    assert world.sets() == _own(4)
    photo.readable, part.on = True, False
    _run_at(world, 5)
    assert world.sets() == sorted(_own(4) + _own(5))


@pytest.mark.parametrize("then", ["works", "fails on the photo again", "fails on a dump"])
def test_the_same_stamp_as_the_set_that_was_kept(world, monkeypatch, then):
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 4)
    part = SimpleNamespace(on=False)
    if then == "works":
        photo.readable = True
        _run(world)
    else:
        if then == "fails on a dump":
            part = _third_dump_fails(world, monkeypatch)
        with pytest.raises((MediaStoreUnavailable, RuntimeError)):
            _run(world)
    assert world.sets() == _own(4)                  # what the second one has just written, above all
    photo.readable, part.on = True, False
    _run_at(world, 5)
    assert world.sets() == sorted((_own(4) if then == "works" else []) + _own(5))


def test_a_target_that_cannot_say_what_it_holds_loses_nothing(world, monkeypatch):
    listed = backup._list_backup_keys

    def _no_answer(store, prefix):
        raise MediaStoreUnavailable("listing refused")

    monkeypatch.setattr(backup, "_list_backup_keys", _no_answer)
    with pytest.raises(MediaStoreUnavailable, match="listing refused"):
        _run_at(world, 4)                           # the media step needs the listing, as it always did
    monkeypatch.setattr(backup, "_list_backup_keys", listed)
    _run_at(world, 5)
    assert world.sets() == sorted(_own(4) + _own(5))


# ---- the removal itself ---------------------------------------------------------------------------------------

def test_a_removal_that_fails_hides_nothing_and_the_rest_is_still_removed(world, monkeypatch):
    remove = backup._remove_backup_object

    def _refuses_one(store, key):
        if "keycloak" in key:
            raise MediaStoreUnavailable("delete refused")
        remove(store, key)

    monkeypatch.setattr(backup, "_remove_backup_object", _refuses_one)
    part = _third_dump_fails(world, monkeypatch)
    with pytest.raises(RuntimeError, match=DUMP_FAULT):
        _run_at(world, 4)
    left = ["db/keycloak-20260301-040000.dump.age"]
    assert world.at_target() == left
    assert [e[3] for e in world.conn.errors()] == [DUMP_FAULT]
    part.on = False
    photo = _a_new_photo_that_cannot_be_read(world, monkeypatch)
    with pytest.raises(MediaStoreUnavailable):
        _run_at(world, 5)
    photo.readable = True
    _run_at(world, 6)                               # nor does it turn a backup that worked into one that failed
    assert world.sets() == sorted(left + ["db/keycloak-20260301-050000.dump.age"] + _own(6))
    assert [s for s, _ in world.conn.rows] == ["error", "error", "ok"]


def test_a_target_that_is_gone_does_not_hold_the_run_up(world, monkeypatch):
    calls = []

    def _hangs(store, key):
        calls.append(key)
        time.sleep(1.5)

    monkeypatch.setattr(backup, "_remove_backup_object", _hangs)
    monkeypatch.setattr(backup, "_CLEANUP_SECONDS", 0.2)
    _third_dump_fails(world, monkeypatch)

    async def _timed():
        started = time.monotonic()
        with pytest.raises(RuntimeError, match=DUMP_FAULT):
            await backup.run_backup(world.conn, "scheduled", _eff())
        return time.monotonic() - started

    assert asyncio.run(_timed()) < 1.0
    assert len(calls) == 1                          # all files together, not each in turn
    assert [e[3] for e in world.conn.errors()] == [DUMP_FAULT]


# ---- the temporary copies on this server -----------------------------------------------------------------------

class _FullDisk:
    """A file on a disk with no room left."""

    def __init__(self, path, mode):
        self.f = open(path, mode)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()

    def write(self, data):
        self.f.write(data[:10])
        raise OSError(28, "No space left on device")


def test_a_dump_the_disk_has_no_room_for_leaves_no_part_of_it(tmp_path, monkeypatch):
    scratch, tools = tmp_path / "tmp", tmp_path / "bin"
    scratch.mkdir()
    tools.mkdir()
    (tools / "pg_dump").write_text("#!/bin/sh\necho the start of a dump that does not fit\n")
    (tools / "pg_dump").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(backup, "open", _FullDisk, raising=False)
    with pytest.raises(OSError, match="No space left"):
        asyncio.run(backup._pg_dump_to_tempfile("postgresql://u:p@h/d"))
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("unlink_fails", [False, True])
def test_a_dump_that_breaks_off_leaves_no_pg_dump_running(tmp_path, monkeypatch, unlink_fails):
    # It would wait for ever for somebody to take its output, with its connection to the database and its locks.
    tools, pid_file = tmp_path / "bin", tmp_path / "pid"
    tools.mkdir()
    (tools / "pg_dump").write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec yes a dump without an end\n")
    (tools / "pg_dump").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(backup, "open", _FullDisk, raising=False)
    if unlink_fails:  # the temporary file cannot be removed either: still the first error, still no child left
        def _refuse(_path):
            raise PermissionError("read-only file system")
        monkeypatch.setattr(backup.os, "unlink", _refuse)

    def _runs():
        try:
            os.kill(int(pid_file.read_text()), 0)
            return True
        except ProcessLookupError:
            return False

    async def _case():
        with pytest.raises(OSError, match="No space left"):
            await backup._pg_dump_to_tempfile("postgresql://u:p@h/d")
        for _ in range(100):
            if not _runs():
                return
            await asyncio.sleep(0.02)

    try:
        asyncio.run(_case())
        assert not _runs()
    finally:
        if _runs():
            os.kill(int(pid_file.read_text()), signal.SIGKILL)


@pytest.mark.parametrize("which", ["talus-backup-", "talus-env-"])
def test_an_encryption_that_breaks_off_leaves_no_part_of_it(world, monkeypatch, which):
    age = backup._age_encrypt_file

    async def _breaks_off(src, recipients):
        out = await age(src, recipients)
        if os.path.basename(src).startswith(which):
            raise RuntimeError("age encrypt failed (rc=1): no space left on device")
        return out

    monkeypatch.setattr(backup, "_age_encrypt_file", _breaks_off)
    with pytest.raises(RuntimeError, match="age encrypt failed"):
        _run(world)
    assert list(world.scratch.iterdir()) == []
    assert world.at_target() == []
