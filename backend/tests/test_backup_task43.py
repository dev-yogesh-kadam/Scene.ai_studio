"""Task 43: backups that don't hold up the start and are proven to restore. The copy is made by the schedule after the
start, never before the first page; a restart on the same day makes no second one; the restore test counts the files
too; the sizes and how long the free space lasts; copies compared with their originals; copies of files deleted in
Studio more than 30 days ago cleared by the daily schedule, and nothing else. Every folder here is a temporary one:
never the live database's, never E:\\SceneBackups."""

import asyncio
import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from conftest import POSTGRES, built, empty_postgres
from scene import backup, health, outputs
from test_api import console, register

DAY = 86400


class _Db:
    """The settings a schedule reads and writes, without a database."""
    suffix = ".dump"
    path = "postgresql://localhost:5432/fake"

    def __init__(self):
        self.settings = {}

    def setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value):
        self.settings[key] = value


# ---------------------------------------------------------------- Part 1: a quick start

def test_a_backup_that_hangs_does_not_hold_up_the_first_page(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from scene.config import Settings
    from scene.main import create_app
    empty_postgres()
    started, release = threading.Event(), threading.Event()

    def hanging(db, folder, config_file="", keep=14):
        started.set()
        release.wait(60)
        raise OSError("the backup disk does not answer")
    monkeypatch.setattr(backup, "make", hanging)
    settings = Settings(database_url=POSTGRES, claude_models="off", storage_dir=str(tmp_path / "storage"),
                        first_account_local=False, web_dist_dir=str(built(tmp_path / "web")), backup_first_wait=0)
    try:
        began = time.time()
        with TestClient(create_app(settings)) as client:
            assert client.get("/healthz").status_code == 200
            assert started.wait(20)   # the copy is under way in the background, and hangs
            assert client.get("/healthz").status_code == 200 and time.time() - began < 20
            release.set()   # let it end before the studio stops
    finally:
        release.set()


def _schedule(tmp_path, monkeypatch):
    made = []

    def attempt(db, folder, config_file="", keep=14):
        target = Path(folder) / "scene_{}.dump".format(date.today().isoformat())
        target.write_bytes(b"PGDMP a new copy")
        made.append(target.name)
        return target
    monkeypatch.setattr(backup, "attempt", attempt)
    db = _Db()
    return db, made, lambda: asyncio.run(backup.Schedule(db, tmp_path).tick())   # each call: a restart


def test_a_restart_on_the_same_day_makes_no_second_copy(tmp_path, monkeypatch):
    db, made, restart = _schedule(tmp_path, monkeypatch)
    (tmp_path / "scene_{}.dump".format(date.today().isoformat())).write_bytes(b"PGDMP this morning's copy")
    assert restart() == [] and restart() == [] and made == []


def test_yesterdays_copy_or_an_unreadable_one_gives_a_new_copy(tmp_path, monkeypatch):
    db, made, restart = _schedule(tmp_path, monkeypatch)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    (tmp_path / "scene_{}.dump".format(yesterday)).write_bytes(b"PGDMP yesterday")
    assert restart() == ["database"] and len(made) == 1
    assert restart() == [] and len(made) == 1                            # made now: not again
    today = tmp_path / "scene_{}.dump".format(date.today().isoformat())
    today.write_bytes(b"")                                                # cut short: empty
    assert restart() == ["database"] and len(made) == 2
    db.settings["backup_check"] = json.dumps({"when": time.time() + 5, "copy": today.name, "ok": False, "detail": "broken"})
    assert restart() == ["database"] and len(made) == 3                  # read back and found broken
    db.settings["backup_check"] = json.dumps({"when": time.time() + 5, "copy": today.name, "ok": True})
    old = time.time() - 2 * DAY                                           # a copy named today but 2 days old (the clock)
    os.utime(today, (old, old))
    assert restart() == ["database"] and len(made) == 4


def test_each_copy_keeps_how_long_it_took_its_size_and_whether_it_worked(client, tmp_path):
    db = client.app.state.db
    assert backup.attempt(db, tmp_path / "copies") is not None
    note = backup.copies_made(db)[0]
    assert note["ok"] is True and note["bytes"] > 0 and note["seconds"] >= 0 and note["copy"].startswith("scene_")
    assert backup.last_check(db)["ok"] is True                          # read back at once
    (tmp_path / "file").write_text("x")
    assert backup.attempt(db, tmp_path / "file" / "copies") is None      # a folder that can't be made
    failed = backup.copies_made(db)[0]
    assert failed["ok"] is False and failed["detail"] and len(backup.copies_made(db)) >= 2


# ---------------------------------------------------------------- Part 2: the restore test, with the files

def _item(db, user_id, filename, created=None):
    return db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
                  "VALUES (?, 'image/x', 'image', 'Shot', ?, '{}', '{}', ?)", (user_id, filename, created or time.time()))


