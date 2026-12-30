"""Shot approval (Task 57A): the state of a picture, video or sound in a project, who may set it, and the lock.

Four states, kept on the item (generations.approval, migration 0057): Draft (the default, shown as nothing), Ready for
review, Changes requested (with a short note) and Approved. Each change is kept in item_states: who, when, which state,
the note. The project role decides on the server (sharing.role_in, an older project too):

    Creator                       Draft, Ready for review (never on or off an approved item)
    Manager, Owner, Studio admin  every state, and unlock (set another state on an approved item)
    Viewer                        sees the state and the notes

One approved take per shot. The shot is the stack the canvas draws (`shot_of`, the same rule as the page's arrange.ts,
checked against it by test_approval's shared fixture): approving another take of it asks first (`replace` names the
approved take the person saw); the earlier one becomes Draft. Two people approving two takes of one shot at once: the
shot's lock (an advisory lock per project, then the rows) lets one win, and the other is told.

Approved means locked: nobody deletes, bins or moves it to another project (`refuse_locked`, asked by every route that
does, and again with the row locked) until a Manager or above sets another state. Playing, downloading, sharing and
using it as a reference stay open. Deleting a whole project or module stays possible for who may do it; the question
says how many approved items it holds (`approved_in`). A Studio admin's removal for broken rules (moderation) still
removes it; the console's plain delete does not.
"""

import time

from fastapi import HTTPException

from . import placement, sharing
from .db import as_everyone

STATES = ("draft", "review", "changes", "approved")
LABELS = {"draft": "Draft", "review": "Ready for review", "changes": "Changes requested", "approved": "Approved"}
KINDS = ("image", "video", "audio")   # a picture, a video or a sound
CREATOR = ("draft", "review")         # what a Creator may set
NOTE_MOST = 500
LOCK_KEY = 57                         # the first half of the advisory lock (the project is the second)
LOCKED = "{} is approved, so it is locked. A Manager or above sets another state first to unlock it."


def label(state):
    return LABELS.get(state or "draft", "Draft")


def may(role, now, to):
    """Whether someone with this project role may move an item from state `now` to `to`."""
    if not role or to not in STATES:
        return False
    rank = sharing.RANK.get(role, 0)
    if rank >= sharing.RANK["manager"]:
        return True
    if rank >= sharing.RANK["creator"]:
        return (now or "draft") != "approved" and to in CREATOR
    return False


def choices(role, now):
    """The states this role may set on an item in state `now` (not the one it is in)."""
    return [s for s in STATES if s != (now or "draft") and may(role, now, s)]


def locked(row):
    return bool(row) and row.get("approval") == "approved"


def refuse_locked(row):
    """409 when the item is approved: it can't be deleted, binned or moved until a Manager or above unlocks it."""
    if locked(row):
        raise HTTPException(409, LOCKED.format('"{}"'.format(row.get("name") or "This item")))


# ---------------------------------------------------------------- the shot an item is a take of

def _shot_number(settings):
    """The story shot number as the page reads it (geometry.ts shotNumber): a whole number above 0, nothing else."""
    n = (settings or {}).get("shot_number") if isinstance(settings, dict) else None
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else None


FINAL_CUTS = ("edit/assemble", "edit/film")
CUTS = ("edit/ffmpeg",) + FINAL_CUTS


def is_final_cut(row):
    """geometry.ts isFinalCut: an assembled film, or a cut (CUTS) that is a video and names Final video."""
    if row["workflow"] in FINAL_CUTS:
        return True
    said = (row["settings"] or {}).get("board") if isinstance(row["settings"], dict) else None
    return (row["workflow"] in CUTS and (row.get("kind") or "video") == "video" and isinstance(said, str)
            and said.strip().lower() == "final video")


