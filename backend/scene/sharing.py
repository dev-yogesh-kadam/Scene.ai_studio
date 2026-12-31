"""Projects shared with other people: who is in a project and what each one may do there.

A project's owner adds people by email, each with a role. A member works in the whole project: its own canvas and every
module. What a member makes stays theirs (their credits, their folder of results), filed in the project for everyone in
it to see. The canvas layout and NeuralCore of a project are the owner's, which members open and,
by their role, change.

Every route that touches a project asks `require` first. Rows of other people are then read for the project only, on
the owner's behalf (db.as_everyone); the database's own guard of each user's rows stays as it is.

A project of an organization (projects.org_id, orgs.py) adds the organization's roles to the project's (`role_in`,
Task 32): its Owner and a Studio admin are the project's owner in every project; everyone else sees only the projects
they made or were added to ("added": in its people list, or the project opened to the whole organization, `org_open`,
which counts as adding everyone). There a Manager is at least a manager (and the owner of what they made), a Creator has
the higher of their stored role, the opened role and owner of what they made, a Viewer is a viewer at most whatever is
stored, and a guest (in the project, not in the organization) a viewer at most. Having made an item is never enough
there: the project role decides (`item_role`). Who adds and removes people is `may_people`. An older project (no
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
    """(whether the organization is open: there and not deleted, the person's role in it or None (an old 'admin' read
    as a Manager), whether they are a Studio admin, orgs.studio_admin)."""
    from . import orgs
    with as_everyone():   # one query: the organization, the person's role in it, and whether they are a Studio admin
        row = db.one("SELECT o.deleted, (SELECT m.role FROM organization_members m WHERE m.org_id = o.id AND m.user_id = ?) AS role, "
                     "EXISTS (SELECT 1 FROM users u WHERE u.id = ? AND u.role = 'admin' AND u.disabled = 0) AS admin "
                     "FROM organizations o WHERE o.id = ?", (user_id, user_id, org_id))
    if row is None or row["deleted"]:
        return False, None, False
    return True, orgs.effective(row["role"]), orgs.ADMIN_EVERYWHERE and bool(row["admin"]) and orgs.VIEWING.get() != user_id


def role_in(db, user_id, project_id, deleted_too=False):
    """(role, the project or module asked for, its project) for this user, role None when they are not in it.

    In an organization's project: its Owner and a Studio admin "owner". Anyone else only where added (in its people
    list, opened to the organization, or made by them while in it): a Manager "manager" (its maker "owner"); a Creator
    the higher of their stored role, the opened role and "owner" for its maker; a Viewer "viewer"; a guest (not in the
    organization) "viewer" at most. A deleted organization's projects open for no one. An older project (no
    organization): its maker is its owner, its members have their stored role. shared_ids holds the same rule in SQL.
    A deleted project or module (projects.deleted, its own or its project's: in the bin, trash.py) opens for no one,
    as a deleted organization's; `deleted_too`: the role it would give, for who may restore it."""
    top, here = top_of(db, project_id)
    if top is None:
        return None, None, None
    if not deleted_too and (top.get("deleted") or here.get("deleted")):   # in the bin (trash.py): open to no one
        return None, here, top
    org_id = top.get("org_id")
    if not org_id:
        if top["user_id"] == user_id:
            return "owner", here, top
        with as_everyone():
            member = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (top["id"], user_id))
        return (member["role"] if member else None), here, top
    open_, org_role, admin = _org_state(db, org_id, user_id)
    if not open_:
        return None, here, top
    if org_role == "owner" or admin:
        return "owner", here, top
    with as_everyone():
        member = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (top["id"], user_id))
    stored = member["role"] if member else None
    if org_role is None:   # a guest: a viewer at most, whatever role is stored; nobody outside spends the organization's credits
        return ("viewer" if stored else None), here, top
    made = top["user_id"] == user_id
    if not (stored or top.get("org_open") or made):   # not added: they can't tell it exists
        return None, here, top
    if org_role == "viewer":   # only looking, whatever is stored or opened, also in what they made
        return "viewer", here, top
    if org_role == "manager":
        return ("owner" if made else "manager"), here, top
    found = [stored, top.get("org_open"), "owner" if made else None]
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
        role, here, top = role_in(db, user_id, row["project_id"])
        if top is not None and (top.get("org_id") or is_deleted(here, top)):   # a deleted project: not even its maker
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


