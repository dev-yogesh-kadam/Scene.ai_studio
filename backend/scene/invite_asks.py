"""Asking to invite someone into an organization from one of its projects (Task 33, part 4; migration 0052).

A Creator adds people only to the projects they made (sharing.may_people) and can't add anyone to the organization
(orgs.RULES). When the share window says someone is not in the organization, a Creator's button is Ask to invite: the
request goes to those who could do it, the organization's Owner and the Managers who add people to that project
(`deciders`), and opens Add people for them with the email, the role and the project filled in. Adding (or inviting)
that email to that project from Add people marks the request done (`close`); they may also decline it. One pending
request for each email and project at a time: asking again returns the one there.

Every check is the server's: the asker must add people to the project (sharing.require_people), be a Creator there
(an Owner, Manager or Studio admin adds them themselves), and the email must not be in the organization already.
"""

import time

from fastapi import HTTPException

from . import invites, orgs, sharing
from .db import as_everyone

YOURSELF = "You can add people to the organization yourself: use Add to organization."
PER_ASKER_PER_DAY = 20   # requests one person may make in a day, in one organization (counted in the database)
PER_ORG_PER_DAY = 50     # requests an organization may get in a day
TOO_MANY = "Too many requests to invite today. Try again tomorrow, or ask the Owner directly."


def ask(db, here, asker, email, role):
    """Ask the Owner and Managers to invite `email` into the organization and this project (`here`:
    sharing.require_people's row) as `role`. Returns (the request's row, made now)."""
    email = str(email or "").strip().lower()
    if not invites.sharing_email(email):
        raise HTTPException(400, "{} is not an email address.".format(email or "That"))
    if role not in sharing.ROLES:
        raise HTTPException(400, "Pick a role: viewer, creator or manager.")
    if not here.get("org_id"):
        raise HTTPException(400, "Only a project of an organization has an organization to invite to.")
    if role == "manager" and here["role"] != "owner":
        raise HTTPException(403, "Only the project's owner can make someone a manager.")
    acting = orgs.acting_role(db, here["org_id"], asker["id"])
    if acting in ("owner", "manager"):
        raise HTTPException(409, YOURSELF)
    if acting != "member":
        raise HTTPException(403, sharing.PEOPLE_REFUSED)
    with db.transaction(), as_everyone():
        db.one("SELECT id FROM organizations WHERE id = ? FOR UPDATE", (here["org_id"],))   # two asks at once: one row
        person = db.one("SELECT u.id FROM users u WHERE LOWER(u.email) = ?", (email,))
        if person is not None and db.one("SELECT 1 FROM organization_members WHERE org_id = ? AND user_id = ?",
                                         (here["org_id"], person["id"])):
            raise HTTPException(409, "{} is in the organization already: add them to the project.".format(email))
        there = db.one("SELECT * FROM invite_asks WHERE project_id = ? AND email = ? AND status = 'pending'",
                       (here["top_id"], email))
        if there is not None:
            return there, False
        since = time.time() - 86400
        counts = db.one("SELECT COUNT(*) FILTER (WHERE asked_by = ?) AS mine, COUNT(*) AS all_ FROM invite_asks "
                        "WHERE org_id = ? AND created > to_timestamp(?)", (asker["id"], here["org_id"], since))
        if counts["mine"] >= PER_ASKER_PER_DAY or counts["all_"] >= PER_ORG_PER_DAY:
            raise HTTPException(429, TOO_MANY)
        org_role = "viewer" if role == "viewer" else "member"
        ask_id = db.run("INSERT INTO invite_asks (org_id, project_id, asked_by, email, role, org_role, created) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)", (here["org_id"], here["top_id"], asker["id"], email, role, org_role, time.time()))
        return db.one("SELECT * FROM invite_asks WHERE id = ?", (ask_id,)), True


