"""Projects shared with other people: who is in a project and what each one may do there.

A project's owner adds people by email, each with a role. A member works in the whole project: its own canvas and every
module. What a member makes stays theirs (their credits, their folder of results), filed in the project for everyone in
it to see. The canvas layout and NeuralCore of a project are the owner's, which members open and,
by their role, change.

Every route that touches a project asks `require` first. Rows of other people are then read for the project only, on
the owner's behalf (db.as_everyone); the database's own guard of each user's rows stays as it is.

A project of an organization (projects.org_id, orgs.py) adds the organization's roles to the project's (`role_in`):
its Owner is the project's owner, an Admin at least a manager, the person who made the project its owner only while they
are in the organization, other members their role in the project or the role the project is opened to the organization
with (`org_open`), whichever is higher, and a guest (in the project, not in the organization) a viewer at most, whatever
role is stored. Having made an item is never enough there: the project role decides (`item_role`). An older project (no
organization) keeps the rules it always had, but no paid work starts in it (`require_making`).
"""

import time

from fastapi import HTTPException

from .db import as_everyone

# A member's role, from least to most. The owner is above them all and is not a member.
ROLES = ("viewer", "creator", "manager")
RANK = {"viewer": 1, "creator": 2, "manager": 3, "owner": 4}
LABELS = {"viewer": "Viewer", "creator": "Creator", "manager": "Manager", "owner": "Owner"}
ABOUT = {
    "viewer": "Sees the project, its canvases and what is made there, and downloads it.",
    "creator": "Also makes things there, adds modules, arranges the canvas and edits NeuralCore.",
    "manager": "Also adds and removes people, renames the project and its modules, and deletes modules.",
}
# What each action needs, so the routes and the studio say the same thing.
NEEDS = {"see": "viewer", "make": "creator", "manage": "manager", "own": "owner"}


def top_of(db, project_id):
    """The project a project id is in (itself, or the project of a module), or None."""
    with as_everyone():
        row = db.one("SELECT * FROM projects WHERE id = ?", (project_id,))
        if row and row["parent_id"]:
            return db.one("SELECT * FROM projects WHERE id = ?", (row["parent_id"],)), row
    return row, row


def _org_state(db, org_id, user_id):
    """(whether the organization is open: there and not deleted, the person's role in it or None)."""
    with as_everyone():
        row = db.one("SELECT o.deleted, (SELECT m.role FROM organization_members m WHERE m.org_id = o.id AND m.user_id = ?) AS role "
                     "FROM organizations o WHERE o.id = ?", (user_id, org_id))
    if row is None or row["deleted"]:
        return False, None
    return True, row["role"]


def role_in(db, user_id, project_id):
    """(role, the project or module asked for, its project) for this user, role None when they are not in it.

    In an organization's project: its Owner is "owner"; an Admin at least "manager"; the project's maker "owner" while
    still in the organization; another member the higher of their project role and the role the project is opened to
    the organization with; a guest (not in the organization) "viewer" at most. A deleted organization's projects open
    for no one. An older project (no organization): its maker is its owner, its members have their stored role."""
    top, here = top_of(db, project_id)
    if top is None:
        return None, None, None
    org_id = top.get("org_id")
    if not org_id:
        if top["user_id"] == user_id:
            return "owner", here, top
        with as_everyone():
            member = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (top["id"], user_id))
        return (member["role"] if member else None), here, top
    open_, org_role = _org_state(db, org_id, user_id)
    if not open_:
        return None, here, top
    if org_role == "owner":
        return "owner", here, top
    with as_everyone():
        member = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (top["id"], user_id))
    stored = member["role"] if member else None
    if org_role is None:   # a guest: a viewer at most, whatever role is stored; nobody outside spends the organization's credits
        return ("viewer" if stored else None), here, top
    found = [stored, top.get("org_open"), "manager" if org_role == "admin" else None,
             "owner" if top["user_id"] == user_id else None]
    return max((r for r in found if r), key=RANK.get, default=None), here, top


OLDER = "Move this project to an organization to keep creating."
NO_PROJECT = "Open a project in an organization to keep creating."


def item_role(db, user_id, row):
    """The person's role for a library item (a row of generations), or None when they may not open it. In an
    organization's project the project role decides, never having made it; in an older project, or in none, the
    maker may as before (as its owner), and the people of its project by their role."""
    if row is None:
        return None
    if row["project_id"]:
        role, _, top = role_in(db, user_id, row["project_id"])
        if top is not None and top.get("org_id"):
            return role
        if row["user_id"] == user_id:
            return "owner"
        return role
    return "owner" if row["user_id"] == user_id else None


def item_open(db, user_id, item_id, need="viewer"):
    """The library item with this id when this person's role for it (item_role) is `need` or more, else None."""
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0:
        return None
    with as_everyone():
        row = db.one("SELECT * FROM generations WHERE id = ?", (item_id,))
    role = item_role(db, user_id, row)
    return row if role and RANK[role] >= RANK[need] else None


