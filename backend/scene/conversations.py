"""The conversation of each agent tab (migration 0010): a row in `conversations` (its own keys: direction, folded,
workflows) and one row per turn in `conversation_messages`. The pages still read and write it as the JSON board
"agent-<tab>" ({"runs": [...turns], "direction", ...}) through /api/boards (api/workspace.py); this builds that JSON
from the rows and keeps it in them. Sync (it queries): called through db.offload from async code."""

import json
import threading
import time

# The same tab as its board was found: by the user, the project (0 or None for all work, in no project) and the tab id.
WHERE = "user_id = ? AND project_id IS NOT DISTINCT FROM NULLIF(?, 0) AND tab = ?"

# One write of a conversation at a time in this process. write() is one statement, and its DELETE sees the turns as
# they were when it began: a second save of the same tab that waited for the first (two windows, the phone and the
# studio) would not see the first one's turns and keep both, the conversation twice over. More than one process
# would need it in the database too: the conversation's row locked first, in a transaction of its own.
_writing, _locks = {}, threading.Lock()


def _one_at_a_time(user_id, project_id, tab):
    key = (int(user_id), int(project_id or 0), str(tab))
    with _locks:
        return _writing.setdefault(key, threading.Lock())


def read(db, user_id, project_id, tab):
    """The conversation as its board's JSON (a dict), or None when the tab has none yet."""
    row = db.one("SELECT id, meta, has_runs FROM conversations WHERE " + WHERE, (user_id, project_id or 0, tab))
    if row is None:
        return None
    data = json.loads(row["meta"] or "{}")
    if row["has_runs"]:
        data["runs"] = [json.loads(m["data"]) for m in db.all(
            "SELECT data FROM conversation_messages WHERE conversation_id = ? ORDER BY position", (row["id"],))]
    return data


class Stale(Exception):
    """The page's copy is older than the one kept (another window, the phone, or a save that arrived late): it is
    not written over the newer one. `rev` and `writer` are the kept copy's."""

    def __init__(self, rev, writer):
        super().__init__("This conversation was changed in another window.")
        self.rev, self.writer = rev, writer


def clean(value):
    """The JSON without NUL characters: PostgreSQL's jsonb refuses "\\u0000", and the whole save would fail."""
    if isinstance(value, str):
        return value.replace("\x00", "") if "\x00" in value else value
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    return value


