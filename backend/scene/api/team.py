"""Studio invite links, in the admin console's Users section (Task 35 fix 17). They were on Studio's "Studio accounts"
page (/settings/team), which is gone from Studio: the console's Users is the place for accounts. What only that page had
moved here: making Studio invite links (an account made with the link even while sign-up is closed), New link and
Revoke. Two-step sign-in and the last sign-in are columns of the console's Users list (api/admin.list_users). Signing a
person out and turning an account off were the console's already.

- The console's routes only (main.create_console), never on Studio's public port.
- The area "team" is ADMIN_ONLY (staff.py): a Studio admin only, never another staff role (none had it before either:
  the old page answered only users.role "admin").
- Every change also needs the admin's own two-step sign-in, as on the old page.
- No organization tools are here: an organization's invites are made in its own Manage team (api/orgs.py). These are
  Studio invites only (invites.org_id empty), optionally to an older project of the admin's.
"""


from fastapi import APIRouter, Depends, HTTPException, Request

from .. import audit, invites
from ..db import as_everyone, offload
from .deps import _refuse, admin_user

router = APIRouter(prefix="/api/admin/team", tags=["team"])


def team_admin(user: dict = Depends(admin_user)):
    """A Studio admin signed in to the console (staff.may already refuses every other role this area)."""
    if user.get("role") != "admin":
        raise HTTPException(403, "Only a Studio admin makes Studio invites.")
    return user


async def changer(request: Request, user: dict = Depends(team_admin)):
    """An admin who may change things here: their own two-step sign-in is on. At most 60 changes in 10 minutes (counted
    by the console's user: deps.limited counts Studio's sign-in, which the console's requests don't carry)."""
    if not user.get("mfa_enabled"):
        raise HTTPException(403, "Turn on two-step sign-in in Studio's Settings to make or change Studio invites.")
    await _refuse(request, "team-change|{}".format(user["id"]), 60, 600)
    return user


@router.get("/invites")
async def open_invites(request: Request, user: dict = Depends(team_admin)):
    """The open Studio invites, how many days a link works, whether this admin may change them (two-step on), and
    Studio's own address for the links (the console's is never one people can open)."""
    state = request.app.state
    studio = state.settings.public_url.strip().rstrip("/") or "http://localhost:{}".format(state.settings.port)
    return {"invites": await offload(invites.open_invites, state.db), "days": invites.DAYS,
            "may_change": bool(user.get("mfa_enabled")), "studio_url": studio}


@router.get("/projects")
async def my_projects(request: Request, user: dict = Depends(team_admin)):
    """The projects this admin may invite people to with a Studio invite: older ones (an organization's project is
    reached through its organization's invites), theirs and those they manage."""
    db = request.app.state.db
    with as_everyone():
        rows = await db.aall("SELECT p.id, p.name, CASE WHEN p.user_id = ? THEN 'owner' ELSE m.role END AS role FROM projects p "
                             "LEFT JOIN project_members m ON m.project_id = p.id AND m.user_id = ? "
                             "WHERE p.parent_id IS NULL AND p.org_id IS NULL AND p.deleted IS NULL AND (p.user_id = ? OR m.role = 'manager') "
                             "ORDER BY LOWER(p.name)",
                             (user["id"], user["id"], user["id"]))
    return {"projects": rows}


@router.post("/invites")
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


@router.post("/invites/{invite_id}/renew")
async def renew_invite(invite_id: int, request: Request, user: dict = Depends(changer)):
    token, email = await offload(invites.renew, request.app.state.db, invite_id)
    await offload(audit.record, request, user, "Renewed an invite", email, "new link")
    return {"id": invite_id, "email": email, "token": token, "days": invites.DAYS}


@router.delete("/invites/{invite_id}")
async def revoke_invite(invite_id: int, request: Request, user: dict = Depends(changer)):
    email = await offload(invites.revoke, request.app.state.db, invite_id)
    await offload(audit.record, request, user, "Revoked an invite", email)
    return {"ok": True}