def test_the_restore_test_finds_a_missing_file_and_a_table_with_fewer_rows(client, tmp_path):
    register(client)
    db = client.app.state.db
    user = db.one("SELECT id, email FROM users")
    _item(db, user["id"], "Pocket Film/a.png")
    _item(db, user["id"], "Pocket Film/b.png")
    folder = tmp_path / "copies"
    made = backup.make(db, folder, keep=3)
    there = folder / "files" / "outputs" / outputs.folder_name(user["email"]) / "Pocket Film"
    there.mkdir(parents=True)
    (there / "a.png").write_bytes(b"a")                                  # b.png is not in the copy
    db.set_setting("backup_files_copy", json.dumps({"when": time.time() + 60}))
    counts = made.with_name(made.stem + ".counts.json")
    expected = json.loads(counts.read_text(encoding="utf-8"))
    items = expected["generations"]
    expected["generations"] += 1                                         # the copy has fewer rows than it should
    counts.write_text(json.dumps(expected), encoding="utf-8")
    found = backup.restore_test(db, folder, POSTGRES)
    assert found["ok"] is False and found["differ"]["generations"] == [items + 1, items]
    assert found["files"]["missing"] == ["outputs/{}/Pocket Film/b.png".format(outputs.folder_name(user["email"]))]
    assert "1 of 2 files are in the copy" in found["detail"] and "b.png" in found["detail"]
    assert found["failing_since"] == found["when"] and found["last_ok"] is None
    expected["generations"] -= 1
    counts.write_text(json.dumps(expected), encoding="utf-8")
    (there / "b.png").write_bytes(b"b")
    passed = backup.restore_test(db, folder, POSTGRES)
    assert passed["ok"] and passed["detail"].startswith("Database whole. 2 of 2 files are in the copy.")
    assert passed["last_ok"] == passed["when"] and passed["failing_since"] is None


def test_a_file_newer_than_the_last_file_copy_is_not_a_fault():
    named = [("outputs/a/old.png", 100.0), ("outputs/a/new.png", 300.0)]
    found = backup.files_in_copy(named, Path("nowhere"), since=200)
    assert found["named"] == 1 and found["missing"] == ["outputs/a/old.png"] and found["newer"] == 1
    assert found["detail"].startswith("0 of 1 files are in the copy.") and "1 newer than the last copy" in found["detail"]


def test_the_restore_test_off_or_failing_for_14_days_is_a_warning():
    class Off:
        backup_keep, restore_test_url = 14, ""
    on = type("On", (), {"backup_keep": 14, "restore_test_url": "postgresql://r@localhost/postgres"})
    db = _Db()
    assert [w["text"] for w in backup.warnings(db, Off)][0].startswith("Restore test is off: no copy has been proven to restore")
    assert backup.warnings(db, on) == []
    now = 1_000 * DAY
    db.settings["restore_test"] = json.dumps({"when": now - DAY, "ok": False, "last_ok": now - 15 * DAY, "failing_since": now - 8 * DAY})
    assert [w["key"] for w in backup.warnings(db, on, now)] == ["restore_overdue"]   # last passed 15 days ago
    assert backup.restore_overdue({"ok": True, "last_ok": now - 13 * DAY}, now) is False
    assert backup.restore_overdue({"ok": True, "last_ok": now - 14 * DAY}, now) is True   # the weekly test stopped
    assert backup.restore_overdue({"ok": False, "failing_since": now - 14 * DAY, "when": now}, now) is True
    assert backup.restore_overdue(None, now) is False


