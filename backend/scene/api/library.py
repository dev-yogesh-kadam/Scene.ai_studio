"""The library: each user's finished images and videos, organised in projects."""

import asyncio
import shutil
import contextlib
import csv
import io
import json
import re
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response

from .. import access, approval, audit, exports, fetch, invite_asks, invites, kit, layers, media, module_limits, motion, orgs, placement, premiere, project_assets, previews, refs, semantic, sharing, showcase, trash
from .. import units as credit_units
from ..db import as_everyone, offload
from ..catalog import KINDS
from ..outputs import MAIN_CANVAS

FIRST_MODULE = "Module 1"
from ..references import keep_reference, kept_reference, media_kind, read_text_upload, read_upload, safe_name, text_kind
from .deps import costly, current_user, limited, uploading

router = APIRouter(prefix="/api", tags=["library"])


def _path(request, row):
    """The item's file."""
    return request.app.state.outputs.folder(row["user_id"]) / row["filename"]


MOVE_WAIT = (0.05, 0.1, 0.2, 0.4)   # seconds: how long a file between two folders is looked for again (_file_now)


async def _file_now(request, item_id, row):
    """The item's file as it is now. An item moved to another project (+ Add to canvas, outputs.refile) is between
    folders for a moment: its file is already in the new one while its row still names the old, so a file not found is
    looked up again by the row a few times before it is called missing. A thumbnail asked for while the canvas moved
    its item got a 404 (the Library panel, Task 46 e2e)."""
    path = await offload(_path, request, row)   # folder() may read the database once: off the loop
    for pause in MOVE_WAIT:
        if path.is_file():
            return path
        await asyncio.sleep(pause)
        with as_everyone():
            now = await request.app.state.db.aone("SELECT user_id, filename FROM generations WHERE id = ?", (item_id,))
        if now is None:
            break
        path = await offload(_path, request, now)
    return path


def _own(request, user, item_id, need=None):
    """An item of the user's, or, with `need`, one made in a project shared with them where their role allows that.

    In an organization's project having made it is never enough: the project role decides (sharing.role_in). Someone
    who left the organization gets the same 404 as for an item that isn't there; without `need` (rename, move, delete)
    the maker must still be a creator or more there. An item of a deleted project or module (in the bin) is closed to
    everyone, its maker too."""
    db = request.app.state.db
    with as_everyone():
        row = db.one("SELECT * FROM generations WHERE id = ?", (item_id,)) if isinstance(item_id, int) else None
    if row is None or (row["project_id"] and sharing.deleted(db, row["project_id"])):   # its project in the bin: closed
        raise HTTPException(404, "No such item.")
    if not (row["project_id"] and sharing.in_org_project(db, row["project_id"])):   # an older project, or none: as before
        if row["user_id"] == user["id"]:
            return row
        if need and row["project_id"] and sharing.role_in(db, user["id"], row["project_id"])[0]:
            sharing.require(db, user, row["project_id"], need)
            return row
        raise HTTPException(404, "No such item.")
    if sharing.role_in(db, user["id"], row["project_id"])[0] is None:
        raise HTTPException(404, "No such item.")
    if need is None:
        if row["user_id"] != user["id"]:
            raise HTTPException(404, "No such item.")
        need = "creator"
    sharing.require(db, user, row["project_id"], need)
    return row


def tell_items(state, project_id, event, maker=None):
    """Task 47: an item event ({"what": "made" | "changed" | "deleted" | "moved", "ids", ...}) told to everyone in the
    project (sharing.people_of: never someone it no longer lets in), or to its maker when it is in none. Each page fetches
    what it may see (GET /api/library/items) and changes its lists. Runs on a database thread."""
    if project_id and sharing.deleted(state.db, project_id):
        return   # in Recently deleted: closed to everyone, nobody is told of it (its former people neither)
    people = sharing.people_of(state.db, project_id) if project_id else ([maker] if maker else [])
    for person in people:   # a project closed to everyone (in the bin, its organization deleted): nobody is told of it
        state.notify(person, items=[dict(event, project=project_id)])


def _own_project(request, user, project_id, need="owner"):
    """A project or module the user may act on: theirs, or one shared with them where their role allows `need`."""
    return sharing.require(request.app.state.db, user, project_id, need)


# ---------------------------------------------------------------- items

LIBRARY_PAGE_MOST = 200   # the most items one page of the library holds (`limit`)


def _cursor(text):
    """A page's place in the list, as the page before gave it: "<created>:<id>" of its last item; None for the start."""
    created, _, item_id = text.partition(":")
    try:
        return float(created), int(item_id)
    except ValueError:
        raise HTTPException(400, "That page of the library can't be found; start from the first page.")


def search_words(q):
    """The words of a library search, at most six: letters and digits of any script, lowercase."""
    return [w.lower() for w in re.findall(r"\w+", q or "")][:6]


def search_sql(q, alias="g"):
    """SQL and its values for the items a search finds: every word is in the item's name, summary, workflow or
    settings (its prompt), as the start of a word there (full-text search, generations.search, migration 0009), or,
    a word of four letters or more, near a word of the name, a letter or two wrong (trigrams). ("", []) when there is
    nothing to search."""
    sql, values = "", []
    for word in search_words(q):
        if len(word) >= SEARCH_TYPOS_FROM:
            sql += " AND ({a}.search @@ to_tsquery('simple', ?) OR ? <% {a}.name)".format(a=alias)
            values += [word + ":*", word]
        else:   # a short word, or a number: as typed ("3" is not "4")
            sql += " AND {a}.search @@ to_tsquery('simple', ?)".format(a=alias)
            values.append(word + ":*")
    return sql, values


SEARCH_TYPOS_FROM = 4   # letters a word of a search has before a near spelling of it counts (search_sql)


def current_titles():
    """The ComfyUI models' names now, {workflow id: name}: work made before a model was renamed ("H3 All In One", now
    "MiniMax H3") shows the name it has today. Only for showing: the saved settings keep what they said."""
    from ..providers import comfyui
    from ..providers.workflows import workflow_id
    found = {}
    for mid, wf in comfyui.library().items():
        wid = workflow_id(comfyui.capability_of(wf["folder"], mid, wf["profile"]), mid)
        if wid and wf["profile"].get("title"):
            found[wid] = wf["profile"]["title"]
    return found


def _shown(item, user, titles=None):
    """An item as the library lists it: its settings and context as JSON, whether it is the user's, who made it if not."""
    item["settings"] = json.loads(item["settings"])
    item["context"] = json.loads(item["context"])
    title = (titles or {}).get(item.get("workflow"))
    if title and isinstance(item["settings"], dict) and item["settings"].get("workflow_title"):
        item["settings"]["workflow_title"] = title
    item["mine"] = item.pop("user_id") == user["id"]
    if item["mine"]:
        del item["made_by"]
    item["has_preview"] = bool(item.pop("preview_bytes", None))   # Task 48: a small copy for the canvas to play
    item.pop("preview_seconds", None)
    return item


