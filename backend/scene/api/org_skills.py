"""Organization skills (Task 37D, org_skills.py): a user shares their own skill with an organization, its Owner or a
Manager (or the Studio admin) approves it, and its members use it as /org-<name> in that organization's projects.

GET    /api/skills/org                               the Skills page's part: my organizations' skills, what waits for me, my shares
POST   /api/skills/mine/{row}/share       {"org"}    share my skill (Creator and up; an Owner's or a Manager's is approved at once)
POST   /api/skills/mine/{row}/unshare     {"org"}    take it back (waiting or approved): members can't use it from now on
POST   /api/orgs/{ref}/skills/{share}/approve  {"revision"}          Owner, Manager, Studio admin
POST   /api/orgs/{ref}/skills/{share}/decline  {"note", "revision"}  Owner, Manager, Studio admin
DELETE /api/orgs/{ref}/skills/{share}                                Owner, Manager, Studio admin: take it out

Every role is checked here (orgs.require), whatever the page shows: someone not in the organization is told there is
no such organization, a Viewer can't share (orgs.VIEW_ONLY), a Creator can't approve. Another user's skill answers as
no skill at all. An admin viewing as a user can only read (current_user refuses the rest).
"""

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import audit, org_skills, orgs
from ..db import offload
from .deps import current_user, json_object, limited, refuse_over

router = APIRouter(prefix="/api")


@router.get("/skills/org")
async def org_skills_page(request: Request, user: dict = Depends(current_user)):
    found = await offload(org_skills.page, request.app.state.db, user["id"])
    if user.get("viewing"):   # names only, as for the person's own skills
        for org in found["orgs"]:
            for skill in org["skills"] + org.get("waiting", []):
                skill.pop("text", None)
    return found


def _org(request, user, body, need):
    ref = body.get("org")
    if not isinstance(ref, str) or not ref:
        raise HTTPException(400, "Choose the organization.")
    return orgs.require(request.app.state.db, user, ref, need)


@router.post("/skills/mine/{row_id}/share", dependencies=[limited("skill_share", 60, 3600)])
async def share_skill(row_id: int, request: Request, user: dict = Depends(current_user)):
    body = await json_object(request)
    org = await offload(_org, request, user, body, "member")
    try:
        found = await offload(org_skills.share, request.app.state.db, user["id"], row_id, org)
    except LookupError:
        raise HTTPException(404, "No such skill.")
    except org_skills.ShareError as error:
        # a refused share is kept in the audit log and counted: REFUSED_MOST in an hour, then 429 (the words never
        # say which line or which Studio skill it matched)
        await offload(audit.record, request, user, "Refused a skill share", org["ref"], "skill {}".format(row_id))
        await refuse_over(request, "skill_share_refused", user["id"])
        raise HTTPException(400, str(error))
    except org_skills.Conflict as error:
        raise HTTPException(409, str(error))
    await offload(audit.record, request, user, "Shared a skill with an organization", org["ref"], "skill {} ({})".format(row_id, found["state"]))
    return {"share": found}


@router.post("/skills/mine/{row_id}/unshare")
async def unshare_skill(row_id: int, request: Request, user: dict = Depends(current_user)):
    body = await json_object(request)
    org = await offload(_org, request, user, body, "viewer")   # a sharer who became a Viewer may still take theirs back
    if not await offload(org_skills.withdraw, request.app.state.db, user["id"], row_id, org["id"]):
        raise HTTPException(404, "This skill isn't shared there.")
    await offload(audit.record, request, user, "Took a skill back from an organization", org["ref"], "skill {}".format(row_id))
    return {"ok": True}


def _approver(request, user, ref):
    return orgs.require(request.app.state.db, user, ref, "manager")


@router.post("/orgs/{ref}/skills/{share_id}/approve")
async def approve_skill(ref: str, share_id: int, request: Request, user: dict = Depends(current_user)):
    body = await json_object(request)
    org = await offload(_approver, request, user, ref)
    try:
        found = await offload(org_skills.approve, request.app.state.db, org["id"], share_id, body.get("revision"), user["id"])
    except LookupError:
        raise HTTPException(404, "No such skill here.")
    except org_skills.ShareError as error:
        raise HTTPException(400, str(error))
    except org_skills.Conflict as error:
        raise HTTPException(409, str(error))
    await offload(audit.record, request, user, "Approved an organization skill", org["ref"], "share {} revision {}".format(share_id, body.get("revision")))
    return {"skill": found}


@router.post("/orgs/{ref}/skills/{share_id}/decline")
async def decline_skill(ref: str, share_id: int, request: Request, user: dict = Depends(current_user)):
    body = await json_object(request)
    org = await offload(_approver, request, user, ref)
    try:
        await offload(org_skills.decline, request.app.state.db, org["id"], share_id, body.get("note"), body.get("revision"), user["id"])
    except LookupError:
        raise HTTPException(404, "No such skill here.")
    except org_skills.ShareError as error:
        raise HTTPException(400, str(error))
    except org_skills.Conflict as error:
        raise HTTPException(409, str(error))
    await offload(audit.record, request, user, "Declined an organization skill", org["ref"], "share {}".format(share_id))
    return {"ok": True}


@router.delete("/orgs/{ref}/skills/{share_id}")
async def remove_skill(ref: str, share_id: int, request: Request, user: dict = Depends(current_user)):
    org = await offload(_approver, request, user, ref)
    if not await offload(org_skills.remove, request.app.state.db, org["id"], share_id):
        raise HTTPException(404, "No such skill here.")
    await offload(audit.record, request, user, "Removed an organization skill", org["ref"], "share {}".format(share_id))
    return {"ok": True}