def test_the_console_says_the_restore_test_is_off_and_to_keep_the_secret_key_elsewhere(client):
    register(client)
    shown = console(client).get("/api/admin/backups").json()
    assert shown["restore"]["on"] is False
    assert any(w["text"].startswith("Restore test is off") for w in shown["warnings"])
    checks = console(client).get("/api/admin/system").json()["checks"]["backup"]
    assert checks["restore_on"] is False
    assert not (Path(shown["folder"]) / "secret.key").exists()   # never in the backup folder


# ---------------------------------------------------------------- Part 3: sizes, months left, copies compared

def test_months_left_and_two_weeks_of_growth_from_made_up_numbers():
    gb = 1024 ** 3
    assert backup.months_left(100 * gb, 10 * gb) == 10.0
    assert backup.months_left(15 * gb, 10 * gb) == 1.5
    assert backup.months_left(100 * gb, 0) is None                     # nothing added: it lasts
    assert backup.space_low(4 * gb, 10 * gb) is True                   # two weeks of 10 GB a month is 4.67 GB
    assert backup.space_low(5 * gb, 10 * gb) is False
    assert backup.space_low(1, 0) is False


def test_the_sizes_are_counted_from_the_folder(tmp_path):
    db, now = _Db(), time.time()
    source, folder = tmp_path / "out", tmp_path / "copies"
    (folder / "files" / "outputs").mkdir(parents=True)
    source.mkdir()
    for name, size, age in (("new.png", 1000, 2 * DAY), ("old.png", 5000, 60 * DAY), ("deleted.png", 300, 90 * DAY)):
        (folder / "files" / "outputs" / name).write_bytes(b"x" * size)
        os.utime(folder / "files" / "outputs" / name, (now - age, now - age))
        if name != "deleted.png":
            (source / name).write_bytes(b"x" * size)
    (folder / "scene_2026-12-28.dump").write_bytes(b"d" * 700)
    found = backup.sizes(db, folder, {"outputs": source}, now=now)
    assert found["files_bytes"] == 6300 and found["files_count"] == 3 and found["added_30_days"] == 1000
    assert found["database_bytes"] == 700 and found["database_copies"] == 1
    assert found["gone_count"] == 1 and found["gone_bytes"] == 300 and found["unknown_count"] == 1   # gone before the first count
    assert found["free"] > 0 and found["months_left"] == round(found["free"] / 1000, 1)
    assert json.loads(db.settings["backup_sizes"])["files_bytes"] == 6300


def test_a_new_copy_that_differs_from_its_original_never_takes_the_place_of_the_old_one(client, tmp_path, monkeypatch):
    db = client.app.state.db
    source, folder = tmp_path / "out", tmp_path / "copies"
    source.mkdir()
    (source / "shot.png").write_bytes(b"one")
    assert backup.copy_files_noted(db, folder, {"outputs": source}) == 1
    (source / "shot.png").write_bytes(b"changed")
    monkeypatch.setattr(backup, "_same", lambda a, b: False)            # the copy differs, twice
    assert backup.copy_files_noted(db, folder, {"outputs": source}) == 0
    assert (folder / "files" / "outputs" / "shot.png").read_bytes() == b"one" and not list(folder.rglob("*.partial"))
    noted = backup.last_files_copy(db)
    assert noted["failed"] == ["outputs/shot.png"] and noted["ok"] is False
    assert any(w["key"] == "backup_copy_failed" for w in backup.warnings(db, client.app.state.settings))


def test_an_older_copy_that_differs_is_reported_and_both_are_kept(client, tmp_path):
    db = client.app.state.db
    source, folder = tmp_path / "out", tmp_path / "copies"
    source.mkdir()
    for name in ("a.png", "b.png"):
        (source / name).write_bytes(b"good " + name.encode())
    backup.copy_files(db, folder, {"outputs": source})
    original = source / "b.png"
    info = original.stat()
    original.write_bytes(b"bad! b.png")                                  # same size, same time: damaged in place
    os.utime(original, (info.st_atime, info.st_mtime))
    found = backup.verify_files(db, folder, {"outputs": source})
    assert found["compared"] == 2 and [d["path"] for d in found["differ"]] == ["outputs/b.png"]
    copy = folder / "files" / "outputs" / "b.png"
    assert copy.read_bytes() == b"good b.png"                            # the copy is never overwritten
    assert (copy.parent / found["differ"][0]["kept"]).read_bytes() == b"bad! b.png"   # the original kept beside it
    assert backup.copy_files(db, folder, {"outputs": source}) == 0 and copy.read_bytes() == b"good b.png"
    warned = [w for w in backup.warnings(db, client.app.state.settings) if w["key"] == "backup_differ"]
    assert warned and "outputs/b.png" in warned[0]["text"]
    assert any(p["key"] == "backup_differ" for p in asyncio.run(health.problems(client.app.state)))


