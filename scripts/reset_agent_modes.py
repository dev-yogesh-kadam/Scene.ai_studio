"""Move every person to Pro, once (Task 17, docs/tasks/2026-12-25/14-agent-modes.md, section 4).

Each person's agent settings are a row of the settings table, agent_prefs.<user id> (preferences.py). This sets its
"model" to null (the studio's default: Pro, agent_model) and its "effort" to empty, and leaves everything else in it
(permission, explain, ...) and every other row (retry_once is a row of its own) as it is. A person with no row already
gets the default: nothing to change. A "mode" the mode button kept ("custom", ...) is taken out with them, and backed up
and restored with them.

It runs once, by hand, at GO LIVE, with the studio stopped. It is not part of starting the studio. --apply and --restore
refuse to run while something answers on the studio's port (port from config.json, 127.0.0.1; or --port): a running
studio keeps each person's settings in memory and could write the old ones back after this.

    python scripts/reset_agent_modes.py                        # dry run: who would change, nothing written
    python scripts/reset_agent_modes.py --apply                # back up the old values, then move everyone to Pro
    python scripts/reset_agent_modes.py --restore <file>       # put the old values back (only for who hasn't chosen since)

--apply first writes the old values to agent-modes-before-<time>.json in --backup-dir (E:\\SceneBackups unless given),
then changes the rows and records that it was done (the setting agent_modes_reset): a second --apply stops and says
so. --restore puts each person's old model and effort back when their row still holds the studio's default (model null,
no effort): a person who chose since keeps their choice, and a person no longer in users is skipped. The marker stays after a restore; to apply again, delete the
setting agent_modes_reset by hand.

The database is database_url from config.json (or SCENE_DATABASE_URL), or --url. It sees every person's row, as db.py
does for work that is no one request's (app.user_id = all)."""

import argparse
import json
import os
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from scene import db as scene_db  # noqa: E402
from scene.preferences import AGENT_KEY  # noqa: E402

MARKER = "agent_modes_reset"
BACKUP_DIR = r"E:\SceneBackups"
PREFIX = AGENT_KEY.format("")   # "agent_prefs."
LOCK = 1712250014   # the transaction-scoped advisory lock --apply and --restore hold: one at a time, the marker read under it
STUDIO_PORT = 8080


def _hold(db):
    """Wait for, then hold until the transaction ends, the script's own lock: a second --apply started at the same
    moment reads the marker only after the first one has written it."""
    db.one("SELECT pg_advisory_xact_lock(?) AS held", (LOCK,))


def studio_running(port, host="127.0.0.1", wait=0.5):
    """Whether something answers on the studio's port on this PC (the studio, unless another program took its port)."""
    try:
        with socket.create_connection((host, int(port)), timeout=wait):
            return True
    except OSError:
        return False


def _studio_port():
    try:
        from scene.config import load_settings
        return int(load_settings().port or STUDIO_PORT)
    except Exception:   # a config that can't be read: the studio's usual port
        return STUDIO_PORT


def _rows(db, lock=False):
    """{user id: the row's JSON as a dict} for every agent_prefs row; a row that is not a JSON object is left out."""
    found = {}
    for row in db.all("SELECT key, value FROM settings WHERE key LIKE ?{}".format(" FOR UPDATE" if lock else ""),
                      (PREFIX + "%",)):
        tail = row["key"][len(PREFIX):]
        if not row["key"].startswith(PREFIX) or not tail.isdigit():   # LIKE's "_" stands for any one character
            continue
        try:
            kept = json.loads(row["value"] or "{}")
        except ValueError:
            continue
        if isinstance(kept, dict):
            found[int(tail)] = kept
    return found


def _chose(kept):
    """Whether a row holds a choice of model, effort or mode (anything that is not the studio's default)."""
    return kept.get("model") is not None or bool(kept.get("effort")) or kept.get("mode") is not None


def _old(kept):
    """What the backup keeps of a row: model and effort, and the mode when one was set (the mode button's choice)."""
    return {"model": kept.get("model"), "effort": kept.get("effort"),
            **({"mode": kept["mode"]} if kept.get("mode") is not None else {})}


def _cleared(kept):
    """A row moved to Pro: no mode kept either (an old "custom" would keep the button on Custom)."""
    kept.pop("mode", None)
    return kept


def survey(db):
    """{"people", "rows", "change": {user id: {"model", "effort"}}}: who would be moved to Pro, with their old values."""
    with scene_db.as_everyone():
        people = int(db.one("SELECT COUNT(*) AS n FROM users")["n"])
        rows = _rows(db)
    change = {uid: _old(kept) for uid, kept in sorted(rows.items()) if _chose(kept)}
    return {"people": people, "rows": len(rows), "change": change}


def done(db):
    """The marker of an --apply already made ({"at", "backup", "moved"}), or None."""
    with scene_db.as_everyone():
        found = db.setting(MARKER)
    if not found:
        return None
    try:
        return json.loads(found)
    except ValueError:
        return {"at": found}


