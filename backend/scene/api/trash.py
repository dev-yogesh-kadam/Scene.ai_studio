"""Recently deleted (Task 55A, trash.py): what a person deleted, to restore or delete now, in the Library (items) and on
All projects (projects and modules). Each person sees and acts on only what they may restore (whoever may delete a
thing); anything else gets the same 404 as something that isn't there. The console (admin_router) lists and restores
everything, for a Studio admin."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from .. import audit, sharing, trash
from ..db import as_everyone, offload
from .deps import admin_user, current_user

router = APIRouter(prefix="/api/trash", tags=["trash"])
admin_router = APIRouter(prefix="/api/admin/trash", tags=["admin"])


def _tell(state, project_id, user_id):
    """The open pages of everyone in the project (or of the maker, in none) see the library change."""
    people = sharing.people_of(state.db, project_id) if project_id else []
    for person in people or [user_id]:
        state.notify(person, library_changed=True)


def _tell_restored(state, item):
    """Task 47: an item back from Recently deleted, told as made: each page fetches it (and only it)."""
    from .library import tell_items
    tell_items(state, item.get("project_id"), {"what": "made", "ids": [item["id"]]}, item["user_id"])


@router.get("")
async def listing(request: Request, user: dict = Depends(current_user)):
    """{"items": [...], "projects": [...], "days": 30}: what this person may restore, newest first. An item: name, kind,
    where it was, who deleted it, days left, whether its project is deleted too (then it comes back with the project).
    A project or module: name, where (a module's project, a project's organization), items, who, days left."""
    state = request.app.state
    if user.get("viewing"):   # an admin's read-only view shows nothing to restore
        return {"items": [], "projects": [], "days": trash.days(state)}
    return {"items": await offload(trash.items_of, state, user), "projects": await offload(trash.projects_of, state, user),
            "days": trash.days(state)}


@router.post("/items/{item_id}/restore")
async def restore_item(item_id: int, request: Request, user: dict = Depends(current_user)):
    state = request.app.state
    item = await offload(trash.restore_item, state, item_id, user)
    await offload(_tell_restored, state, dict(item, id=item_id))
    return {"ok": True, "id": item_id, "project_id": item.get("project_id")}


@router.delete("/items/{item_id}")
async def purge_item(item_id: int, request: Request, user: dict = Depends(current_user)):
    """Delete now: the item goes for good."""
    await offload(trash.purge_item, request.app.state, item_id, user)
    return {"ok": True}


@router.get("/items/{item_id}/poster")
async def item_poster(item_id: int, request: Request, user: dict = Depends(current_user)):
    """The picture of a deleted item's row (its poster, or a picture itself), for whoever may restore it. The item's
    file itself is never served from the bin."""
    path = await offload(trash.poster_of, request.app.state, item_id, user)
    if path is None or not path.is_file():
        raise HTTPException(404, "No picture.")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@router.post("/projects/{project_id}/restore")
async def restore_project(project_id: int, request: Request, user: dict = Depends(current_user)):
    state = request.app.state
    row = await offload(trash.restore_project, state, project_id, user)
    await offload(_tell, state, project_id, user["id"])
    return {"ok": True, "id": project_id, "ref": row["ref"], "parent_id": row["parent_id"]}


def _deleted_project(state, user, project_id):
    with as_everyone():
        row = state.db.one("SELECT * FROM projects WHERE id = ?", (project_id,))
    if row is None or not row["deleted"] or not trash.may_restore_project(state.db, user["id"], row):
        raise HTTPException(404, "Nothing to delete: it is not in Recently deleted.")
    return row


@router.delete("/projects/{project_id}")
async def purge_project(project_id: int, request: Request, user: dict = Depends(current_user)):
    """Delete now: the project or module and everything in it go for good, as deleting did before Task 55."""
    state = request.app.state
    await offload(_deleted_project, state, user, project_id)
    removed = await trash.purge_project(state, project_id)
    return {"ok": True, "items_deleted": removed}


@router.get("/projects/{project_id}/cover")
async def project_cover(project_id: int, request: Request, user: dict = Depends(current_user)):
    """The picture of a deleted project's row: the poster of its newest picture or video."""
    from .library import poster_response
    state = request.app.state
    await offload(_deleted_project, state, user, project_id)
    with as_everyone():
        row = await state.db.aone(
            "SELECT user_id, filename FROM generations WHERE (project_id = ? OR project_id IN (SELECT id FROM projects WHERE parent_id = ?)) "
            "AND run = '' AND kind IN ('image', 'video') ORDER BY created DESC LIMIT 1", (project_id, project_id))
    if row is None:
        raise HTTPException(404, "No picture.")
    return await poster_response(request, await offload(lambda: state.outputs.folder(row["user_id"]) / row["filename"]))


# ---------------------------------------------------------------- the console: a Studio admin restores anything

@admin_router.get("")
async def admin_listing(request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    return {"items": await offload(trash.items_of, state), "projects": await offload(trash.projects_of, state),
            "days": trash.days(state)}


@admin_router.post("/items/{item_id}/restore")
async def admin_restore_item(item_id: int, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    item = await offload(trash.restore_item, state, item_id)
    await offload(_tell, state, item.get("project_id"), item["user_id"])
    await offload(audit.record, request, user, "Restored a deleted item", "item {}".format(item_id), item.get("name") or "")
    return {"ok": True}


@admin_router.post("/projects/{project_id}/restore")
async def admin_restore_project(project_id: int, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    row = await offload(trash.restore_project, state, project_id)
    await offload(_tell, state, project_id, row["user_id"])
    await offload(audit.record, request, user, "Restored a deleted project" if not row["parent_id"] else "Restored a deleted module",
                  "project {}".format(project_id), row["name"])
    return {"ok": True}