def shot_key(row, boards, entries=(), rows=None):
    """The shot an item is a take of, by the page's rule (arrange.ts): the stack its job put it on, on a board other
    than Outputs ("board:<board>:<group>"); on Outputs, its row there: its story shot number, else its stack
    ("outputs:shot:<n>", "outputs:board:..."); elsewhere its story shot number's row ("shot:<n>"); else it is a shot
    of its own ("item:<id>"). Exactly the stacks the canvas draws, so a take is approved against the takes shown with it.
    A NeuralCore entry made from it and on no stack is a card of its own. `boards`: the canvas's placement boards;
    `entries`: the item ids NeuralCore entries of the canvas were made from; `rows`: {id: row} of the stacks' items, to
    tell a final cut (a final cut on Outputs is drawn on Final video). Settings as read from JSON."""
    import json
    settings = row["settings"]
    if isinstance(settings, str):
        try:
            settings = json.loads(settings)
        except ValueError:
            settings = {}
    found = None
    for board in boards:   # the last one naming it wins, as on the page
        for stack in board.get("stacks") or []:
            members = [i for i in stack.get("items") or [] if isinstance(i, int) and (rows is None or i in rows)]
            if row["id"] in members:
                found = (board["name"], stack.get("group"), members)
    n = _shot_number(settings)
    if found:
        name, group, members = found
        key = "board:{}:{}".format(name, group)
        first = (rows or {}).get(members[0]) if members else None
        outputs = str(name).lower() == placement.OUTPUTS.lower() and not (first and is_final_cut(_parsed(first)))
        if not outputs:
            return key
        return "outputs:" + ("shot:{}".format(n) if n else key)   # Outputs is laid out in shots of its own
    if row["id"] in entries:
        return "item:{}".format(row["id"])
    return "shot:{}".format(n) if n else "item:{}".format(row["id"])


def _parsed(row):
    import json
    row = dict(row)
    if isinstance(row.get("settings"), str):
        try:
            row["settings"] = json.loads(row["settings"])
        except ValueError:
            row["settings"] = {}
    return row


def canvas_facts(db, project_id):
    """What the shot rule reads of one canvas: its placement boards, the item ids its NeuralCore entries were made from,
    and its items ({id: row}) in that project."""
    from . import kit
    top, _ = sharing.top_of(db, project_id)
    owner = top["user_id"] if top else 0
    boards = placement.read(db, owner, project_id)["boards"]
    with as_everyone():
        rows = {r["id"]: r for r in db.all("SELECT id, workflow, kind, settings, approval, approval_at, name, user_id, project_id "
                                           "FROM generations WHERE project_id = ? AND run = ''", (project_id,))}
        entries = {e["made_from"] for e in kit.entries(db, owner, project_id) if e.get("made_from") and not e.get("about")}
    return boards, entries, rows


def shot_of(db, row):
    boards, entries, rows = canvas_facts(db, row["project_id"])
    rows.setdefault(row["id"], row)
    return shot_key(row, boards, entries, rows)


def winner_first(rows):
    """Approved takes of one shot, the one that counts first: the latest approved (approval_at, then the higher id).
    A shot's stack can change after an approval (a take added to or taken off NeuralCore, a final cut on Outputs), so
    two may end up approved in one shot; the page (arrange.ts) puts the same one on top and marks both."""
    return sorted(rows, key=lambda r: (r.get("approval_at") or 0, r["id"]), reverse=True)


def approved_takes(db, row, facts=None):
    """The other approved takes of this item's shot, the one that counts first (winner_first)."""
    if not row.get("project_id"):
        return []
    boards, entries, rows = facts or canvas_facts(db, row["project_id"])
    rows.setdefault(row["id"], row)
    mine = shot_key(row, boards, entries, rows)
    return winner_first([other for other in rows.values() if other["id"] != row["id"] and other.get("approval") == "approved"
                         and shot_key(other, boards, entries, rows) == mine])


def approved_take(db, row, facts=None):
    """The approved take of this item's shot that counts (another than this one), or None."""
    found = approved_takes(db, row, facts)
    return found[0] if found else None


# ---------------------------------------------------------------- setting a state

def _where(db, user, item_id):
    """(the item's row, the person's project role). 404 for someone who can't open it (a removed person, a guest
    outside), as every item route; 400 for an item no state is kept for."""
    with as_everyone():
        row = db.one("SELECT * FROM generations WHERE id = ?", (item_id,)) if isinstance(item_id, int) and not isinstance(item_id, bool) else None
    if row is None or not row["project_id"]:
        if row is not None and sharing.item_role(db, user["id"], row):
            raise HTTPException(400, "Only work in a project has a state. Move it to a project first.")
        raise HTTPException(404, "No such item.")
    role = _role(db, user, row["project_id"])
    if role is None:
        raise HTTPException(404, "No such item.")
    return row, role