# ---------------------------------------------------------------- copies of files deleted in Studio: 30 days

@pytest.fixture
def studio(client, tmp_path):
    """A studio with one person, a temporary backup folder, and source folders that hold a file (an empty source
    folder marks nothing gone)."""
    register(client)
    db = client.app.state.db
    user = db.one("SELECT id, email FROM users")
    folder, source = tmp_path / "copies", tmp_path / "out"
    for kind in ("out", "motion"):
        (tmp_path / kind).mkdir()
        (tmp_path / kind / "still-here.txt").write_text("x")
    return db, user, folder, {"outputs": source, "motion": tmp_path / "motion"}


def _copied(folder, path, size=10):
    target = folder / "files" / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x" * size)
    return target


def _day(now, days):
    return now + days * DAY


def _morning():
    """Today at 08:00: whole days later stay on their own dates."""
    return datetime.combine(date.today(), datetime.min.time()).timestamp() + 8 * 3600


def _daily(db, folder, sources, now, days, prune=True):
    """One count a day, as the schedule makes them; returns the last."""
    for day in days:
        found = backup.sizes(db, folder, sources, now=_day(now, day), prune=prune)
    return found


def test_a_copy_deleted_in_studio_over_30_days_ago_is_counted_then_cleared_and_logged(studio):
    db, user, folder, sources = studio
    backup.make(db, folder, keep=3)
    now = _morning()
    backup.sizes(db, folder, sources, now=now)                           # the first count: the ledger starts
    copy = _copied(folder, "outputs/{}/gone.png".format(outputs.folder_name(user["email"])), 1234)
    other = folder / "notes.txt"
    other.write_text("not the backup's own")
    first = _daily(db, folder, sources, now, [1])                        # seen gone: deleted in Studio today
    assert first["gone_count"] == 1 and first["unknown_count"] == 0 and first["due_count"] == 0
    early = _daily(db, folder, sources, now, range(2, 31))               # 30 counts, but 29 days
    assert copy.is_file() and early["old_count"] == 0
    shown = _daily(db, folder, sources, now, [31])
    assert copy.is_file() and shown["due_count"] == 1 and shown["due_bytes"] == 1234 and shown["freed_count"] == 0   # counted first
    same_day = backup.sizes(db, folder, sources, now=_day(now, 31.3), prune=True)
    assert copy.is_file() and same_day["due_count"] == 1                # not on the day it was first shown
    cleared = _daily(db, folder, sources, now, [32])
    assert not copy.exists() and cleared["freed_count"] == 1 and cleared["freed_bytes"] == 1234
    log = folder / "deleted-files-{}.txt".format(datetime.fromtimestamp(_day(now, 32)).date().isoformat())
    assert log.read_text(encoding="utf-8").strip().endswith("\t1234\tfiles/outputs/{}/gone.png".format(outputs.folder_name(user["email"])))
    assert other.is_file() and backup.daily_copies(folder)               # nothing else goes
    assert json.loads((folder / backup.GONE_LEDGER).read_text(encoding="utf-8"))["files"] == {}


def test_thirty_days_without_thirty_daily_counts_is_not_enough(studio):
    db, user, folder, sources = studio
    backup.make(db, folder, keep=3)
    now = _morning()
    backup.sizes(db, folder, sources, now=now)
    copy = _copied(folder, "outputs/x/gone.png")
    found = _daily(db, folder, sources, now, [1, 20, 40, 41, 42, 60])    # the PC was off for weeks: 6 counts
    assert copy.is_file() and found["old_count"] == 0 and found["due_count"] == 0


