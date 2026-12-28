"""The state of a long run: what a skill such as Pocket Motion keeps between its steps, as a tree of paths.

A run belongs to one user and one agent conversation (its id is the conversation's). Each path is a leaf holding one
JSON value ("/motion/chunks/c3" = {...}) or a folder of other paths; a path is never both. Every step of a skill reads its
inputs from here and writes its output here, so nothing depends on what the model remembers of the chat, and a run
can be picked up again after the conversation was compacted or the app restarted.
"""

import json
import re
import time

PATH = re.compile(r"^(/[a-z0-9][a-z0-9_.-]{0,63}){1,12}$")   # lower-case segments: /motion/assets/maya/ref_1500
RUN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
MAX_VALUE = 64_000      # characters of one value, as JSON
MAX_PATHS = 20_000      # leaves in one run
PAGE = 100              # leaves listed at a time
MANY = 2000             # leaves written by one write_many


# A tab's own paths, set by the studio only, one for each module the tab is open in (/skill/p12, /attached/p12,
# /claude/p12, /studio/p12/<name>; p0 outside any project): the same tab id in two modules shares none of them.
SKILL = "/skill"        # the long skill the run follows, kept from the message that named it
ATTACHED = "/attached"  # the library ids of every file attached in the run, so later messages still have them
THREADS = "/claude"     # the Claude session of the run's conversation, one for each module
MARKS = "/studio"       # what the studio did once in a run (the creative process: the brief asked, the review given)
PROTECTED = (SKILL, ATTACHED, THREADS, MARKS)
MOST_ATTACHED = 64


def _protected(path):
    return any(path == p or path.startswith(p + "/") for p in PROTECTED)


class RunError(ValueError):
    pass


def clean_run(run):
    run = str(run or "").strip().lower()
    if not RUN.match(run):
        raise RunError("A run is named with lower-case letters, digits and dashes.")
    return run


def clean_path(path):
    path = str(path or "").strip().rstrip("/").lower()
    if not PATH.match(path) or "/../" in path + "/" or "/./" in path + "/":
        raise RunError("A path is like /motion/chunks/c3: lower-case segments of letters, digits, _ . and -.")
    return path


def _under(path):
    """SQL for the paths below `path`, without LIKE (whose _ would be a wildcard) or a collation-dependent range."""
    return "substr(path, 1, ?) = ?", (len(path) + 1, path + "/")


def write(db, user_id, run, path, value, writer="", trusted=False):
    """Put a value at a leaf, replacing what was there. Refused when the path is a folder, sits under a leaf, the value
    is too large, or the run is full; and a protected path (the run's skill, its attachments, its Claude sessions)
    unless `trusted`: only the studio's own code sets those."""
    run, path = clean_run(run), clean_path(path)
    if _protected(path) and not trusted:
        raise RunError("{} is kept by the studio: the agent cannot set it.".format(path))
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_VALUE:
        raise RunError("{} is too large to keep ({:,} characters; at most {:,}). Split it into several paths.".format(path, len(text), MAX_VALUE))
    where, params = _under(path)
    if db.one("SELECT 1 FROM run_state WHERE user_id = ? AND run = ? AND " + where + " LIMIT 1", (user_id, run, *params)):
        raise RunError("{} is a folder: write to a path inside it.".format(path))
    parents = ["/".join(path.split("/")[:k]) for k in range(2, path.count("/") + 1)]
    if parents and db.one("SELECT path FROM run_state WHERE user_id = ? AND run = ? AND path IN ({})".format(", ".join("?" * len(parents))),
                          (user_id, run, *parents)):
        raise RunError("A path above {} holds a value, so it cannot be a folder.".format(path))
    exists = db.one("SELECT 1 FROM run_state WHERE user_id = ? AND run = ? AND path = ?", (user_id, run, path))
    if not exists and (db.one("SELECT COUNT(*) AS n FROM run_state WHERE user_id = ? AND run = ?", (user_id, run))["n"] >= MAX_PATHS):
        raise RunError("This run holds {:,} paths, the most there may be.".format(MAX_PATHS))
    db.run("INSERT INTO run_state (user_id, run, path, value, writer, updated) VALUES (?, ?, ?, ?, ?, ?) "
           "ON CONFLICT(user_id, run, path) DO UPDATE SET value = excluded.value, writer = excluded.writer, updated = excluded.updated",
           (user_id, run, path, text, str(writer or "")[:40], time.time()))
    return {"path": path, "characters": len(text)}