def _role(db, user, project_id):
    """The project role, and a Studio admin as owner everywhere, an older project's too (the role table: a Studio
    admin sets every state). A project in the bin opens for no one."""
    role = sharing.role_in(db, user["id"], project_id)[0]
    if role is None and not sharing.deleted(db, project_id):
        from . import orgs
        if orgs.studio_admin(db, user["id"]):
            return "owner"
    return role


def about(db, user, item_id):
    """What the viewer shows of an item's state: the state, its note, who set it, the history (newest first), what this
    person may set, and the other approved take of its shot (approving this one asks first)."""
    row, role = _where(db, user, item_id)
    others = approved_takes(db, row) if row["kind"] in KINDS else []
    other = others[0] if others else None
    return {"also_approved": row["approval"] == "approved" and bool(others), "state": row["approval"], "label": label(row["approval"]), "note": row["approval_note"],
            "by": _name(db, row["approval_by"]), "at": row["approval_at"], "role": role,
            "may": choices(role, row["approval"]) if row["kind"] in KINDS and not row["run"] else [],
            "approved_take": {"id": other["id"], "name": other["name"]} if other else None,
            "history": history(db, item_id)}


def _name(db, user_id):
    if not user_id:
        return ""
    with as_everyone():
        found = db.one("SELECT name FROM users WHERE id = ?", (user_id,))
    return found["name"] if found else ""


def history(db, item_id):
    with as_everyone():
        rows = db.all("SELECT s.state, s.note, s.why, s.at, u.name AS by FROM item_states s LEFT JOIN users u ON u.id = s.user_id "
                      "WHERE s.item_id = ? ORDER BY s.at DESC, s.id DESC LIMIT 100", (item_id,))
    return [dict(r, label=label(r["state"]), by=r["by"] or "Someone") for r in rows]


def _record(db, item_id, user_id, state, note="", why=""):
    db.run("INSERT INTO item_states (item_id, user_id, state, note, why, at) VALUES (?, ?, ?, ?, ?, ?)",
           (item_id, user_id, state, note[:NOTE_MOST], why[:200], time.time()))


def clean_note(note):
    if note is None:
        return ""
    if not isinstance(note, str):
        raise HTTPException(400, "A note is text.")
    return " ".join(note.split())[:NOTE_MOST]


def set_state(db, user, item_id, to, note="", replace=None):
    """Set an item's state as this person (their project role decides). `replace`: the approved take of the shot the
    person saw when they asked (None: none); approving while another is approved needs it, and the other becomes Draft.
    Returns {"item": the new state, "moved": the id of the take that lost its approval, or None, "project_id"}."""
    if to not in STATES:
        raise HTTPException(400, "A state is draft, review, changes or approved.")
    note = clean_note(note)
    if to == "changes" and not note:
        raise HTTPException(400, "Say what should change: Changes requested needs a short note.")
    if replace is not None and (isinstance(replace, bool) or not isinstance(replace, int)):
        raise HTTPException(400, "replace is the id of the approved take.")
    row, role = _where(db, user, item_id)   # asked before anything is locked: 404 tells nothing
    if row["kind"] not in KINDS or row["run"]:
        raise HTTPException(400, "Only a picture, a video or a sound on the canvas has a state.")
    if not may(role, row["approval"], to):
        _refuse(role, row["approval"], to)
    project_id = row["project_id"]
    moved = None
    with db.transaction(), as_everyone():
        db.one("SELECT pg_advisory_xact_lock(?::int, ?::int)", (LOCK_KEY, int(project_id) % 2147483647))   # one change of a shot at a time
        row = db.one("SELECT * FROM generations WHERE id = ? FOR UPDATE", (item_id,))
        if row is None or row["project_id"] != project_id:
            raise HTTPException(409, "It was moved or deleted meanwhile. Look again.")
        role = _role(db, user, project_id)   # asked again inside: a role taken away meanwhile counts
        if role is None:
            raise HTTPException(404, "No such item.")
        if not may(role, row["approval"], to):
            _refuse(role, row["approval"], to)
        if row["approval"] == to and (to != "changes" or row["approval_note"] == note):
            return {"item": _state(db, item_id), "moved": None, "project_id": project_id}   # nothing changes, nobody else
        if to == "approved":
            others = approved_takes(db, row)
            if others:
                other = others[0]
                if replace != other["id"]:
                    by = _name(db, db.one("SELECT approval_by FROM generations WHERE id = ?", (other["id"],))["approval_by"])
                    raise HTTPException(409, "Another take of this shot is approved{}: \"{}\". Look again, then approve this "
                                             "one instead if you still want to.".format(" by " + by if by else "", other["name"]))
                for one in others:   # every other approved take of the shot (two, when its stack changed since)
                    db.one("SELECT id FROM generations WHERE id = ? FOR UPDATE", (one["id"],))
                    db.run("UPDATE generations SET approval = 'draft', approval_note = '', approval_by = ?, approval_at = ? WHERE id = ?",
                           (user["id"], time.time(), one["id"]))
                    _record(db, one["id"], user["id"], "draft", why="Approval moved to \"{}\"".format(row["name"])[:200])
                moved = other["id"]
        db.run("UPDATE generations SET approval = ?, approval_note = ?, approval_by = ?, approval_at = ? WHERE id = ?",
               (to, note if to == "changes" else "", user["id"], time.time(), item_id))
        _record(db, item_id, user["id"], to, note)
    return {"item": _state(db, item_id), "moved": moved, "project_id": project_id}


