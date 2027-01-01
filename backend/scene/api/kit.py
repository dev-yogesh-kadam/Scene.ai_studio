"""The kit of a project (see kit.py): what it is made from, by name, and what is always on in its shots.

GET    /api/kit?project=          the entries, in order (none outside a project)
POST   /api/kit                   add: a file (multipart "file", "name", "type", "project_id", "always"), a library item
                                  (JSON {"item", "name", "type", "project_id", "always"}) or a script (JSON {"text", "name"})
PUT    /api/kit/{id}              change: name, type, about, use_note, always
POST   /api/kit/order             {"project_id", "ids"}: the entries in this order
POST   /api/kit/sheet             an asset sheet (a CSV: type, name, link, notes a row) brought in, each picture fetched
DELETE /api/kit/{id}
GET    /api/kit/{id}/file         the entry's file

What the user reads calls it NeuralCore. Each module has its own; modules never share it; there is none outside a project.
In a shared project the kit is the owner's: everyone in it sees it, and a creator or more changes it (sharing.py).
"""

import asyncio
import contextlib
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from .. import kit, made_with, memory, sharing
from ..db import as_everyone, offload
from ..references import media_kind, read_text_upload, read_upload, text_kind
from .deps import current_user, json_object, limited, project_ref, uploading

router = APIRouter(prefix="/api/kit", tags=["kit"])
SCRIPT_CHARS = 200_000   # the most a script typed or pasted into the kit holds


def _folder(request, user):
    return request.app.state.assets_dir / str(user["id"])


def _keeper(request, user, project, need):
    """(project id or None, whose kit it is, and how to read it): the user's own, or for a shared project its owner's,
    read on the owner's behalf once the user is found to be in it with role `need`."""
    project = project_ref(project)
    if not project:
        return None, user, contextlib.nullcontext
    found = sharing.require(request.app.state.db, user, project, need)
    if found["owner_id"] == user["id"]:
        return found["id"], user, contextlib.nullcontext
    return found["id"], {"id": found["owner_id"]}, as_everyone


def _keeper_of_entry(request, user, asset_id, need="creator"):
    """The same for a kit entry asked for by its id: the user's own entry, or one in a project shared with them where
    their role is `need` or more."""
    db = request.app.state.db
    with as_everyone():
        row = db.one("SELECT project_id FROM assets WHERE id = ?", (asset_id,))
    # Their own entry opens as before, except in an organization's project: there the project role decides (someone who
    # left keeps no way in to the NeuralCore kept under their name).
    if kit.entry(db, user["id"], asset_id) is not None and not (row and row["project_id"] and sharing.in_org_project(db, row["project_id"])):
        return user, contextlib.nullcontext
    if row is None or not row["project_id"]:
        raise HTTPException(404, "No such NeuralCore entry.")
    _, keeper, reading = _keeper(request, user, row["project_id"], need)
    return keeper, reading


def describe_soon(request, user, project, asker=None):
    """Have the agent's model look at the kit's pictures it has not described yet, in the background: the panel and
    the agent read the cards when they are done. Only where `asker` (the person whose request this is) may make
    things (sharing.may_make, as /memory asks): never in an older project, nor for a viewer or a guest."""
    state = request.app.state
    if not project or asker is None or asker.get("viewing"):   # never for an admin viewing as this person
        return

    async def look():   # it inherits this request's context: whose rows it reads
        if not await offload(sharing.may_make, state.db, asker["id"], project):
            return   # no paid work for this person there: the pictures are not sent to the model
        from .. import payer as payer_lock
        await payer_lock.use(state, asker, project)
        rows = await offload(kit.entries, state.db, user["id"], project)
        entries = [memory._asset_entry(row) for row in rows if not row["about"]]
        if any(e["kind"] in ("image", "video") for e in entries):
            await memory.describe_missing(state, user["id"], entries, limit=8, seconds=600)
    asyncio.ensure_future(look()).add_done_callback(lambda t: t.exception() if not t.cancelled() else None)


