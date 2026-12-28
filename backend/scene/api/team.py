"""The studio's Studio accounts page (/settings/team, called Manage team before organizations), for admins: who is in the
team, invites, and a few changes to a person (sign out everywhere, turn off or on). Nobody has credits of their own any
more (Task 5): credits and limits belong to organizations, and only a Studio admin adds credits, to an organization, in
the admin console. What a person shows here is only their own old credits and what they used of them (events of no
organization). On the public address, so:

- every route checks for an admin on the server, and answers anyone else as if it did not exist (404);
- every change also needs the admin's own two-step sign-in to be on (else the page is read only);
- rows of other people are read only after that check, for the narrow query (as_everyone);
- an admin can't turn themselves off or change another admin here; making admins, passwords, two-step and deleting
  accounts stay in the admin console (api/admin.py, never exposed here). The changes share its helpers (people.py).
- no organization tools are here: an organization is run from its own settings (api/orgs.py), where a Studio admin has
  only the role they have in it. Its invites are Studio invites only (invites.org_id empty).
"""


from fastapi import APIRouter, Depends, HTTPException, Request

from .. import audit, invites, people, sharing, staff
from ..db import as_everyone, offload
from .deps import current_user, limited

router = APIRouter(prefix="/api/team", tags=["team"])

PAGE = 50
# A person's own use: charges less refunds of their old credits, never an organization's (org_id empty)
SPENT = "c.reason IN ('generation', 'refund', 'agent') AND c.org_id IS NULL"


def team_admin(user: dict = Depends(current_user)):
    """An admin of the studio (not a staff role), or the route doesn't exist."""
    if user.get("role") != "admin":
        raise HTTPException(404, "Not Found")
    return user


def changer(user: dict = Depends(team_admin)):
    """An admin who may change things here: their own two-step sign-in is on."""
    if not user.get("mfa_enabled"):
        raise HTTPException(403, "Turn on two-step sign-in in Settings to change things here.")
    return user


changes = limited("team-change", 60, 600)


def _month_start(db):
    """SQL for the start of this calendar month in the studio's time zone."""
    return "(date_trunc('month', now() AT TIME ZONE '{0}') AT TIME ZONE '{0}')".format(db.time_zone)


def _day_start(db):
    """SQL for the start of today in the studio's time zone."""
    return "(date_trunc('day', now() AT TIME ZONE '{0}') AT TIME ZONE '{0}')".format(db.time_zone)


