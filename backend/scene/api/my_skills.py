"""The skills a user uploads on the Skills page (user_skills.py): theirs alone until an admin publishes one.

POST   /api/skills/mine/preview           a file read as a skill, nothing kept (multipart "file")
POST   /api/skills/mine                   keep it: multipart "file" and the "title", "desc", "slug" left or changed
POST   /api/skills/mine/new               a skill written on the page (New skill): {"title", "desc", "text", "slug"?}
PATCH  /api/skills/mine/{row}             {"title"?, "desc"?, "slug"?, "text"?}
POST   /api/skills/mine/{row}/file        replace its text with a new file (multipart "file")
GET    /api/skills/mine/{row}/download    the skill as a .md file
DELETE /api/skills/mine/{row}
POST   /api/skills/mine/{row}/submit      ask an admin to publish it (at most user_skills.MOST_WAITING waiting)
POST   /api/skills/mine/{row}/withdraw    take the request back
GET    /api/skills/example                a small working skill, as a .md file

Another user's skill answers as one that doesn't exist (404). An admin looking at the studio as a user (view as) can't
upload, change or use one: every route here but the reads is a POST, PATCH or DELETE, which current_user refuses then.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from .. import audit, user_skills
from ..db import offload
from .deps import costly, current_user, json_object, limited

router = APIRouter(prefix="/api/skills")


async def _file(request):
    """(filename, bytes, the form) of a multipart upload of one skill file, refused when too large before it is read."""
    form = await request.form(max_files=1, max_fields=6)
    upload = form.get("file")
    if not hasattr(upload, "filename"):
        raise HTTPException(400, "Choose a skill file: .md, .markdown, .txt, .skill or .zip.")
    most = max(user_skills.PACKAGE_BYTES, user_skills.TEXT_BYTES)
    if (upload.size or 0) > most:
        raise HTTPException(413, "The file is larger than {} MB.".format(most // 1_000_000))
    data = await upload.read(most + 1)
    if len(data) > most:
        raise HTTPException(413, "The file is larger than {} MB.".format(most // 1_000_000))
    return upload.filename or "", data, form


def _read(filename, data):
    try:
        return user_skills.read(filename, data)
    except user_skills.UploadError as error:
        raise HTTPException(400, str(error))


def _preview(parsed):
    return {"slug": parsed["slug"], "command": "/" + "my-" + parsed["slug"], "title": parsed["title"], "desc": parsed["desc"],
            "text": parsed["text"], "source": parsed["source"], "left_out": parsed["left_out"],
            "scripts": user_skills.has_scripts(parsed["left_out"]), "characters": len(parsed["text"])}


def _own(request, user, row_id):
    row = user_skills.one(request.app.state.db, user["id"], row_id)
    if row is None:
        raise HTTPException(404, "No such skill.")
    return row


@router.post("/mine/preview", dependencies=[limited("skill_preview", 60, 3600)])
async def preview_skill(request: Request, user: dict = Depends(current_user)):
    """What a file would be as a skill: its name, command, description, steps and the files left out. Nothing is kept."""
    filename, data, _ = await _file(request)
    return _preview(await offload(_read, filename, data))


@router.post("/mine", dependencies=[costly("skill_upload")])
async def upload_skill(request: Request, user: dict = Depends(current_user)):
    """Keep an uploaded skill, ready to use at once by its owner alone, with the name, description and command left or
    changed in the preview."""
    filename, data, form = await _file(request)
    parsed = await offload(_read, filename, data)
    fields = {k: (str(form.get(k)) if form.get(k) is not None else None) for k in ("title", "desc", "slug")}
    try:
        row = await offload(user_skills.create, request.app.state.db, user["id"], parsed, fields)
    except user_skills.UploadError as error:
        raise HTTPException(400, str(error))
    return {"skill": user_skills.shown(row)}


@router.post("/mine/new", dependencies=[costly("skill_upload")])
async def write_skill(request: Request, user: dict = Depends(current_user)):
    """Keep a skill written on the Skills page (New skill): its name, "Use when" description and steps. Text only,
    the owner's alone, usable at once; a Studio skill's mark or text is refused (user_skills.studio_copy)."""
    body = await json_object(request)
    fields = {k: body.get(k) for k in ("title", "desc", "text", "slug") if isinstance(body.get(k), str)}
    try:
        parsed = user_skills.written(fields)
        row = await offload(user_skills.create, request.app.state.db, user["id"], parsed, {})
    except user_skills.UploadError as error:
        raise HTTPException(400, str(error))
    return {"skill": user_skills.shown(row)}


@router.patch("/mine/{row_id}", dependencies=[limited("skill_edit", 120, 3600)])
async def edit_skill(row_id: int, request: Request, user: dict = Depends(current_user)):
    body = await json_object(request)
    try:
        row, withdrawn = await offload(user_skills.change, request.app.state.db, user["id"], row_id,
                                       {k: body.get(k) for k in ("title", "desc", "slug", "text") if isinstance(body.get(k), str)})
    except LookupError:
        raise HTTPException(404, "No such skill.")
    except user_skills.UploadError as error:
        raise HTTPException(400, str(error))
    return {"skill": user_skills.shown(row), "withdrawn": withdrawn}


@router.post("/mine/{row_id}/file", dependencies=[costly("skill_upload")])
async def replace_skill_file(row_id: int, request: Request, user: dict = Depends(current_user)):
    """Replace a skill's steps with a new file; its name, description and command stay."""
    await offload(_own, request, user, row_id)
    filename, data, _ = await _file(request)
    parsed = await offload(_read, filename, data)
    try:
        row, withdrawn = await offload(user_skills.change, request.app.state.db, user["id"], row_id, {}, parsed)
    except LookupError:
        raise HTTPException(404, "No such skill.")
    except user_skills.UploadError as error:
        raise HTTPException(400, str(error))
    return {"skill": user_skills.shown(row), "withdrawn": withdrawn}