def test_without_prune_nothing_is_deleted(studio):
    db, user, folder, sources = studio
    backup.make(db, folder, keep=3)
    now = _morning()
    backup.sizes(db, folder, sources, now=now)
    copy = _copied(folder, "outputs/x/gone.png")
    _daily(db, folder, sources, now, range(1, 40), prune=False)          # what a count for the console does
    assert copy.is_file()


def test_a_copy_whose_deletion_time_is_not_known_is_kept(studio):
    db, user, folder, sources = studio
    backup.make(db, folder, keep=3)
    copy = _copied(folder, "outputs/x/long-gone.png")                    # already gone at the ledger's first count
    found = _daily(db, folder, sources, _morning(), range(0, 40))
    assert copy.is_file() and found["unknown_count"] == 1 and found["due_count"] == 0


def test_a_ledger_entry_whose_times_cant_be_believed_is_kept(studio):
    db, user, folder, sources = studio
    backup.make(db, folder, keep=3)
    now = _morning()
    backup.sizes(db, folder, sources, now=now)
    copy = _copied(folder, "outputs/x/odd.png")
    backup.sizes(db, folder, sources, now=_day(now, 1))
    ledger = json.loads((folder / backup.GONE_LEDGER).read_text(encoding="utf-8"))
    ledger["files"]["outputs/x/odd.png"].update(seen=_day(now, -100), counted=_day(now, 500), days=99)   # a clock set wrong
    (folder / backup.GONE_LEDGER).write_text(json.dumps(ledger), encoding="utf-8")
    found = _daily(db, folder, sources, now, range(2, 40))
    assert copy.is_file() and found["unknown_count"] == 1


def test_a_copy_still_named_anywhere_is_kept_and_its_clock_starts_again(studio):
    db, user, folder, sources = studio
    home = outputs.folder_name(user["email"])
    _item(db, user["id"], "Film/Live.PNG")                               # its file is lost from storage, its item is not
    in_old_copy = _item(db, user["id"], "Film/in-an-older-copy.png")
    backup.make(db, folder, keep=3)
    os.replace(backup.daily_copies(folder)[-1], folder / "scene_2000-01-01.dump")   # an older daily copy names it
    db.run("DELETE FROM generations WHERE id = ?", (in_old_copy,))       # deleted since that copy
    backup.make(db, folder, keep=3)                                      # the newest copy does not name it
    now = _morning()
    backup.sizes(db, folder, sources, now=now)
    live = _copied(folder, "outputs/{}/film/live.png".format(home))        # other letter case: still the same file
    in_copy = _copied(folder, "outputs/{}/Film/in-an-older-copy.png".format(home))
    project = db.run("INSERT INTO projects (user_id, name, created) VALUES (?, 'Reel', ?)", (user["id"], time.time()))
    motion = _copied(folder, "motion/{}/{}/reel/index.html".format(user["id"], project))
    library = _copied(folder, "motion/registry/blocks.json")             # not a module's: kept
    orphan = _copied(folder, "motion/{}/999999/old/page.html".format(user["id"]))   # its module is gone
    keepsake = _copied(folder, "outputs/x/a.png.original-2026-12-01")    # a "keep both" copy
    before = _copied(folder, "outputs/x/a.png.before-2026-12-01")        # an earlier copy of a changed file
    found = _daily(db, folder, sources, now, range(1, 34))
    assert live.is_file() and in_copy.is_file() and motion.is_file() and library.is_file() and keepsake.is_file() and before.is_file()
    assert not orphan.exists() and found["prune_error"] == ""
    ledger = json.loads((folder / backup.GONE_LEDGER).read_text(encoding="utf-8"))["files"]
    ledger = {k.casefold(): v for k, v in ledger.items()}   # one folder, "film" or "Film" (Windows)
    named = ledger["outputs/{}/film/in-an-older-copy.png".format(home).casefold()]
    assert named["seen"] >= _day(now, 31) and "counted" not in named       # found named: its clock started again


