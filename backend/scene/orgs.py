"""Organizations (migration 0039): the teams projects are made in, and the one place their rules are kept, as sharing.py
keeps a project's. Every route of api/orgs.py asks `require` first, on the server, whatever the page shows.

| Can do                                   | Owner         | Admin         | Member |
|------------------------------------------|---------------|---------------|--------|
| Make projects and generate               | yes           | yes           | yes    |
| Invite and remove people                 | everyone      | Members only  | no     |
| Open every project of the organization   | yes           | yes           | no     |
| Allow or forbid public video links       | yes           | yes           | no     |
| Make Admins, rename, hand over, delete   | yes           | no            | no     |

- Nobody changes their own role. The Owner can't leave or be removed before handing over to another member; there is
  always exactly one Owner (a partial unique index allows no second, and a handover changes both rows in one
  transaction with the organization's row locked, so two handovers at once are one).
- A Studio admin (users.role 'admin') has no rights here beyond their role in the organization: Studio-wide control
  stays in the admin console.
- Someone who leaves or is removed loses everything in that organization at once (`_forget`): its projects (role_in no
  longer lets them in, and their places in its projects go), the items they made there, any one video given to them
  there, their waiting plans (stopped) and running ones (they stop before their next step), their running agent turns
  (stopped by the caller) and the live connection's news of its projects. Their work stays, under their name, in the
  organization's projects; jobs already running finish into the project.
- The organization chosen on the page is only a view: nothing here uses it to decide access or who pays. Work started
  outside a project goes into the person's "Quick creations" project of the organization they chose (`quick_project`,
  made on first use), for which their membership is checked.
- Counts per day (organizations made by a person, invites of an organization) are counted in the database, so they
  hold across restarts and processes.
"""

import time

from fastapi import HTTPException

from . import refs, sharing, units
from .db import as_everyone

ROLES = ("owner", "admin", "member")
RANK = {"member": 1, "admin": 2, "owner": 3}
LABELS = {"owner": "Owner", "admin": "Admin", "member": "Member"}
ABOUT = {
    "owner": "Everything: makes Admins, renames, hands over and deletes the organization.",
    "admin": "Opens every project, invites and removes Members, allows or forbids public video links.",
    "member": "Makes projects and generates; opens the projects they are in or that are opened to everyone.",
}
NAME_MOST = 60
MADE_PER_DAY = 10        # organizations one person may make in 24 hours (against abuse; no limit on how many they have)
INVITES_PER_DAY = 50     # new invites one organization may make in 24 hours
QUICK = "Quick creations"
NO_SUCH = "No such organization."
BUSY = "Work is still running in {}: wait until it ends, or stop it, and try again."
LEFT = "You're no longer in this project's organization."


def clean_name(name):
    name = " ".join(str(name or "").split())[:NAME_MOST]
    if not name:
        raise HTTPException(400, "Give the organization a name.")
    return name


def _by_ref(db, ref):
    if not refs.looks_like(ref, refs.ORG):
        return None
    with as_everyone():
        return db.one("SELECT * FROM organizations WHERE ref = ? AND deleted IS NULL", (ref,))


def by_id(db, org_id):
    """The organization (not deleted) with this id, or None."""
    if not org_id:
        return None
    with as_everyone():
        return db.one("SELECT * FROM organizations WHERE id = ? AND deleted IS NULL", (org_id,))


def role_of(db, org_id, user_id):
    """The person's role in an organization that is not deleted, or None."""
    with as_everyone():
        row = db.one("SELECT m.role FROM organization_members m JOIN organizations o ON o.id = m.org_id "
                     "WHERE m.org_id = ? AND m.user_id = ? AND o.deleted IS NULL", (org_id, user_id))
    return row["role"] if row else None