def module_item(db, user_id, item_id, kinds=(), module=None, need="creator"):
    """A library item (a row of generations) this person may use, or None (31 Dec 2026, the user's rule: inside a
    module nothing is personal). Whoever made it, the project role decides (item_role): `need` or more ("creator":
    to use it in a tool or as a source; "viewer": to look). `module`: the module (or project) it has to be in, strictly
    (0: in none, the person's own); None for any place their role lets them in. Never across modules or organizations:
    an item of another module is never one, and sources stay in their organization (source_fits, by the caller)."""
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0:
        return None
    kinds = ([kinds] if isinstance(kinds, str) else list(kinds or []))
    with as_everyone():
        row = db.one("SELECT * FROM generations WHERE id = ?", (item_id,))
    if row is None or (kinds and row["kind"] not in kinds):
        return None
    if module is not None and (row["project_id"] or 0) != (module or 0):
        return None
    role = item_role(db, user_id, row)
    return row if role and RANK[role] >= RANK[need] else None


def item_file(outputs, row):
    """The file of a library item: in its maker's folder of results, whoever uses it."""
    return outputs.folder(row["user_id"]) / row["filename"]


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


def is_deleted(here, top):
    """Whether a project or module (`here`, with its project `top`, as top_of gives them) is in the bin."""
    return bool((here and here.get("deleted")) or (top and top.get("deleted")))


def deleted(db, project_id):
    """Whether a project or module id is in the bin: deleted itself, or its project is (trash.py)."""
    top, here = top_of(db, project_id) if project_id else (None, None)
    return is_deleted(here, top)