def test_a_file_named_only_in_the_words_of_a_board_or_memory_is_kept(studio):
    db, user, folder, sources = studio
    project = db.run("INSERT INTO projects (user_id, name, created) VALUES (?, 'Reel', ?)", (user["id"], time.time()))
    db.run("INSERT INTO user_memory (user_id, project_id, key, value, updated) VALUES (?, ?, 'look', ?, ?)",
           (user["id"], project, "the hero still is Hero-Frame.png", time.time()))
    backup.make(db, folder, keep=3)
    now = _morning()
    backup.sizes(db, folder, sources, now=now)
    copy = _copied(folder, "outputs/x/hero-frame.png")
    gone = _copied(folder, "outputs/x/nobody-names-me.png")
    _daily(db, folder, sources, now, range(1, 34))
    assert copy.is_file() and not gone.exists()


def test_nothing_is_cleared_when_the_names_cant_be_read(studio):
    db, user, folder, sources = studio
    now = _morning()
    backup.sizes(db, folder, sources, now=now)                           # no database copy in the folder
    copy = _copied(folder, "outputs/x/gone.png")
    found = _daily(db, folder, sources, now, range(1, 35))
    assert copy.is_file() and found["prune_error"] and found["due_count"] == 0
    assert any(w["key"] == "backup_prune" for w in backup.warnings(db, type("S", (), {"backup_keep": 14, "restore_test_url": "x"})))


def test_the_schedule_alone_clears_and_the_console_only_reads(studio):
    """Only the daily schedule passes prune; the console's routes read what is kept and count nothing."""
    import inspect
    from scene.api import admin
    source = inspect.getsource(admin)
    assert "backup.sizes(" not in source and "prune" not in source
    assert "sizes, self.db, self.folder, self.sources, None, True" in inspect.getsource(backup.Schedule.upkeep)


def test_a_source_folder_that_is_not_there_or_empty_marks_nothing_deleted(studio):
    db, user, folder, sources = studio
    backup.make(db, folder, keep=3)
    now = _morning()
    backup.sizes(db, folder, sources, now=now)
    copy = _copied(folder, "outputs/x/still-in-studio.png")
    sources["outputs"].rename(sources["outputs"].with_name("unplugged"))   # the outputs disk is unplugged
    found = _daily(db, folder, sources, now, range(1, 20))
    assert found["gone_count"] == 0
    sources["outputs"].mkdir()                                           # a mount point with nothing in it
    found = _daily(db, folder, sources, now, range(20, 60))
    assert copy.is_file() and found["gone_count"] == 0 and found["due_count"] == 0


def test_many_copies_losing_their_originals_at_once_start_no_clock(studio):
    db, user, folder, sources = studio
    backup.make(db, folder, keep=3)
    for n in range(30):
        (sources["outputs"] / "f{}.png".format(n)).write_bytes(b"x")
        _copied(folder, "outputs/f{}.png".format(n))
    now = _morning()
    backup.sizes(db, folder, sources, now=now)
    for n in range(30):
        (sources["outputs"] / "f{}.png".format(n)).unlink()              # a folder moved away
    found = _daily(db, folder, sources, now, range(1, 40))
    assert found["mass_gone"] == 30 and found["gone_count"] == 30 and found["old_count"] == 0
    assert len(list((folder / "files" / "outputs").glob("f*.png"))) == 30
    assert any(w["key"] == "backup_mass_gone" for w in backup.warnings(db, type("S", (), {"backup_keep": 14, "restore_test_url": "x"})))


def test_a_differing_copy_found_again_next_week_is_kept_once(client, tmp_path):
    db = client.app.state.db
    source, folder = tmp_path / "out", tmp_path / "copies"
    source.mkdir()
    (source / "a.png").write_bytes(b"good")
    backup.copy_files(db, folder, {"outputs": source})
    info = (source / "a.png").stat()
    (source / "a.png").write_bytes(b"bad!")
    os.utime(source / "a.png", (info.st_atime, info.st_mtime))
    first = backup.verify_files(db, folder, {"outputs": source})
    again = backup.verify_files(db, folder, {"outputs": source})
    assert first["differ"][0]["kept"] == again["differ"][0]["kept"]
    assert len(list((folder / "files" / "outputs").glob("a.png.original-*"))) == 1


