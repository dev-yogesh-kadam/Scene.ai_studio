"""A credit limit for each module (Task 14, 11-module-credit-limits.md; migration 0042). Today's limits (Task 5) limit
people; these limit work. Both hold at the same time.

- A module may have a credit limit (`projects.credit_limit`): the most it may use in total, over all time and by
  everybody together. It never resets. A project's own canvas has one too, on the project's own row, like a module.
- A project may have a limit for its own canvas and all its modules together (`projects.project_limit`), and a limit
  each new module starts with (`projects.new_module_limit`).
- Three states, as for people: no limit (None, the default), a number, and 0 (nothing more can be made there).
- A limit is not a balance: setting one moves and reserves no credits, and the limits together may be more than the
  organization has.
- They stop everybody, the organization's Owner and Studio admins too (credits._fits asks `fits` on every charge,
  whatever `cap` says). Manager and above set them (Task 35 fix 4, `may_set_here`, checked on the server): a Studio
  admin in every project, the organization's Owner in each of its projects, a Manager in the projects they made or are
  in the people list of (never only because a project is opened to the whole organization). A project's owner or manager who is only a Creator can't, or they
  could lift their own budget.
- Everyone in the organization who is in the project sees them and what is left (`overview`), Creators and Viewers too
  (Task 35 fix 4: they see, never change); a guest sees neither.
- Used is what the project's organization paid there, less refunds (`credit_events` with that organization and module,
  `project_id`, or project, `top_id`): work paid from old personal credits doesn't count. A deleted module's use stays
  in its project's total (its events keep `top_id`); a copied module starts at 0 (a new id).

Charges lock the rows in one order (credits._lock): the member, the module (`lock`), the project, the organization. A
change of limits locks the modules in that order too (modules first, the project's own row last), so it never waits on
a charge in a circle."""

from fastapi import HTTPException

from . import orgs, sharing, units
from .db import as_everyone

USE = ("generation", "agent", "refund")
ALMOST = 0.8         # from 80% used: "Almost used"
SHOW_LEFT = 0.2      # before generating, the remaining amount is shown when under 20% of the limit
MODULE_LEFT = "{name} has {left} credits left. This needs {need}."
MODULE_REACHED = "{name} has reached its credit limit."
PROJECT_LEFT = "This project has {left} credits left. This needs {need}."
PROJECT_REACHED = "This project has reached its credit limit."
ONLY_ADMINS = "Only the organization's Owner and the project's Managers set credit limits."
NOT_SEEN = "Only people of this project's organization who are in it see its credit limits."


def _n(amount):
    """Stored units in a sentence: the credits people see (Task 8)."""
    return units.shown(amount)


def name_of(row):
    """A module's name, or a project's own canvas's ("Main canvas" until it is named)."""
    if row["parent_id"]:
        return row["name"]
    from .outputs import MAIN_CANVAS
    return row.get("canvas_name") or MAIN_CANVAS


# ---------------------------------------------------------------- inside a charge


def lock(db, payer):
    """Inside the charge's transaction, after the member's row: the module's row, then its project's (one row when the
    work is on the project's own canvas), FOR NO KEY UPDATE, as the organization's. Returns {"module", "top"} (rows or
    None: work in no project). A module deleted since: its project's row alone (the payer's `top_id`), so the project's
    limit still holds."""
    found = {"module": None, "top": None}
    if not getattr(payer, "project_id", None):
        return found
    module = db.one("SELECT id, ref, name, canvas_name, parent_id, credit_limit, project_limit FROM projects WHERE id = ? "
                    "FOR NO KEY UPDATE", (payer.project_id,))
    if module is None:
        top_id = getattr(payer, "top_id", None) or top_id_of(db, payer.project_id)
        if top_id:
            found["top"] = db.one("SELECT id, ref, name, canvas_name, parent_id, credit_limit, project_limit, org_id FROM projects "
                                  "WHERE id = ? FOR NO KEY UPDATE", (top_id,))
        return found
    top = module if not module["parent_id"] else db.one(
        "SELECT id, ref, name, canvas_name, parent_id, credit_limit, project_limit, org_id FROM projects WHERE id = ? FOR NO KEY UPDATE",
        (module["parent_id"],))
    found.update(module=module, top=top)
    return found


