"""Organizations' routes (orgs.py): make one, see mine, run one from its settings (/settings/organization), invite
people to it, the Quick creations project, opening a project to its organization, and moving an older project into one.

GET    /api/orgs                              mine: [{ref, name, role, public_links, people}], and "older": whether I
                                              have older projects or items (the switcher's "Older projects")
POST   /api/orgs                              {"name"}: a new one, with me as its Owner (10 a day per person)
GET    /api/orgs/{ref}                        its settings: name, my role, members, roles, and for its Owner and Admins
                                              its open invites
PUT    /api/orgs/{ref}                        {"name"} (Owner), {"public_links"} (Owner, Admin)
DELETE /api/orgs/{ref}                        {"name"} typed: soft delete (Owner), refused while work runs
PUT    /api/orgs/{ref}/members/{id}           {"role": "admin"|"member"} (Owner; nobody their own)
DELETE /api/orgs/{ref}/members/{id}           remove (Owner: anyone else; Admin: Members), or my own id: leave
POST   /api/orgs/{ref}/hand-over              {"user_id"}: the Owner makes another member the Owner
GET    /api/orgs/{ref}/projects               its projects I may invite people to (Owner, Admin)
POST   /api/orgs/{ref}/invites                {"emails", "role", "project_id"?, "project_role"?} (Owner, Admin)
POST   /api/orgs/{ref}/invites/{id}/renew     a new link (Owner, Admin)
DELETE /api/orgs/{ref}/invites/{id}           revoke (Owner, Admin)
POST   /api/orgs/{ref}/quick                  my Quick creations project there, made on first use (any member)
GET    /api/orgs/{ref}/credits                its balance, what is left of my limits today and this month (any member)
PUT    /api/orgs/{ref}/limits                 the Members' and Admins' daily and monthly limits (Owner; Admin: Members')
PUT    /api/orgs/{ref}/members/{id}/limits    one person's own limits (Owner; Admin: Members'; never one's own)
GET    /api/orgs/{ref}/requests               requests for a higher limit: those I may decide ("waiting"), and my own
                                              latest ("mine") (any member; Task 6)
POST   /api/orgs/{ref}/requests               {"period": "day"|"month", "amount", "note"?}: ask for more (any member
                                              with that limit; asking again updates the waiting one)
POST   /api/orgs/{ref}/requests/{id}          {"choice": "allow"|"for_good"|"decline", "amount"?}: decide (the Owner;
                                              an Admin a Member's; never one's own)
GET    /api/orgs/{ref}/usage?from=&to=        used today, this month and between two dates, by person, project and
                                              model (Owner, Admin: everyone's; a Member: their own)
GET    /api/projects/{id}/credit-limits   the credit limits of a project, its own canvas and its modules, with their
                                              use over all time (anyone who can make things there; not a guest; Task 14)
PUT    /api/projects/{id}/credit-limits   {"modules": [ids] or "all", "limit"}, {"project"}, {"new_modules"}: set them,
                                              all or nothing (the organization's Owner and Admins only)
GET    /api/credit-plans                      the credit plans on offer (Task 15, the Plan and credits page): active ones
                                              only, lowest price first, only what a card shows (anyone signed in)
PUT    /api/projects/{id}/org-open            {"role": null|"viewer"|"creator"}: open the project to its organization
GET    /api/projects/{id}/move?org=           before moving an older project: who loses rights there
POST   /api/projects/{id}/move                {"org"}: move an older project into an organization (its owner)

Every route asks orgs.require (or sharing.require) on the server. The organization the page shows is never sent as a
reason for access: a route names the organization it acts on, and the server checks the person is in it.
"""

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import audit, credit_plans, invites, limit_requests, module_limits, org_usage, orgs, sharing, units
from ..db import as_everyone, offload
from .deps import current_user, json_object, limited

router = APIRouter(prefix="/api", tags=["orgs"])

changes = limited("org-change", 120, 600)