@router.get("")
async def get_kit(request: Request, project: int = 0, user: dict = Depends(current_user)):
    state = request.app.state
    project, keeper, reading = await offload(_keeper, request, user, project, "viewer")
    from .. import project_assets
    with reading():
        describe_soon(request, keeper, project, user)
        rows = await offload(kit.entries, state.db, keeper["id"], project)
    # a module's copy of a project asset that has a newer version there: "Newer version in project assets" (Update)
    newer = await offload(project_assets.newer_for, state.db, user["id"], project, rows)
    # Task 52B: how many results this person may open were made with each entry, and with an earlier picture of it
    used = await offload(made_with.summary, state.db, user["id"], project, [e["id"] for e in rows]) if project else {}
    entries = [dict(memory.kit_row(e), **({"newer": newer[e["id"]]} if e["id"] in newer else {}),
                    **({"used": used[e["id"]]} if e["id"] in used else {}),
                    **({"source_version": e.get("source_version") or 1} if e.get("source_asset_id") else {})) for e in rows]
    return {"entries": entries, "project": bool(project),
            "types": [{"id": tag, "label": said} for tag, said in kit.TYPES.items()]}


@router.post("", dependencies=[limited("kit", 60, 600), uploading])
async def add_entry(request: Request, user: dict = Depends(current_user)):
    state = request.app.state
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await json_object(request)
        project, keeper, reading = await offload(_keeper, request, user, body.get("project_id"), "creator")
        if not project:
            raise HTTPException(400, "NeuralCore belongs to a project. Open a project first.")
        folder = _folder(request, keeper)
        name, tag, always = kit.clean_name(body.get("name")), kit.tag_of(body.get("type")), bool(body.get("always"))
        if body.get("item"):
            from .library import _own   # an item of the user's, or one made by someone else in this shared project
            item = await offload(_own, request, user, body["item"], "creator") if isinstance(body["item"], int) else None
            source = await offload(state.outputs.folder, item["user_id"]) / item["filename"] if item else None
            if not source or not source.is_file():
                raise HTTPException(404, "No such library item.")
            from .. import project_assets   # into a project's Assets: only an item of that project or its organization
            if await offload(project_assets.is_assets, state.db, project) and not await offload(sharing.source_fits, state.db, user["id"], item, project):
                raise HTTPException(400, "This item belongs to another organization: it can't become an asset of this project.")
            with reading():
                asset = await offload(kit.add, state.db, folder, keeper["id"], project, source.read_bytes(), Path(item["filename"]).name, item["kind"],
                                name or item["name"], tag, always, True, item.get("about") or "", made_from=item["id"])
                if body.get("type"):
                    await offload(kit.update, state.db, keeper["id"], asset, {"type": body["type"]})
        elif isinstance(body.get("text"), str) and body["text"].strip():
            if not name:
                raise HTTPException(400, "Give the script a name.")
            words = body["text"].strip()[:SCRIPT_CHARS].encode("utf-8")
            with reading():
                asset = await offload(kit.add, state.db, folder, keeper["id"], project, words, name + ".txt", "text", name, body.get("type") or "script", always)
        else:
            raise HTTPException(400, "Send a file, a library item or the text of a script.")
    else:
        form = await request.form(max_files=1, max_fields=10)
        upload = form.get("file")
        if not hasattr(upload, "filename"):
            raise HTTPException(400, "Choose a file.")
        project, keeper, reading = await offload(_keeper, request, user, form.get("project_id"), "creator")
        if not project:
            raise HTTPException(400, "NeuralCore belongs to a project. Open a project first.")
        if text_kind(upload.filename):
            data, filename = await read_text_upload(upload)
            kind = "text"
        else:
            kind = media_kind(upload.filename)
            if kind is None:
                raise HTTPException(400, "Use a picture, a video, a sound, or a script (.txt, .md, .docx, .pdf).")
            data = await read_upload(upload)
            filename = upload.filename   # a HEIC or AVIF photo is a JPEG or PNG now
        tag = form.get("type") or ("script" if kind == "text" else "voice" if kind == "audio" else "other")
        with reading():
            asset = await offload(kit.add, state.db, _folder(request, keeper), keeper["id"], project, data, filename, kind,
                            str(form.get("name") or filename.rsplit(".", 1)[0]), tag, str(form.get("always") or "") in ("1", "true", "on"),
                            use_note=str(form.get("use_note") or ""))
    with reading():
        describe_soon(request, keeper, project, user)
        return memory.kit_row(await offload(kit.entry, state.db, keeper["id"], asset))


