"""The download menu's Export (Task 21 Part 7, exports.py): what a film can be exported as, an export queued as a job in
the edit lane (free, with its steps, cancel and progress), and how it is going. MP4, MOV, WebM and GIF are filed in the
library beside the film (the film op "export", the same the agent uses); PNG frames come as a ZIP for one download, like
an export for Premiere (GET /api/premiere/<token>). Only the film's owner exports it (as for Premiere)."""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import exports, sharing
from ..db import as_everyone, offload
from .deps import current_user, limited

router = APIRouter(prefix="/api", tags=["exports"])
_queueing = asyncio.Lock()   # the check and the queueing of a frames export as one: two quick presses never make two


def _film(request, user, item_id):
    """The film, the person's own and theirs to open (an organization's project they are still let into)."""
    db = request.app.state.db
    row = db.one("SELECT * FROM generations WHERE id = ? AND user_id = ?", (int(item_id), user["id"]))
    if row is None or sharing.item_role(db, user["id"], row) is None:
        raise HTTPException(404, "No such film. Only its owner exports it.")
    if not (request.app.state.outputs.folder(user["id"]) / row["filename"]).is_file():
        raise HTTPException(409, "The film's file is missing.")
    return dict(row, settings=json.loads(row["settings"]), context=json.loads(row["context"]))


@router.get("/library/{item_id}/export", dependencies=[limited("export-plan", 60, 60)])
async def export_choices(item_id: int, request: Request, user: dict = Depends(current_user)):
    """{"ok", "why"?, "formats", "sizes": [{"size", "width", "height", "bigger", "ok", "why"?}], "fps", "own_fps",
    "gif_fps", "see_through", "width", "height", "notes", "job"? (an export of it under way)}."""
    row = await offload(_film, request, user, item_id)
    why = exports.exportable(row)
    if why:
        return {"ok": False, "why": why}
    settings, context = row["settings"], row["context"]
    width = int(settings.get("width") or context.get("width") or 0)
    height = int(settings.get("height") or context.get("height") or 0)
    if settings.get("project_dir") and context.get("width"):
        width, height = int(context["width"]), int(context["height"])
    out = dict(exports.choices_for(width, height, int(settings.get("fps") or 30)), ok=True,
               notes=["A bigger size is rendered again from the page: words and graphics get sharper, a clip inside it "
                      "doesn't.", "MOV and WebM are see-through where the page draws nothing."])
    found = await request.app.state.db.aone(
        "SELECT id, status FROM jobs WHERE user_id = ? AND workflow IN (?, ?) AND settings->>'video' = ? OR user_id = ? AND "
        "workflow = ? AND settings->>'item' = ? ORDER BY created DESC LIMIT 1",
        (user["id"], exports.WORKFLOW, exports.FRAMES, str(int(item_id)), user["id"], exports.FRAMES, str(int(item_id))))
    if found and found["status"] in ("queued", "running"):
        out["job"] = found["id"]
    return out


@router.post("/library/{item_id}/export", dependencies=[limited("export", 12, 60)])
async def export_film(item_id: int, request: Request, body: dict | None = None, user: dict = Depends(current_user)):
    """Queue an export: {"format", "size", "fps"?} -> {"job", "download": true for a ZIP of PNG frames}. Free."""
    from .film import queue as film_queue
    state = request.app.state
    try:
        wanted = exports.choice(body or {})
    except exports.ExportError as error:
        raise HTTPException(400, str(error))
    row = await offload(_film, request, user, item_id)
    why = exports.exportable(row)
    if why:
        raise HTTPException(400, why)
    if wanted["format"] != "frames":
        queued = await offload(film_queue, request, user, dict(wanted, op="export", video=row["id"],
                                                               project_id=row["project_id"] or None))
        return {"job": queued["job"], "download": False}
    async with _queueing:
        with as_everyone():
            waiting = await state.db.aall("SELECT user_id FROM jobs WHERE workflow = ? AND status IN ('queued', 'running')",
                                          (exports.FRAMES,))
        if any(w["user_id"] == user["id"] for w in waiting) or len(waiting) >= 2:
            raise HTTPException(429, "A set of PNG frames is already being prepared. Try again shortly.")
        job_id = await offload(state.jobs.add, user["id"], "PNG frames · " + row["name"][:80], exports.FRAMES,
                               {"item": row["id"], "size": wanted["size"], "fps": wanted["fps"]},
                               "PNG frames, {}{}".format(wanted["size"], ", {} fps".format(wanted["fps"]) if wanted["fps"] else ""),
                               60, 0, None)
    return {"job": job_id, "download": True}


@router.get("/export/job/{job_id}")
async def export_job(job_id: str, request: Request, user: dict = Depends(current_user)):
    """How an export is going: {"status", "step", "steps", "words", "error"?, and once done "item" (its library id) and
    "url", or for PNG frames "url" (one download), "size", "notes", or "expired"}."""
    state = request.app.state
    row = await state.db.aone("SELECT id, status, error, workflow FROM jobs WHERE id = ? AND user_id = ?", (job_id, user["id"]))
    if not row or row["workflow"] not in (exports.WORKFLOW, exports.FRAMES):
        raise HTTPException(404, "No such export.")
    live = state.jobs.live.get(job_id) or {}
    out = {"status": row["status"], "step": live.get("step", 0), "steps": live.get("steps", 0), "words": live.get("node", "")}
    if row["status"] == "failed":
        out["error"] = row["error"]
    if row["status"] != "done":
        return out
    if row["workflow"] == exports.FRAMES:
        done = state.jobs.premiere_done.get(job_id)
        return dict(out, **done) if done else dict(out, expired=True)
    made = await state.db.aone("SELECT id, context FROM generations WHERE job_id = ? AND user_id = ? ORDER BY id LIMIT 1",
                               (job_id, user["id"]))
    if not made:
        return dict(out, expired=True)
    context = json.loads(made["context"])
    return dict(out, item=made["id"], url="/api/library/{}/file?download=true".format(made["id"]), notes=context.get("notes") or [])