def lost_projects(db, user_id, table="generations"):
    """The ids of the organizations' projects (and modules) holding rows of this person's (`table`: generations, jobs,
    assets) where they are no longer let in: what they made there is not theirs to open from any route. A deleted
    project or module (in the bin), older ones too, is lost to everyone until it is restored."""
    with as_everyone():
        rows = db.all("SELECT DISTINCT r.project_id FROM {} r JOIN projects q ON q.id = r.project_id "
                      "JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) WHERE r.user_id = ? "
                      "AND (t.org_id IS NOT NULL OR q.deleted IS NOT NULL OR t.deleted IS NOT NULL)".format(table),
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


def may_people(db, user_id, project_id, role=None):
    """Whether this person may add and remove people in a project (Task 32). An older project: its owner and managers,
    as before. An organization's: its Owner and a Studio admin in every project; a Manager in the projects they made or
    were added to; a Creator only in projects they made (a Manager's place in someone else's gives the project's other
    manager rights, not this); a Viewer and a guest never. `role`: role_in's answer when the caller has it."""
    found, _, top = role_in(db, user_id, project_id)
    role = found if role is None else role
    if role is None or top is None:
        return False
    if not top.get("org_id"):
        return RANK[role] >= RANK["manager"]
    from . import orgs
    acting = orgs.acting_role(db, top["org_id"], user_id)
    if acting == "owner" or acting == "manager":
        return True
    return acting == "member" and top["user_id"] == user_id


PEOPLE_REFUSED = "Only the project's owner, or a Manager of the organization, adds and removes people here."


def require_people(db, user, project_id):
    """`require` for adding, changing and removing people in a project (may_people), with "may_people" true."""
    found = require(db, user, project_id, "viewer")
    if not may_people(db, user["id"], project_id, found["role"]):
        raise HTTPException(403, PEOPLE_REFUSED)
    return dict(found, may_people=True)


def require_making(db, user, project_id):
    """`require` for work that makes something (generating, the agent, a plan, a retake): a creator or more, in an
    organization's project. An older project opens but starts nothing (OLDER), whoever asks."""
    found = require(db, user, project_id, "creator")
    if not found["org_id"]:
        raise HTTPException(409, OLDER)
    return found


def shared_ids(db, user_id, org_id=None):
    """The ids of the projects shared with this user, and of their modules: role_in's rule in SQL (the two must always
    agree; tests/test_org_roles.py checks every role and kind of project). An older project by their place in it (not
    their own: the caller lists those). An organization's project (the organization not deleted): every project for its
    Owner, and for a Studio admin those of the organizations they are in; for anyone else in it those they made, were
    added to or that are opened to it; for a guest those they were added to. A Studio admin gets every project of an
    organization they are not in only when they open it (`org_id`, "All organizations"). Never one in the bin."""
    from . import orgs
    admin = orgs.studio_admin(db, user_id)
    with as_everyone():
        rows = db.all(
            "SELECT p.id FROM projects p JOIN projects t ON t.id = COALESCE(p.parent_id, p.id) "
            "WHERE p.deleted IS NULL AND t.deleted IS NULL AND ("
            "(t.org_id IS NULL AND t.id IN (SELECT project_id FROM project_members WHERE user_id = ?)) "
            "OR (t.org_id IN (SELECT id FROM organizations WHERE deleted IS NULL) AND ("
            "   (? AND t.org_id = ?) "
            "   OR EXISTS (SELECT 1 FROM organization_members m WHERE m.org_id = t.org_id AND m.user_id = ? AND (m.role = 'owner' OR ? "
            "       OR t.org_open IS NOT NULL OR t.user_id = ? OR t.id IN (SELECT project_id FROM project_members WHERE user_id = ?))) "
            "   OR (t.id IN (SELECT project_id FROM project_members WHERE user_id = ?) "
            "       AND NOT EXISTS (SELECT 1 FROM organization_members m WHERE m.org_id = t.org_id AND m.user_id = ?)))))",
            (user_id, admin, org_id or 0, user_id, admin, user_id, user_id, user_id, user_id))
    return [r["id"] for r in rows]


def members(db, project_id):
    """Everyone in a project: its owner first, then its members in the order they were added. In an organization's
    project each has the role role_in gives them now (a guest is a viewer at most: "guest"; "org_role": their role in
    the organization, so the page can say a Viewer only looks), the maker shows only while in the organization, and its
    Owner, who opens every project of it, follows ("org": not removable here). A Studio admin is never listed."""
    with as_everyone():
        top = db.one("SELECT p.user_id, p.org_id, u.name, u.email FROM projects p JOIN users u ON u.id = p.user_id WHERE p.id = ?", (project_id,))
        rows = db.all("SELECT m.user_id, m.role, m.created, u.name, u.email FROM project_members m JOIN users u ON u.id = m.user_id "
                      "WHERE m.project_id = ? ORDER BY m.created", (project_id,))
    if top is None:
        return []
    from . import orgs
    if not top["org_id"]:
        owner = [{"user_id": top["user_id"], "name": top["name"], "email": top["email"], "role": "owner"}]
        return owner + [{"user_id": r["user_id"], "name": r["name"], "email": r["email"], "role": r["role"], "added": r["created"]} for r in rows]
    with as_everyone():
        heads = db.all("SELECT m.user_id, m.role, u.name, u.email FROM organization_members m JOIN users u ON u.id = m.user_id "
                       "WHERE m.org_id = ? AND m.role = 'owner' ORDER BY m.joined", (top["org_id"],))
        inside = {r["user_id"]: orgs.effective(r["role"]) for r in db.all("SELECT user_id, role FROM organization_members WHERE org_id = ?",
                                                                          (top["org_id"],))}
    found, seen = [], set()
    if top["user_id"] in inside:
        found.append({"user_id": top["user_id"], "name": top["name"], "email": top["email"],
                      "role": role_in(db, top["user_id"], project_id)[0] or "owner", "org_role": inside[top["user_id"]]})
        seen.add(top["user_id"])
    for r in rows:
        if r["user_id"] in seen:
            continue
        role = role_in(db, r["user_id"], project_id)[0]
        if role is None:
            continue
        found.append({"user_id": r["user_id"], "name": r["name"], "email": r["email"], "role": role, "stored": r["role"],
                      "added": r["created"], **({"guest": True} if r["user_id"] not in inside else {"org_role": inside[r["user_id"]]})})
        seen.add(r["user_id"])
    for r in heads:
        if r["user_id"] not in seen:
            found.append({"user_id": r["user_id"], "name": r["name"], "email": r["email"], "role": "owner", "org": r["role"],
                          "org_role": "owner"})
            seen.add(r["user_id"])
    found.sort(key=lambda m: 0 if m["role"] == "owner" else 1)   # owners first, the rest as added
    return found


def not_in_org_words(who, org_name):
    """What the share window says of someone not in the project's organization (Task 33, part 4)."""
    return "{} is not in {}. Add them to the organization first, then they can open this project.".format(who, org_name)


def add(db, project, adder, people):
    """Add [{"email", "role"}] to a project. Returns (added, problems): a problem is an email with no account here, the
    owner, or a role the adder may not give (only the owner makes managers).

    In an organization's project only people in the organization are added (Task 33, part 4): anyone else comes back
    as a problem with "not_in_org" (and "no_account" when there is none), the organization's name and words that name
    the email only (never the account's name, nor whether it is staff), so the page offers Add to organization, Make
    invite link or Ask to invite. Someone already in the project from outside keeps their place, and their role is not
    changed here. A Studio admin outside the organization gets the same answer and is never added: they see every
    project already."""
    added, problems = [], []
    org = None
    if project.get("org_id"):
        from . import orgs
        org = orgs.by_id(db, project["org_id"])
    for person in people:
        email, role = str(person.get("email") or "").strip().lower(), str(person.get("role") or "creator")
        if role not in ROLES:
            problems.append({"email": email, "problem": "Pick a role: viewer, creator or manager."})
            continue
        if role == "manager" and project["role"] != "owner":
            problems.append({"email": email, "problem": "Only the project's owner can make someone a manager."})
            continue
        with as_everyone():
            found = db.one("SELECT id, name, role AS studio_role, disabled FROM users WHERE LOWER(email) = ?", (email,))
        if found is None:
            if org is not None:
                problems.append({"email": email, "role": role, "no_account": True, "not_in_org": True, "org": org["name"],
                                 "problem": not_in_org_words(email, org["name"])})
            else:
                problems.append({"email": email, "problem": "No one has an account with this email yet.", "no_account": True})
            continue
        if found["id"] == project["owner_id"]:
            problems.append({"email": email, "problem": "This is the project's owner."})
            continue
        if org is not None:
            with as_everyone():
                inside = db.one("SELECT 1 FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], found["id"]))
            if inside is None:   # the email only: nothing said of the account (its name, whether it is staff)
                problems.append({"email": email, "role": role, "not_in_org": True, "org": org["name"],
                                 "problem": not_in_org_words(email, org["name"])})
                continue
        with as_everyone():
            there = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (project["top_id"], found["id"]))
            if there and there["role"] == "manager" and role != "manager" and project["role"] != "owner":
                problems.append({"email": email, "problem": "Only the project's owner can change a manager."})
                continue
            if there:
                db.run("UPDATE project_members SET role = ? WHERE project_id = ? AND user_id = ?", (role, project["top_id"], found["id"]))
            else:
                db.run("INSERT INTO project_members (project_id, user_id, role, added_by, created) VALUES (?, ?, ?, ?, ?)",
                       (project["top_id"], found["id"], role, adder["id"], time.time()))
        added.append({"email": email, "role": role, "user_id": found["id"]})
    return added, problems


def org_viewers(db, project, added):
    """Of people just added to an organization's project as Creator or Manager, those who are Viewers in the
    organization, with the words the page shows ("They are a Viewer in {organization}, so they can only look here")."""
    if not project.get("org_id"):
        return []
    from . import orgs
    org = orgs.by_id(db, project["org_id"])
    found = []
    for person in added:
        if person["role"] != "viewer" and orgs.role_of(db, project["org_id"], person["user_id"]) == "viewer":
            found.append({"email": person["email"], "note": "They are a Viewer in {}, so they can only look here.".format(org["name"] if org else "the organization")})
    return found


def change(db, project, user_id, role):
    """Give a member another role, or take them out of the project (role None)."""
    with as_everyone():
        member = db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (project["top_id"], user_id))
        if member is None:
            raise HTTPException(404, "They are not in this project.")
        if project["role"] != "owner" and "manager" in (member["role"], role):
            raise HTTPException(403, "Only the project's owner can make or change a manager.")
        if role in ROLES and RANK[role] > RANK[member["role"]] and project.get("org_id") and not db.one(
                "SELECT 1 FROM organization_members WHERE org_id = ? AND user_id = ?", (project["org_id"], user_id)):
            # someone added from outside before Task 33 keeps their place, but no higher role until they join
            raise HTTPException(403, "They are not in the organization: add them to it first, then give them a higher role.")
        if role is None:
            db.run("DELETE FROM project_members WHERE project_id = ? AND user_id = ?", (project["top_id"], user_id))
        elif role in ROLES:
            db.run("UPDATE project_members SET role = ? WHERE project_id = ? AND user_id = ?", (role, project["top_id"], user_id))
        else:
            raise HTTPException(400, "Pick a role: viewer, creator or manager.")