def write_many(db, user_id, run, folder, values, writer="", replace=False):
    """Put many leaves under one folder at once: {name: value} -> folder/name. replace: the folder's old leaves go
    first (a step done again). Every name and value is checked before anything is written."""
    run, folder = clean_run(run), clean_path(folder)
    if not isinstance(values, dict) or not 1 <= len(values) <= MANY:
        raise RunError("Give 1 to {:,} leaves as an object of name: value.".format(MANY))
    paths = {clean_path("{}/{}".format(folder, name)): value for name, value in values.items()}
    for path, value in paths.items():
        if path.count("/") != folder.count("/") + 1:
            raise RunError("{} is not one level below {}.".format(path, folder))
        if len(json.dumps(value, ensure_ascii=False, separators=(",", ":"))) > MAX_VALUE:
            raise RunError("{} is too large to keep.".format(path))
    if replace:
        delete(db, user_id, run, folder)
    for path, value in paths.items():
        write(db, user_id, run, path, value, writer)
    return {"path": folder, "written": len(paths)}


def append(db, user_id, run, path, line, writer=""):
    """Add one line to the list at a leaf (a log), making it if it is not there."""
    found = read(db, user_id, run, path)
    lines = found["value"] if found.get("value") is not None and isinstance(found["value"], list) else []
    return write(db, user_id, run, path, [*lines, line], writer)


def read(db, user_id, run, path, offset=0, limit=PAGE):
    """A leaf: {"path", "value", "writer", "updated"}. A folder: {"path", "folder": True, "total", "offset", "leaves":
    [{"path", "value"}]} — every leaf under it, in path order, one page at a time. Nothing there: {"path", "missing": True}."""
    run, path = clean_run(run), clean_path(path)
    row = db.one("SELECT value, writer, updated FROM run_state WHERE user_id = ? AND run = ? AND path = ?", (user_id, run, path))
    if row:
        return {"path": path, "value": json.loads(row["value"]), "writer": row["writer"], "updated": row["updated"]}
    where, params = _under(path)
    total = db.one("SELECT COUNT(*) AS n FROM run_state WHERE user_id = ? AND run = ? AND " + where, (user_id, run, *params))["n"]
    if not total:
        return {"path": path, "missing": True}
    offset, limit = max(0, int(offset or 0)), max(1, min(int(limit or PAGE), PAGE))
    rows = db.all("SELECT path, value, writer FROM run_state WHERE user_id = ? AND run = ? AND " + where + " ORDER BY path LIMIT ? OFFSET ?",
                  (user_id, run, *params, limit, offset))
    return {"path": path, "folder": True, "total": total, "offset": offset,
            "leaves": [{"path": r["path"], "value": json.loads(r["value"]), "writer": r["writer"]} for r in rows]}


def children(db, user_id, run, path):
    """The names one level below a folder: /motion/clips -> ["c1", "c2", ...], in order."""
    run, path = clean_run(run), clean_path(path)
    where, params = _under(path)
    names = {r["path"][len(path) + 1:].split("/")[0] for r in
             db.all("SELECT path FROM run_state WHERE user_id = ? AND run = ? AND " + where, (user_id, run, *params))}
    return sorted(names, key=_natural)