@router.post("/sheet", dependencies=[limited("kit-sheet", 10, 600), uploading])
async def import_sheet(request: Request, user: dict = Depends(current_user)):
    """An asset sheet (a CSV or TSV: one row an entry, with its type, name, a link to its picture and notes) brought into
    a project's NeuralCore, each row's picture fetched from its link (sheet.py). Multipart "file" and "project_id", or
    JSON {"text", "project_id"}. Returns what was added, what was there already, the looks linked and the rows that
    failed, with why."""
    from .. import sheet
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await json_object(request)
        given, text = body.get("project_id"), str(body.get("text") or "")
    else:
        form = await request.form(max_files=1, max_fields=4)
        upload = form.get("file")
        if not hasattr(upload, "filename"):
            raise HTTPException(400, "Choose the sheet: a .csv or .tsv file.")
        data, _ = await read_text_upload(upload)
        given, text = form.get("project_id"), data.decode("utf-8-sig")
    project, keeper, reading = await offload(_keeper, request, user, given, "creator")
    if not project:
        raise HTTPException(400, "NeuralCore belongs to a project. Open a project first.")
    try:
        rows, left = sheet.parse(text)
    except sheet.SheetError as error:
        raise HTTPException(400, str(error))
    with reading():
        done = await sheet.bring_in(request.app.state.db, _folder(request, keeper), keeper["id"], project, rows)
        describe_soon(request, keeper, project, user)
    return dict(done, left_out=left)


@router.post("/font", dependencies=[limited("kit-font", 10, 600), uploading])
async def add_font(request: Request, user: dict = Depends(current_user)):
    """The user's own font file for the module's brand (brand.py): multipart "file" (.woff2, .ttf or .otf, at most
    brand.FONT_MOST bytes, checked by its own bytes), "project_id", "family" (its name; a .ttf or .otf names itself) and
    "allowed" ("yes": the user says they may use it; nothing is kept without it)."""
    from .. import brand
    form = await request.form(max_files=1, max_fields=6)
    upload = form.get("file")
    if not hasattr(upload, "filename"):
        raise HTTPException(400, "Choose the font file: a .woff2, .ttf or .otf.")
    if str(form.get("allowed") or "") != "yes":
        raise HTTPException(400, "A font file is used only when you say you may use it.")
    project, keeper, reading = await offload(_keeper, request, user, form.get("project_id"), "creator")
    if not project:
        raise HTTPException(400, "A brand belongs to a module. Open a project first.")
    data = await upload.read(brand.FONT_MOST + 1)
    try:
        with reading():
            done = await offload(brand.add_font, request.app.state.db, request.app.state.assets_dir, user["id"], project, data,
                                 upload.filename, str(form.get("family") or ""), True)
    except brand.BrandError as error:
        raise HTTPException(400, str(error))
    return done


@router.get("/{asset_id}/file")
async def entry_file(asset_id: int, request: Request, user: dict = Depends(current_user)):
    keeper, reading = await offload(_keeper_of_entry, request, user, asset_id, "viewer")
    with reading():
        found = await offload(kit.entry, request.app.state.db, keeper["id"], asset_id)
    path = _folder(request, keeper) / found["filename"] if found else None
    if path is None or not path.is_file():
        raise HTTPException(404, "The file is missing from storage.")
    return FileResponse(path)