def deciders(db, org_id, project_id):
    """The user ids who may act on a request for this project: the organization's Owner(s) and the Managers who add
    people to it (sharing.may_people). A Studio admin outside the organization is not told."""
    with as_everyone():
        rows = db.all("SELECT user_id FROM organization_members WHERE org_id = ? AND role IN ('owner', 'manager', 'admin')",
                      (org_id,))
    return [r["user_id"] for r in rows if sharing.may_people(db, r["user_id"], project_id)]


def asker_still_may(db, row):
    """Whether the person who asked still adds people to that project as a Creator of its organization (they may have
    left, been made a Viewer, or the project moved)."""
    top, _ = sharing.top_of(db, row["project_id"])
    return (bool(top) and top.get("org_id") == row["org_id"] and orgs.acting_role(db, row["org_id"], row["asked_by"]) == "member"
            and sharing.may_people(db, row["asked_by"], row["project_id"]))


def drop_lost(db, org_id):
    """Take away the pending requests of this organization whose asker no longer may ask (left it, made a Viewer or a
    Manager, the project gone from them). Returns how many."""
    with as_everyone():
        rows = db.all("SELECT * FROM invite_asks WHERE org_id = ? AND status = 'pending'", (org_id,))
    lost = [r["id"] for r in rows if not asker_still_may(db, r)]
    if lost:
        with as_everyone():
            db.run("DELETE FROM invite_asks WHERE id = ANY(?) AND status = 'pending'", (lost,))
    return len(lost)


def waiting(db, org, user):
    """The pending requests of this organization that `user` may act on (they add people to the project), newest first,
    each with the asker's name and the project's name."""
    with as_everyone():
        rows = db.all("SELECT a.id, a.org_id, a.asked_by, a.project_id, a.email, a.role, a.org_role, a.created, u.name AS asked_by_name, "
                      "p.name AS project_name FROM invite_asks a JOIN users u ON u.id = a.asked_by "
                      "JOIN projects p ON p.id = a.project_id WHERE a.org_id = ? AND a.status = 'pending' AND p.deleted IS NULL "
                      "ORDER BY a.created DESC",
                      (org["id"],))
    allowed = {}
    found = []
    for r in rows:
        if r["project_id"] not in allowed:
            allowed[r["project_id"]] = sharing.may_people(db, user["id"], r["project_id"])
        if allowed[r["project_id"]] and asker_still_may(db, r):   # an asker who lost the project: not shown
            found.append(dict(r))
    return found


def decline(db, org, user, ask_id):
    """Decline a pending request: only someone who adds people to its project. Returns the row."""
    with db.transaction(), as_everyone():
        row = db.one("SELECT * FROM invite_asks WHERE id = ? AND org_id = ? FOR UPDATE", (ask_id, org["id"]))
        if row is None or row["status"] != "pending":
            raise HTTPException(404, "This request was already decided, or is gone.")
        if not sharing.may_people(db, user["id"], row["project_id"]):
            raise HTTPException(403, sharing.PEOPLE_REFUSED)
        db.run("UPDATE invite_asks SET status = 'declined', decided_by = ?, decided = ? WHERE id = ?",
               (user["id"], time.time(), ask_id))
    return row


def close(db, project_id, email, user):
    """The person was added to the organization and the project (or invited to both): their pending request for this
    project, if any, is done. Returns the closed rows (to tell the asker)."""
    with as_everyone():
        rows = db.all("SELECT * FROM invite_asks WHERE project_id = ? AND email = ? AND status = 'pending'",
                      (project_id, str(email or "").strip().lower()))
        if rows:
            db.run("UPDATE invite_asks SET status = 'done', decided_by = ?, decided = ? WHERE project_id = ? AND email = ? "
                   "AND status = 'pending'", (user["id"], time.time(), project_id, str(email or "").strip().lower()))
    return rows


def pending_emails(db, project_id):
    """The emails with a pending request for this project (the share window says "Asked")."""
    with as_everyone():
        return [r["email"] for r in db.all("SELECT email FROM invite_asks WHERE project_id = ? AND status = 'pending'", (project_id,))]