def _refuse(role, now, to):
    if not role or sharing.RANK.get(role, 0) < sharing.RANK["creator"]:
        raise HTTPException(403, "As viewer in this project you can see states and notes, not change them.")
    if (now or "draft") == "approved":
        raise HTTPException(403, "It is approved. Only a Manager or above unlocks it.")
    raise HTTPException(403, "As creator in this project you can set Draft or Ready for review. A Manager or above sets "
                             "{}.".format(label(to)))


def _state(db, item_id):
    with as_everyone():
        row = db.one("SELECT id, approval, approval_note, approval_by, approval_at FROM generations WHERE id = ?", (item_id,))
    return {"id": row["id"], "approval": row["approval"], "approval_note": row["approval_note"],
            "approval_by": row["approval_by"], "approval_at": row["approval_at"]}


# ---------------------------------------------------------------- the bin, and deleting for good

def back_as_draft(db, item, by):
    """An item coming back from Recently deleted comes back as Draft, with its history (inside the restore's
    transaction; `item` is the row about to be put back, changed in place)."""
    was = item.get("approval") or "draft"
    item["approval"], item["approval_note"], item["approval_by"], item["approval_at"] = "draft", "", None, None
    if was != "draft":
        _record(db, item["id"], by, "draft", why="Back from Recently deleted")


def forget(db, item_ids):
    """The history of items deleted for good."""
    if item_ids:
        with as_everyone():
            db.run("DELETE FROM item_states WHERE item_id = ANY(?)", (list(item_ids),))


def approved_in(db, project_id, modules=False):
    """How many approved items a project or module holds (`modules`: a project with its modules)."""
    with as_everyone():
        if modules:
            return db.one("SELECT COUNT(*) AS n FROM generations WHERE approval = 'approved' AND project_id IN "
                          "(SELECT id FROM projects WHERE id = ? OR parent_id = ?)", (project_id, project_id))["n"]
        return db.one("SELECT COUNT(*) AS n FROM generations WHERE approval = 'approved' AND project_id = ?", (project_id,))["n"]


# ---------------------------------------------------------------- the agent respects it (57B)
#
# The agent never makes an approved shot again by itself. The server asks each step that would (remake_hit): a plan's
# step, a retake, "Another take", an automatic fix and the Director's steps all reach studio.create_job (or aftercare's
# retake_now), which refuse it (ApprovedShot, before anything is charged) unless a person said yes on the card to this
# approved take ("Shot 4 is approved. Make another take?"): settings["approved_ok"] = its id. Only a person's request
# carries that yes: a plan's yes is kept in its progress at plans.create (from the card), never in the model's step.
# The agent is told the states (states_text), may suggest Ready for review, and never sets a state: it has no tool
# that does, and set_state needs a person.

