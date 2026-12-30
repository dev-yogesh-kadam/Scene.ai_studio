"""Dated copies of the database and of config.json (encrypted with the secret key, see vault.py): one of each per day,
made in the background about a minute after the app starts (never before its first page: Task 43) and once a day after
that. A database that is lost or overwritten then costs a day of work at most. The finished pictures, videos and sounds
and the kit's uploads are copied too, into files/ in the same folder: only what is new or changed each time, each new
copy compared with its original (size and SHA-256), and 200 older ones read again each week. A file deleted in the
studio (with its project, say) keeps its copy there for 30 days after it was deleted; then the daily schedule deletes
that copy, when no database names it (sizes, the owner's choice of 29 Dec). How large files/ grows is counted once a
day in the background (sizes). The secret key itself is never in the backup folder: keep a copy of it
somewhere else (docs/restore.md)."""

import asyncio
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import time
from datetime import date, datetime
from pathlib import Path

from . import vault

# The daily copies, and nothing else: a go-live copy (scene_before_<name>_<stamp>.dump, LIVE-DEPLOY.md) sits in the
# same folder and must never be listed, checked, restored or pruned as one of them (Task 43 review).
DAILY = re.compile(r"^scene_\d{4}-\d{2}-\d{2}\.(dump|db)$")
DAILY_COUNTS = re.compile(r"^scene_\d{4}-\d{2}-\d{2}\.counts\.json$")
DAILY_CONFIG = re.compile(r"^config_\d{4}-\d{2}-\d{2}\.json\.enc$")
PLAIN_CONFIG = re.compile(r"^config_\d{4}-\d{2}-\d{2}\.json$")
GO_LIVE = re.compile(r"^scene_before_.+\.dump$")


def _matching(folder, pattern):
    """The files of `folder` whose names match `pattern`, oldest date first (the names sort by their date)."""
    try:
        return sorted((f for f in Path(folder).iterdir() if f.is_file() and pattern.match(f.name)), key=lambda f: f.name)
    except OSError:
        return []


def daily_copies(folder, suffix=".dump"):
    """The daily database copies (scene_<YYYY-MM-DD>.dump), oldest first. Never a go-live copy."""
    return [f for f in _matching(folder, DAILY) if f.suffix == suffix]


def go_live_copies(folder):
    """The copies taken before each go-live (scene_before_*.dump), in the folder and in its deploy/ subfolder: listed
    for the console, never pruned, checked or restored by Studio. [{name, where, bytes, made}], newest first."""
    found = []
    for where in (Path(folder), Path(folder) / "deploy"):
        for f in _matching(where, GO_LIVE):
            info = f.stat()
            found.append({"name": f.name, "where": "deploy" if where.name == "deploy" and where != Path(folder) else "",
                          "bytes": info.st_size, "made": info.st_mtime})
    return sorted(found, key=lambda c: c["made"], reverse=True)


def make(db, folder, config_file="", keep=14):
    """Write today's copies, in place of earlier ones from today, and delete those older than the newest `keep` days."""
    folder = _claim(db, folder)
    day = date.today().isoformat()
    target = folder / "scene_{}{}".format(day, db.suffix)
    partial = folder / "scene.partial"   # a copy that was cut short never stands in for a whole one
    partial.unlink(missing_ok=True)
    counts = db.backup(partial)   # what the restore test checks the copy against: counted in the copy's own snapshot
    partial.replace(target)
    counted = target.with_name(target.stem + ".counts.json")
    _write_whole(counted, json.dumps(counts).encode("utf-8"))
    config_copy = folder / "config_{}.json.enc".format(day)
    if config_file and Path(config_file).is_file():   # it holds keys and passwords: its copy is encrypted (vault.py)
        _write_whole(config_copy, vault.seal_bytes(Path(config_file).read_bytes()))
    for plain in _matching(folder, PLAIN_CONFIG):   # the plain copies made before copies were encrypted
        plain.unlink()
    # Only daily copies are pruned, the oldest beyond `keep` days; a file that does not match DAILY_* is never deleted,
    # and neither are the copies just made, whatever dates the others carry.
    made = {target.name, counted.name, config_copy.name}
    for found in (daily_copies(folder, db.suffix), _matching(folder, DAILY_COUNTS), _matching(folder, DAILY_CONFIG)):
        for old in found[:-keep] if keep > 0 else []:
            if old.name not in made:
                old.unlink()
    return target


def _write_whole(path, data):
    """Write through "<name>.partial" and put it in place: a write cut short never stands in for a whole file."""
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(data)
    partial.replace(path)


def check(db, folder):
    """Whether the newest copy of the database can be read back: pg_restore reads it through and counts its tables of
    data. The finding is kept in the `backup_check` setting: {when, copy, ok, detail}."""
    copies = daily_copies(folder, db.suffix)
    found = {"when": time.time(), "copy": copies[-1].name if copies else "", "ok": False}
    if not copies:
        found["detail"] = "There is no copy yet."
    else:
        from .db import pg_tool
        try:
            listed = subprocess.run([pg_tool("pg_restore"), "--list", str(copies[-1])], capture_output=True, text=True, timeout=120)
            tables = sum(1 for line in listed.stdout.splitlines() if " TABLE DATA " in line)
            found["ok"] = listed.returncode == 0 and tables > 0
            found["detail"] = "pg_restore reads it: {} tables of data.".format(tables) if found["ok"] else "pg_restore can't read it: " + listed.stderr[:200]
        except (OSError, subprocess.SubprocessError, RuntimeError) as error:
            # the program is missing or did not run: the copy is not known to be bad, only not checked (ok None)
            found["ok"] = None
            found["detail"] = "Can't check: pg_restore could not be run: {}".format(error)
    db.set_setting("backup_check", json.dumps(found))
    return found