def source_fits(db, user_id, row, project_id):
    """Whether an item may be a source of work filed in `project_id` (a parent, a clip, a sound): one of an
    organization's projects only for work in that same organization (nothing is carried out of it); an older item, or
    one in no project, only when this person made it."""
    source, _ = top_of(db, row["project_id"]) if row and row["project_id"] else (None, None)
    if source is not None and source.get("org_id"):
        target, _ = top_of(db, project_id) if project_id else (None, None)
        return bool(target) and target.get("org_id") == source["org_id"]
    return bool(row) and row["user_id"] == user_id


def in_org_project(db, project_id):
    """Whether a project or module id is in an organization's project."""
    top, _ = top_of(db, project_id) if project_id else (None, None)
    return bool(top and top.get("org_id"))


def lost_projects(db, user_id, table="generations"):
    """The ids of the organizations' projects (and modules) holding rows of this person's (`table`: generations, jobs,
    assets) where they are no longer let in: what they made there is not theirs to open from any route."""
    with as_everyone():
        rows = db.all("SELECT DISTINCT r.project_id FROM {} r JOIN projects q ON q.id = r.project_id "
                      "JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) WHERE r.user_id = ? AND t.org_id IS NOT NULL".format(table),
                      (user_id,))
    return [r["project_id"] for r in rows if role_in(db, user_id, r["project_id"])[0] is None]


def may_make(db, user_id, project_id):
    """Whether this person may start work there now: a creator or more in an organization's project."""
    if not project_id:
        return False
    role, _, top = role_in(db, user_id, project_id)
    return bool(role and top and top.get("org_id") and RANK[role] >= RANK["creator"])


def require(db, user, project_id, need="viewer"):
    """The project or module, with "role" and "owner_id" added, when `user` may do what `need` asks there. Someone not
    in the project is told there is no such project; a member whose role is too low is told what they would need."""
    role, here, top = role_in(db, user["id"], project_id)
    if role is None:
        raise HTTPException(404, "No such project.")
    if RANK[role] < RANK[need]:
        raise HTTPException(403, "As {} in this project you can't do that. Ask its owner{}.".format(
            LABELS[role].lower(), "" if need == "owner" else " or a manager for the {} role".format(LABELS[need].lower())))
    return dict(here, role=role, owner_id=top["user_id"], top_id=top["id"], org_id=top.get("org_id"))


def require_making(db, user, project_id):
    """`require` for work that makes something (generating, the agent, a plan, a retake): a creator or more, in an
    organization's project. An older project opens but starts nothing (OLDER), whoever asks."""
    found = require(db, user, project_id, "creator")
    if not found["org_id"]:
        raise HTTPException(409, OLDER)
    return found


def shared_ids(db, user_id):
    """The ids of the projects shared with this user, and of their modules: by their place in the project, or in its
    organization (its Owner and Admins see all of its projects; a member those opened to it and those they made).
    Rows of a deleted organization, or a guest's, are left to role_in to answer."""
    with as_everyone():
        rows = db.all(
            "SELECT p.id FROM projects p JOIN projects t ON t.id = COALESCE(p.parent_id, p.id) "
            "WHERE t.id IN (SELECT project_id FROM project_members WHERE user_id = ?) "
            "OR t.org_id IN (SELECT m.org_id FROM organization_members m JOIN organizations o ON o.id = m.org_id "
            "WHERE m.user_id = ? AND o.deleted IS NULL AND (m.role IN ('owner', 'admin') OR t.org_open IS NOT NULL OR t.user_id = ?))",
            (user_id, user_id, user_id))
    return [r["id"] for r in rows]