def apply(db, backup_dir=BACKUP_DIR, now=None):
    """Back up the old values, then move everyone to Pro, in one transaction (a backup that can't be written changes
    nothing). Returns {"moved", "backup"}. Raises RuntimeError when it was already done."""
    now = time.time() if now is None else now
    with scene_db.as_everyone(), db.transaction():
        _hold(db)   # before the marker is read: two at once can't both find it missing
        before = done(db)
        if before is not None:
            raise RuntimeError("Already done on {} (backup {}): nothing changed. Everyone keeps what they chose since."
                               .format(before.get("at", "?"), before.get("backup", "?")))
        rows = _rows(db, lock=True)
        change = {uid: kept for uid, kept in sorted(rows.items()) if _chose(kept)}
        folder = Path(backup_dir)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
        path = folder / "agent-modes-before-{}.json".format(stamp)
        n = 2
        while path.exists():
            path, n = folder / "agent-modes-before-{}-{}.json".format(stamp, n), n + 1
        saved = {"made": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)), "what": "agent_prefs model and effort before Task 17",
                 "people": {str(uid): _old(kept) for uid, kept in change.items()}}
        with open(path, "w", encoding="utf-8") as file:
            json.dump(saved, file, indent=2, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        if json.loads(path.read_text(encoding="utf-8")) != saved:
            raise RuntimeError("The backup {} could not be read back as written: nothing changed.".format(path))
        for uid, kept in change.items():
            db.set_setting(AGENT_KEY.format(uid), json.dumps(_cleared(dict(kept, model=None, effort={}))))
        db.set_setting(MARKER, json.dumps({"at": saved["made"], "backup": str(path), "moved": len(change)}))
    return {"moved": len(change), "backup": str(path)}


def restore(db, backup):
    """Put the old model and effort back for each person in the backup file whose row still holds the studio's default.
    Returns {"restored": [ids], "kept": [ids of people who chose since], "gone": [ids no longer in users, skipped]}."""
    saved = json.loads(Path(backup).read_text(encoding="utf-8"))
    people = saved.get("people") if isinstance(saved, dict) else None
    if not isinstance(people, dict):
        raise RuntimeError("{} is not a backup of this script.".format(backup))
    restored, kept_choice, gone = [], [], []
    with scene_db.as_everyone(), db.transaction():
        _hold(db)
        rows = _rows(db, lock=True)
        there = {int(row["id"]) for row in db.all("SELECT id FROM users")}
        for key, old in sorted(people.items(), key=lambda item: int(item[0])):
            uid = int(key)
            if uid not in there:   # deleted since: no row is written for them
                gone.append(uid)
                continue
            now = rows.get(uid, {})
            if _chose(now):
                kept_choice.append(uid)
                continue
            back = dict(now, model=old.get("model"), effort=old.get("effort") or {})
            if old.get("mode") is not None:
                back["mode"] = old["mode"]
            db.set_setting(AGENT_KEY.format(uid), json.dumps(back))
            restored.append(uid)
        marker = done(db)
        if marker is not None:
            db.set_setting(MARKER, json.dumps(dict(marker, restored=time.strftime("%Y-%m-%d %H:%M:%S"), restored_from=str(backup))))
    return {"restored": restored, "kept": kept_choice, "gone": gone}


def _open(url):
    if url:
        return scene_db.Database(url, seed=False, pool_size=2, loop_guard="off")
    from scene.config import load_settings
    settings = load_settings()
    if not settings.database_url:
        raise SystemExit("No database: set database_url in config.json or SCENE_DATABASE_URL, or give --url.")
    return scene_db.Database(settings.database_url, seed=False, pool_size=2, loop_guard="off", time_zone=settings.time_zone)


def _effort(value):
    return ", ".join("{} {}".format(k, v) for k, v in value.items()) if isinstance(value, dict) and value else "none"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Move every person's agent to Pro, once (Task 17).")
    parser.add_argument("--apply", action="store_true", help="back up the old values, then change them")
    parser.add_argument("--restore", metavar="FILE", help="put back the old values of this backup file")
    parser.add_argument("--backup-dir", default=BACKUP_DIR, help="where --apply writes its backup (default E:\\SceneBackups)")
    parser.add_argument("--url", help="the database (the app's account); default database_url from config.json")
    parser.add_argument("--port", type=int, help="the studio's port, checked to be closed (default: port from config.json)")
    args = parser.parse_args(argv)
    if args.apply and args.restore:
        parser.error("--apply and --restore don't go together")
    if args.apply or args.restore:
        port = args.port or _studio_port()
        if studio_running(port):
            print("STOP: something answers on 127.0.0.1:{} (Studio's port): Studio is running. Nothing changed.\n"
                  "Stop Studio first, then run this again: a running Studio could write the old settings back.".format(port))
            return 2
    db = _open(args.url)
    try:
        if args.restore:
            found = restore(db, args.restore)
            print("Restored {} {}: {}".format(len(found["restored"]), "person" if len(found["restored"]) == 1 else "people",
                                             ", ".join(map(str, found["restored"])) or "none"))
            print("Kept {} who chose since: {}".format(len(found["kept"]), ", ".join(map(str, found["kept"])) or "none"))
            print("Skipped {} no longer in users: {}".format(len(found["gone"]), ", ".join(map(str, found["gone"])) or "none"))
            return 0
        before = done(db)
        if args.apply:
            if before is not None:
                print("Already done on {} (backup {}): nothing changed.".format(before.get("at", "?"), before.get("backup", "?")))
                return 1
            found = apply(db, args.backup_dir)
            print("Backup of the old values: {}".format(found["backup"]))
            print("Moved {} {} to Pro (model: the studio's default, effort: none).".format(
                found["moved"], "person" if found["moved"] == 1 else "people"))
            return 0
        found = survey(db)
        print("People: {}; with agent settings: {}; would change: {}".format(found["people"], found["rows"], len(found["change"])))
        for uid, old in found["change"].items():
            print("  user {}: model {}, effort {}".format(uid, old["model"] or "default", _effort(old["effort"])))
        if before is not None:
            print("Already applied on {} (backup {}): --apply would stop.".format(before.get("at", "?"), before.get("backup", "?")))
        else:
            print("Dry run: nothing changed. Run with --apply to move them to Pro.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