YES = "approved_ok"   # the job setting with a person's yes: the id of the approved take they said yes to


class ApprovedShot(HTTPException):
    """A step would make an approved shot again without a yes: refused before anything is charged."""

    def __init__(self, hit):
        self.hit = hit
        super().__init__(409, refused_words(hit), headers={"X-Scene-Confirm": "approved-shot"})


def ask_words(hit):
    """The question on the card: "Shot 4 is approved. Make another take?" """
    settings = _parsed(hit)["settings"] or {}
    n = _shot_number(settings)
    return "{} is approved. Make another take?".format("Shot {}".format(n) if n else '"{}"'.format(hit.get("name") or "This shot"))


def refused_words(hit):
    return ask_words(hit).replace(" Make another take?", "") + " It is not made again without a yes on the card."


def _kind_of(workflow):
    kind = str(workflow or "").split("/", 1)[0]
    return kind if kind in KINDS else None


def remake_hit(db, project_id, settings, workflow=None, facts=None):
    """The approved take a new job with these settings would make again, or None: one whose shot (the canvas's rule,
    shot_key) the job's result would land in, the approved item it is a retake of (a new picture or video that only
    starts on an approved one, as a reference, is not), or an approved take of the same story shot number. Of the same
    kind (picture, video, sound) only. Cheap when the project has nothing approved (one indexed count)."""
    import copy
    settings = settings if isinstance(settings, dict) else {}
    kind = _kind_of(workflow or settings.get("workflow"))
    if not project_id or not kind:
        return None
    with as_everyone():
        if not db.one("SELECT 1 FROM generations WHERE project_id = ? AND approval = 'approved' AND run = '' LIMIT 1", (project_id,)):
            return None
    boards, entries, rows = facts or canvas_facts(db, project_id)   # `facts`: read once for a whole plan (plan_facts)
    boards = copy.deepcopy(boards)
    new = {"id": 0, "workflow": str(settings.get("workflow") or workflow or ""), "kind": kind, "settings": settings}
    name = placement.clean_board(settings.get("board"))
    if name:   # where placement.place would put it: on its group's stack of that board (made on first use)
        group = placement.group_of(settings, 0)
        board = next((b for b in boards if str(b["name"]).lower() == name.lower()), None)
        if board is None:
            board = {"name": name, "stacks": []}
            boards.append(board)
        stack = next((s for s in board["stacks"] if s.get("group") == group), None)
        if stack is None:
            board["stacks"].append({"group": group, "items": [0]})
        else:
            stack["items"] = [0] + list(stack.get("items") or [])
    rows = dict(rows)
    rows[0] = new
    mine = shot_key(new, boards, entries, rows)
    n = _shot_number(settings)
    parent = settings.get("parent")
    shot = settings.get("shot") if isinstance(settings.get("shot"), dict) else {}
    retake = ((isinstance(shot.get("take"), int) and shot["take"] >= 2) or settings.get("auto_retake") is True
              or str(settings.get("name") or "").endswith(" · retake"))   # made again from `parent` (workspace._retake)
    hits = []
    for row in rows.values():
        # the same kind only: a video started on an approved picture of its shot (its frame) makes that picture again
        # no more than a picture used as a reference does
        if not row["id"] or row.get("approval") != "approved" or row.get("kind") != kind:
            continue
        if (shot_key(row, boards, entries, rows) == mine or (retake and row["id"] == parent)
                or (n and _shot_number(_parsed(row)["settings"]) == n)):
            hits.append(row)
    return winner_first(hits)[0] if hits else None


def plan_facts(db, project_id):
    """canvas_facts read once for checking every step of one plan, or None when nothing in the project is approved
    (remake_hit then answers at once). A single job (create_job) reads them fresh: takes land between a plan's steps."""
    if not project_id:
        return None
    with as_everyone():
        if not db.one("SELECT 1 FROM generations WHERE project_id = ? AND approval = 'approved' AND run = '' LIMIT 1", (project_id,)):
            return None
    return canvas_facts(db, project_id)