def _natural(name):
    """c2 before c10."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def coverage(db, user_id, run, path, against):
    """Whether every name under `against` (the chunks) has one under `path` (their clips): {"ok", "missing", "extra"}."""
    have, need = set(children(db, user_id, run, path)), children(db, user_id, run, against)
    missing = [n for n in need if n not in have]
    return {"ok": not missing and bool(need), "missing": missing, "extra": sorted(have - set(need), key=_natural), "count": len(need)}


def delete(db, user_id, run, path, trusted=False):
    """Remove a leaf, or a folder and everything in it (never a protected path, unless `trusted`). Returns how many went."""
    run, path = clean_run(run), clean_path(path)
    if _protected(path) and not trusted:
        raise RunError("{} is kept by the studio: the agent cannot set it.".format(path))
    where, params = _under(path)
    return db.change("DELETE FROM run_state WHERE user_id = ? AND run = ? AND (path = ? OR " + where + ")", (user_id, run, path, *params))


def _drop_private_skills(db, user_id, run):
    """In a run forked from someone else's: the owner's private skill is never carried over. The skill it followed is
    left out when it is not one of the studio's (a private skill's id), and so are the marks of the private skills the
    conversation had (/studio/.../added_skills)."""
    from . import skills
    where, params = _under(SKILL)
    for row in db.all("SELECT path, value FROM run_state WHERE user_id = ? AND run = ? AND (path = ? OR " + where + ")",
                      (user_id, run, SKILL, *params)):
        value = json.loads(row["value"]) if isinstance(row["value"], str) else row["value"]
        if not isinstance(value, str) or skills.find(value) is None:
            db.run("DELETE FROM run_state WHERE user_id = ? AND run = ? AND path = ?", (user_id, run, row["path"]))
    db.run("DELETE FROM run_state WHERE user_id = ? AND run = ? AND path LIKE ?", (user_id, run, MARKS + "/%/added_skills"))


def copy(db, user_id, source, target, owner=None):
    """A forked agent tab: every path of run `source` copied to `target` (its skill, attachments, marks and a skill's
    own state), so the copy goes on where the original stood. Its Claude sessions are marked "fork": the copy's first
    message resumes the original's session with --fork-session, which gives the copy a session of its own and leaves
    the original's as it was. Returns how many paths were copied. `target` must be a run with nothing in it yet.

    `owner`: the run is someone else's (a conversation forked from another member of a shared project; the caller has
    checked). Its paths are copied to the user, but never its Claude sessions: those live in the owner's Claude Code
    folder and subscription, so the copy's first message starts a session of the user's own, with the turns as history."""
    source, target = clean_run(source), clean_run(target)
    if owner and int(owner) != int(user_id):
        from .db import as_everyone
        where, params = _under(THREADS)
        with as_everyone(), db.transaction():
            db.run("INSERT INTO run_state (user_id, run, path, value, writer, updated) "
                   "SELECT ?, ?, path, value, writer, updated FROM run_state WHERE user_id = ? AND run = ? "
                   "AND path <> ? AND NOT " + where, (user_id, target, owner, source, THREADS, *params))
            _drop_private_skills(db, user_id, target)
        return db.one("SELECT COUNT(*) AS n FROM run_state WHERE user_id = ? AND run = ?", (user_id, target))["n"]
    with db.transaction():
        db.run("INSERT INTO run_state (user_id, run, path, value, writer, updated) "
               "SELECT user_id, ?, path, value, writer, updated FROM run_state WHERE user_id = ? AND run = ?",
               (target, user_id, source))
        where, params = _under(THREADS)
        rows = db.all("SELECT path, value FROM run_state WHERE user_id = ? AND run = ? AND " + where, (user_id, target, *params))
        for row in rows:
            thread = json.loads(row["value"])
            if isinstance(thread, dict) and thread.get("id"):
                thread["fork"] = True
                db.run("UPDATE run_state SET value = ? WHERE user_id = ? AND run = ? AND path = ?",
                       (json.dumps(thread), user_id, target, row["path"]))
        return db.one("SELECT COUNT(*) AS n FROM run_state WHERE user_id = ? AND run = ?", (user_id, target))["n"]


LISTED = 100   # runs listed at most (the newest): one per agent conversation, so a user of a year has thousands


def listing(db, user_id, limit=LISTED):
    """The user's newest runs, newest first: {"run", "paths", "updated", "status"} (status: the newest leaf
    "/<x>/status", if any). One query, its statuses with it (it was one more query per run, for every run)."""
    rows = db.all(
        "WITH listed AS (SELECT run, COUNT(*) AS paths, MAX(updated) AS updated FROM run_state WHERE user_id = ? "
        "GROUP BY run ORDER BY MAX(updated) DESC, run LIMIT ?) "
        "SELECT listed.run, listed.paths, listed.updated, status.value AS status FROM listed LEFT JOIN LATERAL "
        "(SELECT value FROM run_state s WHERE s.user_id = ? AND s.run = listed.run AND s.path LIKE '%/status' "
        "ORDER BY s.updated DESC LIMIT 1) status ON TRUE ORDER BY listed.updated DESC, listed.run",
        (user_id, max(1, min(int(limit), 500)), user_id))
    for row in rows:
        row["status"] = json.loads(row["status"]) if row["status"] else None   # a run without one: NULL, read as ""
    return rows


def saved_any(db, user_id, run):
    """Whether the run holds anything the agent saved (not only what the studio keeps for it)."""
    rows = db.all("SELECT path FROM run_state WHERE user_id = ? AND run = ?", (user_id, clean_run(run)))
    return any(not _protected(r["path"]) for r in rows)


def saved_since(db, user_id, run, since):
    """Whether anything was saved to the run (not by the studio itself) after the time `since`."""
    found = db.one("SELECT MAX(updated) AS last FROM run_state WHERE user_id = ? AND run = ? AND writer <> 'studio'",
                   (user_id, clean_run(run)))
    return bool(found and found["last"] and found["last"] > since)


def _in_module(base, project):
    """A tab's own path for one module: /skill -> /skill/p12."""
    return "{}/p{}".format(base, int(project or 0))


def _module_leaf(db, user_id, run, base, project):
    """The path of `base` for this module, a leaf kept before tabs kept one for each module (a value at /skill itself)
    taken away first: a folder cannot sit under a leaf, and that value belonged to no module in particular."""
    path = _in_module(base, project)
    db.change("DELETE FROM run_state WHERE user_id = ? AND run = ? AND path = ?", (user_id, clean_run(run), base))
    return path