def members(db, project_id):
    """Everyone in a project: its owner first, then its members in the order they were added. In an organization's
    project each has the role role_in gives them now (a guest is a viewer at most: "guest"), the maker shows only while
    in the organization, and its Owner and Admins, who open every project of it, follow ("org": not removable here)."""
    with as_everyone():
        top = db.one("SELECT p.user_id, p.org_id, u.name, u.email FROM projects p JOIN users u ON u.id = p.user_id WHERE p.id = ?", (project_id,))
        rows = db.all("SELECT m.user_id, m.role, m.created, u.name, u.email FROM project_members m JOIN users u ON u.id = m.user_id "
                      "WHERE m.project_id = ? ORDER BY m.created", (project_id,))
    if top is None:
        return []
    if not top["org_id"]:
        owner = [{"user_id": top["user_id"], "name": top["name"], "email": top["email"], "role": "owner"}]
        return owner + [{"user_id": r["user_id"], "name": r["name"], "email": r["email"], "role": r["role"], "added": r["created"]} for r in rows]
    with as_everyone():
        heads = db.all("SELECT m.user_id, m.role, u.name, u.email FROM organization_members m JOIN users u ON u.id = m.user_id "
                       "WHERE m.org_id = ? AND m.role IN ('owner', 'admin') ORDER BY m.role DESC, m.joined", (top["org_id"],))
        inside = {r["user_id"] for r in db.all("SELECT user_id FROM organization_members WHERE org_id = ?", (top["org_id"],))}
    found, seen = [], set()
    if top["user_id"] in inside:
        found.append({"user_id": top["user_id"], "name": top["name"], "email": top["email"],
                      "role": role_in(db, top["user_id"], project_id)[0] or "owner"})
        seen.add(top["user_id"])
    for r in rows:
        if r["user_id"] in seen:
            continue
        role = role_in(db, r["user_id"], project_id)[0]
        if role is None:
            continue
        found.append({"user_id": r["user_id"], "name": r["name"], "email": r["email"], "role": role, "stored": r["role"],
                      "added": r["created"], **({"guest": True} if r["user_id"] not in inside else {})})
        seen.add(r["user_id"])
    for r in heads:
        if r["user_id"] not in seen:
            found.append({"user_id": r["user_id"], "name": r["name"], "email": r["email"],
                          "role": "owner" if r["role"] == "owner" else "manager", "org": r["role"]})
            seen.add(r["user_id"])
    found.sort(key=lambda m: 0 if m["role"] == "owner" else 1)   # owners first, the rest as added
    return found


def add(db, project, adder, people):
    """Add [{"email", "role"}] to a project. Returns (added, problems): a problem is an email with no account here, the
    owner, or a role the adder may not give (only the owner makes managers)."""
    added, problems = [], []
    for person in people:
        email, role = str(person.get("email") or "").strip().lower(), str(person.get("role") or "creator")
        if role not in ROLES:
            problems.append({"email": email, "problem": "Pick a role: viewer, creator or manager."})
            continue
        if role == "manager" and project["role"] != "owner":
            problems.append({"email": email, "problem": "Only the project's owner can make someone a manager."})
            continue
        with as_everyone():
            found = db.one("SELECT id FROM users WHERE LOWER(email) = ?", (email,))
        if found is None:
            problems.append({"email": email, "problem": "No one has an account with this email yet.", "no_account": True})
            continue
        if found["id"] == project["owner_id"]:
            problems.append({"email": email, "problem": "This is the project's owner."})
            continue
        with as_everyone():
            if db.one("SELECT 1 FROM project_members WHERE project_id = ? AND user_id = ?", (project["top_id"], found["id"])):
                db.run("UPDATE project_members SET role = ? WHERE project_id = ? AND user_id = ?", (role, project["top_id"], found["id"]))
            else:
                db.run("INSERT INTO project_members (project_id, user_id, role, added_by, created) VALUES (?, ?, ?, ?, ?)",
                       (project["top_id"], found["id"], role, adder["id"], time.time()))
        added.append({"email": email, "role": role, "user_id": found["id"]})
    return added, problems


def change(db, project, user_id, role):
    """Give a member another role, or take them out of the project (role None)."""
    with as_everyone():
        member = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (project["top_id"], user_id))
        if member is None:
            raise HTTPException(404, "They are not in this project.")
        if project["role"] != "owner" and "manager" in (member["role"], role):
            raise HTTPException(403, "Only the project's owner can make or change a manager.")
        if role is None:
            db.run("DELETE FROM project_members WHERE project_id = ? AND user_id = ?", (project["top_id"], user_id))
        elif role in ROLES:
            db.run("UPDATE project_members SET role = ? WHERE project_id = ? AND user_id = ?", (role, project["top_id"], user_id))
        else:
            raise HTTPException(400, "Pick a role: viewer, creator or manager.")


def people_of(db, project_id):
    """The user ids of everyone in the project a project id is in, to tell them something changed there. In an
    organization's project: everyone role_in lets in now (its Owner and Admins, and all its members when the project is
    opened to them), never someone who left."""
    top, _ = top_of(db, project_id)
    if top is None:
        return []
    with as_everyone():
        rows = db.all("SELECT user_id FROM project_members WHERE project_id = ?", (top["id"],))
        found = [top["user_id"]] + [r["user_id"] for r in rows]
        if top.get("org_id"):
            found += [r["user_id"] for r in db.all(
                "SELECT user_id FROM organization_members WHERE org_id = ?" + ("" if top.get("org_open") else " AND role IN ('owner', 'admin')"),
                (top["org_id"],))]
    found = list(dict.fromkeys(found))
    if not top.get("org_id"):
        return found
    return [person for person in found if role_in(db, person, top["id"])[0] is not None]


def managers_of(db, project_id):
    """The user ids of a project's owner and managers as role_in sees them now (who decides its requests)."""
    return [person for person in people_of(db, project_id)
            if (role_in(db, person, project_id)[0] or "") in ("owner", "manager")]