def module_used(db, org_id, module_id):
    """What a module (or a project's own canvas) used, over all time: its organization's charges less refunds there
    (everybody's: the caller has checked who may see it)."""
    with as_everyone():
            row = db.one("SELECT COALESCE(-SUM(amount), 0) AS n FROM credit_events WHERE org_id = ? AND project_id = ? "
                     "AND reason = ANY(?)", (org_id, module_id, list(USE)))
    return max(0, int(row["n"] or 0))


def project_used(db, org_id, top_id):
    """What a project used, over all time: its own canvas and all its modules, those deleted since too."""
    with as_everyone():
        row = db.one("SELECT COALESCE(-SUM(amount), 0) AS n FROM credit_events WHERE org_id = ? AND top_id = ? "
                     "AND reason = ANY(?)", (org_id, top_id, list(USE)))
    return max(0, int(row["n"] or 0))


def fits(db, org, scope, amount):
    """Raises credits.OverCap (429) when `amount` doesn't fit the module's limit, then the project's, in plain words
    naming which. Inside the charge's transaction, with the rows locked (lock). For everybody: the Owner and Studio
    admins too."""
    from .credits import OverCap
    module, top = (scope or {}).get("module"), (scope or {}).get("top")
    if amount <= 0:
        return
    if module is not None and module["credit_limit"] is not None:
        used = module_used(db, org["id"], module["id"])
        if used + amount > module["credit_limit"]:
            left = max(0, int(module["credit_limit"]) - used)
            words = (MODULE_REACHED if left == 0 else MODULE_LEFT).format(name=name_of(module), left=_n(left), need=_n(amount))
            raise OverCap(words, {"period": "module", "org": org.get("ref"), "project": module["ref"], "project_id": module["id"],
                                  "name": name_of(module), "need": int(amount), "left": left})
    if top is not None and top["project_limit"] is not None:
        used = project_used(db, org["id"], top["id"])
        if used + amount > top["project_limit"]:
            left = max(0, int(top["project_limit"]) - used)
            words = (PROJECT_REACHED if left == 0 else PROJECT_LEFT).format(left=_n(left), need=_n(amount))
            raise OverCap(words, {"period": "project", "org": org.get("ref"), "project": top["ref"], "project_id": top["id"],
                                  "name": top["name"], "need": int(amount), "left": left})


def top_id_of(db, project_id):
    """The project a module (or project) id is in, for an event (credit_events.top_id): for a module deleted since, the
    project its earlier events named; None when nothing says."""
    if not project_id:
        return None
    with as_everyone():
        row = db.one("SELECT COALESCE(parent_id, id) AS top FROM projects WHERE id = ?", (project_id,))
        if row is None:
            row = db.one("SELECT top_id AS top FROM credit_events WHERE project_id = ? AND top_id IS NOT NULL ORDER BY id DESC LIMIT 1",
                         (project_id,))
    return row["top"] if row else None


# ---------------------------------------------------------------- what people see


def _bar(limit, used):
    """{"limit", "used", "left", "state"}: state "none" (no limit), "ok", "almost" (from 80%) or "reached"."""
    if limit is None:
        return {"limit": None, "used": used, "left": None, "state": "none"}
    left = max(0, int(limit) - used)
    state = "reached" if left == 0 else "almost" if used >= ALMOST * int(limit) else "ok"
    return {"limit": int(limit), "used": used, "left": left, "state": state}