def _tell(state, org_id, ref, also=()):
    """Everyone in the organization (and `also`): its people or settings changed. Their open pages load it again."""
    for person in set(orgs.user_ids(state.db, org_id)) | set(also):
        state.say(person, {"org_changed": ref})


@router.get("/orgs")
async def my_orgs(request: Request, user: dict = Depends(current_user)):
    db = request.app.state.db
    return {"orgs": await offload(orgs.mine, db, user["id"]), "older": await offload(orgs.has_older, db, user["id"]),
            "roles": [{"id": r, "label": orgs.LABELS[r], "about": orgs.ABOUT[r]} for r in orgs.ROLES]}


@router.post("/orgs", dependencies=[limited("org-create", 20, 3600)])
async def create_org(request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """A new organization: only a name. The person who makes it is its Owner. It starts with no credits."""
    org = await offload(orgs.create, request.app.state.db, user, body.get("name"))
    await offload(audit.record, request, user, "Made an organization", org["ref"], org["name"])
    return orgs.shown(org)


def _settings(state, user, org):
    db = state.db
    found = dict(orgs.shown(org), people=[
        {"user_id": m["user_id"], "name": m["name"], "email": m["email"], "role": m["role"], "joined": m["joined"],
         "me": m["user_id"] == user["id"], "removable": m["user_id"] != user["id"] and orgs.may_remove(org["role"], m["role"])}
        for m in orgs.members(db, org["id"])],
        roles=[{"id": r, "label": orgs.LABELS[r], "about": orgs.ABOUT[r]} for r in orgs.ROLES],
        may={"rename": org["role"] == "owner", "roles": org["role"] == "owner", "hand_over": org["role"] == "owner",
             "delete": org["role"] == "owner", "invite": org["role"] in ("owner", "admin"),
             "invite_roles": [r for r in ("admin", "member") if orgs.may_invite(org["role"], r)],
             "public_links": org["role"] in ("owner", "admin"), "leave": org["role"] != "owner"},
        days=invites.DAYS)
    if org["role"] in ("owner", "admin"):   # each says whether this person may renew or revoke it (its role theirs to give)
        found["invites"] = [dict(i, changeable=orgs.may_invite(org["role"], i["org_role"])) for i in invites.open_invites(db, org["id"])]
    found["credits"] = _credits(state, user, org)
    found["may"]["limits"] = org["role"] in ("owner", "admin")
    return found


def _credits(state, user, org):
    """What the settings show of credits (Task 5): the balance, my standing (left today, this month, when each starts
    again), the role limits, and for the Owner and Admins each member's use and limit; a Member sees only their own.
    The "would last about N days" line, when every member who can spend has a daily limit."""
    db, credits_api = state.db, state.credits
    with as_everyone():
        row = db.one("SELECT * FROM organizations WHERE id = ?", (org["id"],))
        rows = db.all("SELECT * FROM organization_members WHERE org_id = ?", (org["id"],))
    mine = credits_api.standing(org["id"], user["id"])
    found = {"balance": int(row["credits"]), "mine": mine, "switched_off": bool(row["switched_off"]),
             "limits": {k: row[k] for k in orgs.ROLE_LIMITS}, "lasts_days": orgs.lasts_days(row, rows, credits_api)}
    if org["role"] in ("owner", "admin"):
        found["low"] = org_usage.low_balance(db, org["id"])
        found["people"] = {}
        for member in rows:
            day, month = credits_api.limits_of(row, member)
            used_today, used_month = credits_api.used(org["id"], member["user_id"])
            found["people"][str(member["user_id"])] = {
                "day_rule": member["day_rule"], "day_own": member["day_limit"], "month_rule": member["month_rule"],
                "month_own": member["month_limit"], "day_limit": day, "month_limit": month, "used_today": used_today,
                "used_month": used_month, "may_set": member["user_id"] != user["id"] and orgs.may_set_limit(org["role"], member["role"])}
    return found


@router.get("/orgs/{ref}/credits")
async def org_credits(ref: str, request: Request, user: dict = Depends(current_user)):
    """The balance panel of the top bar: the organization's balance, what is left of my limits today and this month, and
    when each starts again (a member sees only their own use)."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref)
    found = dict(await offload(state.credits.standing, org["id"], user["id"]), ref=org["ref"], name=org["name"], role=org["role"])
    if org["role"] in ("owner", "admin"):
        found["low"] = await offload(org_usage.low_balance, state.db, org["id"])
    return found


@router.put("/orgs/{ref}/limits", dependencies=[changes])
async def set_role_limits(ref: str, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """The daily and monthly limits of Members and Admins ({"member_day": 500, "admin_month": null, ...}; null is no
    limit, 0 a real limit). The Owner sets all; an Admin the Members'. Audited; the people affected see it at once."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "admin")
    changed = await offload(orgs.set_role_limits, state.db, org, user, body)
    if changed:
        await offload(audit.record, request, user, "Set organization limits", org["ref"], "; ".join(
            "{}: {} → {}".format(k.replace("_", " "), module_limits.words(a), module_limits.words(b))
            for k, (a, b) in changed.items()))
        for person in await offload(orgs.user_ids, state.db, org["id"]):
            state.notify(person)
        await offload(_tell, state, org["id"], org["ref"])
    return await offload(_settings, state, user, await offload(orgs.require, state.db, user, ref))


@router.put("/orgs/{ref}/members/{member_id}/limits", dependencies=[changes])
async def set_member_limits(ref: str, member_id: int, request: Request, body: dict = Depends(json_object),
                            user: dict = Depends(current_user)):
    """One person's own limits ({"day": {"rule": "role"|"none"|"own", "limit"}, "month": {...}}). Never one's own. Audited;
    that person sees it at once."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "admin")
    after = await offload(orgs.set_member_limits, state.db, org, user, member_id, body)
    words = lambda p: {"role": "follows the role", "none": "no limit"}.get(after[p + "_rule"]) or units.credits_text(after[p + "_limit"])   # noqa: E731
    await offload(audit.record, request, user, "Set a person's limits", org["ref"],
                  "user {}: day {}, month {}".format(member_id, words("day"), words("month")))
    state.notify(member_id)
    await offload(_tell, state, org["id"], org["ref"])
    return await offload(_settings, state, user, await offload(orgs.require, state.db, user, ref))


@router.get("/orgs/{ref}")
async def org_settings(ref: str, request: Request, user: dict = Depends(current_user)):
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref)
    return await offload(_settings, state, user, org)


@router.put("/orgs/{ref}", dependencies=[changes])
async def change_org(ref: str, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """{"name"}: rename (the Owner). {"public_links": bool}: allow or forbid public video links (Owner and Admins);
    forbidden, the links there end now."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "member")
    if "name" in body:
        await offload(orgs.require, state.db, user, ref, "owner")
        name = await offload(orgs.rename, state.db, org, body["name"])
        await offload(audit.record, request, user, "Renamed an organization", org["ref"], "{} → {}".format(org["name"], name))
    if "public_links" in body:
        await offload(orgs.require, state.db, user, ref, "admin")
        on = bool(body["public_links"])
        ended = await offload(orgs.set_public_links, state.db, org, on)
        await offload(audit.record, request, user, "Allowed public links" if on else "Forbade public links", org["ref"],
                      "" if on else "{} links ended".format(ended))
    await offload(_tell, state, org["id"], org["ref"])
    return await offload(_settings, state, user, await offload(orgs.require, state.db, user, ref))


@router.delete("/orgs/{ref}", dependencies=[changes])
async def delete_org(ref: str, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """Soft delete, by its Owner, who types its name. Refused while a job, a plan or an agent turn runs in it."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "owner")
    people = await offload(orgs.delete, state.db, org, user, body.get("name"))
    await offload(audit.record, request, user, "Deleted an organization", org["ref"], org["name"])
    tops, _ = await offload(orgs.project_ids, state.db, org["id"])
    for person in people:
        state.say(person, {"org_changed": org["ref"]})
        state.notify(person, library_changed=True)
        for project_id in tops:   # its projects stop opening: nobody is told more of them (every process, hub.elsewhere)
            state.hub.forget(person, project_id)
        if getattr(state, "turns", None) is not None:
            state.turns.close_followers(person)
    return {"ok": True}


@router.put("/orgs/{ref}/members/{member_id}", dependencies=[changes])
async def change_member_role(ref: str, member_id: int, request: Request, body: dict = Depends(json_object),
                             user: dict = Depends(current_user)):
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "owner")
    role = str(body.get("role") or "")
    before = await offload(orgs.change_role, state.db, org, user, member_id, role)
    await offload(audit.record, request, user, "Changed a role in an organization", org["ref"],
                  "user {}: {} → {}".format(member_id, before, role))
    await offload(_tell, state, org["id"], org["ref"])
    state.notify(member_id, library_changed=True)   # an Admin opens every project; a Member no longer does
    return await offload(_settings, state, user, await offload(orgs.require, state.db, user, ref))


async def _forgotten(state, org, member_id, found):
    """After someone left or was removed: their running agent turns there stop, their running plans stop before their
    next step, and the live connection tells them nothing more of its projects."""
    for turn_id in found["turns"]:
        try:
            with as_everyone():   # their row, not the remover's (own_rows)
                await state.turns.end_after_answer(turn_id)   # its answer under way is charged to its saved payer
        except Exception:   # a turn that ended meanwhile: nothing to stop
            pass
    if found["plans"] and getattr(state, "plans", None) is not None:
        state.plans._wake()
        for plan_id in found["plans"]:
            await offload(state.plans.tell, plan_id)
    if getattr(state, "turns", None) is not None:
        state.turns.close_followers(member_id)   # a colleague's turn they follow there ends now
    for project_id in found["projects"]:
        state.hub.forget(member_id, project_id)
        state.presence_changed(project_id)
    state.notify(member_id, library_changed=True)
    state.say(member_id, {"org_changed": org["ref"], "org_left": org["ref"]})


@router.delete("/orgs/{ref}/members/{member_id}", dependencies=[changes])
async def remove_org_member(ref: str, member_id: int, request: Request, user: dict = Depends(current_user)):
    """Take someone out (Owner: anyone but themselves; Admin: Members), or, for my own id, leave (not the Owner).
    They lose everything in the organization at once; their work stays."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "member")
    found = await offload(orgs.remove, state.db, org, user, member_id)
    leaving = member_id == user["id"]
    await offload(audit.record, request, user, "Left an organization" if leaving else "Removed someone from an organization",
                  org["ref"], "" if leaving else "user {} ({})".format(member_id, found["role"]))
    await _forgotten(state, org, member_id, found)
    await offload(_tell, state, org["id"], org["ref"])
    if leaving:
        return {"ok": True, "left": True}
    return await offload(_settings, state, user, await offload(orgs.require, state.db, user, ref))


@router.post("/orgs/{ref}/hand-over", dependencies=[changes])
async def hand_over(ref: str, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "owner")
    to_id = body.get("user_id")
    if isinstance(to_id, bool) or not isinstance(to_id, int):
        raise HTTPException(400, "Pick the member to hand the organization over to.")
    await offload(orgs.hand_over, state.db, org, user, to_id)
    await offload(audit.record, request, user, "Handed over an organization", org["ref"], "to user {}".format(to_id))
    await offload(_tell, state, org["id"], org["ref"])
    for person in (user["id"], to_id):
        state.notify(person, library_changed=True)
    return await offload(_settings, state, user, await offload(orgs.require, state.db, user, ref))


@router.get("/orgs/{ref}/projects")
async def org_projects(ref: str, request: Request, user: dict = Depends(current_user)):
    """The organization's projects (not Quick creations) an invite may name: for its Owner and Admins."""
    db = request.app.state.db
    org = await offload(orgs.require, db, user, ref, "admin")
    with as_everyone():
        rows = await db.aall("SELECT id, name FROM projects WHERE org_id = ? AND quick_of IS NULL ORDER BY lower(name)", (org["id"],))
    return {"projects": rows}


@router.post("/orgs/{ref}/invites", dependencies=[limited("org-invite", 60, 600)])
async def make_org_invites(ref: str, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """Invites to the organization for one or more emails, with a role (Admin: Member only) and optionally a project
    of it and a role there. No credits: an organization's invite never carries any. Each link is in the answer once."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "admin")
    emails = [str(e).strip().lower() for e in (body.get("emails") or []) if str(e).strip()] if isinstance(body.get("emails"), list) else []
    if not emails or len(emails) > invites.MOST_AT_ONCE:
        raise HTTPException(400, "Invite between 1 and {} people at a time.".format(invites.MOST_AT_ONCE))
    role = str(body.get("role") or "member")
    project = None
    if body.get("project_id"):
        project = {"project_id": body["project_id"], "role": str(body.get("project_role") or "creator")}
    made = []
    for email in dict.fromkeys(emails):
        token, invite_id, renewed = await offload(invites.create_for_org, state.db, org, user, email, role, project)
        await offload(audit.record, request, user, "Renewed an organization invite" if renewed else "Made an organization invite", email,
                      "{} as {}{}".format(org["ref"], role, "; a project" if project else ""))
        made.append({"id": invite_id, "email": email, "token": token, "renewed": renewed})
    return {"invites": made, "days": invites.DAYS}


@router.post("/orgs/{ref}/invites/{invite_id}/renew", dependencies=[changes])
async def renew_org_invite(ref: str, invite_id: int, request: Request, user: dict = Depends(current_user)):
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "admin")
    token, email = await offload(invites.renew_for_org, state.db, org, user, invite_id)
    await offload(audit.record, request, user, "Renewed an organization invite", email, "{}: new link".format(org["ref"]))
    return {"id": invite_id, "email": email, "token": token, "days": invites.DAYS}


@router.delete("/orgs/{ref}/invites/{invite_id}", dependencies=[changes])
async def revoke_org_invite(ref: str, invite_id: int, request: Request, user: dict = Depends(current_user)):
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "admin")
    email = await offload(invites.revoke_for_org, state.db, org, user, invite_id)
    await offload(audit.record, request, user, "Revoked an organization invite", email, org["ref"])
    return {"ok": True}


@router.post("/orgs/{ref}/quick", dependencies=[limited("org-quick", 120, 600)])
async def quick_creations(ref: str, request: Request, user: dict = Depends(current_user)):
    """My Quick creations project in the organization (work started outside a project goes there), made on first use."""
    db = request.app.state.db
    org = await offload(orgs.require, db, user, ref, "member")
    return await offload(orgs.quick_project, db, user, org)


# ---------------------------------------------------------------- a project and its organization

@router.put("/projects/{project_id}/org-open", dependencies=[changes])
async def open_to_org(project_id: int, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """Open an organization's project to all of its members as Viewer or Creator ({"role"}), or only to its people
    (null). Its owner and managers. Each member then has the higher of this and their own role in it."""
    state = request.app.state
    here = await offload(sharing.require, state.db, user, project_id, "manager")
    if not here["org_id"]:
        raise HTTPException(400, "Only a project of an organization can be opened to it.")
    role = body.get("role")
    if role not in (None, "viewer", "creator"):
        raise HTTPException(400, "Pick viewer, creator, or only the people added.")
    before = await offload(sharing.people_of, state.db, here["top_id"])
    with as_everyone():
        await state.db.arun("UPDATE projects SET org_open = ? WHERE id = ?", (role, here["top_id"]))
    after = await offload(sharing.people_of, state.db, here["top_id"])
    await offload(audit.record, request, user, "Opened a project to its organization" if role else "Closed a project to its organization",
                  "project {}".format(here["top_id"]), role or "")
    for person in set(before) | set(after):
        state.notify(person, library_changed=True)
        if person not in after:
            state.hub.forget(person, here["top_id"])
    state.presence_changed(here["top_id"])
    return {"org_open": role, "members": await offload(sharing.members, state.db, here["top_id"])}


def _move_check(db, user, project_id, ref):
    """(the project, the organization, who loses rights) for moving an older project into an organization: its owner
    only, an organization they are in, nothing running in it or its modules."""
    here = sharing.require(db, user, project_id, "owner")
    if here["parent_id"]:
        raise HTTPException(400, "A module moves with its project.")
    if here["org_id"]:
        raise HTTPException(400, "This project is in an organization already. Moving it out, or to another, isn't possible.")
    org = orgs.require(db, user, ref, "member")
    losing = []
    inside = set(orgs.user_ids(db, org["id"]))
    for person in sharing.members(db, here["top_id"]):
        if person["user_id"] == here["owner_id"] or person["user_id"] in inside:
            continue
        if person["role"] != "viewer":
            losing.append({"user_id": person["user_id"], "name": person["name"], "email": person["email"],
                           "role": person["role"], "becomes": "viewer"})
    return here, org, losing


def _running_in(db, project_id):
    with as_everyone():
        ids = [project_id] + [r["id"] for r in db.all("SELECT id FROM projects WHERE parent_id = ?", (project_id,))]
    return orgs.busy(db, ids)


@router.get("/projects/{project_id}/move")
async def move_preview(project_id: int, request: Request, org: str = "", user: dict = Depends(current_user)):
    """What moving the project into `org` changes: who loses rights (people outside the organization become Viewers),
    and whether something running stops it now."""
    db = request.app.state.db
    here, found, losing = await offload(_move_check, db, user, project_id, org)
    running = await offload(_running_in, db, here["top_id"])
    return {"project": {"id": here["top_id"], "name": here["name"]}, "organization": orgs.shown(found), "losing": losing,
            "running": orgs.BUSY.format("this project ({})".format(running)) if running else ""}


@router.post("/projects/{project_id}/move", dependencies=[changes])
async def move_project(project_id: int, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """Move an older project (no organization) into an organization the owner is in. Refused while it or a module has
    a job, an approved plan or an agent turn waiting or running. Its owner stays its owner (while in the organization);
    people outside it become Viewers there; its Owner and Admins can open it. Past charges stay where they were."""
    state = request.app.state
    db = state.db
    here, org, losing = await offload(_move_check, db, user, project_id, str(body.get("org") or ""))

    def move():
        with db.transaction(), as_everyone():
            row = db.one("SELECT org_id FROM projects WHERE id = ? FOR UPDATE", (here["top_id"],))
            if row is None or row["org_id"]:
                raise HTTPException(409, "This project was moved already.")
            # still in the organization, which is still there (its row shared-locked: a delete waits for this move)
            gone = db.one("SELECT 1 FROM organizations WHERE id = ? AND deleted IS NULL FOR SHARE", (org["id"],)) is None
            if gone or not orgs.role_of(db, org["id"], user["id"]):
                raise HTTPException(404, orgs.NO_SUCH)
            running = _running_in(db, here["top_id"])
            if running:
                raise HTTPException(409, orgs.BUSY.format("this project ({})".format(running)))
            db.run("UPDATE projects SET org_id = ? WHERE id = ?", (org["id"], here["top_id"]))
    before = await offload(sharing.people_of, db, here["top_id"])
    await offload(move)
    await offload(audit.record, request, user, "Moved a project to an organization", "project {}".format(here["top_id"]),
                  "{} ({}){}".format(org["name"], org["ref"], "; now viewers: " + ", ".join(p["email"] for p in losing) if losing else ""))
    after = await offload(sharing.people_of, db, here["top_id"])
    for person in set(before) | set(after):
        state.notify(person, library_changed=True)
    state.presence_changed(here["top_id"])
    return {"ok": True, "organization": orgs.shown(org), "losing": losing}


# ---------------------------------------------------------------- asking for more, and usage (Task 6)

asks = limited("limit-ask", 6, 600)   # asking again updates the waiting request: at most 6 times in 10 minutes


def _tell_request(state, org, asker, role, scope=False):
    """The asker and those who decide their request: their pages load the requests and the count again."""
    for person in set(limit_requests.deciders(state.db, org["id"], role, scope)) | {asker}:
        state.say(person, {"org_changed": org["ref"]})


@router.get("/orgs/{ref}/requests")
async def limit_requests_list(ref: str, request: Request, user: dict = Depends(current_user)):
    """The waiting requests I may decide (the Owner: everyone's; an Admin: Members'), each with what would still stop
    that person, and my own latest request. Studio sends no email: requests show only here."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref)
    return {"waiting": await offload(limit_requests.for_deciding, state.db, state.credits, org, user),
            "mine": await offload(limit_requests.mine, state.db, org["id"], user["id"]),
            # my requests about a module's or the project's credit limit (Task 14), kept apart from my own limit's
            "mine_places": await offload(limit_requests.mine_places, state.db, org["id"], user["id"])}


@router.post("/orgs/{ref}/requests", dependencies=[asks])
async def ask_for_more(ref: str, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """Ask for more of my daily or monthly limit. One waiting request per person and organization: asking again updates
    it. Audited; the Owner (and for a Member, the Admins) see it at once."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref)
    row, made = await offload(limit_requests.ask, state.db, state.credits, org, user, body.get("period"), body.get("amount"),
                              body.get("note"), body.get("project_id"))
    scope = row["period"] in limit_requests.SCOPES
    when = ("of {} {}'s credit limit".format(row["period"], row["project_id"]) if scope
            else "today" if row["period"] == "day" else "this month")
    await offload(audit.record, request, user, "Asked for a higher limit" if made else "Changed a request for a higher limit",
                  org["ref"], "{} more {}{}".format(units.credits_text(row["amount"]), when, " · " + row["note"] if row["note"] else ""))
    await offload(_tell_request, state, org, user["id"], org["role"], scope)
    if scope:   # the request just made or changed (a module's), not the latest of my own limit
        return {"mine": await offload(limit_requests.shown_one, state.db, row["id"])}
    return {"mine": await offload(limit_requests.mine, state.db, org["id"], user["id"])}


@router.post("/orgs/{ref}/requests/{request_id}", dependencies=[changes])
async def decide_request(ref: str, request_id: int, request: Request, body: dict = Depends(json_object),
                         user: dict = Depends(current_user)):
    """Decide a request: allow it until the day or month ends, change the limit for good, or decline. Only a limit
    changes: no credits move. The role is checked again on the server; two decisions at once decide it once. Audited;
    the person sees their new limit at once."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref, "admin")
    done = await offload(limit_requests.decide, state.db, state.credits, org, user, request_id, body.get("choice"),
                         body.get("amount"), body.get("limit"))
    req = done["request"]
    if done["period"] in limit_requests.SCOPES:   # a module's or project's credit limit (Task 14)
        words = ("declined" if req["decision"] == "decline" else "changed the credit limit of {}: {} → {}".format(
            done["name"], module_limits.words(done["before"]), module_limits.words(done["after"])))
        await offload(audit.record, request, user, "Decided a request for a higher limit", org["ref"],
                      "request {} of user {}: {}".format(request_id, done["user_id"], words))
        if req["decision"] != "decline":
            await offload(audit.record, request, user, "Set a project's credit limit" if done["period"] == "project"
                          else "Set a module's credit limit", "project {}".format(done["project_id"]),
                          "{}: {} → {}".format(done["name"], module_limits.words(done["before"]), module_limits.words(done["after"])))
            await offload(tell_limits, state, done["top_id"], org["id"])
        state.notify(done["user_id"])
        await offload(_tell_request, state, org, done["user_id"], done["role"], True)
        return {"request": req, "waiting": await offload(limit_requests.for_deciding, state.db, state.credits, org, user)}
    words = {"allow": "allowed {} more until {}".format(units.credits_text(req["granted"] or 0), "midnight" if done["period"] == "day" else "the 1st"),
             "for_good": "changed the {} limit for good: {} → {}".format(limit_requests.WORDS[done["period"]], module_limits.words(done["before"]),
                                                                              module_limits.words(done["after"])),
             "decline": "declined"}[req["decision"]]
    await offload(audit.record, request, user, "Decided a request for a higher limit", org["ref"],
                  "request {} of user {}: {}".format(request_id, done["user_id"], words))
    state.notify(done["user_id"])   # their open pages: what is left of their limits now
    await offload(_tell_request, state, org, done["user_id"], done["role"])
    return {"request": req, "waiting": await offload(limit_requests.for_deciding, state.db, state.credits, org, user)}


@router.get("/credit-plans")
async def credit_plans_on_offer(request: Request, user: dict = Depends(current_user)):
    """The plans on the Plan and credits page: nothing can be bought here (no payment, order or request)."""
    return {"plans": await offload(credit_plans.active, request.app.state.db)}


@router.get("/orgs/{ref}/usage")
async def org_usage_page(ref: str, request: Request, user: dict = Depends(current_user)):
    """Used today, this month and between two dates (?from=2026-12-01&to=2026-12-31), by person, project and model: the
    Owner and Admins see everyone's, a Member their own."""
    state = request.app.state
    org = await offload(orgs.require, state.db, user, ref)
    query = request.query_params
    return await offload(org_usage.usage, state, org, user, query.get("from") or None, query.get("to") or None)


# ---------------------------------------------------------------- a credit limit for each module (Task 14)


@router.get("/projects/{project_id}/credit-limits")
async def credit_limits(project_id: int, request: Request, user: dict = Depends(current_user)):
    """The limits of a project, its own canvas and every module, and what each used over all time. For anyone who can
    make things there; a guest (not in the organization) and a viewer see none (403)."""
    found = await offload(module_limits.overview, request.app.state.db, user, project_id)
    if found is None:
        raise HTTPException(403, module_limits.NOT_SEEN)
    return found


def tell_limits(state, top_id, org_id):
    """The people who see a project's limits (module_limits.told: in the organization, able to make things there): its
    limits changed. Their open pages read them again."""
    for person in module_limits.told(state.db, top_id, org_id):
        state.say(person, {"limits_changed": top_id})


@router.put("/projects/{project_id}/credit-limits", dependencies=[changes])
async def set_credit_limits(project_id: int, request: Request, body: dict = Depends(json_object), user: dict = Depends(current_user)):
    """Set credit limits: {"modules": [ids] or "all", "limit": n or null} (the project's own canvas by the project's id),
    {"project": n or null} (the whole project), {"new_modules": n or null} (each new module starts with it). All or
    nothing. Only the organization's Owner and Admins (checked again inside the change). Every change is in the audit
    log (who, which module, old and new); the organization's open pages read the limits again at once. Lowering one
    below its use is allowed: new work stops there, work already running finishes."""
    state = request.app.state
    top, changed = await offload(module_limits.set_limits, state.db, user, project_id, body)
    what = {"module": "Set a module's credit limit", "project": "Set a project's credit limit",
            "new_modules": "Set the credit limit for new modules"}
    for kind, target, name, before, after in changed:
        await offload(audit.record, request, user, what[kind], "project {}".format(target),
                      "{}: {} → {}".format(name, module_limits.words(before), module_limits.words(after)))
    if changed:
        await offload(tell_limits, state, top["id"], top["org_id"])
    return await offload(module_limits.overview, state.db, user, project_id)