def require(db, user, ref, need="member"):
    """The organization a ref names, with "role" added, when `user` is in it with `need` or more. Someone not in it (or
    a wrong or deleted ref) is told there is no such organization; a role too low is told who may."""
    org = _by_ref(db, str(ref or ""))
    role = org and role_of(db, org["id"], user["id"])
    if not role:
        raise HTTPException(404, NO_SUCH)
    if RANK[role] < RANK[need]:
        raise HTTPException(403, "As {} of this organization you can't do that. Ask its {}.".format(
            LABELS[role].lower() if role != "admin" else "an admin", "owner" if need == "owner" else "owner or an admin"))
    return dict(org, role=role)


def shown(org, role=None):
    """An organization as the pages get it."""
    found = {"ref": org["ref"], "name": org["name"], "public_links": bool(org["public_links"]), "created": org["created"]}
    if role or org.get("role"):
        found["role"] = role or org["role"]
    return found


def mine(db, user_id):
    """The organizations this person is in, by name: ref, name, role, public links, how many people."""
    with as_everyone():
        rows = db.all("SELECT o.*, m.role, (SELECT COUNT(*) FROM organization_members x WHERE x.org_id = o.id) AS people "
                      "FROM organization_members m JOIN organizations o ON o.id = m.org_id "
                      "WHERE m.user_id = ? AND o.deleted IS NULL ORDER BY lower(o.name), o.id", (user_id,))
    from . import limit_requests
    waiting = limit_requests.counts(db, user_id) if rows else {}
    # requests: how many requests for a higher limit wait for this person to decide there (Task 6)
    return [dict(shown(r), people=r["people"], requests=waiting.get(r["id"], 0)) for r in rows]


def has_older(db, user_id):
    """Whether this person has older projects (made before organizations, in none) or older items in no project: the
    switcher's "Older projects" is shown only to them."""
    with as_everyone():
        return bool(db.one(
            "SELECT (EXISTS (SELECT 1 FROM projects WHERE user_id = ? AND parent_id IS NULL AND org_id IS NULL) "
            "OR EXISTS (SELECT 1 FROM project_members m JOIN projects p ON p.id = m.project_id WHERE m.user_id = ? AND p.org_id IS NULL) "
            # items in no project made before organizations existed (the first one made): newer ones, uploads with no
            # project, don't make "Older projects" appear for someone who joined since
            "OR EXISTS (SELECT 1 FROM generations WHERE user_id = ? AND project_id IS NULL AND run = '' "
            "AND created < COALESCE((SELECT MIN(created) FROM organizations), 'infinity'))) AS found",
            (user_id, user_id, user_id))["found"])


def create(db, user, name):
    """A new organization with this person as its Owner. At most MADE_PER_DAY a day per person (counted in the
    database, with their row locked: two at once can't pass the limit)."""
    name = clean_name(name)
    now = time.time()
    with db.transaction(), as_everyone():
        db.one("SELECT id FROM users WHERE id = ? FOR UPDATE", (user["id"],))
        made = db.one("SELECT COUNT(*) AS n FROM organizations WHERE created_by = ? AND created > ?", (user["id"], now - 86400))["n"]
        if made >= MADE_PER_DAY:
            raise HTTPException(429, "You can make at most {} organizations a day. Try again tomorrow.".format(MADE_PER_DAY))
        ref = refs.new(refs.ORG)
        org_id = db.run("INSERT INTO organizations (ref, name, created_by, created) VALUES (?, ?, ?, ?)", (ref, name, user["id"], now))
        db.run("INSERT INTO organization_members (org_id, user_id, role, added_by, joined) VALUES (?, ?, 'owner', ?, ?)",
               (org_id, user["id"], user["id"], now))
        return dict(db.one("SELECT * FROM organizations WHERE id = ?", (org_id,)), role="owner")


def members(db, org_id):
    """Everyone in the organization: the Owner first, then Admins, then Members, each by when they joined."""
    with as_everyone():
        return db.all("SELECT m.user_id, m.role, m.joined, u.name, u.email FROM organization_members m JOIN users u ON u.id = m.user_id "
                      "WHERE m.org_id = ? ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, m.joined, m.user_id",
                      (org_id,))


def user_ids(db, org_id):
    with as_everyone():
        return [r["user_id"] for r in db.all("SELECT user_id FROM organization_members WHERE org_id = ?", (org_id,))]