def _listing(rows, user, **more):
    """The library's answer as JSON: {"items": [...], **more}. Its rows hold only plain values (str, int, float, None),
    and the settings and context read from JSON, so they are written out as they are: FastAPI's jsonable_encoder walked
    every value of every item first, two thirds of the time of a canvas of 20,000 items."""
    titles = current_titles()
    return json.dumps({"items": [_shown(item, user, titles) for item in rows], **more}, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


# A key the light list passes on as text (a parent or a clip that is not a library id): an id or a job's key ("job:..."),
# at most 64 characters. Library ids are numbers (api/studio.py keeps a parent only as one); free text never passes.
KEY_SHAPE = "^(job:)?[0-9A-Za-z_-]+$"


def _key(path):
    """SQL for the value at `path` when it is a number or a key (KEY_SHAPE), else nothing."""
    return ("CASE WHEN jsonb_typeof({p}) = 'number' OR (jsonb_typeof({p}) = 'string' AND length({p} #>> '{{}}') <= 64 "
            "AND {p} #>> '{{}}' ~ '{shape}') THEN {p} END").format(p=path, shape=KEY_SHAPE)


def _ids_of(path):
    """SQL for the light list (CANVAS_FIELDS): the clips or inputs at `path` of an item's settings with only what places
    them. A chain count (a number) stays as it is; a list keeps, in order, its numbers and of each object only its id and
    item (a number, or a key: KEY_SHAPE), so the canvas finds the same clips (geometry.clipsOf, parentOf). Nothing else."""
    key = ("CASE WHEN jsonb_typeof(c.v->'{k}') = 'number' OR (jsonb_typeof(c.v->'{k}') = 'string' "
           "AND length(c.v->>'{k}') <= 64 AND c.v->>'{k}' ~ '" + KEY_SHAPE + "') THEN c.v->'{k}' END")
    return ("CASE jsonb_typeof({p}) WHEN 'number' THEN {p} WHEN 'array' THEN COALESCE((SELECT jsonb_agg("
            "CASE jsonb_typeof(c.v) WHEN 'number' THEN c.v ELSE jsonb_strip_nulls(jsonb_build_object('id', {i}, 'item', {t})) END "
            "ORDER BY c.n) FROM jsonb_array_elements({p}) WITH ORDINALITY AS c(v, n) "
            "WHERE jsonb_typeof(c.v) IN ('number', 'object')), '[]'::jsonb) END").format(p=path, i=key.format(k="id"), t=key.format(k="item"))


def _kept(path, *types):
    """SQL for the value at `path` when it is one of these JSON types (a short text only), else nothing."""
    said = " OR ".join("jsonb_typeof({}) = '{}'".format(path, t) for t in types if t != "string")
    if "string" in types:
        said += (" OR " if said else "") + "(jsonb_typeof({p}) = 'string' AND length({p} #>> '{{}}') <= 200)".format(p=path)
    return "CASE WHEN {} THEN {} END".format(said, path)


# The library list's tables (list_items): each item, its job's cost, its project's name and its maker's name. The WHERE
# that follows is list_items' own (`where`), the same for the full and the light list.
LIST_FROM = ("FROM generations g LEFT JOIN jobs j ON j.id = g.job_id LEFT JOIN projects p ON p.id = g.project_id "
             "LEFT JOIN users u ON u.id = g.user_id WHERE ")
FULL_FIELDS = "SELECT g.*, j.cost, p.name AS project_name, u.name AS made_by " + LIST_FROM

# The canvas's light list (GET /api/library?all=1&project=...&view=canvas): every item, with only what places it on the
# canvas, draws its frame and its thumbnail. Chosen in the database, so no prompt, option or reference is ever read out
# of it; the viewer, Info and Re-run ask for the one item (GET /api/library/{id}) when they need the rest. `light` tells
# the page this item is not whole. Its approval state, note and time (Task 57) are kept: arrange.ts puts the approved
# take on top of its stack, Frame.tsx marks it and shows the note. Read by arrange.ts, free.ts, geometry.ts, Frame.tsx,
# Selection.tsx, useCanvasActions.ts. `has_preview` (Task 48): the clip has its small preview (Frame.tsx plays it).
CANVAS_FIELDS = (
    "SELECT g.id, g.name, g.kind, g.workflow, g.filename, g.job_id, g.project_id, g.created, g.rating, g.size, g.user_id, "
    "u.name AS made_by, true AS light, g.approval, g.approval_note, g.approval_at, "
    "COALESCE(g.preview_bytes, 0) AS preview_bytes, "
    "jsonb_strip_nulls(jsonb_build_object('shot_number', {shot}, 'parent', {parent}, 'board', {board}, "
    "'clips', {clips}, 'inputs', {inputs})) AS settings, "
    "jsonb_strip_nulls(jsonb_build_object('width', {w}, 'height', {h}, 'duration', {d}, 'audio', {a}, 'seed', {seed})) AS context "
    + LIST_FROM).format(
        shot=_kept("g.settings->'shot_number'", "number"),
        parent=_key("g.settings->'parent'"),
        board=_kept("g.settings->'board'", "string"),
        clips=_ids_of("g.settings->'clips'"),
        inputs=_ids_of("g.settings->'inputs'"),
        w=_kept("g.context->'width'", "number"), h=_kept("g.context->'height'", "number"),
        d=_kept("g.context->'duration'", "number"), a=_kept("g.context->'audio'", "boolean"),
        seed=_kept("g.context->'seed'", "number"))


def _light(item, user):
    """An item of the light list as JSON: its settings and context read, whether it is the user's, who made it if not."""
    item["settings"] = json.loads(item["settings"])
    item["context"] = json.loads(item["context"])
    item["mine"] = item.pop("user_id") == user["id"]
    if item["mine"]:
        del item["made_by"]
    item["has_preview"] = bool(item.pop("preview_bytes", None))   # Task 48: a small copy for the canvas to play
    item.pop("preview_seconds", None)
    return item


def _light_listing(rows, user):
    return json.dumps({"items": [_light(item, user) for item in rows]}, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


async def _listed(rows, user, **more):
    """_listing, made off the event loop (a canvas's whole list is megabytes), as the response."""
    return Response(await offload(_listing, rows, user, **more), media_type="application/json")


@router.get("/library")
async def list_items(request: Request, kind: str = "", q: str = "", project: str = "", run: str = "", modules: int = 0,
                     all: int = 0, limit: int = 0, cursor: str = "", job: str = "", meaning: int = 0, org: str = "",
                     view: str = "", user: dict = Depends(current_user)):
    """`project` is a project id, "none" for items in no project, or empty for everything; with `modules=1` a project's
    modules count as part of it. `run`: the working files of that run (slices, trims, references of a long skill), which
    are otherwise left out. `all=1`: every item, not the newest 500. The canvas asks for it: it drops
    from its saved layout whatever the list leaves out, so a cut-off list would lose the places of older work.
    `limit`: a page of at most that many items (up to 200) instead, with "next_cursor" for the next page (null after the
    last); `cursor`: where that page starts. `job`: only what that job made. `meaning=1` with `q`: the items closest in
    meaning to the words, closest first (semantic.py), when search by meaning is on; otherwise as without it. `org`: of
    the user's own items, those in that organization's projects (its ref), or "older" for those in older projects or
    none. Without a project, items the user made in an organization's project they are no longer let into are never
    listed (sharing.lost_projects). `view=canvas` with `all=1`: the same items, light (CANVAS_FIELDS), newest first;
    without it the answer is as it always was."""
    # Each item comes with what its details panel shows: the job's cost and the project's name.
    # In a project: what everyone in it made (a shared project's members too), read once the user is found to be in it.
    # Anywhere else: the user's own items.
    shared = project.isdigit() and int(project) > 0 and bool(await offload(_own_project, request, user, int(project), "viewer"))
    # `where`: which items (the rights above, then the filters), with `params`; the full and the light list are both
    # made from it, so they always hold the same items
    where = ("1 = 1" if shared else "g.user_id = ?") + " AND g.run = ?"
    params = ([] if shared else [user["id"]]) + [run[:64]]
    if not shared:
        lost, places = await offload(_own_places, request.app.state.db, user, org)
        if lost:
            where, params = where + " AND (g.project_id IS NULL OR NOT g.project_id = ANY(?))", params + [lost]
        if places is not None:
            where, params = where + (" AND (g.project_id IS NULL OR g.project_id = ANY(?))" if org == "older" else " AND g.project_id = ANY(?)"), params + [places]
    if kind in (*KINDS, "text", "model"):
        where, params = where + " AND g.kind = ?", params + [kind]
    if job:
        where, params = where + " AND g.job_id = ?", params + [job[:64]]
    if project == "none":
        where += " AND g.project_id IS NULL"
    elif project.isdigit() and modules:
        where, params = where + " AND g.project_id IN (SELECT id FROM projects WHERE (id = ? OR parent_id = ?) AND deleted IS NULL)", params + [int(project)] * 2
    elif project.isdigit():
        where, params = where + " AND g.project_id = ?", params + [int(project)]
    embedder = request.app.state.embedder
    if embedder is not None and meaning and q.strip() and getattr(embedder, "provider", "") != "fake":
        # a paid embedding API: only for a search in a project of an organization that is on, has credits left, and
        # that this person works in (payer.py); otherwise the plain word search below, with no call sent
        from .. import payer as payer_lock
        found_payer = await offload(payer_lock.find, request.app.state, user, int(project)) if project.isdigit() and int(project) > 0 else None
        if (user.get("viewing") or found_payer is None
                or await offload(payer_lock.problem, request.app.state.db, found_payer.org_id, user["id"])):
            embedder = None
    if meaning and q.strip() and embedder is not None:   # by meaning: the items in view, closest first (semantic.py)
        try:
            with as_everyone() if shared else contextlib.nullcontext():
                ids = [r["id"] for r in await request.app.state.db.aall("SELECT g.id " + LIST_FROM + where, params)]
                near = await offload(semantic.nearest, request.app.state.db, embedder, q, "g.id = ANY(?)", [ids],
                                     min(limit, LIBRARY_PAGE_MOST) if limit > 0 else 60)
                rows = {r["id"]: r for r in await request.app.state.db.aall(FULL_FIELDS + where + " AND g.id = ANY(?)", params + [near])}
            items = [rows[i] for i in near if i in rows]
            return await (_listed(items, user, next_cursor=None) if limit > 0 else _listed(items, user))
        except semantic.SemanticError:
            pass   # the embedding API can't be reached: the words are searched instead, below
    found, values = search_sql(q)   # every word in its name, summary, workflow or prompt; or a name typed a little wrong
    where, params = where + found, params + values
    if view == "canvas" and all and limit <= 0:   # the canvas: the same rows, the same check, only the light fields
        with as_everyone() if shared else contextlib.nullcontext():
            items = await request.app.state.db.aall(CANVAS_FIELDS + where + " ORDER BY g.created DESC, g.id DESC", params)
        return Response(await offload(_light_listing, items, user), media_type="application/json")
    if limit > 0:   # a page: newest first, the same created time ordered by id, so no item is skipped or shown twice
        limit = min(limit, LIBRARY_PAGE_MOST)
        if cursor:
            created, item_id = _cursor(cursor)
            where, params = where + " AND (g.created < ? OR (g.created = ? AND g.id < ?))", params + [created, created, item_id]
        with as_everyone() if shared else contextlib.nullcontext():
            rows = await request.app.state.db.aall(FULL_FIELDS + where + " ORDER BY g.created DESC, g.id DESC LIMIT ?", params + [limit + 1])
        page = rows[:limit]
        after = "{!r}:{}".format(page[-1]["created"], page[-1]["id"]) if len(rows) > limit else None
        return await _listed(page, user, next_cursor=after)
    with as_everyone() if shared else contextlib.nullcontext():
        items = await request.app.state.db.aall(FULL_FIELDS + where + " ORDER BY g.created DESC, g.id DESC" + ("" if all else " LIMIT 500"), params)
    return await _listed(items, user)


def _own_places(db, user, org=""):
    """(the projects holding the user's items that they are no longer let into, and for `org` the projects of their
    items in that organization, or in older projects for "older", else None)."""
    lost = sharing.lost_projects(db, user["id"])
    if not org:
        return lost, None
    org_id = None
    if org != "older":
        found = orgs.require(db, user, org)
        org_id = found["id"]
    with as_everyone():
        rows = db.all("SELECT DISTINCT g.project_id, t.org_id FROM generations g JOIN projects q ON q.id = g.project_id "
                      "JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) WHERE g.user_id = ?", (user["id"],))
    return lost, [r["project_id"] for r in rows if r["org_id"] == org_id]


@router.get("/library/placement")
async def canvas_placement(request: Request, project: int = 0, user: dict = Depends(current_user)):
    """The named boards of a canvas and the stacks on them, as finished jobs placed their results (placement.py). Items
    deleted since are left out. `project` 0: the canvas of the user's work in no project."""
    db = request.app.state.db
    owner = (await offload(_own_project, request, user, project, "viewer"))["owner_id"] if project else user["id"]
    with as_everyone():
        known = {r["id"] for r in await db.aall("SELECT id FROM generations WHERE " + ("project_id = ?" if project else "user_id = ? AND project_id IS NULL"),
                                         (project or user["id"],))}
    return {"boards": await offload(placement.boards, db, owner, project, known), "names": list(placement.BOARDS)}


UPLOADED = "upload/file"   # what an item the user brought in is filed under: it was not made with a workflow


@router.post("/library/upload", dependencies=[limited("upload", 60, 600), uploading])
async def upload_item(request: Request, user: dict = Depends(current_user)):
    """Multipart form with "file" (an image, a video, a sound, a script: .docx, .pdf, .txt, or a transcript: .srt,
    .json) and "project_id".
    The file joins the library and the project's canvas like a finished generation, so it can be a frame to start on, a
    reference or part of a cut. Nothing is charged."""
    form = await request.form(max_files=1, max_fields=10)
    upload = form.get("file")
    if not hasattr(upload, "filename"):
        raise HTTPException(400, "Choose a file.")
    filename, facts = upload.filename, None
    if Path(filename or "").suffix.lower() == ".glb":   # a 3D model for the 3D motion items: checked by hand (glb.py)
        (data, facts), kind = await _read_model(upload), "model"
    elif text_kind(upload.filename):   # a script or a transcript: kept as its words (a Word file as plain text)
        (data, filename), kind = await read_text_upload(upload), "text"
    else:
        data = await read_upload(upload)   # refuses what is too large or is not the image, video or sound it says it is
        filename, kind = upload.filename, media_kind(upload.filename)   # a HEIC or AVIF photo is a JPEG or PNG now
    project = str(form.get("project_id") or "")
    project_id = (await offload(_own_project, request, user, int(project), "creator"))["id"] if project.isdigit() and int(project) else None
    return await _file_in(request, user, data, filename, kind, project_id, "Uploaded", facts=facts)


async def _read_model(upload):
    """(bytes, facts) of an uploaded .glb, refused before it is read when it is too large, and after it is read when it is
    not one binary glTF 2.0 with everything inside it (glb.check: nothing it names outside itself, no decoder it needs),
    checked once, off the event loop."""
    from .. import glb
    label = upload.filename or "The file"
    if (upload.size or 0) > glb.GLB_MOST:
        raise HTTPException(413, "{} is larger than {} MB.".format(label, glb.GLB_MOST // (1024 * 1024)))
    data = await upload.read(glb.GLB_MOST + 1)
    try:
        facts = await offload(glb.check, data)
    except glb.GlbError as error:
        raise HTTPException(413 if len(data) > glb.GLB_MOST else 400, "{} can't be used as a 3D model: {}.".format(label, error))
    return data, facts


IMPORTED = "upload/link"   # an item brought in from a link on another site


@router.post("/library/import", dependencies=[costly("import"), uploading])
async def import_link(body: dict, request: Request, user: dict = Depends(current_user)):
    """{"url", "project_id"?, "name"?}: the picture, clip or sound at a link on another site, brought into the library
    (see fetch.py for what is fetched and what is refused). Nothing is charged."""
    url = str(body.get("url") or "").strip()
    if not url or len(url) > 2000:
        raise HTTPException(400, "Give the link to bring in.")
    project_id = (await offload(_own_project, request, user, body["project_id"], "creator"))["id"] if isinstance(body.get("project_id"), int) and body["project_id"] else None
    try:
        data, kind, final = await fetch.fetch(url)
    except fetch.FetchError as error:
        raise HTTPException(400, str(error))
    name = " ".join(str(body.get("name") or "").split())[:80]
    return await _file_in(request, user, data, fetch.filename_for(final, kind, data), kind, project_id, "Brought in from a link",
                          workflow=IMPORTED, name=name, source=url)


async def _file_in(request, user, data, filename, kind, project_id, summary, workflow=UPLOADED, name="", source="", facts=None):
    """A file the user brought in, saved and filed in the library like a finished generation. facts: a 3D model's
    (glb.check, made when it was read)."""
    folder = await offload(request.app.state.outputs.folder, user["id"])
    folder.mkdir(parents=True, exist_ok=True)
    name = name or (filename.rsplit(".", 1)[0].strip() or kind)[:80]
    target = folder / "{}_{}_{}".format("upload", time.strftime("%Y%m%d_%H%M%S"), safe_name(filename))
    target.write_bytes(data)
    # A "video" that is only a sound (cover art, or one frame held still: audio exported "as a video") is kept as the
    # sound it is, its codec copied, and filed as audio.
    if kind == "video" and await media.sound_only(target):
        sound = await media.keep_sound(target, target.stem)
        target.unlink(missing_ok=True)
        target, kind, data = sound, "audio", sound.read_bytes()
    context = {}
    if kind in ("video", "image"):
        found = await media.probe(target)
        context = {k: v for k, v in (("width", found["width"]), ("height", found["height"])) if v}
        if kind == "video" and found["seconds"]:
            context["duration"] = round(found["seconds"], 2)
        if kind == "video":
            context["audio"] = found["audio"]   # whether it has a sound track: the canvas's sound button
    elif kind == "audio":
        found = await media.probe(target)
        if found["seconds"]:
            context["duration"] = round(found["seconds"], 2)
    elif kind == "model":   # what is in it, for the agent and the viewer: its meshes, triangles and pictures
        context = {k: v for k, v in (facts or {}).items() if k in ("meshes", "triangles", "pictures")}
    db = request.app.state.db
    filed = await offload(request.app.state.outputs.settle, user["id"], project_id, target)   # into its project's folder
    await db.arun("INSERT INTO generations (user_id, job_id, project_id, workflow, kind, name, filename, summary, settings, "
           "context, seconds, size, created) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
           (user["id"], project_id, workflow, kind, name, filed, summary,
            json.dumps({"name": name, "prompt": "", **({"source": source} if source else {})}), json.dumps(context), len(data), time.time()))
    row = await db.aone("SELECT * FROM generations WHERE user_id = ? AND filename = ?", (user["id"], filed))
    await offload(tell_items, request.app.state, project_id, {"what": "made", "ids": [row["id"]]}, user["id"])
    if kind == "video":   # Task 48: its small preview for the canvas, made in the background
        request.app.state.previews.ask(row["id"])
    return dict(row, settings=json.loads(row["settings"]), context=json.loads(row["context"]))


ITEMS_MOST = 50   # the most items GET /api/library/items gives at once
IDS_TEXT_MOST = 1024   # the longest `ids` it reads (50 ids of up to 10 digits fit with room)


def _some_items(request, user, ids):
    """The items of `ids` the person may open, as GET /api/library/{id} decides (_own, viewer), light."""
    allowed = []
    for item_id in ids:
        try:
            _own(request, user, item_id, "viewer")
        except HTTPException:
            continue   # not there, or not theirs to see: left out, and nothing says which
        allowed.append(item_id)
    if not allowed:
        return []
    db = request.app.state.db
    with as_everyone():   # only the ids _own let through
        rows = db.all(CANVAS_FIELDS + "g.id = ANY(?) ORDER BY g.created DESC, g.id DESC", (allowed,))
        more = {r["id"]: r for r in db.all(
            "SELECT g.id, g.run <> '' AS working, COALESCE(q.parent_id, q.id) AS top, o.ref AS org FROM generations g "
            "LEFT JOIN projects q ON q.id = g.project_id LEFT JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) "
            "LEFT JOIN organizations o ON o.id = t.org_id WHERE g.id = ANY(?)", (allowed,))}
    found = []
    for row in rows:
        item = _light(dict(row), user)
        extra = more.get(item["id"]) or {}
        item.update(top=extra.get("top"), org=extra.get("org"), working=bool(extra.get("working")))
        found.append(item)
    return found


@router.get("/library/items")
async def some_items(request: Request, ids: str = "", user: dict = Depends(current_user)):
    """Task 47: up to ITEMS_MOST items by id (`ids=1,2,3`), for a page told by the live connection that they were made
    or changed: the light fields of the canvas's list (CANVAS_FIELDS), and "top" (the project, for a module's item),
    "org" (its organization's ref) and "working" (a run's working file, which only that run's list shows). Each with
    the same rights check as one item (GET /api/library/{id}); one the person may not see, or that is not there, is
    left out without a word. Newest first. Declared before /library/{item_id}."""
    if len(ids) > IDS_TEXT_MOST:
        raise HTTPException(400, "At most {} items at once.".format(ITEMS_MOST))
    try:
        wanted = list(dict.fromkeys(int(part) for part in ids.split(",") if part.strip()))
    except ValueError:
        raise HTTPException(400, "ids is a list of item ids, such as 1,2,3.")
    wanted = [n for n in wanted if 0 < n < 2 ** 31]   # an id no row can have is left out like any other
    if len(wanted) > ITEMS_MOST:
        raise HTTPException(400, "At most {} items at once.".format(ITEMS_MOST))
    return {"items": await offload(_some_items, request, user, wanted)}


@router.get("/library/{item_id}")
async def get_item(item_id: int, request: Request, user: dict = Depends(current_user)):
    """One item as the library list gives it (settings, context, cost, project), for a page that needs only that one."""
    await offload(_own, request, user, item_id, "viewer")
    with as_everyone():   # an item of a project shared with the user is not one of their rows; _own asked
        item = await request.app.state.db.aone(
            "SELECT g.*, j.cost, p.name AS project_name, u.name AS made_by FROM generations g LEFT JOIN jobs j ON j.id = g.job_id "
            "LEFT JOIN projects p ON p.id = g.project_id LEFT JOIN users u ON u.id = g.user_id WHERE g.id = ?", (item_id,))
    return _shown(dict(item), user, await offload(current_titles))


def _about(request, user, row):
    """What the viewer adds to an item's details: who made it (a name, in a project with more than one person) and what
    it was made from, each source the person may open and whose file is there (watch.sources_of, and the NeuralCore
    entries its references came from)."""
    from .. import watch
    from .kit import _folder, _keeper_of_entry
    db = request.app.state.db
    made_by = ""
    if row["project_id"] and len(sharing.people_of(db, row["project_id"])) > 1:
        with as_everyone():
            found = db.one("SELECT name FROM users WHERE id = ?", (row["user_id"],))
        made_by = (found["name"] if found else "") or ""
    sources = []
    for source_id in watch.sources_of(row):
        if len(sources) >= watch.MADE_FROM_MOST:
            break
        try:
            source = _own(request, user, source_id, "viewer")
        except HTTPException:
            continue   # gone, or not this person's to open
        if source["kind"] in ("image", "video") and _path(request, source).is_file():
            sources.append({"table": "item", "id": source["id"], "name": source["name"], "kind": source["kind"]})
    settings = json.loads(row["settings"]) if isinstance(row["settings"], str) else (row["settings"] or {})
    refs = settings.get("refs") if isinstance(settings, dict) else None
    for ref in (refs.values() if isinstance(refs, dict) else []):
        asset_id = ref.get("asset_id") if isinstance(ref, dict) else None
        if not isinstance(asset_id, int) or isinstance(asset_id, bool) or len(sources) >= watch.MADE_FROM_MOST:
            continue
        try:
            keeper, reading = _keeper_of_entry(request, user, asset_id, "viewer")
            with reading():
                entry = kit.entry(db, keeper["id"], asset_id)
        except HTTPException:
            continue
        if entry and entry["kind"] in ("image", "video") and (_folder(request, keeper) / entry["filename"]).is_file():
            sources.append({"table": "asset", "id": asset_id, "name": entry["name"], "kind": entry["kind"]})
    return {"made_by": made_by, "made_from": sources, "uploaded": str(row["workflow"]).startswith("upload/")}


@router.get("/library/{item_id}/about", dependencies=[limited("item-about", 600, 3600)])
async def item_about(item_id: int, request: Request, user: dict = Depends(current_user)):
    """Made by and Made from, for the viewer."""
    row = await offload(_own, request, user, item_id, "viewer")
    return await offload(_about, request, user, row)


async def _export_lookup(request, owner):
    """Rows of the exporter's own library only, with safe local paths (premiere.build trusts nothing else)."""
    state = request.app.state
    folder = (await offload(state.outputs.folder, owner)).resolve()
    cache = {}

    async def lookup(key):
        if key not in cache:
            row = await state.db.aone("SELECT id, name, filename, workflow, kind, settings, context, project_id, user_id "
                                      "FROM generations WHERE id = ? AND user_id = ?", (key, owner))
            if row and not await offload(sharing.item_role, state.db, owner, row):   # made in an organization they left
                row = None
            if not row:
                raise HTTPException(404, f"Item {key} is unavailable. Only the owner can export its source files.")
            path = (folder / row["filename"]).resolve()
            if not path.is_relative_to(folder) or not path.is_file():
                raise HTTPException(409, f"The source file for {row['name']} is missing.")
            if row["kind"] not in ("video", "audio", "image") or not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", path.suffix):
                raise HTTPException(409, "A source is not a supported media file.")
            cache[key] = dict(row, settings=json.loads(row["settings"]), context=json.loads(row["context"]), path=path)
        return cache[key]

    return lookup, folder


@router.get("/library/{item_id}/premiere", dependencies=[limited("premiere-plan", 30, 60)])
async def plan_premiere(item_id: int, request: Request, user: dict = Depends(current_user)):
    """What an export of this video will hold, before it is made: {"layers", "summary" ("6 shots, 9 titles, music"),
    "notes"}. A film made as a page or a motion project is read with HyperFrames (a few seconds)."""
    lookup, folder = await _export_lookup(request, user["id"])
    target = await lookup(item_id)
    if target["kind"] != "video":
        raise HTTPException(400, "Select a video for Premiere export.")
    jobs = request.app.state.jobs
    # the export of this film already under way or ready (from this tab or another): the window takes it up again
    found = await request.app.state.db.aone(
        "SELECT id, status FROM jobs WHERE user_id = ? AND workflow = ? AND settings->>'item' = ? ORDER BY created DESC LIMIT 1",
        (user["id"], premiere.WORKFLOW, str(int(item_id))))
    going = found["id"] if found and (found["status"] in ("queued", "running") or found["id"] in jobs.premiere_done) else None
    try:
        plan = await layers.plan(target, lookup, folder, jobs.node_path)
    except premiere.ExportError as problem:
        plan = {"layers": False, "summary": "one clip", "notes": [str(problem)]}
    except motion.MotionError:
        plan = {"layers": False, "summary": "one clip", "notes": ["HyperFrames can't read this film's parts here."]}
    except HTTPException as problem:   # a part of it is gone or unreadable: the film itself still comes out as one clip
        words = ("A shot used in this film is no longer in your library" if problem.status_code == 404
                 else "A file this film was made from is missing or can't be used")
        plan = {"layers": False, "summary": "one clip", "notes": [words + ", so it comes out as one clip."]}
    return dict(plan, **({"job": going} if going else {}))


@router.post("/library/{item_id}/premiere", dependencies=[limited("premiere", 12, 60)])
async def prepare_premiere(item_id: int, request: Request, body: dict | None = None, user: dict = Depends(current_user)):
    """Queue an export for Premiere (premiere.py) as a job in the edit lane: {"job"}. It runs in the background with its
    steps, can be cancelled, costs nothing, and ends as a one-time download (GET /api/premiere/job/{job}). body:
    {"mode": "layers" (default) or "quick"}."""
    state = request.app.state
    owner = user["id"]
    mode = (body or {}).get("mode", "layers")
    if mode not in ("layers", "quick"):
        raise HTTPException(400, "mode is layers or quick.")
    lookup, _ = await _export_lookup(request, owner)
    target = await lookup(item_id)
    if target["kind"] != "video":
        raise HTTPException(400, "Select a video for Premiere export.")
    # no Premiere export from a project's Assets: it makes assets, never a cut (project_assets.py)
    await offload(project_assets.refuse_here, state.db, target.get("project_id"))
    async with _queueing:   # the check and the queueing as one: two quick presses never make two exports
        with as_everyone():
            waiting = await state.db.aall("SELECT user_id FROM jobs WHERE workflow = ? AND status IN ('queued', 'running')",
                                          (premiere.WORKFLOW,))
        if any(w["user_id"] == owner for w in waiting) or len(waiting) >= 2:
            raise HTTPException(429, "A Premiere export is already being prepared. Try again shortly.")
        job_id = await offload(state.jobs.add, owner, "Premiere · " + target["name"][:80], premiere.WORKFLOW,
                               {"item": item_id, "mode": mode}, "Export for Premiere ({})".format(
                                   "separate layers" if mode == "layers" else "one clip"), 60, 0, None)
    return {"job": job_id}


_queueing = asyncio.Lock()


@router.get("/premiere/job/{job_id}")
async def premiere_job(job_id: str, request: Request, user: dict = Depends(current_user)):
    """How an export is going: {"status", "step", "steps", "words", "error"?, and once ready "url", "size", "notes",
    "summary" counts}."""
    jobs = request.app.state.jobs
    row = await request.app.state.db.aone("SELECT id, status, error, workflow FROM jobs WHERE id = ? AND user_id = ?",
                                          (job_id, user["id"]))
    if not row or row["workflow"] != premiere.WORKFLOW:
        raise HTTPException(404, "No such export.")
    live = jobs.live.get(job_id) or {}
    out = {"status": row["status"], "step": live.get("step", 0), "steps": live.get("steps", 0), "words": live.get("node", "")}
    if row["status"] == "failed":
        out["error"] = row["error"]
    done = jobs.premiere_done.get(job_id)
    if done and not await offload(_export_open, request.app.state.db, user, _export_ids(jobs, job_id)):
        _forget_export(jobs, job_id)   # a source was removed, or the person lost access to it (left its organization)
        done = None
    if row["status"] == "done":
        if done:
            out.update(done)
        else:
            out["expired"] = True
    return out


def _export_ids(jobs, job_id):
    """The library ids an export of this job holds (None when it holds none any more)."""
    return next((entry[3] for entry in jobs.premiere.values() if entry[5] == job_id), None)


def _forget_export(jobs, job_id):
    for token, entry in list(jobs.premiere.items()):
        if entry[5] == job_id:
            jobs._forget_premiere(token)


def _export_open(db, user, ids):
    """Whether every item of an export is still there, the person's own, and theirs to open (in an organization's
    project, while they are let in: sharing.item_role)."""
    if not ids:
        return False
    with as_everyone():
        rows = db.all("SELECT id, project_id, user_id FROM generations WHERE id = ANY(?)", (list(ids),))
    return len(rows) == len(set(ids)) and all(r["user_id"] == user["id"] and sharing.item_role(db, user["id"], r) for r in rows)


@router.get("/premiere/{token}")
async def download_premiere(token: str, request: Request, user: dict = Depends(current_user)):
    jobs = request.app.state.jobs
    entry = jobs.premiere.get(token)
    if not entry or entry[0] != user["id"]:
        raise HTTPException(404, "This download is unavailable. Prepare the export again.")
    owner, work, filename, ids, _, _ = entry
    if not await offload(_export_open, request.app.state.db, user, ids) or jobs.premiere.get(token) is not entry:
        jobs._forget_premiere(token)   # nothing of it is served any more (a source removed, or access to it lost)
        raise HTTPException(409, "The export expired or a source was removed. Prepare the export again.")
    jobs.premiere.pop(token, None)
    jobs.premiere_done.pop(entry[5], None)

    class Download(FileResponse):
        async def __call__(self, scope, receive, send):
            try:
                await super().__call__(scope, receive, send)
            finally:
                shutil.rmtree(work, ignore_errors=True)

    zipped = Path(work) / exports.ZIP   # PNG frames (exports.py), else the export for Premiere
    return Download(zipped if zipped.is_file() else Path(work) / "Premiere.zip", filename=filename, media_type="application/zip",
                    headers={"Cache-Control": "private, no-store"})


@router.get("/library/{item_id}/file")
async def get_file(item_id: int, request: Request, download: bool = False, user: dict = Depends(current_user)):
    row = await offload(_own, request, user, item_id, "viewer")
    path = await _file_now(request, item_id, row)
    if not path.is_file():
        raise HTTPException(404, "The file is missing from storage.")
    return FileResponse(path, filename=path.name if download else None)


PUBLIC_ID = re.compile(r"[0-9a-f]{12}")


@router.get("/m/{ref}")
async def media_link(ref: str, request: Request, download: bool = False, user: dict = Depends(current_user)):
    """The studio's own link to a result or a NeuralCore entry, by its 12-character id (/api/m/3f9a1c2b7e44): it stays
    the same however the file is moved or renamed. Only someone signed in who may see the item opens it: the file is
    served by the item's or the entry's own route, which asks."""
    ref = ref.split(".", 1)[0].lower()
    if not PUBLIC_ID.fullmatch(ref):
        raise HTTPException(404, "No such item.")
    db = request.app.state.db
    with as_everyone():
        item = await db.aone("SELECT id FROM generations WHERE public_id = ?", (ref,))
        entry = None if item else await db.aone("SELECT id FROM assets WHERE public_id = ?", (ref,))
    if item:
        return await get_file(item["id"], request, download, user)
    if entry:
        from .kit import entry_file
        return await entry_file(entry["id"], request, user)
    raise HTTPException(404, "No such item.")


NOT_READY = {"Retry-After": "1", "Cache-Control": "no-store"}


async def _made_poster(path):
    """The poster, made once (media.poster: a second request waits for the first). One that can't be read is a 404; one
    that can't be put in place yet (Windows: its older copy still being sent) is a 503 the browser asks again for."""
    try:
        return await media.poster(path)
    except media.MediaError as error:
        raise HTTPException(404, str(error))
    except OSError:
        raise HTTPException(503, "The thumbnail is being made. Ask again in a moment.", headers=NOT_READY)


KEEP_POSTER = "private, max-age=2592000, immutable"   # a poster asked for with its file's version (?v=): kept 30 days


async def poster_response(request, path, kept=False):
    """A video's poster. The browser keeps it and only asks whether it has changed, which costs no download. `kept`: the
    address names the file's version (?v=, the library's own pages), so the browser keeps it without asking again."""
    if not path.is_file():
        raise HTTPException(404, "The file is missing from storage.")
    poster = await _made_poster(path)
    webp = media.webp_of(poster)   # the smaller copy, to a browser that takes WebP, once it was made (new results)
    if "image/webp" in request.headers.get("accept", "") and webp.is_file() and webp.stat().st_mtime >= poster.stat().st_mtime:
        poster = webp
    headers = {"Cache-Control": KEEP_POSTER if kept else "private, no-cache", "Vary": "Accept"}
    response = FileResponse(poster, stat_result=poster.stat(), headers=headers)
    if request.headers.get("if-none-match") == response.headers["etag"]:
        return Response(status_code=304, headers={"ETag": response.headers["etag"], **headers})
    return response


@router.get("/library/{item_id}/preview")
async def get_preview(item_id: int, request: Request, user: dict = Depends(current_user)):
    """Task 48: a video's small preview (previews.py), for the canvas's hover and pin: the same rights as /file, with
    ranges (FileResponse answers Range). 404 when it has none (the page knows from the item's has_preview)."""
    row = await offload(_own, request, user, item_id, "viewer")
    if row["kind"] != "video" or not row.get("preview_bytes"):
        raise HTTPException(404, "This item has no preview.")
    video = await _file_now(request, item_id, row)
    path = previews.preview_path(video)
    if not path.is_file():   # its preview is gone from disk: the item says none again, one is made, the original plays
        with as_everyone():   # also when someone it is shared with plays it
            await request.app.state.db.arun("UPDATE generations SET preview_bytes = NULL, preview_seconds = NULL "
                                            "WHERE id = ?", (item_id,))
        request.app.state.previews.ask(item_id)
        if not video.is_file():
            raise HTTPException(404, "The file is missing from storage.")
        return FileResponse(video)
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, no-cache"})


@router.post("/library/{item_id}/preview", dependencies=[limited("preview-ask", 600, 600)])
async def ask_preview(item_id: int, request: Request, user: dict = Depends(current_user)):
    """Task 48: an older video played on the canvas for the first time: its preview is made (in the background, one
    at a time, never a job, no credits). The same rights as /file. {"has_preview", "asked"}."""
    row = await offload(_own, request, user, item_id, "viewer")
    if row["kind"] != "video":
        raise HTTPException(400, "Only a video has a preview.")
    asked = row.get("preview_bytes") is None
    if asked:
        request.app.state.previews.ask(item_id)
    return {"has_preview": bool(row.get("preview_bytes")), "asked": asked}


@router.get("/library/{item_id}/poster")
async def get_poster(item_id: int, request: Request, v: str = "", user: dict = Depends(current_user)):
    """`v`: the file's version as the canvas names it (its size and created time): such an address always means the same
    picture, so it is kept (KEEP_POSTER). The rights are checked as for any other; without `v` as before."""
    row = await offload(_own, request, user, item_id, "viewer")
    return await poster_response(request, await _file_now(request, item_id, row), kept=bool(v))


@router.get("/library/{item_id}/frame")
async def get_frame(item_id: int, request: Request, at: float = 0.0, user: dict = Depends(current_user)):
    """The frame of a video at `at` seconds, for the keyframes the agent shows under a result. Made once and kept,
    per tenth of a second, next to the video's poster."""
    row = await offload(_own, request, user, item_id, "viewer")
    if row["kind"] != "video":
        raise HTTPException(400, "Only a video has frames.")
    path = await offload(_path, request, row)
    if not path.is_file():
        raise HTTPException(404, "The file is missing from storage.")
    tenth = max(0, min(int(round(at * 10)), 36000))
    target = media.poster_path(path).with_name("{}.{}.jpg".format(path.name, tenth))
    if not media.fresh(target, path):
        async with media.making(target):   # made once: the keyframes under a result are asked for together
            if not media.fresh(target, path):
                target.parent.mkdir(exist_ok=True)
                try:
                    made = await media.frame_at(path, tenth / 10, target)
                except OSError:
                    raise HTTPException(503, "The frame is being made. Ask again in a moment.", headers=NOT_READY)
                if not made:
                    raise HTTPException(404, "The video has no frame there.")
    return FileResponse(target, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.put("/library/{item_id}")
async def update_item(item_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """Rename an item, move it to a project (project_id null = no project) or rate it (rating 1, -1, or 0 to clear)."""
    was = await offload(_own, request, user, item_id)
    db = request.app.state.db
    if "name" in body and str(body["name"]).strip():
        await db.arun("UPDATE generations SET name = ? WHERE id = ?", (str(body["name"]).strip()[:80], item_id))
    if "rating" in body:
        if body["rating"] not in (1, -1, 0) or isinstance(body["rating"], bool):
            raise HTTPException(400, "A rating is 1, -1 or 0.")
        await db.arun("UPDATE generations SET rating = ? WHERE id = ?", (body["rating"], item_id))
        if body["rating"]:   # Langfuse: the user's thumb, as a score on the turn that made it (turned over, it is replaced)
            await offload(request.app.state.traces.langfuse.item_score, item_id, "user-thumb", 1 if body["rating"] > 0 else 0, "rating-{}".format(item_id))
    if "project_id" in body:
        with as_everyone():
            now = await db.aone("SELECT name, project_id, approval FROM generations WHERE id = ?", (item_id,))
        if now and now["project_id"] != body["project_id"]:
            approval.refuse_locked(now)   # approved: not moved to another project until it is unlocked (Task 57)
        if body["project_id"] is not None:
            target = await offload(_own_project, request, user, body["project_id"], "creator")
            if target.get("kind") == project_assets.KIND:   # an asset is added to Assets as one (POST /api/kit), never moved there
                raise HTTPException(409, "Add it to the project's Assets with Add assets: a library item is not moved there.")
        await offload(_org_boundary, request, item_id, body["project_id"])
        gone = await offload(_move, request, item_id, body["project_id"])
        if any(gone):   # one-video access belongs to the project it was given in (watch.py)
            await offload(audit.record, request, user, "Ended access to a moved video", "item {}".format(item_id),
                          "{} people, {} waiting requests".format(*gone))
            for person in gone[2]:
                request.app.state.notify(person, library_changed=True)
        await offload(request.app.state.outputs.refile, user["id"], item_id, body["project_id"])   # its file follows it to that project's folder
    await offload(_tell_update, request.app.state, was, item_id, body)
    return {"ok": True}


def _tell_update(state, was, item_id, body):
    """Task 47: a rename, a rating or a move, told to everyone in its project. A move is told to the people of both
    projects, each told only the project(s) of the two they are in ("from", "to"), so nobody learns of a project closed
    to them; the page takes the item out where it was and fetches it (GET /api/library/items) to put it where it is."""
    if "project_id" in body and body["project_id"] != was["project_id"]:
        old, new = was["project_id"], body["project_id"]
        people = {place: set(sharing.people_of(state.db, place) if place else [was["user_id"]]) for place in (old, new)}
        for person in people[old] | people[new]:
            event = {"what": "moved", "ids": [item_id]}
            if person in people[old]:
                event["from"] = old
            if person in people[new]:
                event["to"] = new
            state.notify(person, items=[event])
    elif ("name" in body and str(body["name"]).strip()) or "rating" in body:
        tell_items(state, was["project_id"], {"what": "changed", "ids": [item_id]}, was["user_id"])


def _org_boundary(request, item_id, project_id):
    """An item in an organization's project stays in that organization: it may go to another of its projects, never to
    no project, an older project or another organization's (moving work out of an organization isn't possible). An
    older item may go into an organization's project where the person may create (the caller asked)."""
    db = request.app.state.db
    with as_everyone():
        row = db.one("SELECT project_id FROM generations WHERE id = ?", (item_id,))
    _within_org(db, row, project_id)


def _within_org(db, row, project_id):
    """The boundary of _org_boundary for an item's row (its project_id as read now)."""
    top, _ = sharing.top_of(db, row["project_id"]) if row and row["project_id"] else (None, None)
    if not top or not top.get("org_id"):
        return
    target, _ = sharing.top_of(db, project_id) if project_id else (None, None)
    if not target or target.get("org_id") != top["org_id"]:
        raise HTTPException(400, "This stays in its organization: move it to another of its projects.")


def _move(request, item_id, project_id):
    """Move an item to a project (None: no project). When it leaves its top-level project, the people given it alone and
    the waiting requests to watch it go in the same transaction. Returns (people, requests, their user ids)."""
    from .. import watch
    db = request.app.state.db
    with db.transaction(), as_everyone():
        row = db.one("SELECT name, project_id, approval FROM generations WHERE id = ? FOR UPDATE", (item_id,))
        _within_org(db, row, project_id)   # asked again with the row locked: a move meanwhile can't carry it out
        if row is not None and row["project_id"] != project_id:
            approval.refuse_locked(row)   # approved meanwhile: locked (Task 57)
        db.run("UPDATE generations SET project_id = ? WHERE id = ?", (project_id, item_id))
        if row is None or watch.top_id(db, row["project_id"]) == watch.top_id(db, project_id):
            return 0, 0, []
        told = [r["user_id"] for r in db.all("SELECT user_id FROM item_access WHERE item_id = ?", (item_id,))]
        people, asked = watch.forget_item(db, item_id)
    return people, asked, told


@router.delete("/library/{item_id}")
async def delete_item(item_id: int, request: Request, user: dict = Depends(current_user)):
    """Move an item to Recently deleted (trash.py): its row and files leave the library, and it can be restored, with
    the same id, for trash_days days. Its public links and one-person access end now and stay ended."""
    row = await offload(_own, request, user, item_id)
    approval.refuse_locked(row)   # approved: locked until a Manager or above unlocks it (Task 57); bin_item asks again
    state = request.app.state
    await offload(trash.bin_item, state, item_id, user["id"])
    await offload(tell_items, state, row["project_id"], {"what": "deleted", "ids": [item_id]}, row["user_id"])
    return {"ok": True}   # the page says "Moved to Recently deleted", with Undo (POST /api/trash/items/{id}/restore)


# A video's content hash -> the reference its last frame is kept under (as_reference), the newest last.
_LAST_FRAMES = {}
LAST_FRAMES_KEPT = 512


def _content_hash(path):
    """sha256 of a file's content, read in pieces."""
    import hashlib
    whole = hashlib.sha256()
    with open(path, "rb") as source:
        for piece in iter(lambda: source.read(1 << 20), b""):
            whole.update(piece)
    return whole.hexdigest()


@router.post("/library/{item_id}/reference")
async def as_reference(item_id: int, request: Request, kind: str = "image", user: dict = Depends(current_user)):
    """Make a library item usable as a reference in a new job. kind is what the slot takes: an image slot gets an
    image as it is or a video's last frame; a video slot a video; an audio slot a sound, or a video for its sound."""
    row = await offload(_own, request, user, item_id, "creator")   # a picture someone else made in the project, used to make the next
    path = await offload(_path, request, row)
    if not path.is_file():
        raise HTTPException(404, "The file is missing from storage.")
    store = request.app.state.storage   # kept by the studio, sent to the provider when the job runs
    if kind == "image" and row["kind"] == "video":
        # The same video always gives the same last-frame file (Task 41): a press of Generate sent again (its answer
        # was lost) must send the very same reference, or the studio would take it for other settings (409) and the
        # next press would make a second job. Kept by the video's content, for as long as the studio runs.
        digest = await offload(_content_hash, path)
        name = _LAST_FRAMES.get(digest)
        if name and await offload(kept_reference, store, name):
            await request.app.state.db.arun("INSERT INTO uploads (user_id, name, created) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                                            (user["id"], name, time.time()))   # this person's to use too (owns_upload)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                frame = await media.last_frame(path, Path(tmp) / (path.stem + "_last.png"))
                name = await keep_reference(store, frame.name, frame.read_bytes(), db=request.app.state.db, user_id=user["id"])
            _LAST_FRAMES[digest] = name
            while len(_LAST_FRAMES) > LAST_FRAMES_KEPT:
                _LAST_FRAMES.pop(next(iter(_LAST_FRAMES)))
        return {"comfy_name": name, "name": "End of " + row["name"]}
    if row["kind"] == kind or (kind == "audio" and row["kind"] == "video"):
        name = await keep_reference(store, path.name, path.read_bytes(), db=request.app.state.db, user_id=user["id"])
        return {"comfy_name": name, "name": row["name"]}
    raise HTTPException(400, "{} is {}, and this needs {}.".format(
        row["name"], {"image": "an image", "video": "a video", "audio": "a sound"}.get(row["kind"], "a text"),
        {"image": "an image or a video", "video": "a video", "audio": "a sound"}.get(kind, "something else")))


# ---------------------------------------------------------------- shot approval (Task 57, approval.py)

@router.get("/library/{item_id}/state")
async def item_state(item_id: int, request: Request, user: dict = Depends(current_user)):
    """An item's state, its note, its history, what this person may set, and the approved take of its shot if another."""
    return await offload(approval.about, request.app.state.db, user, item_id)


@router.put("/library/{item_id}/state", dependencies=[limited("item-state", 600, 600)])
async def set_item_state(item_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """Set an item's state: {"state": "draft" | "review" | "changes" | "approved", "note", "replace": the id of the
    approved take of its shot the person saw (approving another asks first)}. The project role decides (approval.py).
    Everyone with the project open sees it at once (the live connection's `items`, Task 47)."""
    state = request.app.state
    done = await offload(approval.set_state, state.db, user, item_id, body.get("state"), body.get("note"), body.get("replace"))
    changed = [item_id] + ([done["moved"]] if done.get("moved") else [])   # the take that lost its approval too
    await offload(tell_items, state, done["project_id"], {"what": "changed", "ids": changed})
    return {"ok": True, "item": done["item"], "moved": done["moved"]}


# ---------------------------------------------------------------- projects

# A project and its modules: "p.id = ? OR p.parent_id = ?" in the counts below, so a project counts what its modules hold
# (not a module in Recently deleted).
_IN_PROJECT = "g.project_id IN (SELECT q.id FROM projects q WHERE (q.id = p.id OR q.parent_id = p.id) AND q.deleted IS NULL)"


@router.get("/projects")
async def list_projects(request: Request, org: str = "", user: dict = Depends(current_user)):
    """Every project and module of the user, and those shared with them. A module has "parent_id" and "parent_name"; a
    project has "modules", the number of its modules, and counts (items, cover, updated) over itself and its modules
    together. "role" is the user's in it ("owner" in their own), and a shared one says whose it is ("owner_name").
    "org" is the organization it belongs to ({"ref", "name"}), or None for an older project ("older": true), which
    opens but starts no paid work; "quick": the person's Quick creations project of that organization. A project of an
    organization the user is no longer in is not listed, even one they made. `org`: for a Studio admin, also every
    project of that organization when they are not in it ("All organizations", Task 32; audited)."""
    db = request.app.state.db
    opened = None
    if org and await offload(orgs.studio_admin, db, user["id"]):
        found = await offload(orgs.require, db, user, org)
        opened = found["id"]
        if not found["member"]:
            from .orgs import audit_visit
            await offload(audit_visit, request, user, found, "Opened an organization's projects as Studio admin")
    shared = await offload(sharing.shared_ids, db, user["id"], opened)
    # their own older projects, never one in Recently deleted (shared_ids leaves those out too)
    where = "(p.user_id = ? AND COALESCE(pp.org_id, p.org_id) IS NULL AND p.deleted IS NULL AND pp.deleted IS NULL)" + (" OR p.id IN ({})".format(", ".join("?" * len(shared))) if shared else "")
    with as_everyone():   # the organizations' rows are read for the projects found: the role of each is asked below
        rows = await db.aall(
        "SELECT p.id, p.ref, p.name, p.canvas_name, p.created, p.parent_id, p.user_id, pp.name AS parent_name, pp.ref AS parent_ref, ow.name AS owner_name, "
        "o.ref AS org_ref, o.name AS org_name, COALESCE(pp.org_id, p.org_id) AS org_id, p.quick_of, COALESCE(pp.org_open, p.org_open) AS org_open, "
        "(SELECT COUNT(*) FROM project_members pm WHERE pm.project_id = COALESCE(p.parent_id, p.id)) AS members, "
        "(SELECT COUNT(*) FROM projects m WHERE m.parent_id = p.id AND " + project_assets.modules_only("m") + ") AS modules, "
        "(SELECT COUNT(*) FROM generations g WHERE " + _IN_PROJECT + " AND g.run = '') AS items, "
        # approved items (Task 57): deleting the project still works, and its question says how many
        "(SELECT COUNT(*) FROM generations g WHERE " + _IN_PROJECT + " AND g.approval = 'approved') AS approved, "
        # The newest item of a project is its cover on the Home page, and tells when it was last worked on.
        "(SELECT g.id FROM generations g WHERE " + _IN_PROJECT + " AND g.run = '' ORDER BY g.created DESC LIMIT 1) AS cover_id, "
        "(SELECT g.kind FROM generations g WHERE " + _IN_PROJECT + " AND g.run = '' ORDER BY g.created DESC LIMIT 1) AS cover_kind, "
        "(SELECT MAX(g.created) FROM generations g WHERE " + _IN_PROJECT + ") AS updated "
        "FROM projects p LEFT JOIN projects pp ON pp.id = p.parent_id JOIN users ow ON ow.id = p.user_id "
        "LEFT JOIN organizations o ON o.id = COALESCE(pp.org_id, p.org_id) "
        # a project's Assets is not a module: never in this list of projects and modules (project_assets.py)
        "WHERE (" + where + ") AND " + project_assets.modules_only("p") + " ORDER BY lower(p.name)", (user["id"], *shared))
    found = []
    for row in rows:
        mine = row.pop("user_id") == user["id"]
        org_id, org_ref, org_name, quick_of = row.pop("org_id"), row.pop("org_ref"), row.pop("org_name"), row.pop("quick_of")
        row["role"] = "owner" if mine and not org_id else (await offload(sharing.role_in, db, user["id"], row["id"]))[0]
        if row["role"] is None:   # an organization they left, or one deleted
            continue
        row["org"] = {"ref": org_ref, "name": org_name} if org_id else None
        row["older"] = not org_id
        row["quick"] = bool(quick_of) and quick_of == user["id"]
        if mine:
            row.pop("owner_name")
        found.append(row)
    return {"projects": found}


@router.get("/refs/{ref}")
async def find_ref(ref: str, request: Request, project: str = "", user: dict = Depends(current_user)):
    """The project or module a link's id (PRJ..., MOD...) names, if the user may see it: {"id", "ref", "parent_id",
    "parent_ref", "org"} ("org": its organization, {"ref", "name"}, for the page to show; None for an older project). `project`: the project the link names with a module (/canvas/PRJ.../module/MOD...), which must be the
    module's own. 404, always with the same words, for an id that names nothing, a deleted project, something the user is
    not in, or a module and project that don't belong together: the answer never tells which links are real."""
    db = request.app.state.db
    with as_everyone():
        # "kind": "assets" for a project's Assets, which the studio opens as its own page, never as a canvas
        row = await db.aone("SELECT p.id, p.ref, p.parent_id, p.kind, pp.ref AS parent_ref FROM projects p LEFT JOIN projects pp ON pp.id = p.parent_id "
                     "WHERE p.ref = ?", (ref,)) if refs.looks_like(ref, refs.PROJECT, refs.MODULE) else None
    if not row or (project and project != (row["parent_ref"] or row["ref"])):
        raise HTTPException(404, "No such project.")
    here = await offload(_own_project, request, user, row["id"], "viewer")
    org = await offload(orgs.by_id, db, here["org_id"]) if here["org_id"] else None
    kind = row.pop("kind")   # said only for a project's Assets: a module's answer stays as it was
    return dict(row, org={"ref": org["ref"], "name": org["name"]} if org else None, **({"kind": kind} if kind == project_assets.KIND else {}))


@router.get("/projects/{project_id}")
async def get_project(project_id: int, request: Request, user: dict = Depends(current_user)):
    """A project's page: the project, its own canvas as the first module ("main"), then its modules, each with its items,
    cover and last change. For a module, the project it is in."""
    db = request.app.state.db
    here = await offload(_own_project, request, user, project_id, "viewer")
    top = await offload(_own_project, request, user, here["top_id"], "viewer")

    def counted(row, main=False):
        stats = db.one("SELECT COUNT(*) FILTER (WHERE run = '') AS items, MAX(created) FILTER (WHERE run = '') AS updated, "
                       "COUNT(*) FILTER (WHERE approval = 'approved') AS approved FROM generations WHERE project_id = ?", (row["id"],))
        cover = db.one("SELECT id, kind FROM generations WHERE project_id = ? AND run = '' ORDER BY created DESC LIMIT 1", (row["id"],))
        name = (row["canvas_name"] or MAIN_CANVAS) if main else row["name"]   # the project's own canvas goes by its own name
        return {"id": row["id"], "ref": row["ref"], "name": name, "created": row["created"], "main": main, "items": stats["items"],
                "approved": stats["approved"], "updated": stats["updated"], "cover_id": cover and cover["id"], "cover_kind": cover and cover["kind"]}
    with as_everyone():   # what everyone in the project made, now that the user is found to be in it
        # the modules only: the project's Assets is a section of the page of its own (GET /api/projects/{id}/assets)
        modules = [await offload(counted, top, True)] + [await offload(counted, m) for m in await db.aall(
            "SELECT * FROM projects WHERE parent_id = ? AND " + project_assets.MODULES_ONLY + " ORDER BY created", (top["id"],))]
    # waiting requests for access: for those who decide them (sharing.may_people, Task 32)
    requests = await offload(access.count, db, top["id"]) if await offload(sharing.may_people, db, user["id"], top["id"], top["role"]) else 0
    org = await offload(orgs.by_id, db, top["org_id"]) if top["org_id"] else None
    return {"project": {"id": top["id"], "ref": top["ref"], "name": top["name"], "created": top["created"], "role": top["role"], "members": await offload(sharing.members, db, top["id"]),
                        "requests": requests, "org": {"ref": org["ref"], "name": org["name"]} if org else None, "older": not top["org_id"],
                        "org_open": top.get("org_open"), "quick": top.get("quick_of") == user["id"],
                        "items": sum(m["items"] for m in modules), "approved": sum(m["approved"] for m in modules), "updated": max((m["updated"] or 0 for m in modules), default=0) or None,
                        **next(({"cover_id": m["cover_id"], "cover_kind": m["cover_kind"]} for m in sorted(modules, key=lambda m: -(m["updated"] or 0))
                                if m["cover_id"]), {"cover_id": None, "cover_kind": None})},
            "modules": modules,
            # the credit limits (Task 14), for those who can make things here; a guest sees none (None)
            "limits": await offload(module_limits.overview, db, user, top["id"])}


# ---------------------------------------------------------------- a project's analytics

# What a project's credits went on, by the kind of thing made. A sound is music or a voice by its workflow.
ASSET_TYPES = (("video", "Videos"), ("voiceover", "Voiceover"), ("music", "Music"), ("image", "Images"),
               ("motion", "Motion graphics"), ("edit", "Edits"), ("llm", "Agent"))
PERIODS = ("today", "7", "30", "month")


def _asset_type(workflow, kind):
    if str(workflow).startswith("audio/"):
        return "music" if "music" in str(workflow).lower() else "voiceover"
    return {"video": "video", "upscaler": "video", "image": "image", "motion": "motion"}.get(kind, "edit")


def _period(period, now=None):
    """(start, end) of a period, by this machine's clock: today, the last 7 or 30 days, or this month."""
    now = now or time.time()
    day = time.localtime(now)
    midnight = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))
    if period == "today":
        return midnight, now
    if period == "month":
        return time.mktime((day.tm_year, day.tm_mon, 1, 0, 0, 0, 0, 0, -1)), now
    return midnight - (int(period) - 1) * 86400, now


def project_analytics_data(db, user, project_id, period):
    sharing.require(db, user, project_id, "viewer")
    # Who sees whose (Task 14): in an organization's project its Owner and Admins see everybody's work; another member
    # who can make things sees each module's total but only their own rows in its breakdown; anyone else (a guest, an
    # older project) only their own. The credit limits (all time) only for those who can make things there.
    limits = module_limits.overview(db, user, project_id)
    everyone = bool(limits and limits["may_set"])
    with as_everyone():   # the spend and the work of everyone in the project
        return _project_analytics(db, user, project_id, period, everyone=everyone, totals=limits is not None, limits=limits)


def _project_analytics(db, user, project_id, period, everyone=False, totals=False, limits=None):
    row = db.one("SELECT * FROM projects WHERE id = ?", (project_id,))
    root = row["parent_id"] or project_id
    project = db.one("SELECT * FROM projects WHERE id = ?", (root,))
    # the modules in their numbers, then the project's Assets (no number, never an active module): its use shows as "Assets"
    modules = [dict(project, main=True)] + [dict(m, main=False) for m in db.all(
        "SELECT * FROM projects WHERE parent_id = ? AND deleted IS NULL ORDER BY (kind = 'assets'), id", (root,))]
    ids = [m["id"] for m in modules]
    marks = ", ".join("?" * len(ids))
    period = period if period in PERIODS else "7"
    start, end = _period(period)
    before = start - (end - start)
    # Everybody's (totals) or only the reader's own: one query for each table, never one for each module.
    who, whose = ("", ()) if totals else ("user_id = ? AND ", (user["id"],))
    # What a job spent is its price less what was given back: the charge itself is written before the job has an id.
    jobs = db.all("SELECT j.id, j.project_id, j.workflow, j.kind, j.status, j.created, j.user_id, j.cost - j.credits_refunded AS spent "
                  "FROM jobs j WHERE {}j.project_id IN ({}) AND j.created >= ? AND j.created < ?".format(who and "j." + who, marks),
                  (*whose, *ids, before, end))
    talks = db.all("SELECT project_id, user_id, created, -amount AS spent FROM credit_events WHERE {}reason = 'agent' AND project_id IN ({}) "
                   "AND created >= ? AND created < ?".format(who, marks), (*whose, *ids, before, end))
    made = db.all("SELECT project_id, user_id, kind, workflow, created FROM generations WHERE {}project_id IN ({}) AND run = '' "
                  "AND created >= ? AND created < ?".format(who, marks), (*whose, *ids, start, end))
    first = {r["project_id"]: r["first"] for r in db.all(
        "SELECT project_id, MIN(created) AS first FROM generations WHERE {}project_id IN ({}) GROUP BY project_id".format(who, marks),
        (*whose, *ids))}
    spends = [(j["project_id"], _asset_type(j["workflow"], j["kind"]), j["created"], j["spent"] or 0, j["user_id"]) for j in jobs] + \
             [(t["project_id"], "llm", t["created"], t["spent"] or 0, t["user_id"]) for t in talks]
    people = {u["id"]: u["name"] or u["email"] for u in db.all(
        "SELECT id, name, email FROM users WHERE id = ANY(?)", (list({x[4] for x in spends} | {g["user_id"] for g in made}),))}
    # Who the project is by, under Contributors and on each module's first generation (Task 29, Fix 13): its maker's
    # email only where every viewer sees that person in the project's members list (sharing.members: in an
    # organization's project the maker shows only while still in it); otherwise the organization's name, or nothing.
    # sharing.members' rule, in two queries (not one for each member): an older project always lists its maker; an
    # organization's lists them only while they are still in the organization.
    if project["org_id"]:
        maker = db.one("SELECT u.email FROM users u JOIN organization_members m ON m.user_id = u.id AND m.org_id = ? WHERE u.id = ?",
                       (project["org_id"], project["user_id"]))
    else:
        maker = db.one("SELECT email FROM users WHERE id = ?", (project["user_id"],))
    organization = db.one("SELECT name FROM organizations WHERE id = ?", (project["org_id"],)) if project["org_id"] else None
    now_spend = [x for x in spends if x[2] >= start]
    spent, spent_before = sum(x[3] for x in now_spend), sum(x[3] for x in spends if x[2] < start)

    days, at = [], start
    while at < end and len(days) < 40:
        days.append(time.strftime("%Y-%m-%d", time.localtime(at)))
        at += 86400
    daily = {day: {t: 0 for t, _ in ASSET_TYPES} for day in days}
    for _, kind, when, credits, _ in now_spend:
        day = time.strftime("%Y-%m-%d", time.localtime(when))
        if day in daily:
            daily[day][kind] += credits
    by_type = {t: {"credits": 0, "generations": 0} for t, _ in ASSET_TYPES}
    for _, kind, _, credits, _ in now_spend:
        by_type[kind]["credits"] += credits
    for g in made:
        by_type[_asset_type(g["workflow"], g["kind"])]["generations"] += 1

    rows = []
    for number, m in enumerate(modules, start=1):
        mine = [x for x in now_spend if x[0] == m["id"]]
        items = [g for g in made if g["project_id"] == m["id"]]
        kinds = {x[1] for x in mine} | {_asset_type(g["workflow"], g["kind"]) for g in items}
        types = {t: {"credits": sum(x[3] for x in mine if x[1] == t), "generations": sum(1 for g in items if _asset_type(g["workflow"], g["kind"]) == t)}
                 for t, _ in ASSET_TYPES}
        # Open a row: use by person and kind of thing made, a subtotal for each person (a Member: only their own rows)
        by_person = {}
        for x in mine:
            if everyone or x[4] == user["id"]:
                person = by_person.setdefault(x[4], {"user_id": x[4], "name": people.get(x[4], ""), "credits": 0, "types": {}})
                person["credits"] += x[3]
                kind = person["types"].setdefault(x[1], {"credits": 0, "generations": 0})
                kind["credits"] += x[3]
        for g in items:
            if everyone or g["user_id"] == user["id"]:
                person = by_person.setdefault(g["user_id"], {"user_id": g["user_id"], "name": people.get(g["user_id"], ""), "credits": 0, "types": {}})
                person["types"].setdefault(_asset_type(g["workflow"], g["kind"]), {"credits": 0, "generations": 0})["generations"] += 1
        assets = m.get("kind") == project_assets.KIND
        rows.append({"id": m["id"], "ref": m["ref"], "number": None if assets else number, "assets": assets,
                     "name": (m["canvas_name"] or MAIN_CANVAS) if m["main"] else project_assets.NAME if assets else m["name"], "main": m["main"],
                     "first": first.get(m["id"]), "generations": len(items), "asset_types": len(kinds),
                     "credits": sum(x[3] for x in mine), "types": {t: v for t, v in types.items() if v["credits"] or v["generations"]},
                     "people": sorted(by_person.values(), key=lambda p: (-p["credits"], p["name"])),
                     # the module's credit limit and its use over all time (Task 14), whatever period is shown
                     "limit": (limits or {}).get("modules", {}).get(m["id"]) if limits else None})
    rows.sort(key=lambda r: (-r["credits"], -r["generations"], r["number"] or len(modules) + 1))
    return {
        "limits": {"may_set": limits["may_set"], "project": limits["project"]} if limits else None,
        "everyone": everyone,
        "project": {"id": root, "ref": project["ref"], "name": project["name"]}, "period": period, "start": start, "end": end,
        "owner": maker["email"] if maker else "", "organization": organization["name"] if organization and not maker else "",
        "spend": spent, "spend_before": spent_before,
        "change": None if not spent_before else round(100 * (spent - spent_before) / spent_before),
        "generations": len(made), "active_modules": sum(1 for r in rows if not r["assets"] and (r["generations"] or r["credits"])),
        # everyone who spent (jobs, the agent) or made something in the period (Task 29, Fix 13: the agent counts too)
        # (a job that failed, was refunded or cancelled spent nothing: it alone does not count)
        "contributors": len({x[4] for x in now_spend if x[3] > 0} | {g["user_id"] for g in made}),
        "types": [{"id": t, "label": label, **by_type[t]} for t, label in ASSET_TYPES],
        "days": days, "daily": [daily[d] for d in days], "modules": rows,
    }


@router.get("/projects/{project_id}/analytics")
async def project_analytics(project_id: int, request: Request, period: str = "7", user: dict = Depends(current_user)):
    """What a project (its modules too) spent and made in a period (today, 7, 30 or month): by day and kind of thing
    made, and by module. Credits are what the jobs cost less their refunds, and the agent's messages in the project."""
    return await offload(project_analytics_data, request.app.state.db, user, project_id, period)


@router.get("/projects/{project_id}/analytics.csv")
async def project_analytics_csv(project_id: int, request: Request, period: str = "7", user: dict = Depends(current_user)):
    found = await offload(project_analytics_data, request.app.state.db, user, project_id, period)
    out = io.StringIO()
    writer = csv.writer(out)
    shown = found["limits"] is not None   # the credit limit and all-time use (Task 14), for those who see them
    money = credit_units.csv_credits   # credits in shown credits (Task 8: 1 credit = ₹1), not the stored units
    writer.writerow(["module", "first generation", "generations", "asset types", credit_units.CSV_HEADER]
                    + [label + " " + credit_units.CSV_HEADER for _, label in ASSET_TYPES]
                    + (["credit limit (1 = INR 1)", "used all time (1 = INR 1)"] if shown else []))
    for r in found["modules"]:
        limit = r.get("limit") or {}
        writer.writerow([r["name"], time.strftime("%Y-%m-%d", time.localtime(r["first"])) if r["first"] else "", r["generations"],
                         r["asset_types"], money(r["credits"])] + [money(r["types"].get(t, {}).get("credits", 0)) for t, _ in ASSET_TYPES]
                        + (["" if limit.get("limit") is None else money(limit["limit"]), money(limit.get("used", 0))] if shown else []))
    name = "".join(c if c.isalnum() else "-" for c in found["project"]["name"]).strip("-") or "project"
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="{}-{}.csv"'.format(name, found["period"])})


@router.post("/projects/{project_id}/duplicate")
async def duplicate_project(project_id: int, request: Request, user: dict = Depends(current_user)):
    """A copy of a project to start again from: its modules (empty canvases of the same names) and its NeuralCore,
    named "<name> copy". What was made stays with the first project."""
    db = request.app.state.db
    row = await offload(_own_project, request, user, project_id)
    if not row["org_id"]:   # a new project is always made in an organization
        raise HTTPException(409, sharing.OLDER)
    with as_everyone():   # the project may be another's, in an organization this owner runs
        root = await db.aone("SELECT * FROM projects WHERE id = ?", (row["parent_id"] or project_id,))
    ref = refs.of_project(None)
    # The credit limits are copied (Task 14); the copy's use starts at 0, its modules being new ones.
    copy = await db.arun("INSERT INTO projects (user_id, name, created, canvas_name, ref, org_id, credit_limit, project_limit, new_module_limit) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (user["id"], (root["name"] + " copy")[:60], time.time(), root["canvas_name"], ref, row["org_id"], root["credit_limit"],
                   root["project_limit"], root["new_module_limit"]))
    with as_everyone():
        modules = await db.aall("SELECT id, name, credit_limit FROM projects WHERE parent_id = ? AND " + project_assets.MODULES_ONLY + " ORDER BY id",
                                (root["id"],))
    new_ids = {}   # every copied NeuralCore entry: {the first project's entry: its copy}
    for m in modules:
        module = await db.arun("INSERT INTO projects (user_id, name, created, parent_id, ref, credit_limit) VALUES (?, ?, ?, ?, ?, ?)",
                        (user["id"], m["name"], time.time(), copy, refs.of_project(copy), m["credit_limit"]))
        new_ids.update(await offload(kit.copy_entries, db, user["id"], m["id"], module) or {})   # each module's NeuralCore is its own
    new_ids.update(await offload(kit.copy_entries, db, user["id"], root["id"], copy) or {})
    # the project's Assets is copied as Assets (never as a module), and the modules' copies of its assets name the copy's
    if await offload(project_assets.duplicate, db, user["id"], root["id"], copy, new_ids):
        await offload(project_assets.relink, db, new_ids)
    return {"id": copy, "ref": ref, "name": (root["name"] + " copy")[:60]}


@router.post("/projects")
async def create_project(body: dict, request: Request, user: dict = Depends(current_user)):
    """{"name", "parent_id"?, "org"?}: a project, or with parent_id a module inside that project (a module holds no
    modules). A new project is always made in an organization the person is in: "org" names it (its ref); with none,
    the only one they are in. Someone in none is refused. A module follows its project's organization."""
    name = str(body.get("name", "")).strip()[:60]
    if not name:
        raise HTTPException(400, "Give the project a name.")
    parent = org = None
    if body.get("parent_id"):
        parent = await offload(_own_project, request, user, body["parent_id"], "creator") if isinstance(body["parent_id"], int) else None
        if parent is None or parent["parent_id"]:
            raise HTTPException(400, "A module goes inside a project, not inside another module.")
    else:
        org = await offload(orgs.pick, request.app.state.db, user, str(body.get("org") or "") or None)
    # A new project's own canvas is its first module, "Module 1"; the modules added to it go on from "Module 2".
    # A module of a shared project is the project owner's, like the project: everyone in it works there.
    ref = refs.of_project(parent and parent["id"])
    with as_everyone():
        # a new module starts with its project's limit for new modules (Task 14; empty: no limit)
        start = (await request.app.state.db.aone("SELECT new_module_limit FROM projects WHERE id = ?", (parent["id"],)))["new_module_limit"] if parent else None
        project_id = await request.app.state.db.arun("INSERT INTO projects (user_id, name, created, parent_id, canvas_name, ref, org_id, credit_limit) "
                                                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                              (parent["owner_id"] if parent else user["id"], name, time.time(), parent and parent["id"],
                                               "" if parent else FIRST_MODULE, ref, org and org["id"], start))
    return {"id": project_id, "ref": ref, "name": name, "parent_id": parent and parent["id"],
            "parent_ref": parent and parent.get("ref"), "org": {"ref": org["ref"], "name": org["name"]} if org else None}


@router.put("/projects/{project_id}")
async def rename_project(project_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    here = await offload(_own_project, request, user, project_id, "manager")
    if here.get("kind") == project_assets.KIND:
        raise HTTPException(400, project_assets.NOT_A_MODULE)
    name = str(body.get("name", "")).strip()[:60]
    if not name:
        raise HTTPException(400, "Give the project a name.")
    outputs = request.app.state.outputs
    before = await offload(outputs.folder_of, project_id)
    with as_everyone():   # a manager's rename of the owner's row: the role was checked above (Task 32: a Manager renames)
        await request.app.state.db.arun("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))
    await offload(outputs.rename, user["id"], before, await offload(outputs.folder_of, project_id))   # its folder (with its modules') takes the new name
    return {"ok": True}


@router.put("/projects/{project_id}/canvas")
async def rename_canvas(project_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """Rename a project's own canvas (shown as "Main canvas" until it is named). Its folder of results takes the name."""
    here = await offload(_own_project, request, user, project_id, "manager")
    if here["parent_id"]:
        raise HTTPException(400, "A module is renamed as a module.")
    name = str(body.get("name", "")).strip()[:60]
    if not name:
        raise HTTPException(400, "Give the canvas a name.")
    outputs = request.app.state.outputs
    before = await offload(outputs.relative, project_id)
    await request.app.state.db.arun("UPDATE projects SET canvas_name = ? WHERE id = ?", ("" if name == MAIN_CANVAS else name, project_id))
    await offload(outputs.rename, user["id"], before, await offload(outputs.relative, project_id))
    return {"ok": True, "name": name}


@router.delete("/projects/{project_id}")
async def delete_project(project_id: int, request: Request, user: dict = Depends(current_user)):
    """Move a project, or a module, to Recently deleted (trash.py): it closes for everyone in it, and nothing of it is
    moved or removed, so a restore within trash_days days gives back its canvas, chats, NeuralCore, Assets and people.
    Its jobs still waiting or running are cancelled (their credits given back), as before. A project takes its modules
    with it. A module: a manager and above; a project: its owner."""
    probe = await offload(_own_project, request, user, project_id, "viewer")
    if probe.get("kind") == project_assets.KIND:   # a project's Assets goes only with its project (which takes it along below)
        raise HTTPException(400, project_assets.NOT_A_MODULE)
    await offload(_own_project, request, user, project_id, "manager" if probe["parent_id"] else "owner")   # a module: a manager; a project: its owner
    state = request.app.state
    people = await offload(sharing.people_of, state.db, project_id)   # who to tell, asked while it is still open to them
    _, places = await offload(trash.bin_project, state, project_id, user["id"])
    await trash.stop_turns(state, places)   # the agent's turns there stop: nothing more is queued in it
    cancelled = await trash.cancel_jobs(state, places)   # a running one stops at its next check; its result is not filed
    for person in people:
        state.notify(person, library_changed=True)
        if not probe["parent_id"]:
            state.hub.forget(person, probe["top_id"])   # gone from who's here at once
    return {"ok": True, "binned": True, "days": trash.days(state), "jobs_cancelled": cancelled}


# ---------------------------------------------------------------- people in a project

@router.get("/projects/{project_id}/members")
async def project_members(project_id: int, request: Request, user: dict = Depends(current_user)):
    """Everyone in a project and their roles, the user's own role, and the roles there are to give. Its owner and
    managers also get how many requests for access wait (`requests`)."""
    db = request.app.state.db
    here = await offload(_own_project, request, user, project_id, "viewer")
    found = {"members": await offload(sharing.members, db, here["top_id"]), "role": here["role"],
             "roles": [{"id": r, "label": sharing.LABELS[r], "about": sharing.ABOUT[r]} for r in sharing.ROLES]}
    if here["org_id"]:   # an organization's project: whether it is opened to the organization, and as what
        top, _ = await offload(sharing.top_of, db, here["top_id"])
        found.update(in_org=True, org_open=top.get("org_open"))
        org = await offload(orgs.by_id, db, here["org_id"])
        acting = await offload(orgs.acting_role, db, here["org_id"], user["id"])
        # the organization, my role there, and the roles I may give when adding someone not in it yet (Task 32)
        found["org"] = {"ref": org["ref"], "name": org["name"], "role": acting,
                        "give": [r for r in orgs.GIVEN if orgs.may_invite(acting, r)] if acting else []} if org else None
    found["may_people"] = await offload(sharing.may_people, db, user["id"], here["top_id"], here["role"])
    if found["may_people"]:
        found["requests"] = await offload(access.count, db, here["top_id"])
        if here["org_id"]:   # the emails a request to invite waits for (Ask to invite pressed): "Asked" beside them
            found["asked"] = await offload(invite_asks.pending_emails, db, here["top_id"])
    return found


@router.get("/people", dependencies=[limited("people", 120, 60)])
async def find_people(request: Request, q: str = "", user: dict = Depends(current_user)):
    """People to suggest in the share dialog, by name or email (at least one letter typed): those who already share a
    project with this user (as its owner or a member), or, for an admin, every account that is on. Never the whole list
    of users to a member. At most 8."""
    q = q.strip().lower()[:80]
    if not q:
        return {"people": []}
    like = "%{}%".format(q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_"))
    match = "(LOWER(u.name) LIKE ? ESCAPE '\\' OR LOWER(u.email) LIKE ? ESCAPE '\\')"
    if user["role"] == "admin":
        sql = "SELECT u.id, u.name, u.email FROM users u WHERE u.id <> ? AND u.disabled = 0 AND " + match + " ORDER BY LOWER(u.name) LIMIT 8"
        params = (user["id"], like, like)
    else:
        # the projects they made before organizations, those they are a member of, and the people of their organizations
        # (a project of an organization they left is not theirs to look through: their places in it went with them)
        sql = ("WITH teams AS (SELECT m.org_id FROM organization_members m JOIN organizations o ON o.id = m.org_id "
               "WHERE m.user_id = ? AND o.deleted IS NULL), "
               "mine AS (SELECT id FROM projects WHERE user_id = ? AND parent_id IS NULL "
               "AND (org_id IS NULL OR org_id IN (SELECT org_id FROM teams)) "
               "UNION SELECT m.project_id FROM project_members m JOIN projects p ON p.id = m.project_id WHERE m.user_id = ? "
               "AND (p.org_id IS NULL OR p.org_id IN (SELECT id FROM organizations WHERE deleted IS NULL))), "
               "near AS (SELECT p.user_id FROM projects p JOIN mine ON mine.id = p.id "
               "UNION SELECT m.user_id FROM project_members m JOIN mine ON mine.id = m.project_id "
               "UNION SELECT m.user_id FROM organization_members m JOIN teams ON teams.org_id = m.org_id) "
               "SELECT u.id, u.name, u.email FROM users u JOIN near ON near.user_id = u.id "
               "WHERE u.id <> ? AND u.disabled = 0 AND " + match + " ORDER BY LOWER(u.name) LIMIT 8")
        params = (user["id"], user["id"], user["id"], user["id"], like, like)
    with as_everyone():   # other people's rows, only those this user already works with (or all, for an admin)
        rows = await request.app.state.db.aall(sql, params)
    return {"people": [{"name": r["name"], "email": r["email"]} for r in rows]}


@router.post("/projects/{project_id}/members", dependencies=[limited("org-invite", 60, 600)])
async def add_members(project_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """{"people": [{"email", "role"}]}: add people to the whole project (all its modules). Someone already in it gets
    the role given. Each email that could not be added comes back with why; the others are added at once. Only those
    who add people there (sharing.may_people). In an organization's project someone not in the organization is not
    added (Task 33, part 4): their problem says so ("not_in_org", "no_account"), with "asked" when a request to invite
    them here waits; the page offers Add to organization (POST /api/orgs/{ref}/people with this project), Make invite
    link or Ask to invite (POST /api/projects/{id}/invite-asks). "viewers": those added as Creator or Manager who are
    Viewers in the organization, with the words to show."""
    db = request.app.state.db
    here = await offload(sharing.require_people, db, user, project_id)
    people = body.get("people") if isinstance(body.get("people"), list) else []
    if not people or len(people) > 50:
        raise HTTPException(400, "Add between 1 and 50 people at a time.")
    people = [p for p in people if isinstance(p, dict)]
    added, problems = await offload(sharing.add, db, here, user, people)
    if any(p.get("not_in_org") for p in problems):
        asked = set(await offload(invite_asks.pending_emails, db, here["top_id"]))
        for p in problems:
            if p.get("not_in_org") and p["email"] in asked:
                p["asked"] = True
    if added:
        await offload(audit.record, request, user, "Shared a project", "project {}".format(here["top_id"]), ", ".join("{} as {}".format(a["email"], a["role"]) for a in added))
    for person in added:
        request.app.state.notify(person["user_id"], library_changed=True)   # the project appears in their list
    return {"added": added, "problems": problems,
            "viewers": await offload(sharing.org_viewers, db, here, added),
            "members": await offload(sharing.members, db, here["top_id"])}


@router.post("/projects/{project_id}/invite-asks", dependencies=[limited("invite-ask", 20, 600)])
async def ask_to_invite(project_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """{"email", "role"}: a Creator who adds people to this project asks the organization's Owner and Managers to
    invite someone not in it (invite_asks.ask). One pending request per email and project: asking again returns it.
    Those who decide are told at once, with what Add people needs to open filled in."""
    state = request.app.state
    here = await offload(sharing.require_people, state.db, user, project_id)
    row, made = await offload(invite_asks.ask, state.db, here, user, body.get("email"), str(body.get("role") or "creator"))
    org = await offload(orgs.by_id, state.db, here["org_id"])
    if made:
        await offload(audit.record, request, user, "Asked to invite someone to an organization", row["email"],
                      "{} as {} in project {}".format(org["ref"], row["role"], here["top_id"]))
        top, _ = await offload(sharing.top_of, state.db, here["top_id"])
        for person in await offload(invite_asks.deciders, state.db, here["org_id"], here["top_id"]):
            acting = await offload(orgs.acting_role, state.db, here["org_id"], person)
            state.say(person, {"org_changed": org["ref"], "invite_ask": {
                "id": row["id"], "org": org["name"], "ref": org["ref"], "email": row["email"], "role": row["role"],
                "org_role": row["org_role"], "project_id": here["top_id"], "project": top["name"],
                "roles": [r for r in orgs.GIVEN if orgs.may_invite(acting, r)], "days": invites.DAYS,
                "text": "{} asks you to invite {} to {} and to the project {} as {}.".format(
                    user["name"], row["email"], org["name"], top["name"], sharing.LABELS[row["role"]])}})
    return {"ok": True, "made": made, "email": row["email"]}


@router.put("/projects/{project_id}/members/{member_id}")
async def change_member(project_id: int, member_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    here = await offload(sharing.require_people, request.app.state.db, user, project_id)
    state = request.app.state
    await offload(sharing.change, state.db, here, member_id, str(body.get("role") or ""))
    state.notify(member_id, library_changed=True)   # their open pages follow the new role (a viewer's canvas is view only)
    state.presence_changed(here["top_id"])          # who's here shows the new role
    return {"members": await offload(sharing.members, state.db, here["top_id"])}


@router.delete("/projects/{project_id}/members/{member_id}")
async def remove_member(project_id: int, member_id: int, request: Request, user: dict = Depends(current_user)):
    """Take someone out of a project, or, for their own id, leave it. What they made there stays in it."""
    here = await offload(_own_project, request, user, project_id, "viewer") if member_id == user["id"] else \
        await offload(sharing.require_people, request.app.state.db, user, project_id)
    if member_id == user["id"] and here["role"] == "owner":
        raise HTTPException(400, "The owner can't leave their own project. Delete it instead.")
    await offload(sharing.change, request.app.state.db, dict(here, role="owner") if member_id == user["id"] else here, member_id, None)
    request.app.state.notify(member_id, library_changed=True)
    request.app.state.hub.forget(member_id, here["top_id"])   # gone from who's here at once, and told nothing more of it
    if getattr(request.app.state, "turns", None) is not None:
        request.app.state.turns.close_followers(member_id)   # a colleague's turn they follow ends now
    return {"members": await offload(sharing.members, request.app.state.db, here["top_id"])}


# ---------------------------------------------------------------- the showcase on the Home page

def _showcase_file(request, key):
    item = showcase.find(request.app.state.db, key)
    path = item and showcase.path_of(request.app.state.showcase_dir, item)
    if not path or not path.is_file():
        raise HTTPException(404, "No such item on the Home page.")
    return item, path


@router.get("/showcase")
async def get_showcase(request: Request, user: dict = Depends(current_user)):
    """What an admin picked for every user's Home page: its sections, and the items in the order they are shown."""
    data = await offload(showcase.load, request.app.state.db)
    return {"sections": data["sections"], "items": [showcase.public(i) for i in data["items"]]}


@router.get("/showcase/{key}/file")
async def showcase_file(key: str, request: Request, download: bool = False, user: dict = Depends(current_user)):
    item, path = await offload(_showcase_file, request, key)
    return FileResponse(path, filename=safe_name(item["name"]) + path.suffix if download else None)


@router.get("/showcase/{key}/poster")
async def showcase_poster(key: str, request: Request, user: dict = Depends(current_user)):
    return await poster_response(request, (await offload(_showcase_file, request, key))[1])
