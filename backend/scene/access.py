"""Asking for access to a project from a link, and its owner or a manager deciding (access_requests, migration 0033).

Someone at a link's "Access required" page asks; the project's owner and managers see the request in the share dialog
and approve it (with a role) or decline it. Nothing here tells the person asking whether the link is real: `ask` gives
the same answer for a made-up link, a deleted project, a project they are already in and a request it stores. Approving
adds the person through `sharing.add`, the one way members are added, in the same transaction as the request's status.

A request can also name one video (`item_id`, migration 0038), asked from its /v page. Approving it gives that one video
(`watch.give`, "This video only", the default) or the whole project as Viewer; a video in no project can't be asked for.
"""

import time

from fastapi import HTTPException

from . import refs, sharing, watch
from .db import as_everyone

NOTE_MOST = 200
DECLINED_QUIET = 7 * 86400   # after a decline, a new request from the same person is taken but not kept for 7 days


def _place(db, ref, project_ref=""):
    """The top-level project id and the module id (None for the project's own canvas) a link names, or (None, None)."""
    if not refs.looks_like(ref, refs.PROJECT, refs.MODULE):
        return None, None
    with as_everyone():
        row = db.one("SELECT p.id, p.ref, p.parent_id, pp.ref AS parent_ref FROM projects p "   # never one in Recently deleted
                     "LEFT JOIN projects pp ON pp.id = p.parent_id WHERE p.ref = ? AND p.deleted IS NULL AND pp.deleted IS NULL", (ref,))
    if row is None or (project_ref and project_ref != (row["parent_ref"] or row["ref"])):
        return None, None
    return (row["parent_id"] or row["id"]), (row["id"] if row["parent_id"] else None)


def ask(db, user, ref, project_ref="", note=""):
    """Ask for access to the project a link names. Returns the project id when a request was stored or changed (to tell
    its owner and managers), else None; the caller answers the same either way."""
    top, module = _place(db, ref, project_ref)
    if top is None:
        return None
    role, _, _ = sharing.role_in(db, user["id"], top)
    if role is not None:
        return None   # already in it: nothing to ask
    return _store(db, user, top, module, None, note)


def ask_item(db, user, public_id, note=""):
    """Ask to watch one item (its /v page). Returns its project's id when a request was stored or changed, else None:
    a made-up or deleted item, one in no project (nobody to ask), or one the person may already watch."""
    row = watch.by_public_id(db, str(public_id or "").lower()[:12])
    if row is None or not row["project_id"] or watch.may_watch(db, user, row):
        return None
    top, here = sharing.top_of(db, row["project_id"])
    if top is None:
        return None
    return _store(db, user, top["id"], here["id"] if here and here["id"] != top["id"] else None, row["id"], note)


def _store(db, user, top, module, item_id, note):
    """Keep the request (one waiting per person, project and item: asking again changes its note), unless the person
    was declined for the same thing less than 7 days ago."""
    note = " ".join(str(note or "").split())[:NOTE_MOST]
    now = time.time()
    with as_everyone():
        if db.one("SELECT 1 FROM access_requests WHERE project_id = ? AND user_id = ? AND COALESCE(item_id, 0) = ? "
                  "AND status = 'declined' AND decided > ?", (top, user["id"], item_id or 0, now - DECLINED_QUIET)):
            return None
        db.run("INSERT INTO access_requests (project_id, module_id, user_id, item_id, note, created) VALUES (?, ?, ?, ?, ?, ?) "
               "ON CONFLICT (project_id, user_id, (COALESCE(item_id, 0))) WHERE status = 'pending' DO UPDATE SET "
               "note = EXCLUDED.note, module_id = EXCLUDED.module_id, created = EXCLUDED.created",
               (top, module, user["id"], item_id, note, now))
    return top


def count(db, project_id):
    """How many requests wait in a project (its top-level id)."""
    with as_everyone():
        return db.one("SELECT COUNT(*) AS n FROM access_requests WHERE project_id = ? AND status = 'pending'", (project_id,))["n"]


