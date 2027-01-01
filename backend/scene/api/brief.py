"""Task 51: the brief card's routes (scene/brief.py keeps the brief).

GET /api/brief/{project_id}    the brief one module (or a project's main canvas) works to, for anyone in the project
PUT /api/brief/{project_id}    {"scope": "project" | "module", "fields": {...}, "version": <versions[scope] as read>}:
                               creators and above; a brief saved since it was read answers 409 with the newer one
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from .. import brief
from ..db import offload
from .deps import current_user, json_object, limited, project_ref

router = APIRouter(prefix="/api", tags=["brief"])


@router.get("/brief/{project_id}")
async def read_brief(project_id: int, request: Request, user: dict = Depends(current_user)):
    try:
        return await offload(brief.view, request.app.state.db, user["id"], project_ref(project_id))
    except brief.BriefError as error:
        raise HTTPException(404, str(error))


@router.put("/brief/{project_id}", dependencies=[limited("brief-save", 60, 600)])
async def save_brief(project_id: int, request: Request, user: dict = Depends(current_user)):
    body = await json_object(request)
    try:
        return await offload(brief.save, request.app.state.db, user["id"], project_ref(project_id), body.get("scope"),
                             body.get("fields"), body.get("version"))
    except brief.Conflict as stale:
        return JSONResponse({"detail": str(stale), "current": stale.current}, status_code=409)
    except PermissionError as error:
        raise HTTPException(403, str(error))
    except brief.BriefError as error:
        raise HTTPException(404 if str(error) == "No such project." else 400, str(error))
