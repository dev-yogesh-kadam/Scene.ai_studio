"""Earlier versions of a project's canvas (Task 40, Release B; migration 0060_board_versions): the two canvas boards
(the layout "canvas" and the marks "canvas-marks") are saved here (`save`, from PUT /api/boards), and the copy a save
replaces is kept in `board_versions` when the newest kept one of that board is older than SPACING. Everything of the
last day stays at that spacing, then the newest of each day for KEEP_DAYS days; the rest is deleted (`tidy`, at every
save that kept one). Only a project's canvas has a history (the canvas of work in no project has none).

`restore` puts a kept version back on its own board only (api/canvas_versions.py): today's copy is kept as a version first, whatever the
spacing; the old one is then saved as a new version (rev + 1), so every page with the canvas open loads it through
the usual live message, and a page's unsaved changes go on top of it as on top of anyone's save. A restore changes
places, shots' names, takes on top, texts and drawings only: the library is never touched. A video or picture deleted
since is left out (`clean_layout`, canvas_marks.clean), and one made since is not in the old copy, so the page places
it as it places anything new (arrange.ts)."""

import json
import time

from . import canvas_marks
from .db import as_everyone

KINDS = ("canvas", canvas_marks.KIND)
SPACING = 10 * 60          # seconds between two kept versions of one board
DAY = 24 * 60 * 60
KEEP_DAYS = 14             # after the last day: the newest of each day, for this many days
LISTED = 400               # versions listed at most (both boards: about 2 x (6 an hour x 24 + 14))

clock = time.time          # the tests set it

BOARD = "user_id = ? AND project_id IS NOT DISTINCT FROM NULLIF(?, 0) AND kind = ?"
UPSERT = ("INSERT INTO boards (user_id, project_id, kind, data, updated, rev, saved_by) VALUES (?, NULLIF(?, 0), ?, ?, ?, 1, ?) "
          "ON CONFLICT(user_id, project_id, kind) DO UPDATE SET data = excluded.data, updated = excluded.updated, "
          "saved_by = excluded.saved_by, rev = boards.rev + 1")


def keep(db, owner, project_id, kind, now, force=False):
    """Keep the board's copy now as a version (inside the save's transaction, its row locked): when the newest kept one
    is older than SPACING, or `force` (a restore). True when one was kept."""
    if not project_id:
        return False
    if not force and db.one("SELECT 1 AS found FROM board_versions WHERE user_id = ? AND project_id = ? AND kind = ? "
                            "AND kept_at > ? LIMIT 1", (owner, project_id, kind, now - SPACING)):
        return False
    return db.change(
        "INSERT INTO board_versions (user_id, project_id, kind, rev, data, saved_by, saved_at, kept_at) "
        "SELECT user_id, project_id, kind, rev, data, saved_by, updated, to_timestamp(?) FROM boards "
        "WHERE user_id = ? AND project_id = ? AND kind = ?", (now, owner, project_id, kind)) > 0


def tidy(db, owner, project_id, kind, now):
    """Everything of the last day stays; older: the newest of each day (the studio's calendar day, settings.time_zone:
    db.local_day) for KEEP_DAYS days; the rest goes."""
    day = db.local_day("kept_at")
    db.run("DELETE FROM board_versions WHERE user_id = ? AND project_id = ? AND kind = ? AND kept_at < ?",
           (owner, project_id, kind, now - DAY * (1 + KEEP_DAYS)))
    db.run("DELETE FROM board_versions WHERE user_id = ? AND project_id = ? AND kind = ? AND kept_at < ? AND id NOT IN ("
           "SELECT DISTINCT ON (" + day + ") id FROM board_versions "
           "WHERE user_id = ? AND project_id = ? AND kind = ? AND kept_at < ? "
           "ORDER BY " + day + ", kept_at DESC, id DESC)",
           (owner, project_id, kind, now - DAY, owner, project_id, kind, now - DAY))


def save(db, owner, project_id, kind, data, rev, who):
    """Save a canvas board (`data`: its JSON text) for `who`; with `rev`, only when that is still the kept copy's
    version. The copy replaced is kept as a version (keep). Returns the new rev, or None when `rev` is no longer the
    kept one (nothing changed)."""
    now = clock()
    with db.transaction(), as_everyone():
        kept = db.one("SELECT rev FROM boards WHERE " + BOARD + " FOR UPDATE", (owner, project_id, kind))
        if kept is not None and (rev is None or kept["rev"] == rev) and keep(db, owner, project_id, kind, now):
            tidy(db, owner, project_id, kind, now)
        saved = db.one(UPSERT + (" WHERE boards.rev = ?" if rev is not None else "") + " RETURNING rev",
                       (owner, project_id, kind, data, now, who) + ((rev,) if rev is not None else ()))
    return saved and saved["rev"]


