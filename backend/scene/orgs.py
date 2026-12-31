"""Organizations (migration 0039, roles of Task 32 / 0049): the teams projects are made in, and the one place their rules
are kept, as sharing.py keeps a project's. Every route of api/orgs.py asks `require` first, on the server, whatever the
page shows.

From the top: Studio admin, Owner, Manager, Creator (stored as 'member'), Viewer.

| Can do                                         | Studio admin | Owner    | Manager           | Creator       | Viewer |
|------------------------------------------------|--------------|----------|-------------------|---------------|--------|
| See every project                              | every org    | yes      | no                | no            | no     |
| See the projects they made or were added to    | yes          | yes      | yes               | yes           | looking|
| Make projects, generate, agent, spend credits  | yes          | yes      | yes               | yes           | no     |
| Add, invite, remove people, change roles       | everyone     | everyone | Creators, Viewers | no            | no     |
| Credit limits, requests for more, public links | yes          | yes      | no                | no            | no     |
| Rename, hand over, delete the organization     | yes          | yes      | no                | no            | no     |

The people rules are one table, RULES, used by every route and sent to the page in `may`. The project rules (who sees
and adds people in a project) are sharing.role_in's and sharing.may_people's.

- Nobody changes their own role. The Owner can't leave or be removed before handing over to another member; there is
  always exactly one Owner (a partial unique index allows no second, and a handover changes both rows in one
  transaction with the organization's row locked, so two handovers at once are one). After a handover the old Owner
  is a Manager (AFTER_HANDOVER).
- The organization's own Admin role is gone. A row still stored as 'admin' is read as a Manager (`effective`); the
  stored name stays allowed in the database so nothing breaks.
- 31 Dec 2026 (user's choice): ADMIN_EVERYWHERE is off, so a Studio admin is in an organization only as its members
  are: by being in it (the console's Join, admin_join.py, for the emails of org_join_emails), with that role. What
  follows describes it when on. A Studio admin (users.role 'admin', `studio_admin`) acts as the Owner in every organization, whether in it or not,
  but is not a member: not listed, not told. Not while viewing Studio as another person (VIEWING), and never for the
  console's other staff roles. Their work is paid by that organization's credits with no limit of a person, project or
  module (credits._fits); an empty balance or an organization switched off still stops it.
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

import contextvars
import time

from fastapi import HTTPException

from . import model_rules, refs, sharing, units
from .db import as_everyone

ROLES = ("owner", "manager", "member", "viewer")   # the roles there are; 'member' is shown as Creator
GIVEN = ("manager", "member", "viewer")             # the roles one can give (the Owner changes only by handing over)
RANK = {"viewer": 1, "member": 2, "manager": 3, "owner": 4}
LABELS = {"owner": "Owner", "manager": "Manager", "member": "Creator", "viewer": "Viewer"}
ABOUT = {
    "owner": "Everything: sees every project, adds people, sets limits, renames, hands over and deletes the organization.",
    "manager": "Makes projects; manages the projects they made or are added to; adds and removes Creators and Viewers.",
    "member": "Makes projects and generates; sees only the projects they made or are added to.",
    "viewer": "Only looks: sees the projects they are added to, plays and downloads. Makes and spends nothing.",
}
AFTER_HANDOVER = "manager"   # the old Owner's role after handing over (user's choice, 28 Dec: one place)
VIEW_ONLY = "You can view projects in {}. Ask its owner if you need to create."

# Who may do what to whom, by the actor's role (a Studio admin acts as "owner"): "give" the roles they may add, invite
# or change someone to; "manage" the roles of the people they may change or remove; the rest yes or no.
RULES = {
    "owner": {"give": ("manager", "member", "viewer"), "manage": ("manager", "member", "viewer"), "people": True,
              "limits": True, "public_links": True, "rename": True, "hand_over": True, "delete": True, "see_all": True},
    "manager": {"give": ("member", "viewer"), "manage": ("member", "viewer"), "people": True,
                "limits": False, "public_links": False, "rename": False, "hand_over": False, "delete": False, "see_all": False},
    "member": {"give": (), "manage": (), "people": False,
               "limits": False, "public_links": False, "rename": False, "hand_over": False, "delete": False, "see_all": False},
    "viewer": {"give": (), "manage": (), "people": False,
               "limits": False, "public_links": False, "rename": False, "hand_over": False, "delete": False, "see_all": False},
}

# Whether a Studio admin acts as the Owner in every organization, in it or not (Task 32). Off since 31 Dec 2026 (the
# user's choice): an admin is in only the organizations they are in, with their role there, like anyone.
ADMIN_EVERYWHERE = False

# The user id of a person whose Studio an admin is viewing (api/deps.current_user): that account's own Studio admin
# rights are off for the request (a read-only view shows what the person sees, never more).
VIEWING = contextvars.ContextVar("orgs_viewing", default=None)


def effective(role):
    """The role a stored role works as: an old organization 'admin' is a Manager (user's choice, 28 Dec: one place)."""
    return "manager" if role == "admin" else role


def studio_admin(db, user_id):
    """Whether this account has the Studio admin's rights in every organization: users.role 'admin', not disabled,
    and not while someone views Studio as them. The console's other staff roles never."""
    if not ADMIN_EVERYWHERE or not user_id or VIEWING.get() == user_id:
        return False
    with as_everyone():
        row = db.one("SELECT 1 FROM users WHERE id = ? AND role = 'admin' AND disabled = 0", (user_id,))
    return row is not None


def acting_role(db, org_id, user_id):
    """The role this person acts with in an organization: "owner" for a Studio admin (in it or not), else their
    (effective) role, or None when they are not in it (or it is deleted)."""
    with as_everyone():   # one query: the role, and whether a Studio admin (in an organization not deleted)
        row = db.one("SELECT (SELECT m.role FROM organization_members m WHERE m.org_id = o.id AND m.user_id = ?) AS role, "
                     "EXISTS (SELECT 1 FROM users u WHERE u.id = ? AND u.role = 'admin' AND u.disabled = 0) AS admin "
                     "FROM organizations o WHERE o.id = ? AND o.deleted IS NULL", (user_id, user_id, org_id)) if org_id else None
    if row is None:
        return None
    if ADMIN_EVERYWHERE and row["admin"] and VIEWING.get() != user_id:
        return "owner"
    return effective(row["role"])


def rules(role):
    return RULES.get(effective(role)) or RULES["viewer"]


def may_change(actor_role, target_role, role):
    """Whether someone with `actor_role` may move someone with `target_role` to `role` (never the Owner)."""
    target_role = effective(target_role)
    return target_role != "owner" and target_role in rules(actor_role)["manage"] and role in rules(actor_role)["give"]


def may_make(role):
    """Whether this organization role makes and spends (every role but Viewer)."""
    return role is not None and effective(role) != "viewer"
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
    return effective(row["role"]) if row else None


def require(db, user, ref, need="viewer"):
    """The organization a ref names, with "role" added, when `user` is in it with `need` or more ("viewer": anyone in
    it; "member": someone who makes things, never a Viewer; "manager"; "owner"). A Studio admin is there as its Owner
    ("as_admin": true, "member": whether they are in it too). Someone not in it (or a wrong or deleted ref) is told
    there is no such organization; a role too low is told who may."""
    org = _by_ref(db, str(ref or ""))
    mine_ = org and role_of(db, org["id"], user["id"])
    role = mine_
    as_admin = bool(org) and mine_ != "owner" and studio_admin(db, user["id"])
    if as_admin:
        role = "owner"
    if not role:
        raise HTTPException(404, NO_SUCH)
    if RANK[role] < RANK[need]:
        if need == "member":
            raise HTTPException(403, VIEW_ONLY.format(org["name"]))
        raise HTTPException(403, "As {} of this organization you can't do that. Ask its {}.".format(
            LABELS[role].lower() if role != "manager" else "a manager", "owner" if need == "owner" else "owner or a manager"))
    return dict(org, role=role, as_admin=as_admin, member=mine_ is not None)


def shown(org, role=None):
    """An organization as the pages get it."""
    found = {"ref": org["ref"], "name": org["name"], "public_links": bool(org["public_links"]), "created": org["created"]}
    if role or org.get("role"):
        found["role"] = effective(role or org["role"])
    if org.get("as_admin"):   # a Studio admin here as its Owner, whether in it or not (the page marks it)
        found["as_admin"] = True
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
    # started: whether anyone made something there yet (Task 33: Home's first steps until then), never who or where
    return [dict(shown(r), people=r["people"], requests=waiting.get(r["id"], 0), started=r["started"] is not None)
            for r in rows]


def mark_started(db, project_id):
    """A job recorded a result in this project (or one of its modules): its organization has started (Task 33), once
    and for good. Returns (org id, ref) when this is the first one there, else None. Uploads never come here."""
    if not project_id:
        return None
    with as_everyone():
        found = db.one("UPDATE organizations SET started = now() WHERE started IS NULL AND id = ("
                       "SELECT COALESCE(p.org_id, top.org_id) FROM projects p LEFT JOIN projects top ON top.id = p.parent_id "
                       "WHERE p.id = ?) RETURNING id, ref", (project_id,))
    return (found["id"], found["ref"]) if found else None


def every_org(db, q="", most=50):
    """For a Studio admin's "All organizations": every organization not deleted, by name, those matching `q` (name or
    ref): ref, name, how many people. The caller checked studio_admin."""
    q = str(q or "").strip().lower()[:80]
    like = "%{}%".format(q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_"))
    with as_everyone():
        rows = db.all("SELECT o.ref, o.name, o.public_links, o.created, (SELECT COUNT(*) FROM organization_members x WHERE x.org_id = o.id) AS people "
                      "FROM organizations o WHERE o.deleted IS NULL AND (lower(o.name) LIKE ? ESCAPE '\\' OR lower(o.ref) LIKE ? ESCAPE '\\') "
                      "ORDER BY lower(o.name), o.id LIMIT ?", (like, like, most))
    return [dict(shown(r), people=r["people"]) for r in rows]


def has_older(db, user_id):
    """Whether this person has older projects (made before organizations, in none) or older items in no project: the
    switcher's "Older projects" is shown only to them."""
    with as_everyone():
        return bool(db.one(
            "SELECT (EXISTS (SELECT 1 FROM projects WHERE user_id = ? AND parent_id IS NULL AND org_id IS NULL AND deleted IS NULL) "
            "OR EXISTS (SELECT 1 FROM project_members m JOIN projects p ON p.id = m.project_id WHERE m.user_id = ? AND p.org_id IS NULL "
            "AND p.deleted IS NULL) "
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
        # Task 34: a new organization starts on "ComfyUI models only" (model_rules.NEW_ORG_CHOICE, also 0049's default)
        org_id = db.run("INSERT INTO organizations (ref, name, created_by, created, model_source) VALUES (?, ?, ?, ?, ?)",
                        (ref, name, user["id"], now, model_rules.NEW_ORG_CHOICE))
        db.run("INSERT INTO organization_members (org_id, user_id, role, added_by, joined) VALUES (?, ?, 'owner', ?, ?)",
               (org_id, user["id"], user["id"], now))
        return dict(db.one("SELECT * FROM organizations WHERE id = ?", (org_id,)), role="owner")


def members(db, org_id):
    """Everyone in the organization: the Owner first, then Managers, Creators and Viewers, each by when they joined.
    "role" is the role they work as (an old 'admin' is a Manager)."""
    with as_everyone():
        rows = db.all("SELECT m.user_id, m.role, m.joined, u.name, u.email FROM organization_members m JOIN users u ON u.id = m.user_id "
                      "WHERE m.org_id = ? ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 WHEN 'manager' THEN 1 "
                      "WHEN 'member' THEN 2 ELSE 3 END, m.joined, m.user_id", (org_id,))
    return [dict(r, role=effective(r["role"])) for r in rows]


def user_ids(db, org_id):
    with as_everyone():
        return [r["user_id"] for r in db.all("SELECT user_id FROM organization_members WHERE org_id = ?", (org_id,))]


def may_remove(actor_role, target_role):
    """Whether someone with `actor_role` may take someone with `target_role` out (RULES "manage"; never the Owner)."""
    target_role = effective(target_role)
    return target_role != "owner" and target_role in rules(actor_role)["manage"]


def may_invite(actor_role, role):
    """Whether someone with `actor_role` may add or invite someone as `role` (RULES "give")."""
    return role in rules(actor_role)["give"]


def may(role):
    """What the page may show to someone acting with `role` (RULES), for the settings' `may`."""
    found = rules(role)
    return {"rename": found["rename"], "roles": bool(found["give"]), "hand_over": found["hand_over"],
            "delete": found["delete"], "invite": found["people"], "add_people": found["people"],
            "invite_roles": [r for r in GIVEN if r in found["give"]], "public_links": found["public_links"],
            "limits": found["limits"], "leave": effective(role) != "owner", "make": may_make(role)}


# Task 35 (fix 18): the organization's pages each role sees, in the account menu, the settings side menu and on the
# server (a Studio admin acts as "owner"). Plan and credits is everyone's; the rest are refused to the roles left out.
PAGES = {
    "settings": ("owner",),                 # Organization settings: name, balance, public links, models, delete
    "team": ("owner", "manager"),           # Manage team: invite, role limits, people and their spend
    "analytics": ("owner",),                # the whole organization's spend and spend by project
    "plan": ("owner", "manager", "member", "viewer"),
}
PAGE_REFUSED = "Your role in this organization doesn't open this page. Ask its owner."


def pages(role):
    """The organization's pages someone acting with `role` sees: {"settings": bool, "team", "analytics", "plan"}."""
    role = effective(role)
    return {page: role in roles for page, roles in PAGES.items()}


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
    """The role the actor acts with, read inside the caller's transaction: "owner" for a Studio admin."""
    row = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?", (org_id, user_id))
    if row is not None and row["role"] == "owner":
        return "owner"
    if studio_admin(db, user_id):
        return "owner"
    if row is None:
        raise HTTPException(404, NO_SUCH)
    return effective(row["role"])


def _refused_change(actor_role, target_role, role):
    """The words for a role change or removal the RULES refuse."""
    if effective(target_role) == "owner":
        return "The Owner's role changes only by handing the organization over."
    if not rules(actor_role)["people"]:
        return "Ask the Owner or a Manager to change roles."
    return "As a Manager you can add, change and remove Creators and Viewers only."


def change_role(db, org, actor, member_id, role):
    """Move a member between Manager, Creator and Viewer (RULES: the Owner and a Studio admin any of the three; a
    Manager between Creator and Viewer only, and never another Manager or the Owner). Nobody their own; the Owner's role
    changes only by handing over. Returns the role before. Made a Viewer: `stop_work` (the caller stops and tells)."""
    if member_id == actor["id"]:
        raise HTTPException(403, "Nobody can change their own role.")
    if role not in GIVEN:
        raise HTTPException(400, "Pick a role: manager, member (Creator) or viewer. To make someone the Owner, hand the "
                                 "organization over.")
    with db.transaction(), as_everyone():
        _lock(db, org["id"])
        mine_ = _actor_role(db, org["id"], actor["id"])
        target = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], member_id))
        if target is None:
            raise HTTPException(404, "They are not in this organization.")
        before = effective(target["role"])
        if not may_change(mine_, target["role"], role):
            raise HTTPException(403, _refused_change(mine_, target["role"], role))
        db.run("UPDATE organization_members SET role = ? WHERE org_id = ? AND user_id = ?", (role, org["id"], member_id))
        stopped = stop_work(db, org["id"], member_id) if role == "viewer" and before != "viewer" else None
        if role == "viewer":
            from . import limit_requests, org_skills
            limit_requests.withdraw(db, org["id"], member_id)   # nothing to spend: their waiting requests end
            org_skills.made_viewer(db, org["id"], member_id)   # their shared skills wait for approval again (Task 37D)
        return before, stopped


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


def stop_work(db, org_id, user_id, why=None):
    """Inside the caller's transaction: someone made a Viewer stops making there, but stays in the organization and in
    its projects. Their waiting plans stop, their running ones stop before their next step; their running agent turns
    are returned for the caller to end. Jobs already sent finish. Returns {"projects", "plans", "turns"}."""
    why = why or "You're a Viewer in this organization now: you can only look."
    _, every = project_ids(db, org_id)
    if not every:
        return {"projects": [], "plans": [], "turns": []}
    db.run("UPDATE agent_plans SET state = 'stopped', error = ? WHERE user_id = ? AND project_id = ANY(?) AND state = 'waiting'",
           (why, user_id, every))
    plans = [r["id"] for r in db.all("UPDATE agent_plans SET state = 'stopping', error = ? WHERE user_id = ? AND project_id = ANY(?) "
                                     "AND state = 'running' RETURNING id", (why, user_id, every))]
    turns = [r["id"] for r in db.all("SELECT id FROM agent_turns WHERE user_id = ? AND project_id = ANY(?) AND state = 'running'",
                                     (user_id, every))]
    # their Scene Director productions there pause (they can't start new work; the owner may resume them later)
    db.run("UPDATE director_runs SET status = 'paused', data = jsonb_set(data::jsonb, '{status}', '\"paused\"')::text "
           "WHERE user_id = ? AND project_id = ANY(?) AND status IN ('running', 'pilot')", (user_id, every))
    return {"projects": [], "plans": plans, "turns": turns}


def _forget(db, org_id, user_id):
    """Inside the removal's transaction: what this person had in the organization goes. Their places in its projects,
    the videos given to them alone there, their waiting requests, their waiting plans (stopped). Their running plans
    are asked to stop (before their next step). Returns (the organization's project ids, running plan ids, running
    turn ids) for the caller to stop and tell."""
    from . import limit_requests
    limit_requests.withdraw(db, org_id, user_id)   # their waiting requests for a higher limit (Task 6)
    from . import org_skills
    org_skills.left(db, org_id, user_id)   # their skills shared there (Task 37D)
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
            if target["role"] == "owner":
                raise HTTPException(409, "Hand the organization over to another member before you leave.")
        elif not may_remove(mine_, target["role"]):
            raise HTTPException(403, "The Owner can't be removed." if target["role"] == "owner" else
                                "Only the Owner removes Managers." if effective(target["role"]) == "manager" and rules(mine_)["people"]
                                else "Ask the Owner or a Manager to remove people.")
        db.run("DELETE FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], member_id))
        tops, plans, turns = _forget(db, org["id"], member_id)
    return {"role": target["role"], "projects": tops, "plans": plans, "turns": turns}


def hand_over(db, org, actor, to_id):
    """The Owner (or a Studio admin) makes another member the Owner; the old Owner becomes AFTER_HANDOVER (a Manager).
    One transaction with the organization's row locked: two handovers at once are one after the other, and the second
    finds its sender no longer the Owner. Returns the old Owner's id."""
    if to_id == actor["id"]:
        raise HTTPException(400, "Pick another member to hand the organization over to.")
    with db.transaction(), as_everyone():
        _lock(db, org["id"])
        if _actor_role(db, org["id"], actor["id"]) != "owner":
            raise HTTPException(403, "Only the organization's Owner can hand it over.")
        target = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], to_id))
        if target is None:
            raise HTTPException(404, "They are not in this organization.")
        if target["role"] == "owner":
            raise HTTPException(400, "They are the Owner already.")
        old = db.one("SELECT user_id FROM organization_members WHERE org_id = ? AND role = 'owner' FOR UPDATE", (org["id"],))
        if old is not None:
            db.run("UPDATE organization_members SET role = ? WHERE org_id = ? AND user_id = ?", (AFTER_HANDOVER, org["id"], old["user_id"]))
        db.run("UPDATE organization_members SET role = 'owner' WHERE org_id = ? AND user_id = ?", (org["id"], to_id))
        from . import limit_requests
        limit_requests.withdraw(db, org["id"], to_id)   # the new Owner has no limit: their waiting request ends (Task 6)
    return old["user_id"] if old else None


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
    an organization's only while it is there and allows them. Never in a project or module in Recently deleted."""
    top, here = sharing.top_of(db, project_id) if project_id else (None, None)
    if sharing.is_deleted(here, top):   # its links stop while it is in the bin (Task 55), and work again after a restore
        return False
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
    """The organization work started outside a project (a new project, Quick creations) goes into: the one the person
    named (they must make things there: never a Viewer, VIEW_ONLY), or, when they name none, the only one they are in.
    None named while they are in several: asked to pick."""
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
# Each organization has a daily and a monthly limit for its Creators (organizations.member_day, member_month) and for
# its Managers (admin_day, admin_month: the columns the Admins had, Task 32) (empty is no limit, 0 a real limit: nothing
# may be spent). A person can have their own instead (organization_members day_rule/month_rule: 'role' follows the role,
# 'none' no limit, 'own' a number). The Owner has none; a Viewer spends nothing. Only the Owner (and a Studio admin) sets
# limits. Nobody sets their own. Credits never belong to a person: only limits.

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


