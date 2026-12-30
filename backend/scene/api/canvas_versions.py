"""Earlier versions of a project's canvas (Task 40, Release B): the list in the canvas's "Earlier versions" window, and
putting one back (board_versions.py). Owner, Manager and Creator of the project only, as for saving the canvas: a
Viewer is refused (403), someone outside is told there is no such project (404)."""

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import board_versions
from ..db import offload
from .deps import current_user
from .workspace import _board_owner, _on_canvas, tell_canvas

router = APIRouter(prefix="/api", tags=["workspace"])


async def _canvas_of(request, user, project):
    project_id, owner = await offload(_board_owner, request, user, project, "canvas", "creator")
    if not project_id:
        raise HTTPException(404, "Only a project's canvas keeps earlier versions.")
    return project_id, owner


@router.get("/canvas/versions")
async def versions(request: Request, project: int = 0, user: dict = Depends(current_user)):
    """{"versions": [{"id", "kind" (canvas: the frames' places and shots; canvas-marks: texts, drawings and frames
    moved freely), "at" (when that copy was saved), "by" (who saved it)}]}, the newest first."""
    project_id, owner = await _canvas_of(request, user, project)
    return {"versions": await offload(board_versions.listed, request.app.state.db, owner, project_id)}


@router.post("/canvas/versions/{version_id}/restore")
async def restore(version_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """Put an earlier version back: today's canvas is kept as a version first, the old one is saved as a new version,
    and everyone with the canvas open is told (the usual live message). Returns {"ok", "revs": {kind: rev}}."""
    project_id, owner = await _canvas_of(request, user, body.get("project"))
    db = request.app.state.db
    items, files = await offload(_on_canvas, db, owner, project_id)
    try:
        revs = await offload(board_versions.restore, db, owner, project_id, version_id, user["id"], items, files)
    except board_versions.Gone as gone:
        raise HTTPException(404, str(gone))
    for kind, rev in revs.items():
        await tell_canvas(request, project_id, kind, rev)
    return {"ok": True, "revs": revs}