def test_a_changed_original_never_replaces_the_good_copy_alone(client, tmp_path):
    db = client.app.state.db
    source, folder = tmp_path / "out", tmp_path / "copies"
    source.mkdir()
    (source / "a.png").write_bytes(b"good")
    backup.copy_files_noted(db, folder, {"outputs": source})
    (source / "a.png").write_bytes(b"damaged or changed")
    assert backup.copy_files_noted(db, folder, {"outputs": source}) == 1
    copies = folder / "files" / "outputs"
    assert (copies / "a.png").read_bytes() == b"damaged or changed"
    kept = list(copies.glob("a.png.before-*"))
    assert len(kept) == 1 and kept[0].read_bytes() == b"good"
    assert backup.last_files_copy(db)["before"] == ["outputs/a.png"]
    assert any(w["key"] == "backup_changed" for w in backup.warnings(db, client.app.state.settings))


# ---------------------------------------------------------------- go-live copies are never daily ones

def test_go_live_copies_are_never_listed_kept_or_pruned_as_daily_ones(client, tmp_path):
    db = client.app.state.db
    folder = tmp_path / "copies"
    (folder / "deploy").mkdir(parents=True)
    for n in range(15):   # the go-live copies sort after the dated names ("scene_b" > "scene_2")
        (folder / "scene_before_release_{}_202612{:02d}_1200.dump".format(n, n + 1)).write_bytes(b"PGDMP go-live")
    (folder / "deploy" / "scene_before_task43_20261229_1200.dump").write_bytes(b"PGDMP go-live")
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        (folder / "scene_{}.dump".format(day)).write_bytes(b"PGDMP old daily")
    (folder / "notes.dump").write_bytes(b"not ours")
    made = backup.make(db, folder, keep=2)
    assert made.is_file() and made.name == "scene_{}.dump".format(date.today().isoformat())   # the new copy stays
    assert [f.name for f in backup.daily_copies(folder)] == ["scene_2026-12-03.dump", made.name]
    assert len(list(folder.glob("scene_before_*.dump"))) == 15 and (folder / "notes.dump").is_file()
    assert backup.newest(folder) == made.stat().st_mtime
    assert backup.check(db, folder)["copy"] == made.name
    note = backup.attempt(db, folder, keep=2)
    assert note is not None and backup.copies_made(db)[0]["ok"] is True
    listed = backup.go_live_copies(folder)
    assert len(listed) == 16 and {c["where"] for c in listed} == {"", "deploy"}
    schedule = backup.Schedule(db, folder)
    assert schedule.database_due(date.today().isoformat()) is False   # today's daily copy is there: no hourly pg_dump
    only_go_live = tmp_path / "only"
    only_go_live.mkdir()
    (only_go_live / "scene_before_x_20261229_1200.dump").write_bytes(b"PGDMP")
    assert backup.newest(only_go_live) is None and backup.check(db, only_go_live)["detail"] == "There is no copy yet."


def test_the_console_lists_go_live_copies_apart(client, tmp_path):
    register(client)
    folder = client.app.state.backup_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scene_before_task43_20261229_1200.dump").write_bytes(b"PGDMP")
    backup.make(client.app.state.db, folder, keep=2)
    shown = console(client).get("/api/admin/backups").json()
    assert [c["name"] for c in shown["go_live"]] == ["scene_before_task43_20261229_1200.dump"]
    assert all(not c["name"].startswith("scene_before") for c in shown["copies"])


# ---------------------------------------------------------------- can't check is not unreadable; database first

def test_pg_restore_that_cant_run_is_not_an_unreadable_copy(client, tmp_path, monkeypatch):
    from scene import db as storage
    db = client.app.state.db
    folder = tmp_path / "copies"
    backup.make(db, folder, keep=2)

    def missing(name):
        raise RuntimeError("pg_restore was not found")
    monkeypatch.setattr(storage, "pg_tool", missing)
    found = backup.check(db, folder)
    assert found["ok"] is None and found["detail"].startswith("Can't check")
    assert backup.Schedule(db, folder).database_due(date.today().isoformat()) is False   # no pg_dump every hour
    assert any(w["key"] == "backup_unchecked" for w in backup.warnings(db, client.app.state.settings))
    assert not any(p["key"] == "backup_check" for p in asyncio.run(health.problems(client.app.state)))


def test_each_look_makes_the_database_copy_before_the_files(tmp_path, monkeypatch):
    order = []
    monkeypatch.setattr(backup, "attempt", lambda *a, **k: order.append("database") or tmp_path / "x")
    monkeypatch.setattr(backup, "attempt_files", lambda *a, **k: order.append("files") or 1)
    schedule = backup.Schedule(_Db(), tmp_path, sources={"outputs": tmp_path})
    assert asyncio.run(schedule.tick()) == ["database", "files"] and order == ["database", "files"]