def _members(db, q, offset):
    """One page of the team in one query: their own old credits, what they used of them today and this calendar month
    (in the studio's time zone; never an organization's credits), last sign-in, two-step."""
    where, params = "", []
    if q:
        like = "%{}%".format(q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_"))
        where = "WHERE (LOWER(u.name) LIKE ? ESCAPE '\\' OR LOWER(u.email) LIKE ? ESCAPE '\\') "
        params += [like, like]
    sql = ("SELECT u.id, u.name, u.email, u.role, u.credits, u.mfa_enabled, u.disabled, u.created, "
           "(SELECT MAX(s.created) FROM sessions s WHERE s.user_id = u.id AND s.console = 0) AS last_sign_in, "
           "GREATEST(0, -COALESCE(SUM(c.amount) FILTER (WHERE c.created >= " + _day_start(db) + "), 0)) AS used_day, "
           "GREATEST(0, -COALESCE(SUM(c.amount) FILTER (WHERE c.created >= " + _month_start(db) + "), 0)) AS used_month "
           "FROM users u LEFT JOIN credit_events c ON c.user_id = u.id AND " + SPENT + " " + where +
           "GROUP BY u.id ORDER BY LOWER(u.name), u.id LIMIT ? OFFSET ?")
    with as_everyone():
        rows = db.all(sql, (*params, PAGE + 1, offset))
    for row in rows:
        row["role_label"] = "Member" if row["role"] == "user" else staff.label(row["role"]) or row["role"]
    return rows[:PAGE], (offset + PAGE if len(rows) > PAGE else None)


def _summary(db, credits_api):
    with as_everyone():
        counts = db.one("SELECT COUNT(*) FILTER (WHERE disabled = 0) AS members, COUNT(*) AS accounts FROM users")
        used = db.one("SELECT COALESCE(SUM(per.used), 0) AS n FROM (SELECT GREATEST(0, -SUM(c.amount)) AS used FROM credit_events c "
                      "WHERE " + SPENT + " AND c.created >= " + _month_start(db) + " GROUP BY c.user_id) per")
        open_count = db.one("SELECT COUNT(*) AS n FROM invites WHERE org_id IS NULL AND used_at IS NULL AND revoked_at IS NULL")["n"]
    return {"members": counts["members"], "accounts": counts["accounts"], "open_invites": open_count, "used_month": used["n"]}


@router.get("")
async def team(request: Request, q: str = "", offset: int = 0, user: dict = Depends(team_admin)):
    state = request.app.state
    members, next_offset = await offload(_members, state.db, q.strip().lower()[:80], max(0, offset))
    return {"summary": await offload(_summary, state.db, state.credits), "members": members, "next_offset": next_offset,
            "invites": await offload(invites.open_invites, state.db), "may_change": bool(user.get("mfa_enabled")),
            "me": user["id"], "days": invites.DAYS}


@router.get("/projects")
async def my_projects(request: Request, user: dict = Depends(team_admin)):
    """The projects this admin may invite people to with a Studio invite: older ones (an organization's project is
    reached through its organization's invites), theirs and those they manage."""
    db = request.app.state.db
    with as_everyone():
        rows = await db.aall("SELECT p.id, p.name, CASE WHEN p.user_id = ? THEN 'owner' ELSE m.role END AS role FROM projects p "
                      "LEFT JOIN project_members m ON m.project_id = p.id AND m.user_id = ? "
                      "WHERE p.parent_id IS NULL AND p.org_id IS NULL AND (p.user_id = ? OR m.role = 'manager') ORDER BY LOWER(p.name)",
                      (user["id"], user["id"], user["id"]))
    return {"projects": rows}


@router.post("/invites", dependencies=[changes])
async def make_invites(body: dict, request: Request, user: dict = Depends(changer)):
    """Invites for one or more emails, optionally to a project with a role. Each link is in the answer once: only its
    token's hash is kept. An invite gives no credits and no limit (Task 5): "credits" or "daily_cap" in the body are
    ignored."""
    state = request.app.state
    emails = [str(e).strip().lower() for e in (body.get("emails") or []) if str(e).strip()]
    if not emails or len(emails) > invites.MOST_AT_ONCE:
        raise HTTPException(400, "Invite between 1 and {} people at a time.".format(invites.MOST_AT_ONCE))
    projects = [{"project_id": body["project_id"], "role": body.get("role") or "viewer"}] if body.get("project_id") else []
    made = []
    for email in dict.fromkeys(emails):
        token, invite_id, renewed = await offload(invites.create, state.db, user, email, projects)
        await offload(audit.record, request, user, "Renewed an invite" if renewed else "Made an invite", email,
                      "a project" if projects else "no project")
        made.append({"id": invite_id, "email": email, "token": token, "renewed": renewed})
    return {"invites": made, "days": invites.DAYS}


@router.post("/invites/{invite_id}/renew", dependencies=[changes])
async def renew_invite(invite_id: int, request: Request, user: dict = Depends(changer)):
    token, email = await offload(invites.renew, request.app.state.db, invite_id)
    await offload(audit.record, request, user, "Renewed an invite", email, "new link")
    return {"id": invite_id, "email": email, "token": token, "days": invites.DAYS}


@router.delete("/invites/{invite_id}", dependencies=[changes])
async def revoke_invite(invite_id: int, request: Request, user: dict = Depends(changer)):
    email = await offload(invites.revoke, request.app.state.db, invite_id)
    await offload(audit.record, request, user, "Revoked an invite", email)
    return {"ok": True}


def _target(db, me, user_id):
    """A member of the team that this admin may change here: not themselves, not another admin."""
    with as_everyone():
        row = db.one("SELECT id, email, role, disabled FROM users WHERE id = ?", (user_id,))
    if row is None:
        raise HTTPException(404, "No such person.")
    if row["id"] == me["id"]:
        raise HTTPException(400, "You can't change your own account here.")
    if row["role"] == "admin":
        raise HTTPException(403, "Another admin's account is changed in the admin console.")
    return row


@router.get("/members/{user_id}/projects")
async def member_projects(user_id: int, request: Request, user: dict = Depends(team_admin)):
    """A person's projects and their role in each: theirs (owner) and those shared with them."""
    db = request.app.state.db
    with as_everyone():
        rows = await db.aall("SELECT p.id, p.name, 'owner' AS role FROM projects p WHERE p.user_id = ? AND p.parent_id IS NULL "
                      "UNION ALL SELECT p.id, p.name, m.role FROM project_members m JOIN projects p ON p.id = m.project_id "
                      "WHERE m.user_id = ? ORDER BY name", (user_id, user_id))
    return {"projects": rows, "labels": sharing.LABELS}


@router.post("/members/{user_id}/sign-out", dependencies=[changes])
async def sign_out(user_id: int, request: Request, user: dict = Depends(changer)):
    state = request.app.state
    target = await offload(_target, state.db, user, user_id)
    with as_everyone():
        ended = await offload(people.sign_out_everywhere, state, user_id)
    await offload(audit.record, request, user, "Signed a user out", target["email"], "everywhere (Manage team)")
    return {"ended": ended}


@router.put("/members/{user_id}/disabled", dependencies=[changes])
async def set_disabled(user_id: int, body: dict, request: Request, user: dict = Depends(changer)):
    """Turn an account off (signed out everywhere and its live connections closed at once) or on again."""
    state = request.app.state
    target = await offload(_target, state.db, user, user_id)
    off = bool(body.get("disabled"))
    with as_everyone():
        await offload(people.set_disabled, state, user_id, off)
    await offload(audit.record, request, user, "Disabled account" if off else "Enabled account", target["email"], "Manage team")
    return {"disabled": off}