def waiting(db, project_id):
    """A project's waiting requests, oldest first: who asks (name, email, when their account was made), the note, the
    module the link named, the video a request to watch one names (item_id, item_name) and when they asked.
    "not_in_org": in an organization's project, the person is not in it (Task 33, part 4): approving them to the whole
    project needs them added to the organization first (Add to organization, or a Creator's Ask to invite)."""
    with as_everyone():
        rows = db.all(
            "SELECT r.id, r.note, r.created, r.user_id, u.name, u.email, u.created AS account_created, "
            "m.name AS module_name, r.item_id, g.name AS item_name, "
            "(t.org_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM organization_members om "
            "WHERE om.org_id = t.org_id AND om.user_id = r.user_id)) AS not_in_org "
            "FROM access_requests r JOIN users u ON u.id = r.user_id JOIN projects t ON t.id = r.project_id "
            "LEFT JOIN projects m ON m.id = r.module_id LEFT JOIN generations g ON g.id = r.item_id "
            "WHERE r.project_id = ? AND r.status = 'pending' ORDER BY r.created",
            (project_id,))
    return [dict(r, not_in_org=bool(r["not_in_org"])) for r in rows]


def approve_added(db, project_id, user_id, decider_id):
    """Someone just put in a project another way (Add to organization with the project): their waiting request for the
    whole project is approved. Returns how many."""
    with as_everyone():
        return db.change("UPDATE access_requests SET status = 'approved', decided_by = ?, decided = ? WHERE project_id = ? "
                         "AND user_id = ? AND status = 'pending' AND item_id IS NULL", (decider_id, time.time(), project_id, user_id))


def decide(db, project, decider, request_id, approve, role="viewer", to="item"):
    """Approve (adding the person with `role`) or decline a waiting request of `project` (sharing.require's row, at
    manager or above). A request to watch one video is approved for that video only (`to` "item", the default) or for
    the whole project as Viewer (`to` "project"). Returns (the request's row, whether the person was added, what they
    were given: "item" or "project"). One transaction, with the request row locked: two people deciding at once, or
    one twice, decide it once."""
    if approve and role not in sharing.ROLES:
        raise HTTPException(400, "Pick a role: viewer, creator or manager.")
    if approve and to not in ("item", "project"):
        raise HTTPException(400, "Pick this video only, or the whole project.")
    gone = HTTPException(404, "This request was already decided, or is gone.")
    with db.transaction(), as_everyone():
        # The video first, then the request: the order a move takes (api/library._move), so the two never deadlock.
        asked = db.one("SELECT item_id FROM access_requests WHERE id = ? AND project_id = ?", (request_id, project["top_id"]))
        item = asked and asked["item_id"] and db.one("SELECT project_id FROM generations WHERE id = ? FOR UPDATE",
                                                     (asked["item_id"],))
        row = db.one("SELECT r.*, u.email, u.name, u.disabled FROM access_requests r JOIN users u ON u.id = r.user_id "
                     "WHERE r.id = ? AND r.project_id = ? FOR UPDATE OF r", (request_id, project["top_id"]))
        if row is None or row["status"] != "pending":
            raise gone
        one_item = bool(row["item_id"]) and to == "item"
        if one_item and (not item or watch.top_id(db, item["project_id"]) != project["top_id"]):
            raise gone   # the video left the project since it was asked for: it is not this project's to give
        if row["item_id"] and to == "project":
            role = "viewer"   # a request to watch one video opens the whole project as Viewer, never more
        if approve and not one_item and role == "manager" and project["role"] != "owner":
            raise HTTPException(403, "Only the project's owner can make someone a manager.")
        added = False
        if approve:
            if row["disabled"]:
                raise HTTPException(409, "This account is turned off, so it can't be added. Decline the request.")
            if one_item:
                watch.give(db, row["item_id"], row["user_id"], decider["id"])
                added = True
            else:
                member = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?",
                                (project["top_id"], row["user_id"]))
                if member is None and row["user_id"] != project["owner_id"]:
                    done, problems = sharing.add(db, project, decider, [{"email": row["email"], "role": role}])
                    if problems:
                        raise HTTPException(400, problems[0]["problem"])
                    added = bool(done)
                # someone added another way meanwhile keeps the role they have
        db.run("UPDATE access_requests SET status = ?, decided_by = ?, decided = ? WHERE id = ?",
               ("approved" if approve else "declined", decider["id"], time.time(), request_id))
    return row, added, ("item" if one_item else "project")
