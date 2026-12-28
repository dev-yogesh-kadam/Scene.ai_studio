"""One shared item's page, /v/<public id>: its details, its poster and its file, for the people who may watch it
(watch.py). The page itself is the studio's (main.py's page paths); these are what it asks for.

Every route asks watch.watchable first, so a wrong id, a deleted item and one the person may not see all get the same
404 and body, and nothing about the item (not its name, project, owner or poster). An old link to a NeuralCore entry
(/api/m/<id> named one too) opens it simply, for whoever its own routes let see it.
"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from .. import watch
from ..db import as_everyone, offload
from ..references import safe_name
from .deps import current_user, limited
from .library import PUBLIC_ID, current_titles, poster_response

router = APIRouter(prefix="/api/v", tags=["watch"])

PRIVATE = {"Cache-Control": "private, no-store"}


def _public_id(ref):
    ref = str(ref or "").split(".", 1)[0].lower()
    if not PUBLIC_ID.fullmatch(ref):
        raise watch.no_such()
    return ref


def _entry(request, user, ref):
    """A NeuralCore entry with this public id the person may see (its own route's rule), or None."""
    from .kit import _keeper_of_entry
    db = request.app.state.db
    with as_everyone():
        entry = db.one("SELECT id, name, kind FROM assets WHERE public_id = ?", (ref,))
    if entry is None:
        return None
    try:
        _keeper_of_entry(request, user, entry["id"], "viewer")
    except HTTPException:
        return None
    return entry


def _file_of(request, row):
    return request.app.state.outputs.folder(row["user_id"]) / row["filename"]


@router.get("/{ref}", dependencies=[limited("watch", 120, 60, by="address")])
async def watch_data(ref: str, request: Request, user: dict = Depends(current_user)):
    """What the page shows: the short details for everyone who may watch; the project, module, models, prompt and
    canvas for people in the project only (watch.details)."""
    ref = _public_id(ref)
    db = request.app.state.db
    row = await offload(watch.by_public_id, db, ref)
    if row is None:
        entry = await offload(_entry, request, user, ref)
        if entry is None:
            raise watch.no_such()
        return _private({"public_id": ref, "name": entry["name"], "kind": entry["kind"], "entry": True, "insider": True,
                         "download": True, "file": "/api/kit/{}/file".format(entry["id"])})
    if not await offload(watch.may_watch, db, user, row):
        raise watch.no_such()
    titles = await offload(current_titles)
    return _private(await offload(watch.details, db, user, row, titles))


def _private(found):
    return JSONResponse(found, headers=PRIVATE)


@router.get("/{ref}/poster", dependencies=[limited("watch-poster", 240, 60, by="address")])
async def watch_poster(ref: str, request: Request, user: dict = Depends(current_user)):
    row = await offload(watch.watchable, request.app.state.db, user, _public_id(ref))
    if row["kind"] not in ("video", "image"):
        raise watch.no_such()
    return await poster_response(request, await offload(_file_of, request, row))


@router.get("/{ref}/file", dependencies=[limited("watch-file", 600, 60, by="address")])
async def watch_file(ref: str, request: Request, download: bool = False, user: dict = Depends(current_user)):
    """The file, in pieces as the player asks (Range: 206). A download is refused to people outside the project when
    the switch of the item is off."""
    db = request.app.state.db
    row = await offload(watch.watchable, db, user, _public_id(ref))
    if download and not await offload(watch.may_download, db, user, row):
        raise HTTPException(403, "Downloads of this video are turned off.")
    path = await offload(_file_of, request, row)
    if not path.is_file():
        raise HTTPException(404, "The file is missing from storage.")
    name = safe_name(row["name"])[:80] + Path(row["filename"]).suffix.lower() if download else None
    return FileResponse(path, filename=name, headers=PRIVATE)