def may_remove(actor_role, target_role):
    """Whether someone with `actor_role` may take someone with `target_role` out: the Owner everyone else, an Admin
    Members only."""
    if target_role == "owner":
        return False
    return actor_role == "owner" or (actor_role == "admin" and target_role == "member")


def may_invite(actor_role, role):
    """Whether someone with `actor_role` may invite someone as `role`: the Owner as Admin or Member, an Admin as Member."""
    return role in ("admin", "member") and (actor_role == "owner" or (actor_role == "admin" and role == "member"))


def _lock(db, org_id):
    """The organization's row (after its members' rows), locked until the transaction ends: member changes, handovers,
    limits and deletes take it first, so two at once happen one after the other. A deleted one is gone."""
    # its members' rows first, then its own: the order a charge takes them in (credits._lock: the member, then the
    # organization), so a change here and a charge at the same moment wait for each other and never deadlock
    db.all("SELECT user_id FROM organization_members WHERE org_id = ? ORDER BY user_id FOR UPDATE", (org_id,))
    row = db.one("SELECT * FROM organizations WHERE id = ? FOR UPDATE", (org_id,))
    if row is None or row["deleted"]:
        raise HTTPException(404, NO_SUCH)
    return row


def _actor_role(db, org_id, user_id):
    row = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?", (org_id, user_id))
    if row is None:
        raise HTTPException(404, NO_SUCH)
    return row["role"]


def change_role(db, org, actor, member_id, role):
    """Make a member an Admin or a Member. Only the Owner changes roles, and nobody their own; the Owner's role changes
    only by handing over."""
    if member_id == actor["id"]:
        raise HTTPException(403, "Nobody can change their own role.")
    if role not in ("admin", "member"):
        raise HTTPException(400, "Pick a role: admin or member. To make someone the Owner, hand the organization over.")
    with db.transaction(), as_everyone():
        _lock(db, org["id"])
        if _actor_role(db, org["id"], actor["id"]) != "owner":
            raise HTTPException(403, "Only the organization's Owner can change roles.")
        target = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], member_id))
        if target is None:
            raise HTTPException(404, "They are not in this organization.")
        if target["role"] == "owner":
            raise HTTPException(403, "The Owner's role changes only by handing the organization over.")
        db.run("UPDATE organization_members SET role = ? WHERE org_id = ? AND user_id = ?", (role, org["id"], member_id))
        return target["role"]


def project_ids(db, org_id):
    """(the organization's projects, those and their modules): ids."""
    with as_everyone():
        tops = [r["id"] for r in db.all("SELECT id FROM projects WHERE org_id = ?", (org_id,))]
        every = tops + [r["id"] for r in db.all("SELECT id FROM projects WHERE parent_id = ANY(?)", (tops,))] if tops else []
    return tops, every


def busy(db, ids):
    """What is still running in these projects or modules, in words, or "" when nothing is: a job waiting or running, a
    plan approved or running, an agent turn running. A plan never approved (waiting) doesn't count."""
    if not ids:
        return ""
    with as_everyone():
        row = db.one(
            "SELECT (SELECT COUNT(*) FROM jobs WHERE project_id = ANY(?) AND status IN ('queued', 'running')) AS jobs, "
            "(SELECT COUNT(*) FROM agent_plans WHERE project_id = ANY(?) AND state IN ('approved', 'running', 'stopping')) AS plans, "
            "(SELECT COUNT(*) FROM agent_turns WHERE project_id = ANY(?) AND state = 'running') AS turns", (ids, ids, ids))
    said = [words for n, words in ((row["jobs"], "a job"), (row["plans"], "a plan"), (row["turns"], "an agent message")) if n]
    return " and ".join(said)