@router.get("/{asset_id}/poster")
async def entry_poster(asset_id: int, request: Request, user: dict = Depends(current_user)):
    """A small copy of an entry's picture, or a still from its clip, for its thumbnail (as a library item's poster)."""
    from .library import poster_response
    keeper, reading = await offload(_keeper_of_entry, request, user, asset_id, "viewer")
    with reading():
        found = await offload(kit.entry, request.app.state.db, keeper["id"], asset_id)
    if found is None:
        raise HTTPException(404, "No such NeuralCore entry.")
    return await poster_response(request, _folder(request, keeper) / found["filename"])


@router.put("/{asset_id}")
async def change_entry(asset_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    keeper, reading = await offload(_keeper_of_entry, request, user, asset_id)
    with reading():
        try:
            found = await offload(kit.update, request.app.state.db, keeper["id"], asset_id, body)
        except ValueError as error:   # a look, a palette or a relative that does not fit (kit._links)
            raise HTTPException(400, str(error))
    if found is None:
        raise HTTPException(404, "No such NeuralCore entry.")
    return memory.kit_row(found)


@router.get("/{asset_id}/used")
async def entry_used(asset_id: int, request: Request, prices: int = 0, user: dict = Depends(current_user)):
    """Task 52B: the results made with this entry (its looks and its copies in the project's other modules too) that
    this person may open: {"used", "old", "left", "shots": [{"id", "name", "kind", "project_id", "created", "old",
    "before", "credits"?}]}. prices=1: each result made with an earlier picture priced as made again (way 5), for a
    person who may make things; nothing is queued."""
    state = request.app.state
    keeper, reading = await offload(_keeper_of_entry, request, user, asset_id, "viewer")
    with reading():
        if await offload(kit.entry, state.db, keeper["id"], asset_id) is None:
            raise HTTPException(404, "No such NeuralCore entry.")
    found = await offload(made_with.made_with, state.db, user["id"], asset_id)
    with as_everyone():
        place = await offload(state.db.one, "SELECT project_id FROM assets WHERE id = ?", (asset_id,))
    role = (await offload(sharing.role_in, state.db, user["id"], place["project_id"]))[0] if place and place["project_id"] else None
    found["may_leave"] = bool(role and sharing.RANK[role] >= sharing.RANK["creator"])   # Leave them: not for a Viewer
    if prices and found["may_leave"]:
        from .studio import _history
        from .workspace import _retake_credits
        history = await offload(_history, state)   # read once for every price below
        for shot in [s for s in found["shots"] if s["old"] or s["before"]][:made_with.PRICED]:
            item = await offload(sharing.module_item, state.db, user["id"], shot["id"], ("image", "video"))
            shot["credits"] = await _retake_credits(state, user, item, history) if item else None
    return found


@router.post("/{asset_id}/used/leave")
async def entry_used_leave(asset_id: int, request: Request, user: dict = Depends(current_user)):
    """Task 52B: "Leave them": the results made with the earlier picture are not offered again for this picture."""
    keeper, reading = await offload(_keeper_of_entry, request, user, asset_id)
    with reading():
        if await offload(kit.entry, request.app.state.db, keeper["id"], asset_id) is None:
            raise HTTPException(404, "No such NeuralCore entry.")
    await offload(made_with.leave, request.app.state.db, asset_id)
    return {"ok": True}


@router.post("/order")
async def order_entries(body: dict, request: Request, user: dict = Depends(current_user)):
    project, keeper, reading = await offload(_keeper, request, user, body.get("project_id"), "creator")
    ids = [i for i in body["ids"] if isinstance(i, int) and not isinstance(i, bool)] if isinstance(body.get("ids"), list) else []
    with reading():
        await offload(kit.reorder, request.app.state.db, keeper["id"], project, ids)
        return {"entries": [memory.kit_row(e) for e in await offload(kit.entries, request.app.state.db, keeper["id"], project)]}


@router.delete("/{asset_id}")
async def delete_entry(asset_id: int, request: Request, user: dict = Depends(current_user)):
    keeper, reading = await offload(_keeper_of_entry, request, user, asset_id)
    with reading():
        removed = await offload(kit.remove, request.app.state.db, _folder(request, keeper), keeper["id"], asset_id)
    if not removed:
        raise HTTPException(404, "No such NeuralCore entry.")
    return {"ok": True}