def people_of(db, project_id, deleted_too=False):
    """The user ids of everyone in the project a project id is in, to tell them something changed there. In an
    organization's project: everyone role_in lets in now (its Owner, and all its members when the project is opened to
    them), never someone who left. A Studio admin who is not in the organization is never told. `deleted_too`: of a
    project in the bin, those it would let in (trash.py: whose work is in it, when it goes for good)."""
    top, _ = top_of(db, project_id)
    if top is None:
        return []
    with as_everyone():
        rows = db.all("SELECT user_id FROM project_members WHERE project_id = ?", (top["id"],))
        found = [top["user_id"]] + [r["user_id"] for r in rows]
        if top.get("org_id"):
            found += [r["user_id"] for r in db.all(
                "SELECT user_id FROM organization_members WHERE org_id = ?" + ("" if top.get("org_open") else " AND role = 'owner'"),
                (top["org_id"],))]
    found = list(dict.fromkeys(found))
    if not top.get("org_id"):
        return found
    return [person for person in found if role_in(db, person, top["id"], deleted_too)[0] is not None]


def managers_of(db, project_id):
    """The user ids of those who decide a project's requests now: who may add people there (may_people; Task 32: not a
    Creator given Manager in someone else's project)."""
    return [person for person in people_of(db, project_id) if may_people(db, person, project_id)]
