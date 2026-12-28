"""Requests for access to a project (access.py): asked from a link's "Access required" page, seen and decided by the
project's owner and managers in its share dialog."""

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import access, audit, sharing
from ..db import offload
from .deps import current_user, limited

router = APIRouter(prefix="/api", tags=["access"])

# The one answer to every request for access, whatever the link names: it never says whether the link is real.
SENT = {"sent": True}


def _tell_managers(state, project_id):
    """The project's owner and managers: its waiting requests changed (the Share button's count, the dialog's list)."""
    for person in sharing.managers_of(state.db, project_id):   # its organization's Owner and Admins too
        state.say(person, {"access_requests": project_id})


@router.post("/access-requests", dependencies=[limited("access-request", 20, 3600)])
async def ask_for_access(body: dict, request: Request, user: dict = Depends(current_user)):
    """Ask for access to the project a link names ({"ref", "project", "note"}), or to watch one video ({"item": its
    public id, "note"}, from its /v page). Counted against the limit before the link is looked at, so a made-up link
    counts too; the same answer, always."""
    state = request.app.state
    if body.get("item"):
        stored = await offload(access.ask_item, state.db, user, str(body.get("item") or ""), str(body.get("note") or ""))
    else:
        stored = await offload(access.ask, state.db, user, str(body.get("ref") or ""), str(body.get("project") or ""),
                               str(body.get("note") or ""))
    if stored:
        await offload(_tell_managers, state, stored)
    return SENT


@router.get("/projects/{project_id}/access-requests")
async def list_requests(project_id: int, request: Request, user: dict = Depends(current_user)):
    """A project's waiting requests, for its owner and managers only."""
    db = request.app.state.db
    here = await offload(sharing.require, db, user, project_id, "manager")
    return {"requests": await offload(access.waiting, db, here["top_id"]), "role": here["role"]}


@router.post("/projects/{project_id}/access-requests/{request_id}", dependencies=[limited("access-decide", 120, 3600)])
async def decide_request(project_id: int, request_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """Approve ({"decision": "approve", "role"}) or decline ({"decision": "decline"}) a waiting request. A request to
    watch one video takes "to": "item" (this video only, the default) or "project" (the whole project as Viewer)."""
    state = request.app.state
    decision = str(body.get("decision") or "")
    if decision not in ("approve", "decline"):
        raise HTTPException(400, "Approve or decline.")
    here = await offload(sharing.require, state.db, user, project_id, "manager")
    approve = decision == "approve"
    role = str(body.get("role") or "viewer")
    to = str(body.get("to") or "item")
    row, added, given = await offload(access.decide, state.db, here, user, request_id, approve, role, to)
    if approve and given == "item":
        said = "{}: this video only (item {})".format(row["email"], row["item_id"])
    elif not approve and row["item_id"]:
        said = "{}: a request to watch item {}".format(row["email"], row["item_id"])
    else:
        said = "{}{}".format(row["email"], " as " + ("viewer" if row["item_id"] else role) if added else "")
    await offload(audit.record, request, user, "Approved an access request" if approve else "Declined an access request",
                  "project {}".format(here["top_id"]), said)
    if approve:
        state.notify(row["user_id"], library_changed=True)   # their Access required page opens the canvas or the video
    await offload(_tell_managers, state, here["top_id"])
    return {"requests": await offload(access.waiting, state.db, here["top_id"]),
            "members": await offload(sharing.members, state.db, here["top_id"]), "added": added}