def check_remake(db, project_id, settings, workflow=None):
    """Refuse a job that would make an approved shot again unless its settings carry a person's yes to that take
    (YES). The yes is taken out of the settings either way. Returns the approved take a yes let through, or None."""
    yes = settings.pop(YES, None) if isinstance(settings, dict) else None
    hit = remake_hit(db, project_id, settings, workflow)
    if hit is None:
        return None
    if isinstance(yes, int) and not isinstance(yes, bool) and yes == hit["id"]:
        return hit
    raise ApprovedShot(hit)


STATES_MOST = 60   # lines of states the agent is told; the rest are counted


def states_text(db, project_id):
    """The shot states the agent is told, briefly: only items not Draft, one line each (a shot by its number when it
    has one), at most STATES_MOST, the notes of Changes requested (people's words: framed as data, agent.external), and
    the rule. "" when everything is Draft (nothing is added then)."""
    with as_everyone():
        rows = db.all("SELECT id, name, kind, settings, approval, approval_note, approval_at FROM generations "
                      "WHERE project_id = ? AND run = '' AND approval <> 'draft' ORDER BY id", (project_id,))
    if not rows:
        return ""
    lines, notes = [], []
    for row in rows[:STATES_MOST]:
        n = _shot_number(_parsed(row)["settings"])
        what = "Shot {} {} #{}".format(n, row["kind"], row["id"]) if n else "#{} \"{}\"".format(row["id"], str(row["name"] or "")[:40])
        lines.append("- {}: {}".format(what, label(row["approval"]) + (" (note below)" if row["approval"] == "changes" else "")))
        if row["approval"] == "changes":
            notes.append("#{}: {}".format(row["id"], " ".join(str(row["approval_note"] or "").split())[:160]))
    if len(rows) > STATES_MOST:
        lines.append("- and {} more".format(len(rows) - STATES_MOST))
    from .agent import external
    return ("Shot states (set by people; every other item is Draft):\n" + "\n".join(lines) +
            ("\nWhat people asked to change:\n" + external("\n".join(notes), "review notes") if notes else "") +
            "\nAn approved shot is never made again unless the user asks for it by name; then the plan's card asks them. "
            "When you cut a film yourself, use each shot's approved take (#id above). "
            "You may suggest Ready for review; only people approve or unlock.")


def _shot_name(row):
    n = _shot_number(_parsed(row)["settings"])
    return "Shot {}".format(n) if n else '"{}"'.format(row.get("name") or "#{}".format(row["id"]))


def film_takes(db, project_id, ids, user_id=None):
    """The takes a film is put together from: for each id, the approved take of its shot (of the same kind) when there
    is one, else the id as it is today. `user_id`: whose cut it is: the cut is made from their own files only, so
    another member's approved take is never put in: a shot that has only that (a step held for it) is left out (None),
    one with a take of today's keeps it; both are named. Returns (ids, None for a shot left out; the names of the shots
    not approved yet; notes, one sentence each)."""
    if not project_id or not ids:
        return list(ids), [], []
    facts = canvas_facts(db, project_id)
    rows = facts[2]
    out, waiting, notes = [], [], []
    for item_id in ids:
        row = rows.get(item_id)
        if row is None:
            out.append(item_id)
        elif row.get("approval") == "approved":
            if user_id is not None and row.get("user_id") != user_id:
                out.append(None)
                notes.append("{}: its approved take is another member's, so it is left out.".format(_shot_name(row)))
            else:
                out.append(item_id)
        else:
            others = [o for o in approved_takes(db, row, facts) if o.get("kind") == row.get("kind")]
            mine = [o for o in others if user_id is None or o.get("user_id") == user_id]
            if mine:
                out.append(mine[0]["id"])
                notes.append("{}: the approved take is used; the new take waits for approval.".format(_shot_name(row)))
            else:
                out.append(item_id)
                waiting.append(_shot_name(row))
                if others:
                    notes.append("{}: its approved take is another member's, so today's take is used.".format(_shot_name(row)))
    return out, waiting, notes


def not_approved_words(waiting, notes=()):
    """What the cut says: the shots not approved yet, then the notes."""
    said = "Not approved yet: {}.".format(", ".join(waiting[:20]) + (" and {} more".format(len(waiting) - 20) if len(waiting) > 20 else "")) if waiting else ""
    return " ".join(t for t in (said, *notes[:20]) if t)