def row_counts(db):
    """{table: rows} of every table, every user's."""
    from .db import as_everyone
    with as_everyone():
        tables = [r["tablename"] for r in db.all("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")]
        return {t: db.one('SELECT COUNT(*) AS n FROM "{}"'.format(t))["n"] for t in tables}


RESTORE_EVERY = 7 * 86400


def restore_test(db, folder, url):
    """Put the newest copy back into a scratch database made with `url`'s account (it may CREATE DATABASE), count its
    rows against the counts taken with the copy, and drop it again. Kept in the `restore_test` setting:
    {when, copy, ok, detail, tables, differ}. Sync: run on a thread."""
    import secrets
    from urllib.parse import unquote, urlsplit, urlunsplit
    import psycopg
    from .db import pg_tool
    copies = daily_copies(folder, db.suffix)
    found = {"when": time.time(), "copy": copies[-1].name if copies else "", "ok": False, "tables": 0, "differ": {}}
    if not copies:
        found["detail"] = "There is no copy to restore yet."
        db.set_setting("restore_test", json.dumps(found))
        return found
    name = "scene_restore_" + secrets.token_hex(4)
    parts = urlsplit(url)
    scratch = urlunsplit((parts.scheme, parts.netloc, "/" + name, parts.query, ""))
    try:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute('CREATE DATABASE "{}"'.format(name))
        env = dict(os.environ, PGPASSWORD=unquote(parts.password or ""), PGOPTIONS="-c app.user_id=all")
        address = urlunsplit((parts.scheme, "{}@{}:{}".format(parts.username, parts.hostname, parts.port or 5432),
                              "/" + name, parts.query, ""))
        restored = subprocess.run([pg_tool("pg_restore"), "--no-owner", "--no-privileges", "--exit-on-error",
                                   "--dbname", address, str(copies[-1])], env=env, capture_output=True, text=True, timeout=1800)
        if restored.returncode != 0:
            found["detail"] = "pg_restore failed: " + restored.stderr[-300:]
        else:
            with psycopg.connect(scratch, autocommit=True) as conn:
                conn.execute("SELECT set_config('app.user_id', 'all', false)")
                tables = [r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
                got = {t: conn.execute('SELECT COUNT(*) FROM "{}"'.format(t)).fetchone()[0] for t in tables}
                named = named_files(_conn_fetch(conn))
            sidecar = copies[-1].with_name(copies[-1].stem + ".counts.json")
            expected = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.is_file() else {}
            found["tables"] = len(got)
            found["differ"] = {t: [expected.get(t), got.get(t)] for t in set(expected) | set(got)
                               if expected and expected.get(t) != got.get(t)}
            found["ok"] = bool(got.get("users")) and not found["differ"]
            found["files"] = files_in_copy(named, Path(folder) / "files", (last_files_copy(db) or {}).get("when") or 0)
            if found["ok"]:
                found["detail"] = "Database whole. {} {} tables and {:,} rows, every count as when the copy was made.".format(
                    found["files"]["detail"], len(got), sum(got.values()))
            elif found["differ"]:
                found["detail"] = "Restored, but {} tables have other counts than when the copy was made: {}. {}".format(
                    len(found["differ"]), ", ".join(sorted(found["differ"]))[:200], found["files"]["detail"])
            else:
                found["detail"] = "Restored, but it has no accounts."
    except (OSError, subprocess.SubprocessError, psycopg.Error) as error:
        found["detail"] = "The restore test could not run: {}".format(str(error).splitlines()[0] if str(error) else error)
    finally:
        try:
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute('DROP DATABASE IF EXISTS "{}" WITH (FORCE)'.format(name))
        except psycopg.Error:
            pass
    _carry(db, found)
    db.set_setting("restore_test", json.dumps(found))
    return found


def _carry(db, found):
    """Since when the restore test works or fails: `last_ok`, when it last passed; `failing_since`, the first failure
    after that (what restore_overdue reads)."""
    before = last_restore_test(db) or {}
    found["last_ok"] = found["when"] if found["ok"] else before.get("last_ok")
    if found["ok"]:
        found["failing_since"] = None
    else:
        found["failing_since"] = (before.get("failing_since") or before.get("when")) if before and not before.get("ok") else found["when"]


RESTORE_OVERDUE = 14 * 86400


def restore_overdue(result, now=None):
    """Whether the restore test has not worked for 14 days: it last passed that long ago, or, never passed, it has failed
    that long."""
    if not result:
        return False
    now = now or time.time()
    since = result.get("last_ok") or result.get("failing_since") or result.get("when")
    return bool(since) and now - since >= RESTORE_OVERDUE


FILE_TABLES = {"generations": ("user_id", "filename", "created"), "users": ("id", "email"),
               "assets": ("user_id", "filename", "created"), "uploads": ("name", "created"), "settings": ("key", "value"),
               "projects": ("id",)}


def _conn_fetch(conn):
    """fetch(table) for a psycopg connection: [{column: value}] of FILE_TABLES' columns, times as seconds."""
    def fetch(table):
        columns = FILE_TABLES[table]
        shown = ", ".join("EXTRACT(EPOCH FROM {0}) AS {0}".format(c) if c == "created" else c for c in columns)
        try:
            return [dict(zip(columns, row)) for row in conn.execute("SELECT {} FROM {}".format(shown, table)).fetchall()]
        except Exception:   # an older copy without it (autocommit: the next query is not affected)
            return []
    return fetch


def _db_fetch(db):
    """fetch(table) for the studio's own database, every user's rows."""
    from .db import as_everyone

    def fetch(table):
        with as_everyone():
            return db.all("SELECT {} FROM {}".format(", ".join(FILE_TABLES[table]), table))
    return fetch


def named_files(fetch):
    """[(path inside files/, when its item was made)] of every file a database names (`fetch`: _conn_fetch,
    _db_fetch or copy_fetch): the library's items, the kit's assets, the reference files people added, the Home
    page's showcase and the site media. A table or setting an older copy does not have is skipped."""
    from .outputs import folder_name
    from .references import UPLOAD_NAME
    found = []

    def seconds(value):
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0
    emails = {str(u["id"]): u["email"] for u in fetch("users")}
    for g in fetch("generations"):
        if g.get("filename") and str(g.get("user_id")) in emails:
            found.append(("outputs/{}/{}".format(folder_name(emails[str(g["user_id"])]), g["filename"]), seconds(g.get("created"))))
    for a in fetch("assets"):
        if a.get("filename"):
            found.append(("assets/{}/{}".format(a["user_id"], a["filename"]), seconds(a.get("created"))))
    for u in fetch("uploads"):
        if UPLOAD_NAME.match(u.get("name") or ""):
            found.append(("references/" + u["name"], seconds(u.get("created"))))
    settings = {r["key"]: r["value"] for r in fetch("settings") if r.get("key") in ("showcase", "site_media")}
    try:
        for item in json.loads(settings.get("showcase") or "{}").get("items") or []:
            if isinstance(item, dict) and item.get("key"):
                found.append(("showcase/{}{}".format(item["key"], item.get("ext") or ""), seconds(item.get("added"))))
    except (ValueError, AttributeError, TypeError):
        pass
    try:
        for items in (json.loads(settings.get("site_media") or "{}").get("places") or {}).values():
            for item in items if isinstance(items, list) else []:
                if isinstance(item, dict) and item.get("key"):
                    names = [item["key"] + ".mp4", item["key"] + "-poster.webp"] if item.get("kind") == "video" else [item["key"] + ".webp"]
                    found += [("site_media/" + n, seconds(item.get("added"))) for n in names]
    except (ValueError, AttributeError, TypeError):
        pass
    return found


def files_in_copy(named, files, since):
    """How many of the `named` files [(path, made)] are in the backup's files/ folder. A file whose item was made after
    the last copy of the files (`since`) is not a fault: the next copy takes it. {named, in_copy, newer, missing,
    missing_count, detail}."""
    named = dict(sorted(named))   # a path named twice counts once
    newer = {p for p, made in named.items() if since and made > since}
    counted = [p for p in named if p not in newer]
    missing = [p for p in counted if not (Path(files) / p).is_file()]
    detail = "{:,} of {:,} files are in the copy.".format(len(counted) - len(missing), len(counted))
    if missing:
        detail += " Missing: " + ", ".join(missing[:5]) + (" and {:,} more".format(len(missing) - 5) if len(missing) > 5 else "") + "."
    if newer:
        detail += " {:,} newer than the last copy of the files: the next one takes them.".format(len(newer))
    return {"named": len(counted), "in_copy": len(counted) - len(missing), "newer": len(newer), "missing": missing[:200],
            "missing_count": len(missing), "detail": detail}


def last_restore_test(db):
    try:
        return json.loads(db.setting("restore_test", "") or "null")
    except ValueError:
        return None


def last_check(db):
    try:
        return json.loads(db.setting("backup_check", "") or "null")
    except ValueError:
        return None


def _claim(db, folder):
    """The folder remembers which database it holds copies of. A second copy of the app (a test run) that was given the
    same folder is refused, so it cannot put its own database or files in place of the real one's copies."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    owner = folder / "database.txt"
    if owner.is_file() and owner.read_text(encoding="utf-8").strip() != str(db.path):
        raise RuntimeError("it holds the copies of another database, {}".format(owner.read_text(encoding="utf-8").strip()))
    owner.write_text(str(db.path), encoding="utf-8")
    return folder


def _setting(db, key):
    try:
        return json.loads(db.setting(key, "") or "null")
    except (ValueError, TypeError):
        return None


def _keep_setting(db, key, value):
    """Kept in a setting; a database that does not answer loses this note, never the copy."""
    try:
        db.set_setting(key, json.dumps(value))
    except Exception as error:
        print("The backup's note {} could not be kept: {}".format(key, error))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _same(a, b):
    """Whether two files hold the same bytes: the size, then SHA-256."""
    return Path(a).stat().st_size == Path(b).stat().st_size and sha256(a) == sha256(b)


def copy_files(db, folder, sources, keep=14, now=None, report=None):
    """Copy each source folder ({"outputs": path, ...}) into files/<name>/ of the backup folder: the files that are not
    there yet or whose size or time has changed (the studio writes a file once and does not change it in place). Each
    new copy is compared with its original, size and SHA-256, before it takes its place; one that differs is tried once
    more, then left out and named in `report["failed"]`. Posters and keyframes are not copied: they are made again from
    the file. A copy that a changed original replaces is kept beside it as "<name>.before-<date>" (a damaged original
    never takes a good copy's place alone; the console warns). Returns how many files were copied.

    Nothing is deleted from the copy here: `keep` and `now` are not used, on purpose. The one deletion is sizes(prune=True),
    run by the daily schedule: copies of files deleted in Studio more than 30 days ago that nothing names (the owner's
    choice of 29 Dec, Task 43)."""
    files = _claim(db, folder) / "files"
    copied = 0
    failed, before = [], []
    day = date.today().isoformat()
    for name, source in sources.items():
        source = Path(source)
        if not source.is_dir():
            continue
        for path in source.rglob("*"):
            if not path.is_file() or ".posters" in path.parts:
                continue
            target = files / name / path.relative_to(source)
            info = path.stat()
            if target.is_file():
                there = target.stat()
                if there.st_size == info.st_size and int(there.st_mtime) == int(info.st_mtime):
                    continue
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(target.name + ".partial")   # a copy cut short never stands in for a whole one
            for _ in range(2):
                shutil.copy2(path, partial)
                if _same(path, partial):
                    break
            else:   # differs twice: the original is being written, or a disk fails; the old copy stays as it is
                partial.unlink(missing_ok=True)
                failed.append(str(Path(name) / path.relative_to(source)).replace("\\", "/"))
                continue
            if target.is_file():   # the original changed after it was copied (or was damaged): the earlier copy is kept
                kept = target.with_name("{}.before-{}".format(target.name, day))
                n = 1
                while kept.exists():
                    n += 1
                    kept = target.with_name("{}.before-{}-{}".format(target.name, day, n))
                target.replace(kept)
                before.append(str(Path(name) / path.relative_to(source)).replace("\\", "/"))
            partial.replace(target)
            copied += 1
    if report is not None:
        report["failed"] = failed
        report["before"] = before
    return copied


def newest(folder):
    """When the last daily copy of the database was made, or None if there is none (a go-live copy does not count)."""
    return max((f.stat().st_mtime for f in _matching(folder, DAILY)), default=None)


KEEP_NOTES = 60   # the newest notes of the copies kept in `backup_copies` (two months of daily ones)


def record_copy(db, note):
    """Each database copy's note, newest first, in the `backup_copies` setting: {when, copy, seconds, bytes, ok, detail}."""
    notes = [note] + [n for n in (_setting(db, "backup_copies") or []) if isinstance(n, dict)]
    _keep_setting(db, "backup_copies", notes[:KEEP_NOTES])


def copies_made(db):
    return [n for n in (_setting(db, "backup_copies") or []) if isinstance(n, dict)]


def make_noted(db, folder, config_file="", keep=14):
    """make, with its note kept (how long it took, its size, whether it worked) and the new copy read back (check).
    Raises what make raised."""
    started = time.time()
    try:
        target = make(db, folder, config_file, keep)
    except Exception as error:
        record_copy(db, {"when": started, "copy": "", "seconds": round(time.time() - started, 1), "bytes": 0, "ok": False,
                         "detail": str(error)[:300]})
        raise
    record_copy(db, {"when": started, "copy": target.name, "seconds": round(time.time() - started, 1),
                     "bytes": target.stat().st_size, "ok": True, "detail": ""})
    try:   # read back at once: an unreadable copy is made again at the schedule's next look (Schedule.database_due)
        check(db, folder)
    except Exception as error:
        print("The new backup could not be read back: {}".format(error))
    return target


def attempt(db, folder, config_file="", keep=14):
    """A backup that fails (a disk that is full or unplugged) must not stop the app: say so and carry on."""
    try:
        return make_noted(db, folder, config_file, keep)
    except Exception as error:
        print("The backup to {} failed: {}".format(folder, error))
        return None


def last_files_copy(db):
    """The last copy of the files: {when, seconds, copied, failed, ok, detail} (the `backup_files_copy` setting)."""
    return _setting(db, "backup_files_copy")


def copy_files_noted(db, folder, sources, keep=14):
    """copy_files, with its note kept in `backup_files_copy`. Raises what copy_files raised."""
    started, report = time.time(), {}
    try:
        copied = copy_files(db, folder, sources, keep, report=report)
    except Exception as error:
        _keep_setting(db, "backup_files_copy", dict(last_files_copy(db) or {}, failed_at=started, error=str(error)[:300]))
        raise
    _keep_setting(db, "backup_files_copy", {"when": started, "seconds": round(time.time() - started, 1), "copied": copied,
                                            "failed": report.get("failed", [])[:200], "failed_count": len(report.get("failed", [])),
                                            "before": report.get("before", [])[:200], "before_count": len(report.get("before", [])),
                                            "ok": not report.get("failed")})
    return copied


def attempt_files(db, folder, sources, keep=14):
    try:
        return copy_files_noted(db, folder, sources, keep)
    except Exception as error:
        print("The copy of the files to {} failed: {}".format(folder, error))
        return None


# ---------------------------------------------------------------- older copies read again, once a week

VERIFY_EVERY = 7 * 86400
VERIFY_SAMPLE = 200


def verify_files(db, folder, sources, sample=VERIFY_SAMPLE, pick=None):
    """Read `sample` random older copies in files/ and compare them, SHA-256, with their originals: only those whose
    original is still there with the same size and time (what copy_files takes for the same file). A pair that differs
    is kept both ways: the copy stays as it is, never overwritten, and the original's bytes are put beside it as
    "<name>.original-<date>", since which one is damaged is not known. Kept in `backup_files_verify`:
    {when, compared, differ: [{path, kept}], ok}."""
    files = Path(folder) / "files"
    pairs = []
    for name, source in (sources or {}).items():
        base = files / name
        if not base.is_dir():
            continue
        for copy in base.rglob("*"):
            if not copy.is_file() or copy.name.endswith(".partial") or ".original-" in copy.name or ".before-" in copy.name:
                continue
            original = Path(source) / copy.relative_to(base)
            try:
                a, b = copy.stat(), original.stat()
            except OSError:
                continue   # deleted in the studio: nothing to compare with
            if a.st_size == b.st_size and int(a.st_mtime) == int(b.st_mtime):
                pairs.append((copy, original, str(Path(name) / copy.relative_to(base)).replace("\\", "/")))
    chosen = (pick or random.sample)(pairs, min(sample, len(pairs)))
    differ = []
    for copy, original, shown in chosen:
        try:
            if sha256(copy) == sha256(original):
                continue
        except OSError as error:
            differ.append({"path": shown, "kept": "", "detail": "could not be read: {}".format(error)})
            continue
        kept = sorted(p for p in copy.parent.iterdir() if p.name.startswith(copy.name + ".original-"))
        if kept:   # found on an earlier week: kept once, not again each week
            differ.append({"path": shown, "kept": kept[-1].name})
            continue
        beside = copy.with_name("{}.original-{}".format(copy.name, date.today().isoformat()))
        partial = beside.with_name(beside.name + ".partial")
        shutil.copy2(original, partial)
        partial.replace(beside)
        differ.append({"path": shown, "kept": beside.name})
    found = {"when": time.time(), "compared": len(chosen), "differ": differ, "ok": not differ}
    _keep_setting(db, "backup_files_verify", found)
    return found


def last_verify(db):
    return _setting(db, "backup_files_verify")


# ---------------------------------------------------------------- how large it grows, counted once a day

GONE_LEDGER = "files-gone.json"   # in the backup folder: when each copied file was first seen gone from the studio
GONE_AFTER = 30 * 86400   # the owner's choice (29 Dec): a copy of a file deleted in Studio is kept 30 days, then it may go
MONTH = 30 * 86400


def months_left(free, added_30_days):
    """About how many months the free space lasts at the last 30 days' rate; None when nothing was added."""
    return round(free / added_30_days, 1) if added_30_days > 0 else None


def space_low(free, added_30_days):
    """Whether the backup disk has less free space than two weeks of growth at the last 30 days' rate."""
    return added_30_days > 0 and free < added_30_days * 14 / 30


def _unescape(field):
    """One field of COPY's text format: a backslash and N is NULL; backslash escapes as PostgreSQL writes them."""
    if field == "\\N":
        return None
    if "\\" not in field:
        return field
    out, i = [], 0
    simple = {"t": "\t", "n": "\n", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "\\": "\\"}
    while i < len(field):
        c = field[i]
        if c == "\\" and i + 1 < len(field):
            nxt = field[i + 1]
            if nxt in simple:
                out.append(simple[nxt])
                i += 2
                continue
            if nxt in "01234567":
                j = i + 1
                while j < len(field) and j < i + 4 and field[j] in "01234567":
                    j += 1
                out.append(chr(int(field[i + 1:j], 8)))
                i = j
                continue
            out.append(nxt)
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


# Tables whose words may name a file in other ways than FILE_TABLES do (a run's state, the canvases' boards, NeuralCore's
# memory, the agent's plans, project assets' links, jobs' and items' settings, the chats): a copy whose file name
# appears anywhere in them is kept. Listed in docs/tasks/2026-12-25/43-notes.md.
MENTION_TABLES = ("run_state", "boards", "user_memory", "agent_plans", "assets", "generations", "jobs", "conversations",
                  "conversation_messages", "agent_turns", "director_runs", "bug_reports", "review_versions", "settings",
                  "projects")


def copy_fetch(dump):
    """fetch(table) over a database copy (pg_restore's data, read as text, nothing restored), with fetch.text: the
    casefolded words of MENTION_TABLES. Raises when pg_restore can't read it."""
    from .db import pg_tool
    args = [pg_tool("pg_restore"), "--data-only", "--file", "-"]
    for table in sorted(set(FILE_TABLES) | set(MENTION_TABLES)):
        args += ["--table", table]
    listed = subprocess.run(args + [str(dump)], capture_output=True, timeout=1800)
    if listed.returncode != 0:
        raise RuntimeError("pg_restore can't read {}: {}".format(Path(dump).name, listed.stderr.decode("utf-8", "replace")[:200]))
    tables, current, columns, words = {}, None, [], []
    for line in listed.stdout.decode("utf-8", "replace").replace("\r\n", "\n").split("\n"):   # CRLF on Windows
        if current is None:
            if line.startswith("COPY ") and line.endswith("FROM stdin;"):
                name = line[5:line.index(" (")].split(".")[-1].strip('"')
                columns = [c.strip().strip('"') for c in line[line.index("(") + 1:line.rindex(")")].split(",")]
                current = tables.setdefault(name, []) if name in FILE_TABLES else []
                mention = name in MENTION_TABLES
            continue
        if line == "\\.":
            current = None
            continue
        if mention:
            words.append(line)
        current.append(dict(zip(columns, (_unescape(f) for f in line.split("\t")))))

    def fetch(table):
        wanted = FILE_TABLES[table]
        return [{c: row.get(c) for c in wanted if c != "created"} for row in tables.get(table, [])]
    fetch.text = "\n".join(words).casefold()
    return fetch


def _live_text(db):
    """The casefolded words of MENTION_TABLES in the studio's own database. Raises when one can't be read."""
    from .db import as_everyone
    with as_everyone():
        there = {r["tablename"] for r in db.all("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
        return "\n".join(r["j"] for t in MENTION_TABLES if t in there
                         for r in db.all('SELECT row_to_json(t)::text AS j FROM "{}" t'.format(t))).casefold()


def _protected(path, names, projects, text=""):
    """Whether a copy must stay whatever its age: a database (the studio's own, or any kept daily copy) names it, or
    its file name appears in their words (MENTION_TABLES), or it is a motion project's file whose module (project) is
    still there, or a motion file outside any module. Compared casefolded (Windows paths)."""
    path = path.casefold()
    if path in names:
        return True
    base = path.rsplit("/", 1)[-1]
    if base and base in text:
        return True
    parts = path.split("/")
    if parts[0] == "motion":
        return len(parts) < 4 or not (parts[1].isdigit() and parts[2].isdigit()) or parts[2] in projects
    return False


def _still_named(db, folder):
    """(paths, project ids, words) the studio's database and EVERY kept daily database copy name, casefolded. Raises
    when any of them can't be read: then nothing is cleared."""
    copies = daily_copies(folder, db.suffix)
    if not copies:
        raise RuntimeError("there is no database copy to check against")
    sources = [_db_fetch(db)] + [copy_fetch(c) for c in copies]
    names = {p.casefold() for fetch in sources for p, _ in named_files(fetch)}
    projects = {str(r["id"]) for fetch in sources for r in fetch("projects")}
    text = "\n".join([_live_text(db)] + [f.text for f in sources[1:]])
    return names, projects, text


GONE_DAYS = 30            # ... and seen gone on at least this many separate daily counts (both are needed)
MASS_GONE = 200           # more copies than this losing their original in one count: no clock starts (a disk, a move)
MASS_SHARE = 0.05         # ... or more than this share of the copies, when that is over MASS_FLOOR files
MASS_FLOOR = 20


def _consistent(entry, now, today, since=0):
    """Whether a ledger entry's times can be believed: finite numbers, none in the future, none before the ledger
    began (`since`), and no more daily counts than the days since it was first seen allow."""
    try:
        seen = float(entry.get("seen"))
        counted = float(entry.get("counted") or 0)
        days = int(entry.get("days") or 0)
    except (TypeError, ValueError, OverflowError):
        return False
    if not (math.isfinite(seen) and math.isfinite(counted)) or seen <= float(since or 0) - 1:
        return False
    return (seen <= now + 60 and counted <= now + 60 and 0 <= days <= (now - seen) // 86400 + 2
            and str(entry.get("last_day") or "") <= today)


def sizes(db, folder, sources, now=None, prune=False):
    """How large the backup is and grows, counted from the folder (never while a page loads: once a day, by the
    schedule). Kept in `backup_sizes`: {when, database_bytes, database_copies, files_bytes, files_count, added_30_days,
    free, total, months_left, space_low, gone_*, unknown_*, old_*, due_*, freed_*, prune_error, mass_gone, gone_since}.

    "Gone": a copy whose original is no longer in the studio (deleted there, or moved). Its deletion is dated by when
    it was first seen gone (the ledger GONE_LEDGER), known only for files seen gone after the ledger's first count:
    those already gone then, and any entry whose times can't be believed, are "unknown" and kept for good. "Old":
    seen gone for 30 days AND on 30 separate daily counts. "Due": old ones that nothing names (the studio's database,
    every kept daily copy, their words, a live motion module): what deleting them frees. A copy found named starts its
    clock again. A source folder that is not there or is empty marks nothing gone; more than MASS_GONE (or MASS_SHARE)
    copies newly gone in one count start no clock either (mass_gone, a warning).

    With `prune` (the daily schedule only), a due copy that an earlier day's count already showed as due is deleted,
    and each one is written with its size to deleted-files-<date>.txt in the backup folder. Nothing else is ever
    deleted, and nothing at all when the names can't be read (prune_error)."""
    now = now or time.time()
    today = datetime.fromtimestamp(now).date().isoformat()
    folder = Path(folder)
    files = folder / "files"
    folder.mkdir(parents=True, exist_ok=True)
    ledger_path = folder / GONE_LEDGER
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ledger = {}
    first_count = not ledger.get("last")
    seen = {k.casefold(): v for k, v in (ledger.get("files") or {}).items()} if isinstance(ledger.get("files"), dict) else {}
    started = ledger.get("since") or now
    found = {"when": now, "files_bytes": 0, "files_count": 0, "added_30_days": 0, "gone_since": started, "mass_gone": 0}
    for part in ("gone", "unknown", "old", "due", "freed"):
        found[part + "_bytes"] = found[part + "_count"] = 0
    found["prune_error"] = ""
    gone_now, new, old = {}, [], []
    sources = {k: Path(v) for k, v in (sources or {}).items()}
    # a folder not there (a disk unplugged) or empty (not mounted) marks nothing gone
    sources = {k: v for k, v in sources.items() if v.is_dir() and next(v.rglob("*"), None) is not None}
    for root, _, names in os.walk(files):
        for name in names:
            path = Path(root) / name
            try:
                info = path.stat()
            except OSError:
                continue
            found["files_bytes"] += info.st_size
            found["files_count"] += 1
            if info.st_mtime >= now - MONTH:
                found["added_30_days"] += info.st_size
            inside = path.relative_to(files)
            kind = inside.parts[0] if inside.parts else ""
            if kind not in sources or name.endswith(".partial") or ".original-" in name or ".before-" in name \
                    or (sources[kind] / Path(*inside.parts[1:])).exists():
                continue
            key = inside.as_posix()
            entry = seen.get(key.casefold())
            if not isinstance(entry, dict):   # first seen gone now; known only after the ledger's first count
                entry = {"seen": now, "known": not first_count, "days": 0, "last_day": ""}
                new.append(key)
            elif entry.get("known") and not _consistent(entry, now, today, started):
                entry = dict(entry, known=False)   # times that can't be believed: kept for good
            if entry.get("last_day") != today:   # one more separate daily count
                entry["days"] = int(entry.get("days") or 0) + 1
                entry["last_day"] = today
            gone_now[key] = entry
            found["gone_bytes"] += info.st_size
            found["gone_count"] += 1
            if not entry.get("known"):
                found["unknown_bytes"] += info.st_size
                found["unknown_count"] += 1
            elif now - float(entry["seen"]) >= GONE_AFTER and entry["days"] >= GONE_DAYS:
                found["old_bytes"] += info.st_size
                found["old_count"] += 1
                old.append((key, path, info.st_size))
    if not first_count and (len(new) > MASS_GONE or (len(new) > MASS_FLOOR and len(new) > MASS_SHARE * found["files_count"])):
        found["mass_gone"] = len(new)   # no clock starts for them: they are looked at again at the next count
        for key in new:
            gone_now.pop(key, None)
    if old:
        try:
            names, projects, text = _still_named(db, folder)
        except Exception as error:   # nothing is deleted, nor counted as due, without every list of names
            found["prune_error"] = str(error)[:300]
            names = None
        deleted = []
        for key, path, size in old if names is not None else []:
            if _protected(key, names, projects, text):   # named: its clock starts again
                gone_now[key].update(seen=now, days=1, last_day=today)
                gone_now[key].pop("counted", None)
                continue
            counted = gone_now[key].get("counted")
            if prune and counted and datetime.fromtimestamp(counted).date().isoformat() < today:
                try:
                    path.unlink()
                except OSError as error:
                    print("The old backup copy {} could not be deleted: {}".format(key, error))
                    continue
                deleted.append((key, size))
                gone_now.pop(key)
                found["freed_bytes"] += size
                found["freed_count"] += 1
                continue
            gone_now[key].setdefault("counted", now)   # shown as due first; deleted on a later day
            found["due_bytes"] += size
            found["due_count"] += 1
        if deleted:
            with open(folder / "deleted-files-{}.txt".format(today), "a", encoding="utf-8") as log:
                for key, size in deleted:
                    log.write("{}\t{}\tfiles/{}\n".format(datetime.fromtimestamp(now).isoformat(timespec="seconds"), size, key))
            found["files_bytes"] -= found["freed_bytes"]
            found["files_count"] -= found["freed_count"]
    try:
        partial = ledger_path.with_name(ledger_path.name + ".partial")
        partial.write_text(json.dumps({"since": started, "last": now, "files": gone_now}), encoding="utf-8")
        partial.replace(ledger_path)
    except OSError as error:
        print("The backup's ledger of deleted files could not be written: {}".format(error))
    dumps = daily_copies(folder, getattr(db, "suffix", ".dump"))
    found["database_bytes"] = sum(f.stat().st_size for f in dumps)
    found["database_copies"] = len(dumps)
    disk = shutil.disk_usage(folder)
    found.update(free=disk.free, total=disk.total, months_left=months_left(disk.free, found["added_30_days"]),
                 space_low=space_low(disk.free, found["added_30_days"]))
    _keep_setting(db, "backup_sizes", found)
    return found


def last_sizes(db):
    return _setting(db, "backup_sizes")


def warnings(db, settings, now=None):
    """The backup's warnings for the console, from what is kept (nothing is counted here): [{key, level, text}]."""
    now = now or time.time()
    found = []
    if settings.backup_keep <= 0:
        return found
    tested = last_restore_test(db)
    if not settings.restore_test_url:
        found.append({"key": "restore_off", "level": "warning",
                      "text": "Restore test is off: no copy has been proven to restore. docs/restore.md says how to switch it on."})
    elif restore_overdue(tested, now):
        found.append({"key": "restore_overdue", "level": "warning",
                      "text": "The restore test has not worked for 14 days: {}".format((tested or {}).get("detail", ""))})
    if tested and (tested.get("files") or {}).get("missing_count"):
        found.append({"key": "restore_files", "level": "warning",
                      "text": "The restore test found {:,} files the database names that are not in the copy.".format(
                          tested["files"]["missing_count"])})
    checked_copy = last_check(db)
    if checked_copy and checked_copy.get("ok") is None and checked_copy.get("copy"):
        found.append({"key": "backup_unchecked", "level": "warning", "text": "The newest copy can't be checked: {}".format(
            checked_copy.get("detail", ""))})
    counted = last_sizes(db)
    if counted and counted.get("space_low"):
        found.append({"key": "backup_space", "level": "warning",
                      "text": "The backup disk has {:.1f} GB free, less than two weeks of growth ({:.1f} GB a week at the last "
                              "30 days' rate).".format(counted["free"] / 1024 ** 3, counted["added_30_days"] * 7 / 30 / 1024 ** 3)})
    if counted and counted.get("mass_gone"):
        found.append({"key": "backup_mass_gone", "level": "warning",
                      "text": "{:,} copied files lost their originals in one count: no 30-day clock was started for them. Check "
                              "that Studio's folders are all there.".format(counted["mass_gone"])})
    if counted and counted.get("prune_error"):
        found.append({"key": "backup_prune", "level": "warning",
                      "text": "Old copies of files deleted in Studio were kept, not cleared: {}".format(counted["prune_error"])})
    checked = last_verify(db)
    if checked and checked.get("differ"):
        found.append({"key": "backup_differ", "level": "warning",
                      "text": "{} backup copies differ from their originals: both are kept ({}).".format(
                          len(checked["differ"]), ", ".join(d["path"] for d in checked["differ"][:3]))})
    copied = last_files_copy(db)
    if copied and copied.get("before_count"):
        found.append({"key": "backup_changed", "level": "warning",
                      "text": "{} files changed in Studio after they were copied (Studio writes a file once): the earlier copies "
                              "are kept beside them as .before-<date>: {}".format(copied["before_count"], ", ".join(copied["before"][:3]))})
    if copied and copied.get("failed_count"):
        found.append({"key": "backup_copy_failed", "level": "warning",
                      "text": "{} files did not copy whole (size or SHA-256 differed twice) and are tried again tomorrow: {}".format(
                          copied["failed_count"], ", ".join(copied["failed"][:3]))})
    return found


CHECK_EVERY = 3600   # seconds between looks at whether the day's copies are made
FIRST_WAIT = 60      # seconds after the start before the first look: people opening Studio go first
DAY = 86400


async def run_forever(db, folder, config_file="", keep=14, sources=None, database=True, restore_url="", retention_days=0,
                      first_wait=FIRST_WAIT):
    """The copies, in the background: the first look about a minute after the app starts (none is made before its
    first page), then every hour. See Schedule."""
    await Schedule(db, folder, config_file, keep, sources, database, restore_url, retention_days).run_forever(first_wait)


def readable(db, copy):
    """Whether a copy can stand: not empty, and not one the check read back and found broken after it was made."""
    try:
        info = Path(copy).stat()
    except OSError:
        return False
    if info.st_size == 0:
        return False
    checked = last_check(db)
    return not (checked and checked.get("copy") == Path(copy).name and checked.get("ok") is False
                and (checked.get("when") or 0) >= info.st_mtime)


class Schedule:
    """The daily copies, by the calendar: every CHECK_EVERY seconds it looks whether today's are made, and makes them
    when not. So a studio that runs for weeks makes its copy soon after midnight each day, one that was asleep (the PC
    suspended) or whose copy failed (the backup disk unplugged) makes it within the hour, and a restart on the same day
    does not make a second one, unless the newest copy is older than 24 hours or can't be read. The files' copies come
    with it; once a week the restore test (when `restore_url` is set) and the reading of 200 older file copies; once a
    day the sizes; the agent's old records archived once a month (when `retention_days`). Each part's failure is
    printed and tried again the next time: none stops the others or the schedule."""

    def __init__(self, db, folder, config_file="", keep=14, sources=None, database=True, restore_url="", retention_days=0):
        self.db, self.folder, self.config_file, self.keep = db, Path(folder), config_file, keep
        self.sources, self.database, self.restore_url, self.retention_days = sources, database, restore_url, retention_days
        self.files_day = None   # the day the files were last copied

    def copied_today(self, today):
        return (self.folder / "scene_{}{}".format(today, self.db.suffix)).is_file()

    def database_due(self, today, now=None):
        """Whether a database copy is to be made now: none today, or the newest is older than 24 hours or unreadable."""
        if not self.copied_today(today):
            return True
        copies = daily_copies(self.folder, self.db.suffix)
        newest_copy = copies[-1] if copies else None
        if newest_copy is None or not readable(self.db, newest_copy):
            return True
        return (now or time.time()) - newest_copy.stat().st_mtime > DAY

    async def tick(self, today=None):
        """One look: what is due is done. Returns the parts it did."""
        from . import retention
        today = today or date.today().isoformat()
        done = []
        if self.database and await asyncio.to_thread(self.database_due, today):
            if await asyncio.to_thread(attempt, self.db, self.folder, self.config_file, self.keep) is not None:
                done.append("database")
        if self.sources and self.files_day != today:
            if await asyncio.to_thread(attempt_files, self.db, self.folder, self.sources, self.keep) is not None:
                self.files_day = today
                done.append("files")
        try:
            last = (await asyncio.to_thread(last_restore_test, self.db) or {}).get("when") or 0
            if self.restore_url and time.time() - last >= RESTORE_EVERY:
                await asyncio.to_thread(restore_test, self.db, self.folder, self.restore_url)
                done.append("restore_test")
        except Exception as error:
            print("The restore test of the backups could not run: {}".format(error))
        if self.retention_days > 0:
            try:
                if await asyncio.to_thread(retention.due, self.db):
                    await asyncio.to_thread(retention.archive, self.db, self.folder, self.retention_days)
                    done.append("archive")
            except Exception as error:
                print("The agent's old records were not archived: {}".format(error))
        return done

    async def upkeep(self, today=None):
        """What is counted and read again in the background, apart from the copies: once a week 200 older file copies
        compared with their originals (verify_files), once a day the sizes. Returns the parts it did."""
        today = today or date.today().isoformat()
        done = []
        if not self.sources:
            return done
        try:
            last = (await asyncio.to_thread(last_verify, self.db) or {}).get("when") or 0
            if time.time() - last >= VERIFY_EVERY:
                await asyncio.to_thread(verify_files, self.db, self.folder, self.sources)
                done.append("verify")
        except Exception as error:
            print("The older copies of the files could not be read again: {}".format(error))
        try:
            counted = await asyncio.to_thread(last_sizes, self.db) or {}
            if datetime.fromtimestamp(counted.get("when") or 0).date().isoformat() != today:
                await asyncio.to_thread(sizes, self.db, self.folder, self.sources, None, True)
                done.append("sizes")
        except Exception as error:
            print("The backup's sizes could not be counted: {}".format(error))
        return done

    async def run_forever(self, first_wait=0):
        await asyncio.sleep(first_wait)   # the start and the first pages go first
        while True:
            try:
                await self.tick()
                await self.upkeep()
            except Exception as error:   # whatever it was, the next look comes
                print("The backup schedule's look failed: {}".format(error))
            await asyncio.sleep(CHECK_EVERY)