def listed(db, owner, project_id):
    """The kept versions of a project's canvas, the newest first: [{"id", "kind", "at" (when that copy was saved),
    "by" (who saved it: a name, or "" when unknown)}]. Cleaned first (tidy), so a canvas nobody edits any more still
    loses what is past KEEP_DAYS."""
    now = clock()
    with db.transaction(), as_everyone():
        for kind in KINDS:
            tidy(db, owner, project_id, kind, now)
        rows = db.all(
            "SELECT v.id, v.kind, v.saved_at, COALESCE(u.name, '') AS who FROM board_versions v "
            "LEFT JOIN users u ON u.id = v.saved_by WHERE v.user_id = ? AND v.project_id = ? "
            "ORDER BY v.saved_at DESC, v.id DESC LIMIT ?", (owner, project_id, LISTED))
    return [{"id": r["id"], "kind": r["kind"], "at": r["saved_at"], "by": r["who"]} for r in rows]


def clean_layout(data, items, files, count=0):
    """An old layout as it is put back: frames of library items or NeuralCore files deleted since are left out (never
    brought back), and so is a take put on top that is deleted; a job's place stays (the page drops it when the job is done). `count` (the shots numbered so far
    today) is never set back, so a shot made later never takes the number of one put back."""
    if not isinstance(data, dict):
        data = {}
    rows = []
    for row in data.get("rows") if isinstance(data.get("rows"), list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("keys"), list):
            continue
        keys = []
        for key in row["keys"]:
            if isinstance(key, bool):
                continue
            if isinstance(key, int):
                if key in items:
                    keys.append(key)
            elif isinstance(key, str):
                if key.startswith("kit:"):
                    if key[4:].isdigit() and int(key[4:]) in files:
                        keys.append(key)
                elif key.isdigit():
                    if int(key) in items:
                        keys.append(key)
                else:
                    keys.append(key)
        rows.append(dict(row, keys=keys))
    picks = {}
    for stack, pick in (data.get("picks") if isinstance(data.get("picks"), dict) else {}).items():
        key = pick.get("key") if isinstance(pick, dict) else None
        if isinstance(key, bool) or key is None:
            continue
        if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
            if int(key) not in items:
                continue   # a take deleted since: not put back on top
        elif isinstance(key, str) and key.startswith("kit:") and not (key[4:].isdigit() and int(key[4:]) in files):
            continue
        picks[stack] = pick
    old = data.get("count")
    old = old if isinstance(old, int) and not isinstance(old, bool) else 0
    return dict(data, rows=rows, count=max(old, count, 0), picks=picks)


class Gone(LookupError):
    """No such version of this canvas (another project's, or deleted by the cleaning)."""


def restore(db, owner, project_id, version_id, who, items, files):
    """Put a kept version back on its own board only (the layout or the marks); the other board is not touched.
    Today's copy is kept first (whatever the spacing). `items`, `files`: the project's library items and NeuralCore
    files now. Returns {kind: new rev}. Raises Gone."""
    now = clock()
    with db.transaction(), as_everyone():
        chosen = db.one("SELECT id, kind, data FROM board_versions WHERE id = ? AND user_id = ? AND project_id = ?",
                        (version_id, owner, project_id))
        if not chosen:
            raise Gone("That version of the canvas is no longer kept.")
        kind = chosen["kind"]
        today = db.one("SELECT rev, data FROM boards WHERE " + BOARD + " FOR UPDATE", (owner, project_id, kind))
        then = json.loads(chosen["data"]) if isinstance(chosen["data"], str) else chosen["data"]
        if kind == "canvas":
            now_count = (json.loads(today["data"]) if today and today["data"] else {}).get("count", 0)
            then = clean_layout(then, items, files, now_count if isinstance(now_count, int) else 0)
            text = json.dumps(then)
        else:
            then = canvas_marks.clean(then, items, files)
            text = json.dumps(then, separators=(",", ":"), ensure_ascii=False)
        if today is not None:
            keep(db, owner, project_id, kind, now, force=True)
        rev = db.one(UPSERT + " RETURNING rev", (owner, project_id, kind, text, now, who))["rev"]
        tidy(db, owner, project_id, kind, now)
    return {kind: rev}