def kept_skill(db, user_id, run, project):
    """The id of the long skill this run follows in this module, or None."""
    found = read(db, user_id, run, _in_module(SKILL, project))
    return found["value"] if isinstance(found.get("value"), str) else None


def keep_skill(db, user_id, run, project, skill_id):
    """Remember the long skill this run follows in this module, so the messages after the one that named it carry on with it."""
    write(db, user_id, run, _module_leaf(db, user_id, run, SKILL, project), skill_id, "studio", trusted=True)


def kept_attached(db, user_id, run, project):
    """The library ids of the files attached so far in this run, in this module, oldest first."""
    found = read(db, user_id, run, _in_module(ATTACHED, project))
    return [i for i in found.get("value") or [] if isinstance(i, int)] if isinstance(found.get("value"), list) else []


def keep_attached(db, user_id, run, project, ids):
    """Add files attached to a message of this run, in this module, to the ones it keeps."""
    kept = kept_attached(db, user_id, run, project)
    more = [i for i in ids if isinstance(i, int) and i not in kept]
    if more:
        write(db, user_id, run, _module_leaf(db, user_id, run, ATTACHED, project), (kept + more)[-MOST_ATTACHED:], "studio", trusted=True)


def marked(db, user_id, run, project, name):
    """What the studio marked once in this run, in this module, under `name` (mark), or None."""
    found = read(db, user_id, run, "{}/{}".format(_in_module(MARKS, project), name))
    return None if found.get("missing") else found.get("value")


def mark(db, user_id, run, project, name, value=True):
    """Mark that the studio did something once in this run, in this module (the creative process's brief, concept, review)."""
    write(db, user_id, run, "{}/{}".format(_in_module(MARKS, project), name), value, "studio", trusted=True)


def _thread_path(project):
    return _in_module(THREADS, project)


def kept_thread(db, user_id, run, project):
    """The thread (agent.chat) this run's conversation in `project` goes on in, whatever the Claude model, or None.
    A conversation from before kept one for each model ("p3-claude.sonnet"): the one with a session is taken up."""
    found = read(db, user_id, run, _thread_path(project))
    if isinstance(found.get("value"), dict):
        return found["value"]
    older = "p{}-".format(int(project or 0))
    return next((value for name, value in leaves(db, user_id, run, THREADS)
                 if name.startswith(older) and isinstance(value, dict) and value.get("id")), None)


def keep_thread(db, user_id, run, project, thread):
    write(db, user_id, run, _thread_path(project), thread, "studio", trusted=True)


def threads_of(db, user_id, run):
    """Every thread the run keeps, to let their sessions go with it."""
    found = read(db, user_id, run, THREADS, limit=PAGE)
    return [leaf["value"] for leaf in found.get("leaves") or [] if isinstance(leaf.get("value"), dict)]


STATE_REF = re.compile(r"^\$state:(/[a-z0-9_./-]+?)(/\*)?$")


def leaves(db, user_id, run, folder):
    """Every leaf one level below a folder, in natural order (2 before 10): [(name, value)]."""
    run, folder = clean_run(run), clean_path(folder)
    where, params = _under(folder)
    rows = db.all("SELECT path, value FROM run_state WHERE user_id = ? AND run = ? AND " + where, (user_id, run, *params))
    found = [(r["path"][len(folder) + 1:], json.loads(r["value"])) for r in rows if "/" not in r["path"][len(folder) + 1:]]
    return sorted(found, key=lambda pair: _natural(pair[0]))


def resolve(db, user_id, run, reference):
    """What a "$state:/motion/assets/maya/ref_1500" reference stands for: the value at that leaf. A value that is
    {"item": id} or a bare library id gives the id. "$state:/folder/*" stands for every leaf of the folder, as a list:
    each value with "n" (its name, a number when it is one) added. Raises RunError, naming the path, when nothing is
    written there: a step may only point at state that already exists."""
    match = STATE_REF.match(str(reference or ""))
    if not match:
        raise RunError("A state reference is written $state:/path/to/leaf, or $state:/folder/* for all of a folder.")
    if match.group(2):
        found = leaves(db, user_id, run, match.group(1))
        if not found:
            raise RunError("state_reference_unresolved: nothing is written under {} yet.".format(match.group(1)))
        name = lambda n: int(n) if n.isdigit() else n
        return [dict(value, n=name(n)) if isinstance(value, dict) else {"n": name(n), "value": value} for n, value in found]
    found = read(db, user_id, run, match.group(1))
    if found.get("missing") or found.get("folder"):
        raise RunError("state_reference_unresolved: nothing is written at {} yet.".format(match.group(1)))
    value = found["value"]
    return value.get("item", value) if isinstance(value, dict) else value