def may_set_here(org_role, role, added=False):
    """Whether someone with this organization role (a Studio admin: "owner") and this role in the project sets its
    credit limits (Task 35 fix 4): the Owner in every project; a Manager where role_in makes them its manager or owner
    and they made the project or are in its people list (`added`): a project only opened to the whole organization is
    not theirs to budget. Creators and Viewers never."""
    if org_role == "owner":
        return True
    return org_role == "manager" and added and role is not None and sharing.RANK[role] >= sharing.RANK["manager"]


def added_to(db, user_id, top):
    """Whether this person made the project (`top`, its row) or is in its people list (project_members)."""
    if top["user_id"] == user_id:
        return True
    with as_everyone():
        return db.one("SELECT 1 FROM project_members WHERE project_id = ? AND user_id = ?", (top["id"], user_id)) is not None


def may_see(db, user, project_id, looking=False):
    """(the project's row with role, may set) when this person sees the project's limits: someone in the project and in
    its organization (a guest sees none) who can make things there, or, `looking`, a Viewer too. (None, False)
    otherwise."""
    role, here, top = sharing.role_in(db, user["id"], project_id)
    if top is None or not top.get("org_id") or role is None or sharing.RANK[role] < sharing.RANK["viewer" if looking else "creator"]:
        return None, False
    org_role = orgs.acting_role(db, top["org_id"], user["id"])   # a Studio admin: as the Owner
    if org_role is None:
        return None, False
    return dict(top, role=role, org_role=org_role), may_set_here(org_role, role,
                                                                 org_role == "manager" and added_to(db, user["id"], top))


def overview(db, user, project_id):
    """The credit limits of a project, its own canvas and every module, for someone who may see them (may_see), or None.
    One query for the modules and one for the use: {"may_set", "project": {limit, used, left, state, "new_modules"},
    "modules": {id: {limit, used, left, state}}}. Use is over all time."""
    top, may_set = may_see(db, user, project_id, looking=True)
    if top is None:
        return None
    with as_everyone():
        rows = db.all("SELECT id, credit_limit FROM projects WHERE id = ? OR parent_id = ?", (top["id"], top["id"]))
        use = {r["project_id"]: max(0, int(r["n"] or 0)) for r in db.all(
            "SELECT project_id, -SUM(amount) AS n FROM credit_events WHERE org_id = ? AND top_id = ? AND reason = ANY(?) "
            "GROUP BY project_id", (top["org_id"], top["id"], list(USE)))}
        whole = db.one("SELECT project_limit, new_module_limit FROM projects WHERE id = ?", (top["id"],))
    return {"may_set": may_set,
            "project": dict(_bar(whole["project_limit"], sum(use.values())), new_modules=whole["new_module_limit"]),
            "modules": {r["id"]: _bar(r["credit_limit"], use.get(r["id"], 0)) for r in rows}}


def here(db, user, project_id):
    """What is left of the limits of the module work would be made in, for a price shown before generating, or {}:
    {"module": {name, id, ref, limit, used, left, state}, "project": {...}} (each only when it has a limit)."""
    top, _ = may_see(db, user, project_id)
    if top is None:
        return {}
    with as_everyone():
        module = db.one("SELECT id, ref, name, canvas_name, parent_id, credit_limit FROM projects WHERE id = ?", (project_id,))
        whole = db.one("SELECT project_limit FROM projects WHERE id = ?", (top["id"],))
        found = {}
        if module is not None and module["credit_limit"] is not None:
            found["module"] = dict(_bar(module["credit_limit"], module_used(db, top["org_id"], module["id"])), name=name_of(module),
                                   id=module["id"], ref=module["ref"])
        if whole and whole["project_limit"] is not None:
            found["project"] = dict(_bar(whole["project_limit"], project_used(db, top["org_id"], top["id"])), name=top["name"],
                                    id=top["id"], ref=top["ref"])
    return found


# ---------------------------------------------------------------- setting them