def limit_role(role):
    """Which role limits a member follows: "admin" (the Managers' columns) or "member" (the Creators')."""
    return "admin" if effective(role) == "manager" else "member"


def may_set_limit(actor_role, target_role):
    """Whether someone with `actor_role` may set the limits of someone with `target_role` (RULES "limits": the Owner
    everyone else's). The Owner has no limit to set."""
    return effective(target_role) != "owner" and rules(actor_role)["limits"]


def set_role_limits(db, org, actor, values):
    """Change the role limits given in `values` ({"member_day": 500, "admin_month": None, ...}: admin_* are the
    Managers'). The Owner (RULES "limits") sets all four. Returns {name: (before, after)} of what changed."""
    asked = {k: limit_value(values[k]) for k in ROLE_LIMITS if k in values}
    if not asked:
        raise HTTPException(400, "Name a limit to change.")
    with db.transaction(), as_everyone():
        row = _lock(db, org["id"])
        role = _actor_role(db, org["id"], actor["id"])
        allowed = ROLE_LIMITS if rules(role)["limits"] else ()
        refused = [k for k in asked if k not in allowed]
        if refused:
            raise HTTPException(403, "Ask the Owner to set limits.")
        changed = {k: (row[k], v) for k, v in asked.items() if row[k] != v}
        for k, (_, v) in changed.items():
            db.run("UPDATE organizations SET {} = ? WHERE id = ?".format(k), (v, org["id"]))
    return changed


def set_member_limits(db, org, actor, member_id, values):
    """A person's own limits: {"day": {"rule": "role"|"none"|"own", "limit": n}, "month": {...}}. Nobody their own; the
    Owner sets everyone else's. Returns the member's row after."""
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
            raise HTTPException(403, "The Owner has no limit." if target["role"] == "owner" else "Ask the Owner to set limits.")
        for period, (rule, number) in asked.items():
            db.run("UPDATE organization_members SET {0}_rule = ?, {0}_limit = ? WHERE org_id = ? AND user_id = ?".format(period),
                   (rule, number, org["id"], member_id))
        return db.one("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], member_id))


def lasts_days(org, members_rows, credits_api):
    """"If everyone used their full daily limit, this balance would last about N days": N, or None when someone who
    can spend has no daily limit (the Owner, who never has one, is left out) or nobody can spend."""
    total = 0
    for member in members_rows:
        if member["role"] == "owner" or not may_make(member["role"]):   # the Owner has no limit; a Viewer spends nothing
            continue
        day, _ = credits_api.limits_of(org, member, raised=False)   # the limits as set, not a raise for today
        if day is None:
            return None
        total += day
    if total <= 0:
        return None
    return int(org["credits"]) // total