def _forget(db, org_id, user_id):
    """Inside the removal's transaction: what this person had in the organization goes. Their places in its projects,
    the videos given to them alone there, their waiting requests, their waiting plans (stopped). Their running plans
    are asked to stop (before their next step). Returns (the organization's project ids, running plan ids, running
    turn ids) for the caller to stop and tell."""
    from . import limit_requests
    limit_requests.withdraw(db, org_id, user_id)   # their waiting requests for a higher limit (Task 6)
    tops, every = project_ids(db, org_id)
    if not every:
        return tops, [], []
    db.run("DELETE FROM project_members WHERE user_id = ? AND project_id = ANY(?)", (user_id, tops))
    db.run("DELETE FROM item_access WHERE user_id = ? AND item_id IN (SELECT id FROM generations WHERE project_id = ANY(?))",
           (user_id, every))
    db.run("DELETE FROM access_requests WHERE user_id = ? AND status = 'pending' AND project_id = ANY(?)", (user_id, tops))
    db.run("UPDATE agent_plans SET state = 'stopped', error = ? WHERE user_id = ? AND project_id = ANY(?) AND state = 'waiting'",
           (LEFT, user_id, every))
    plans = [r["id"] for r in db.all("UPDATE agent_plans SET state = 'stopping', error = ? WHERE user_id = ? AND project_id = ANY(?) "
                                     "AND state = 'running' RETURNING id", (LEFT, user_id, every))]
    turns = [r["id"] for r in db.all("SELECT id FROM agent_turns WHERE user_id = ? AND project_id = ANY(?) AND state = 'running'",
                                     (user_id, every))]
    return tops, plans, turns


def remove(db, org, actor, member_id):
    """Take someone out of the organization, or (their own id) leave it. The Owner can't leave before handing over, and
    is never removed. Returns {"role": theirs, "projects", "plans", "turns"} for the caller to tell and stop."""
    with db.transaction(), as_everyone():
        _lock(db, org["id"])
        mine_ = _actor_role(db, org["id"], actor["id"])
        target = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], member_id))
        if target is None:
            raise HTTPException(404, "They are not in this organization.")
        if member_id == actor["id"]:
            if mine_ == "owner":
                raise HTTPException(409, "Hand the organization over to another member before you leave.")
        elif not may_remove(mine_, target["role"]):
            raise HTTPException(403, "Only the Owner removes Admins." if target["role"] == "admin" else
                                "The Owner can't be removed." if target["role"] == "owner" else "Ask the Owner or an Admin to remove people.")
        db.run("DELETE FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], member_id))
        tops, plans, turns = _forget(db, org["id"], member_id)
    return {"role": target["role"], "projects": tops, "plans": plans, "turns": turns}


def hand_over(db, org, actor, to_id):
    """The Owner makes another member the Owner and becomes an Admin, in one transaction with the organization's row
    locked: two handovers at once are one after the other, and the second finds its sender no longer the Owner."""
    if to_id == actor["id"]:
        raise HTTPException(400, "Pick another member to hand the organization over to.")
    with db.transaction(), as_everyone():
        _lock(db, org["id"])
        if _actor_role(db, org["id"], actor["id"]) != "owner":
            raise HTTPException(403, "Only the organization's Owner can hand it over.")
        target = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], to_id))
        if target is None:
            raise HTTPException(404, "They are not in this organization.")
        db.run("UPDATE organization_members SET role = 'admin' WHERE org_id = ? AND user_id = ?", (org["id"], actor["id"]))
        db.run("UPDATE organization_members SET role = 'owner' WHERE org_id = ? AND user_id = ?", (org["id"], to_id))
        from . import limit_requests
        limit_requests.withdraw(db, org["id"], to_id)   # the new Owner has no limit: their waiting request ends (Task 6)


def rename(db, org, name):
    name = clean_name(name)
    with as_everyone():
        db.run("UPDATE organizations SET name = ? WHERE id = ?", (name, org["id"]))
    return name


def set_public_links(db, org, on):
    """Allow or forbid public video links in the organization's projects. Forbidden, every link there is ended now (and
    /s/<token> asks the organization each time, api/shares._shared). Returns how many links ended."""
    with db.transaction(), as_everyone():
        db.run("UPDATE organizations SET public_links = ? WHERE id = ?", (bool(on), org["id"]))
        if on:
            return 0
        _, every = project_ids(db, org["id"])
        return db.change("DELETE FROM shares WHERE item_id IN (SELECT id FROM generations WHERE project_id = ANY(?))", (every,)) if every else 0