# ---------------------------------------------------------------- the restore test from the console

def test_a_studio_admin_runs_the_restore_test_from_the_console(client):
    register(client)
    state = client.app.state
    desk = console(client)
    assert desk.post("/api/admin/backups/restore-test").status_code == 400   # off: no account set
    backup.make(state.db, state.backup_dir, keep=2)
    state.settings.restore_test_url = POSTGRES                           # the tests' account may make databases
    try:
        assert desk.post("/api/admin/backups/restore-test").json()["started"] is True
        for _ in range(300):
            shown = desk.get("/api/admin/backups").json()["restore"]
            if not shown["running"]:
                break
            time.sleep(0.1)
        assert shown["last"]["ok"] is True and shown["last"]["detail"].startswith("Database whole.")
    finally:
        state.settings.restore_test_url = ""


def test_only_a_studio_admin_may_run_the_restore_test(client):
    from test_staff_roles import staff_member
    desk, _, _ = staff_member(client, "support")
    client.app.state.settings.restore_test_url = POSTGRES
    try:
        assert desk.post("/api/admin/backups/restore-test").status_code == 403
    finally:
        client.app.state.settings.restore_test_url = ""


# ---------------------------------------------------------------- hardening

def test_make_never_prunes_the_copy_it_just_made(client, tmp_path):
    db = client.app.state.db
    folder = tmp_path / "copies"
    folder.mkdir()
    for n in range(14):   # copies that carry later dates (a clock set wrong once)
        (folder / "scene_2099-01-{:02d}.dump".format(n + 1)).write_bytes(b"PGDMP later")
        (folder / "scene_2099-01-{:02d}.counts.json".format(n + 1)).write_text("{}")
    made = backup.make(db, folder, keep=2)
    assert made.is_file() and made.with_name(made.stem + ".counts.json").is_file()


def test_only_dated_plain_config_copies_are_removed(client, tmp_path):
    db = client.app.state.db
    folder = tmp_path / "copies"
    folder.mkdir()
    (folder / "config_2026-01-01.json").write_text("{}")                 # a plain copy from before encryption
    (folder / "config_notes.json").write_text("{}")                      # not one of ours
    backup.make(db, folder, keep=2)
    assert not (folder / "config_2026-01-01.json").exists() and (folder / "config_notes.json").is_file()


def test_a_write_cut_short_never_stands_in_for_a_whole_counts_or_config_file(client, tmp_path, monkeypatch):
    db = client.app.state.db
    folder = tmp_path / "copies"
    config = tmp_path / "config.json"
    config.write_text('{"port": 1}', encoding="utf-8")
    made = backup.make(db, folder, str(config), keep=2)
    counts = made.with_name(made.stem + ".counts.json")
    sealed = folder / "config_{}.json.enc".format(date.today().isoformat())
    whole = counts.read_bytes(), sealed.read_bytes()
    real = Path.write_bytes

    def cut_short(self, data):
        if self.name.endswith(".partial"):
            real(self, data[:3])
            raise OSError("the disk is full")
        return real(self, data)
    monkeypatch.setattr(Path, "write_bytes", cut_short)
    with pytest.raises(OSError):
        backup.make(db, folder, str(config), keep=2)
    assert counts.read_bytes() == whole[0] and sealed.read_bytes() == whole[1]


def test_a_ledger_entry_must_have_finite_times_after_the_ledger_began_and_believable_counts():
    now, today = 1_000 * DAY, "1972-09-27"
    good = {"seen": now - 40 * DAY, "days": 35, "last_day": "1972-09-26"}
    assert backup._consistent(good, now, today, since=now - 50 * DAY)
    assert not backup._consistent(dict(good, seen=float("inf")), now, today, since=0)
    assert not backup._consistent(dict(good, seen=float("nan")), now, today, since=0)
    assert not backup._consistent(good, now, today, since=now - 10 * DAY)   # seen before the ledger began
    assert not backup._consistent(dict(good, days=300), now, today, since=0)  # more counts than days