def _rev(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def write(db, user_id, project_id, tab, data):
    """Keep the conversation the page sent (its whole JSON), in one statement: its own keys, and its turns in place of
    the ones before. A page reading at the same moment sees the one before or this one, never half of each.

    Each save carries `rev`, one more than the copy the page loaded or last saved, and `writer`, the page's own id.
    A save that is not newer than the kept copy raises Stale, so an old copy (a window left open at the first turn)
    never takes the place of the whole conversation; the same save sent twice (a retry) is kept once. The
    conversation's row is locked for the check, so this holds across processes too."""
    data = clean(data)
    rev, writer = _rev(data.get("rev")), data.get("writer")
    with _one_at_a_time(user_id, project_id, tab), db.transaction():
        kept = db.one("SELECT meta->>'rev' AS rev, meta->>'writer' AS writer FROM conversations WHERE " + WHERE + " FOR UPDATE",
                      (user_id, project_id or 0, tab))
        kept_rev = _rev(kept["rev"]) if kept else None
        if kept_rev is not None:
            if rev is not None and rev == kept_rev and writer and writer == kept["writer"]:
                return   # this very save, sent again
            if rev is None or rev <= kept_rev:
                raise Stale(kept_rev, kept["writer"])
        _write(db, user_id, project_id, tab, data)


def _write(db, user_id, project_id, tab, data):
    runs = data.get("runs")
    has_runs = isinstance(runs, list)
    meta = {k: v for k, v in data.items() if k != "runs"} if has_runs else data
    db.run("""
        WITH kept AS (
            INSERT INTO conversations (user_id, project_id, tab, meta, has_runs, updated)
            VALUES (?, NULLIF(?, 0), ?, CAST(? AS jsonb), ?, to_timestamp(?))
            ON CONFLICT (user_id, project_id, tab)
            DO UPDATE SET meta = excluded.meta, has_runs = excluded.has_runs, updated = excluded.updated
            RETURNING id, user_id),
        gone AS (DELETE FROM conversation_messages WHERE conversation_id = (SELECT id FROM kept))
        INSERT INTO conversation_messages (conversation_id, user_id, position, data)
        SELECT kept.id, kept.user_id, turn.place - 1, turn.value
        FROM kept, jsonb_array_elements(CAST(? AS jsonb)) WITH ORDINALITY AS turn(value, place)""",
           (user_id, project_id or 0, tab, json.dumps(meta), has_runs, time.time(),
            json.dumps(runs if has_runs else [])))


def copy(db, user_id, project_id, source, target, owner=None, shown=None):
    """A forked tab's conversation: the turns and keys of `source` kept again as `target`, which is then a conversation
    of its own (its own rev, from 1). `owner`: whose `source` is, when it is someone else's in a shared project (the
    caller has checked the user is in it): read across users, the copy is the user's, as `shown` (the user's filter,
    internals.Reader.conversation) gives it. Returns the copy, or None when `source` has none. Raises ValueError when
    `target` has one already."""
    if owner and int(owner) != int(user_id):
        data = read_others(db, owner, project_id, source)
        if data is not None and shown is not None:
            data = shown(data)
    else:
        data = read(db, user_id, project_id, source)
    if data is None:
        return None
    with _one_at_a_time(user_id, project_id, target), db.transaction():
        if db.one("SELECT 1 AS x FROM conversations WHERE " + WHERE, (user_id, project_id or 0, target)):
            raise ValueError("That tab has a conversation already.")
        data = {**{k: v for k, v in data.items() if k not in ("rev", "writer", "forked_owner")}, "rev": 1, "writer": "fork",
                "forked_from": source, **({"forked_owner": int(owner)} if owner and int(owner) != int(user_id) else {})}
        if isinstance(data.get("runs"), list):
            # Each copied turn is marked: its credits were the original's, not counted again on the copy's tab. A plan
            # still waiting for Approve stays the original's to approve: in the copy it is dismissed.
            data["runs"] = [{**turn, "forked": True, **({"state": "dismissed"} if turn.get("state") == "proposed" else {})}
                            if isinstance(turn, dict) else turn for turn in data["runs"]]
        _write(db, user_id, project_id, target, data)
    return data


def delete(db, user_id, project_id, tab):
    """Forget a tab's conversation (its turns go with it)."""
    with _one_at_a_time(user_id, project_id, tab):
        db.run("DELETE FROM conversations WHERE " + WHERE, (user_id, project_id or 0, tab))


def of_others(db, project_id, me, emails=False):
    """The conversations other people had in one project or module, to be read there by everyone in it (the caller has
    checked that `me` is): [{"user_id", "name", "email", "tabs": [{"id", "name", "spent", "updated", "turns", "running"}]}],
    newest first. A tab whose first message is still being answered (agent_turns) is listed too, with no turns yet. A
    tab's name is the one its owner gave it on their tab list (the board "agent"). "email" is "" unless `emails` (an
    admin reads it): everyone else reads the name. Read across users (db.as_everyone)."""
    from .db import as_everyone
    with as_everyone():
        rows = db.all(
            "SELECT c.user_id, c.tab, EXTRACT(EPOCH FROM c.updated) AS updated, u.name AS person, u.email, "
            "(SELECT COUNT(*) FROM conversation_messages m WHERE m.conversation_id = c.id) AS turns "
            "FROM conversations c JOIN users u ON u.id = c.user_id "
            "WHERE c.project_id = ? AND c.user_id <> ? ORDER BY c.updated DESC", (project_id, me))
        running = db.all(
            "SELECT t.user_id, t.tab, EXTRACT(EPOCH FROM t.started) AS updated, u.name AS person, u.email "
            "FROM agent_turns t JOIN users u ON u.id = t.user_id "
            "WHERE t.project_id = ? AND t.user_id <> ? AND t.state = 'running' ORDER BY t.started DESC", (project_id, me))
        names = {}
        for b in db.all("SELECT user_id, data FROM boards WHERE project_id = ? AND kind = 'agent' AND user_id <> ?",
                        (project_id, me)):
            try:
                tabs = json.loads(b["data"] or "{}").get("tabs") or []
            except (TypeError, ValueError, AttributeError):
                tabs = []
            for t in tabs if isinstance(tabs, list) else []:
                if isinstance(t, dict) and t.get("id"):
                    names[(b["user_id"], str(t["id"]))] = t
    people = {}
    busy = {(r["user_id"], r["tab"]) for r in running}
    listed = set()
    for r in list(rows) + [dict(r, turns=0) for r in running]:
        if (r["user_id"], r["tab"]) in listed or not (r["turns"] or (r["user_id"], r["tab"]) in busy):
            continue   # an empty tab with nothing running: nothing to read
        listed.add((r["user_id"], r["tab"]))
        person = people.setdefault(r["user_id"], {"user_id": r["user_id"], "name": r["person"] or "",
                                                  "email": r["email"] if emails else "", "tabs": []})
        row = names.get((r["user_id"], r["tab"])) or {}
        spent = row.get("spent") if isinstance(row.get("spent"), dict) else None
        person["tabs"].append({"id": r["tab"], "name": str(row.get("name") or "Conversation"), "spent": spent,
                               "updated": float(r["updated"]) * 1000, "turns": int(r["turns"]),
                               "running": (r["user_id"], r["tab"]) in busy})
    return list(people.values())


def read_others(db, user_id, project_id, tab):
    """Someone else's conversation in a project, read for a member of it (checked by the caller), or None."""
    from .db import as_everyone
    if not project_id:
        return None   # work in no project is no one else's to read
    with as_everyone():
        return read(db, user_id, project_id, tab)


def waiting(db, user_id, most=30):
    """The newest turn waiting for approval ("proposed") of each conversation that has one, newest conversation first:
    [{"project_id", "tab", "run", "updated"}]."""
    rows = db.all(
        "SELECT DISTINCT ON (c.id) c.id, c.project_id, c.tab, c.updated, m.data FROM conversation_messages m "
        "JOIN conversations c ON c.id = m.conversation_id WHERE m.user_id = ? AND m.state = 'proposed' "
        "ORDER BY c.id, m.position DESC", (user_id,))
    rows.sort(key=lambda r: r["updated"], reverse=True)
    return [{"project_id": r["project_id"], "tab": r["tab"], "run": json.loads(r["data"]), "updated": r["updated"]}
            for r in rows[:most]]