def links_allowed(db, project_id):
    """Whether an item in this project (or module) may have a public link: always in an older project or in none; in
    an organization's only while it is there and allows them."""
    top, _ = sharing.top_of(db, project_id) if project_id else (None, None)
    if not top or not top.get("org_id"):
        return True
    org = by_id(db, top["org_id"])
    return bool(org and org["public_links"])


def delete(db, org, actor, typed):
    """Soft delete, by the Owner, who types its name. Refused while work runs in it. Its projects and links stop
    opening (role_in, links_allowed); restoring it is for a Studio admin in the console."""
    with db.transaction(), as_everyone():
        row = _lock(db, org["id"])
        if _actor_role(db, org["id"], actor["id"]) != "owner":
            raise HTTPException(403, "Only the organization's Owner can delete it.")
        if " ".join(str(typed or "").split()) != row["name"]:
            raise HTTPException(400, "Type the organization's name to delete it.")
        running = busy(db, project_ids(db, org["id"])[1])
        if running:
            raise HTTPException(409, BUSY.format("this organization ({})".format(running)))
        db.run("UPDATE organizations SET deleted = ?, deleted_by = ? WHERE id = ?", (time.time(), actor["id"], org["id"]))
    return user_ids(db, org["id"])


def quick_project(db, user, org):
    """This person's "Quick creations" project in the organization (they are in it: the caller asked), made on first
    use: one per person and organization, also with two requests at once (a unique index; the second finds the
    first's). Returns {"id", "ref", "name"}."""
    with as_everyone():
        db.run("INSERT INTO projects (user_id, name, created, canvas_name, ref, org_id, quick_of) VALUES (?, ?, ?, 'Module 1', ?, ?, ?) "
               "ON CONFLICT (org_id, quick_of) WHERE quick_of IS NOT NULL DO NOTHING",
               (user["id"], QUICK, time.time(), refs.new(refs.PROJECT), org["id"], user["id"]))
        row = db.one("SELECT id, ref, name FROM projects WHERE org_id = ? AND quick_of = ?", (org["id"], user["id"]))
    return dict(row)


def pick(db, user, ref=None):
    """The organization work started outside a project goes into: the one the person named (they must be in it), or,
    when they name none, the only one they are in. None named while they are in several: asked to pick."""
    if ref:
        return require(db, user, ref, "member")
    found = mine(db, user["id"])
    if not found:
        raise HTTPException(409, "Create an organization, or join one with an invite link, to start creating.")
    if len(found) > 1:
        raise HTTPException(400, "Pick the organization to make this in.")
    return require(db, user, found[0]["ref"], "member")


def place_of_work(db, user, project_id, ref=None):
    """Where work that makes something goes: the project given (a creator or more, in an organization's project:
    sharing.require_making), or, with none, the person's Quick creations of the organization they chose. Returns the
    project or module id."""
    if project_id:
        return sharing.require_making(db, user, project_id)["id"]
    return quick_project(db, user, pick(db, user, ref))["id"]


# ---------------------------------------------------------------- limits (Task 5)
#
# Each organization has a daily and a monthly limit for its Members and for its Admins (organizations.member_day ...:
# empty is no limit, 0 a real limit: nothing may be spent). A person can have their own instead (organization_members
# day_rule/month_rule: 'role' follows the role, 'none' no limit, 'own' a number). The Owner has none. The Owner sets
# everyone's; an Admin only Members'. Nobody sets their own. Credits never belong to a person: only limits.

ROLE_LIMITS = ("member_day", "member_month", "admin_day", "admin_month")
MOST_LIMIT = 10000000