@router.get("/mine/{row_id}/download")
async def download_skill(row_id: int, request: Request, user: dict = Depends(current_user)):
    row = await offload(_own, request, user, row_id)
    return Response(user_skills.download(row), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="my-{}.md"'.format(row["slug"]), "Cache-Control": "no-store"})


@router.delete("/mine/{row_id}")
async def delete_skill(row_id: int, request: Request, user: dict = Depends(current_user)):
    if not await offload(user_skills.delete, request.app.state.db, user["id"], row_id):
        raise HTTPException(404, "No such skill.")
    return {"ok": True}


@router.get("/example")
async def example_skill(user: dict = Depends(current_user)):
    return Response(user_skills.EXAMPLE, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="cafe-reel.md"'})


@router.post("/mine/{row_id}/submit")
async def submit_skill(row_id: int, request: Request, user: dict = Depends(current_user)):
    """Ask an admin to publish the skill: if approved, everyone in the studio can use it (others see its name and description, not its text). The user goes
    on using their own while it waits."""
    try:
        row = await offload(user_skills.submit, request.app.state.db, user["id"], row_id)
    except LookupError:
        raise HTTPException(404, "No such skill.")
    except user_skills.UploadError as error:
        raise HTTPException(400, str(error))
    await offload(audit.record, request, user, "Asked to publish a skill", "/" + user_skills.command(row), "revision {}".format(row["revision"]))
    return {"skill": user_skills.shown(row)}


@router.post("/mine/{row_id}/withdraw")
async def withdraw_skill(row_id: int, request: Request, user: dict = Depends(current_user)):
    try:
        row = await offload(user_skills.withdraw, request.app.state.db, user["id"], row_id)
    except LookupError:
        raise HTTPException(404, "No such skill.")
    await offload(audit.record, request, user, "Took back a skill request", "/" + user_skills.command(row))
    return {"skill": user_skills.shown(row)}

