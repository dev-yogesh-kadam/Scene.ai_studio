"""The join page's routes (invites.py): look at an invite, join with it (a new account), or accept it (an account that is
there). The token comes in a POST body, never in an address, and is never written to the audit log or an error."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import audit, invites, orgs
from ..db import offload
from .auth import invite_fits, new_hash, password_problem, shown, signup_open, start_session
from .deps import current_user, limited

router = APIRouter(prefix="/api/invites", tags=["invites"])


def _token(body):
    return str((body or {}).get("token") or "").strip()


@router.post("/look", dependencies=[limited("invite-look", 30, 300, by="address")])
async def look(body: dict, request: Request):
    """What the join page shows: whose invite, for which email and projects, and whether that email has an account."""
    return await offload(invites.look, request.app.state.db, _token(body))


@router.post("/join", dependencies=[limited("invite-join", 10, 300, by="address")])
async def join(body: dict, request: Request, response: Response):
    """Make the invited account: a Member with the invite's email (nothing in the request changes either) and its
    projects. No invite gives credits or a limit (Task 5; an older one that carries credits adds none). A Studio invite
    works with sign-up open or closed; an organization's only while it is open. Neither is counted in the day's sign-ups from
    this address (a team often shares one)."""
    state = request.app.state
    name = str(body.get("name", "")).strip()[:80]
    password = str(body.get("password", ""))
    if password_problem(password):
        raise HTTPException(400, password_problem(password))
    hashed = await new_hash(password)   # before the transaction: a strong hash takes a moment
    # An organization's invite makes an account only as an ordinary sign-up could: sign-up open, and the Studio's
    # sign-up code given when it asks for one (auth.invite_fits). A Studio invite works either way, as before.
    open_now = await offload(signup_open, state) and invite_fits(state, body)
    user_id, added, skipped, row = await offload(invites.join, state.db, state.credits, _token(body), name, hashed, open_now)
    await offload(start_session, request, response, user_id)
    user = await state.db.aone("SELECT id, email, name, role, credits FROM users WHERE id = ?", (user_id,))
    await offload(audit.record, request, user, "Joined from an invite", user["email"],
                  "invite {}; {}".format(row["id"], ", ".join("{} as {}".format(a["name"], a["role"]) for a in added) or "no projects"))
    await offload(_tell_org, state, row)
    return dict(shown(state, user), added=added, skipped=skipped, organization=await offload(_joined_org, state, row))


def _joined_org(state, row):
    """The organization an invite put the person in ({"ref", "name"}), for the page to switch to, or None."""
    org = orgs.by_id(state.db, row.get("org_id")) if row.get("org_id") else None
    return {"ref": org["ref"], "name": org["name"]} if org else None


def _tell_org(state, row):
    if row.get("org_id"):
        org = orgs.by_id(state.db, row["org_id"])
        for person in orgs.user_ids(state.db, row["org_id"]) if org else []:
            state.say(person, {"org_changed": org["ref"]})


@router.post("/accept", dependencies=[limited("invite-join", 10, 300, by="address")])
async def accept(body: dict, request: Request, user: dict = Depends(current_user)):
    """The invite's projects and roles for an account that is there already (signed in with the invite's email)."""
    state = request.app.state
    added, skipped, row = await offload(invites.accept, state.db, _token(body), user)
    if added or row.get("org_id"):
        state.notify(user["id"], library_changed=True)   # the projects appear in their list
    await offload(_tell_org, state, row)
    await offload(audit.record, request, user, "Accepted an invite", user["email"],
                  "invite {}; {}".format(row["id"], ", ".join("{} as {}".format(a["name"], a["role"]) for a in added) or "no projects"))
    return {"added": added, "skipped": skipped, "organization": await offload(_joined_org, state, row)}