def limit_value(value):
    """A limit from a request: None (no limit) or a whole number of stored units from 0 to MOST_LIMIT (typed in credits
    with one decimal at most, Task 8)."""
    if value is None or value == "":
        return None
    try:
        number = int(value)
        if isinstance(value, float) and value != number:
            raise ValueError("more than one decimal of a credit")
    except (TypeError, ValueError):
        raise HTTPException(400, "A limit is a number of credits with at most one decimal, or empty for no limit.")
    if isinstance(value, bool) or not 0 <= number <= MOST_LIMIT:
        raise HTTPException(400, "A limit is between 0 and {} credits.".format(units.shown(MOST_LIMIT)))
    return number


def may_set_limit(actor_role, target_role):
    """Whether someone with `actor_role` may set the limits of someone with `target_role`: the Owner everyone else's,
    an Admin Members' only. The Owner has no limit to set."""
    return target_role != "owner" and (actor_role == "owner" or (actor_role == "admin" and target_role == "member"))


def set_role_limits(db, org, actor, values):
    """Change the role limits given in `values` ({"member_day": 500, "admin_month": None, ...}). The Owner sets all four,
    an Admin the Members' two. Returns {name: (before, after)} of what changed."""
    asked = {k: limit_value(values[k]) for k in ROLE_LIMITS if k in values}
    if not asked:
        raise HTTPException(400, "Name a limit to change.")
    with db.transaction(), as_everyone():
        row = _lock(db, org["id"])
        role = _actor_role(db, org["id"], actor["id"])
        allowed = ROLE_LIMITS if role == "owner" else ("member_day", "member_month") if role == "admin" else ()
        refused = [k for k in asked if k not in allowed]
        if refused:
            raise HTTPException(403, "Only the Owner sets the Admins' limits." if role == "admin" else "Ask the Owner or an Admin to set limits.")
        changed = {k: (row[k], v) for k, v in asked.items() if row[k] != v}
        for k, (_, v) in changed.items():
            db.run("UPDATE organizations SET {} = ? WHERE id = ?".format(k), (v, org["id"]))
    return changed


def set_member_limits(db, org, actor, member_id, values):
    """A person's own limits: {"day": {"rule": "role"|"none"|"own", "limit": n}, "month": {...}}. Nobody their own; the
    Owner sets Admins' and Members', an Admin Members'. Returns the member's row after."""
    if member_id == actor["id"]:
        raise HTTPException(403, "Nobody can change their own limits.")
    asked = {}
    for period in ("day", "month"):
        if period not in values:
            continue
        given = values[period] if isinstance(values[period], dict) else {}
        rule = given.get("rule")
        if rule not in ("role", "none", "own"):
            raise HTTPException(400, "A limit follows the role, is none, or is a number (rule: role, none or own).")
        number = limit_value(given.get("limit")) if rule == "own" else None
        if rule == "own" and number is None:
            raise HTTPException(400, "Give the number of credits (0 means this person can't spend).")
        asked[period] = (rule, number)
    if not asked:
        raise HTTPException(400, "Name a limit to change: day or month.")
    with db.transaction(), as_everyone():
        _lock(db, org["id"])
        role = _actor_role(db, org["id"], actor["id"])
        target = db.one("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], member_id))
        if target is None:
            raise HTTPException(404, "They are not in this organization.")
        if not may_set_limit(role, target["role"]):
            raise HTTPException(403, "The Owner has no limit." if target["role"] == "owner" else
                                "Only the Owner sets an Admin's limits." if role == "admin" else "Ask the Owner or an Admin to set limits.")
        for period, (rule, number) in asked.items():
            db.run("UPDATE organization_members SET {0}_rule = ?, {0}_limit = ? WHERE org_id = ? AND user_id = ?".format(period),
                   (rule, number, org["id"], member_id))
        return db.one("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], member_id))


def lasts_days(org, members_rows, credits_api):
    """"If everyone used their full daily limit, this balance would last about N days": N, or None when someone who
    can spend has no daily limit (the Owner, who never has one, is left out) or nobody can spend."""
    total = 0
    for member in members_rows:
        if member["role"] == "owner":
            continue
        day, _ = credits_api.limits_of(org, member, raised=False)   # the limits as set, not a raise for today
        if day is None:
            return None
        total += day
    if total <= 0:
        return None
    return int(org["credits"]) // total