def set_limits(db, user, project_id, body):
    """Set limits of a project, all or nothing, for Manager and above (may_set_here, checked here, inside the
    transaction): {"modules": [ids] or "all", "limit": n or None} (each module, or the project's own canvas by the
    project's id, gets that limit), {"project": n or None}, {"new_modules": n or None}. Returns (the top project's row,
    [(what, its id, its name, before, after)] of what changed)."""
    role, _, top = sharing.role_in(db, user["id"], project_id)
    if top is None or role is None:
        raise HTTPException(404, "No such project.")
    if not top.get("org_id"):
        raise HTTPException(409, "Older projects have no credit limits: nothing paid can start there.")
    asked = {}
    if "modules" in body:
        if "limit" not in body:
            raise HTTPException(400, "Give the limit: a number of credits, or empty for no limit.")
        asked["modules"] = (body["modules"], orgs.limit_value(body["limit"]))
    for key in ("project", "new_modules"):
        if key in body:
            asked[key] = orgs.limit_value(body[key])
    if not asked:
        raise HTTPException(400, "Name a limit to change: modules, project or new_modules.")
    changed = []
    with db.transaction(), as_everyone():
        # checked again here, inside the change: the organization role and the project role now (Task 35 fix 4)
        role, _, _ = sharing.role_in(db, user["id"], project_id)
        acting = orgs.acting_role(db, top["org_id"], user["id"])
        if not may_set_here(acting, role, acting == "manager" and added_to(db, user["id"], top)):
            raise HTTPException(403, ONLY_ADMINS)
        rows = db.all("SELECT id, name, canvas_name, parent_id, credit_limit FROM projects WHERE id = ? OR parent_id = ?",
                      (top["id"], top["id"]))
        by_id = {r["id"]: r for r in rows}
        if "modules" in asked:
            wanted, value = asked["modules"]
            if wanted == "all":
                ids = sorted(by_id)
            elif isinstance(wanted, list) and wanted and all(isinstance(i, int) and not isinstance(i, bool) for i in wanted):
                ids = sorted(set(wanted))
                if any(i not in by_id for i in ids):
                    raise HTTPException(400, "A module named is not in this project.")
            else:
                raise HTTPException(400, "Name the modules: a list of their ids, or \"all\".")
            # the modules' rows first, the project's own row last: the order a charge locks them (module, project); each
            # read again once locked, so the audit's "old" is what was there
            order = [i for i in ids if i != top["id"]] + ([top["id"]] if top["id"] in ids else [])
            for i in order:
                by_id[i] = db.one("SELECT id, name, canvas_name, parent_id, credit_limit FROM projects WHERE id = ? FOR NO KEY UPDATE", (i,))
                if by_id[i] is None:
                    raise HTTPException(409, "A module named was deleted meanwhile. Try again.")
            for i in order:
                row = by_id[i]
                if row["credit_limit"] != value:
                    db.run("UPDATE projects SET credit_limit = ? WHERE id = ?", (value, i))
                    changed.append(("module", i, name_of(row), row["credit_limit"], value))
        if "project" in asked or "new_modules" in asked:
            whole = db.one("SELECT project_limit, new_module_limit FROM projects WHERE id = ? FOR NO KEY UPDATE", (top["id"],))
            if "project" in asked and whole["project_limit"] != asked["project"]:
                db.run("UPDATE projects SET project_limit = ? WHERE id = ?", (asked["project"], top["id"]))
                changed.append(("project", top["id"], top["name"], whole["project_limit"], asked["project"]))
            if "new_modules" in asked and whole["new_module_limit"] != asked["new_modules"]:
                db.run("UPDATE projects SET new_module_limit = ? WHERE id = ?", (asked["new_modules"], top["id"]))
                changed.append(("new_modules", top["id"], top["name"], whole["new_module_limit"], asked["new_modules"]))
    return top, changed


def told(db, top_id, org_id):
    """Who is told a project's limits changed: the organization's people who see them there (may_see)."""
    return [person for person in orgs.user_ids(db, org_id) if may_see(db, {"id": person}, top_id, looking=True)[0] is not None]


def words(value):
    return "no limit" if value is None else units.credits_text(value)
