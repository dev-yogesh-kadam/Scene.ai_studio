"""A project's Assets (project_assets.py): the place of its own where the characters, places, props, voices and scripts
every module can use are kept, and the copies modules take of them.

GET  /api/projects/{id}/assets              the assets, by type, with their looks and the modules each is used in;
                                            ?module=: which of them that module has a copy of. `id`: the project, or
                                            any module of it. A GET never makes the place ("place": null until made).
POST /api/projects/{id}/assets/place        the place (made now if it has none): {"id", "ref"}. The Assets page asks it
                                            when it opens, and every add before it writes into it (POST /api/kit with its
                                            id as project_id: an upload, a library item, a script)
POST /api/projects/{id}/assets/use          {"module", "assets": [ids]}: copies of these assets in that module's
                                            NeuralCore, linked to them; one taken twice is the copy it has. Free.
GET  /api/projects/{id}/assets/module       ?module= (default: Module 1): what a module holds, to choose from
POST /api/projects/{id}/assets/take         {"module", "items": [library ids], "entries": [NeuralCore ids]}: copied into
                                            Assets; the module doesn't change ("Choose from Module 1", "From a module")
POST /api/kit/{id}/to-assets                a module's NeuralCore entry kept in its project's Assets ("Save to project
                                            assets")
POST /api/kit/{id}/update-copy              a module's copy of an asset brought up to the asset's newest version
                                            ("Update"): its file and fields copied again. Free; nothing is read again.
POST /api/kit/{id}/keep-copy                "Keep this one": the module keeps its version, and is not offered this one again

Rights are the project's (sharing.py): a viewer looks, a creator or more adds and takes. Someone not in the project
(another project's, another organization's) gets the same 404 as for a project that isn't there.
"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import kit, project_assets, sharing
from ..db import as_everyone, offload
from .deps import current_user, json_object, limited

router = APIRouter(prefix="/api", tags=["assets"])
MOST_AT_ONCE = 50   # assets, items or entries in one request


def _ids(value, what):
    if not isinstance(value, list) or len(value) > MOST_AT_ONCE or not all(isinstance(i, int) and not isinstance(i, bool) for i in value):
        raise HTTPException(400, "{} is a list of up to {} ids.".format(what, MOST_AT_ONCE))
    return list(dict.fromkeys(value))


def _top(db, user, project_id, need):
    """(the project, as sharing.require gives it, the user's role in it) for any id of the project or its modules."""
    here = sharing.require(db, user, project_id, need)
    return sharing.require(db, user, here["top_id"], need)


def _module(db, user, top, module_id, need):
    """A module of this project (or its own canvas, Module 1) where the user's role is `need` or more. Never its Assets."""
    if isinstance(module_id, bool) or not isinstance(module_id, int) or not module_id:
        raise HTTPException(400, "Name the module.")
    found = sharing.require(db, user, module_id, need)
    if found["top_id"] != top["id"] or found.get("kind") != "module":
        raise HTTPException(404, "No such module in this project.")
    return found


def _overview(db, user, project_id, module_id=None):
    top = _top(db, user, project_id, "viewer")
    may_add = sharing.RANK[top["role"]] >= sharing.RANK["creator"]
    place = project_assets.place_of(db, top["id"])   # a GET never makes it: /place does (the Assets page, an add)
    module = _module(db, user, top, module_id, "viewer") if module_id else None
    found = project_assets.listing(db, top["owner_id"], place, top["id"], module and module["id"])
    modules = project_assets.modules(db, top["id"])
    with as_everyone():   # Module 1's files, for "Choose from Module 1" in an empty Assets
        first = db.one("SELECT COUNT(*) AS n FROM generations WHERE project_id = ? AND run = '' AND kind IN ('image', 'video', 'audio', 'text')",
                       (top["id"],))["n"]
        covers = db.all("SELECT id, kind FROM generations WHERE project_id = ? AND run = '' AND kind IN ('image', 'video') "
                        "ORDER BY created DESC LIMIT 6", (top["id"],))
    updated = max((one["created"] for e in found["entries"] for one in [e, *e["looks"]]), default=None)
    return dict(found, place={"id": place["id"], "ref": place["ref"], "name": project_assets.NAME} if place else None,
                project={"id": top["id"], "ref": top["ref"], "name": top["name"], "role": top["role"]},
                may_add=may_add, modules=modules, updated=updated,
                module_one={"items": first, "covers": [dict(c) for c in covers]})


@router.get("/projects/{project_id}/assets")
async def project_assets_list(project_id: int, request: Request, module: int = 0, user: dict = Depends(current_user)):
    return await offload(_overview, request.app.state.db, user, project_id, module or None)


@router.post("/projects/{project_id}/assets/place")
async def assets_place(project_id: int, request: Request, user: dict = Depends(current_user)):
    db = request.app.state.db
    top = await offload(_top, db, user, project_id, "creator")
    place = await offload(project_assets.ensure, db, top["id"])
    return {"id": place["id"], "ref": place["ref"], "name": project_assets.NAME}


@router.post("/projects/{project_id}/assets/use", dependencies=[limited("assets-use", 60, 600)])
async def use_assets(project_id: int, request: Request, user: dict = Depends(current_user)):
    """Copies of assets in a module's NeuralCore. Free: nothing is charged and no model reads them again."""
    from ..memory import kit_row
    state = request.app.state
    body = await json_object(request)
    asset_ids = _ids(body.get("assets"), "assets")
    top = await offload(_top, state.db, user, project_id, "viewer")
    module = await offload(_module, state.db, user, top, body.get("module"), "creator")
    place = await offload(project_assets.place_of, state.db, top["id"])
    if place is None or not asset_ids:
        raise HTTPException(404, "That asset is not in this project's Assets.")
    done = await offload(project_assets.use_in_module, state.db, state.assets_dir,
                         top["owner_id"], place, module["id"], asset_ids)
    with as_everyone():
        rows = [await offload(kit.entry, state.db, top["owner_id"], i) for i in done["added"] + done["already"]]
    return dict(done, entries=[kit_row(r) for r in rows if r])


def _module_holds(db, user, project_id, module_id):
    top = _top(db, user, project_id, "creator")
    module = _module(db, user, top, module_id or top["id"], "creator")
    with as_everyone():
        items = db.all("SELECT id, name, kind, created FROM generations WHERE project_id = ? AND run = '' "
                       "AND kind IN ('image', 'video', 'audio', 'text') ORDER BY created DESC LIMIT 200", (module["id"],))
    from ..memory import kit_row
    entries = [kit_row(e) for e in kit.entries(db, user["id"], module["id"])]
    name = next((m["name"] for m in project_assets.modules(db, top["id"]) if m["id"] == module["id"]), module["name"])
    return {"module": {"id": module["id"], "ref": module["ref"], "name": name}, "items": [dict(i) for i in items], "entries": entries}


@router.get("/projects/{project_id}/assets/module")
async def module_holds(project_id: int, request: Request, module: int = 0, user: dict = Depends(current_user)):
    """What a module holds (its files and its NeuralCore entries), to choose which become assets. Module 1 by default."""
    return await offload(_module_holds, request.app.state.db, user, project_id, module or None)


@router.post("/projects/{project_id}/assets/take", dependencies=[limited("assets-take", 30, 600)])
async def take_from_module(project_id: int, request: Request, user: dict = Depends(current_user)):
    """Files and NeuralCore entries of a module copied into the project's Assets: the module doesn't change. Each file
    becomes an asset of the type given ("type", default by its kind), named as it is."""
    from .kit import describe_soon
    state = request.app.state
    body = await json_object(request)
    items, entries = _ids(body.get("items") or [], "items"), _ids(body.get("entries") or [], "entries")
    top = await offload(_top, state.db, user, project_id, "creator")
    module = await offload(_module, state.db, user, top, body.get("module") or top["id"], "creator")
    place = await offload(project_assets.ensure, state.db, top["id"])
    keeper = top["owner_id"]
    folder = state.assets_dir / str(keeper)
    added = []
    for item_id in items:
        with as_everyone():
            row = await state.db.aone("SELECT * FROM generations WHERE id = ? AND project_id = ?", (item_id, module["id"]))
        source = (await offload(state.outputs.folder, row["user_id"])) / row["filename"] if row else None
        if source is None or not source.is_file():
            raise HTTPException(404, "No such file in {}.".format(module["name"] or "that module"))
        tag = kit.tag_of(body.get("type") or {"audio": "voice", "text": "script"}.get(row["kind"], "other"))
        with as_everyone():   # copied by its path, in pieces: never a whole file in memory
            added.append(await offload(kit.add_file, state.db, folder, keeper, place["id"], source, Path(row["filename"]).name,
                                       row["kind"], row["name"], tag, False, True, row.get("about") or "", made_from=row["id"], origin="module"))
    for entry_id in entries:
        with as_everyone():
            entry = await state.db.aone("SELECT * FROM assets WHERE id = ? AND project_id = ? AND user_id = ?", (entry_id, module["id"], keeper))
        if entry is None:
            raise HTTPException(404, "No such NeuralCore entry in {}.".format(module["name"] or "that module"))
        added.append(await offload(project_assets.save_from_module, state.db, state.assets_dir, keeper, place, dict(entry)))
    with as_everyone():
        describe_soon(request, {"id": keeper}, place["id"], user)
    return {"place": {"id": place["id"], "ref": place["ref"]}, "added": [a for a in dict.fromkeys(added) if a]}


@router.post("/kit/{asset_id}/to-assets", dependencies=[limited("assets-take", 30, 600)])
async def save_to_assets(asset_id: int, request: Request, user: dict = Depends(current_user)):
    """A module's NeuralCore entry kept in its project's Assets ("Save to project assets"): {"asset": its id there}."""
    state = request.app.state
    with as_everyone():
        entry = await state.db.aone("SELECT * FROM assets WHERE id = ?", (asset_id,))
    if entry is None or not entry["project_id"]:
        raise HTTPException(404, "No such NeuralCore entry.")
    module = await offload(sharing.require, state.db, user, entry["project_id"], "creator")
    if module.get("kind") != "module" or entry["user_id"] != module["owner_id"]:
        raise HTTPException(404, "No such NeuralCore entry.")
    place = await offload(project_assets.ensure, state.db, module["top_id"])
    made = await offload(project_assets.save_from_module, state.db, state.assets_dir, module["owner_id"], place, dict(entry))
    return {"asset": made, "place": {"id": place["id"], "ref": place["ref"]}}


def _module_copy(db, user, entry_id):
    """(the module, as sharing.require gives it, for a creator or more) of a module's copy of an asset: a 404 for
    anything else, and for someone not let in."""
    with as_everyone():
        entry = db.one("SELECT id, user_id, project_id, source_asset_id, look_of FROM assets WHERE id = ?", (entry_id,))
    if entry is None or not entry["project_id"] or not entry["source_asset_id"] or entry["look_of"]:
        raise HTTPException(404, "That entry is not a copy of a project asset.")
    module = sharing.require(db, user, entry["project_id"], "creator")
    if module.get("kind") != "module" or entry["user_id"] != module["owner_id"]:
        raise HTTPException(404, "That entry is not a copy of a project asset.")
    place = project_assets.place_of(db, module["top_id"])   # and who may see the project's Assets (not a guest of this module alone)
    if place is None or sharing.role_in(db, user["id"], place["id"])[0] is None:
        raise HTTPException(404, "That entry is not a copy of a project asset.")
    return module


@router.post("/kit/{entry_id}/update-copy", dependencies=[limited("assets-use", 60, 600)])
async def update_copy(entry_id: int, request: Request, user: dict = Depends(current_user)):
    """Update: the module's copy brought up to the asset's newest version. Free: nothing is charged, no model reads it."""
    from ..memory import kit_row
    state = request.app.state
    body = await json_object(request) if await request.body() else {}
    module = await offload(_module_copy, state.db, user, entry_id)
    keeper = module["owner_id"]
    # {"confirm": true}: the person was told that Update replaces the changes made to the copy in this module
    with as_everyone():
        was = await offload(kit.entry, state.db, keeper, entry_id)
    done = await offload(project_assets.update_copy, state.db, state.assets_dir / str(keeper), keeper, entry_id,
                         body.get("confirm") is True)
    with as_everyone():
        row = await offload(kit.entry, state.db, keeper, done)
    if was and row and was["filename"] != row["filename"]:   # Task 52B: results made before this say so (made_with.py)
        from .. import made_with
        await offload(made_with.mark_file, state.db, done)
        with as_everyone():
            row = await offload(kit.entry, state.db, keeper, done)
    return {"entry": kit_row(row)}


@router.post("/kit/{entry_id}/keep-copy", dependencies=[limited("assets-use", 60, 600)])
async def keep_copy(entry_id: int, request: Request, user: dict = Depends(current_user)):
    """Keep this one: the module keeps the version it has; the notice comes back with the asset's next version."""
    state = request.app.state
    module = await offload(_module_copy, state.db, user, entry_id)
    await offload(project_assets.keep_this_one, state.db, module["owner_id"], entry_id)
    return {"ok": True}
