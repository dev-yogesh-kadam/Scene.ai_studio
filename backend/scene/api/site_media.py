"""Site media (site_media.py, Task 28): the clips and pictures of the landing page and Home, uploaded in the console.

GET    /api/site-media                    public (the landing asks it signed out): {version, places}, no-cache + ETag
GET    /api/site-media/file/<key>.<ext>   one file of an item in the list: kept a year by browsers (immutable: a new
                                          file, a new key), 10 minutes by a CDN (Cloudflare), so a deleted file goes

The console's, an admin's only (staff.ADMIN_ONLY), each change in the audit log:
GET    /api/admin/site-media              the same, with each item's file name and every place's limit
POST   /api/admin/site-media?place=...    multipart "file", "title", "sentence", "label", "note" (and "place", when
                                          the address has none): at the end of the place
PUT    /api/admin/site-media/order        {place, keys: [...]}
PUT    /api/admin/site-media/{key}        {title?, sentence?, label?, note?, place?} (a new place: at its end)
DELETE /api/admin/site-media/{key}        the item and its files
"""

import asyncio
import hashlib
import json
import logging
import weakref

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response

from .. import audit, site_media
from ..db import offload
from .deps import admin_user, json_object

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/site-media", tags=["site-media"])
admin_router = APIRouter(prefix="/api/admin/site-media", tags=["admin"])

# Browsers keep a file a year (its key changes with its content). The studio is reached through Cloudflare, which keeps
# .mp4 and .webp at its edge: told to keep them 10 minutes only, so a deleted file is gone from it by then.
FILE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable",
                "CDN-Cache-Control": "max-age=600", "Cloudflare-CDN-Cache-Control": "max-age=600"}
LIST_HEADERS = {"Cache-Control": "no-cache"}
NOT_THERE = {"Cache-Control": "no-store"}
FORM_SLACK = 1024 * 1024   # the form's words and the multipart's own bytes, beside the file
RECEIVING_AT_ONCE = 2   # uploads whose bytes are being received at once (their conversion has its own limit, 2)
_receiving = weakref.WeakKeyDictionary()   # one gate per event loop


def _receiving_gate():
    loop = asyncio.get_running_loop()
    if loop not in _receiving:
        _receiving[loop] = asyncio.Semaphore(RECEIVING_AT_ONCE)
    return _receiving[loop]


async def tidy(state):
    """Files of the site media that no item names, and work files a stopped conversion left (site_media.sweep): at
    start-up and after each delete. It never fails what called it."""
    try:
        removed = await asyncio.to_thread(site_media.sweep, state.site_media_dir, state.site_media_work,
                                          lambda: site_media.listed_keys(state.db))
        if removed:
            log.info("Site media: tidied away %s", ", ".join(removed))
    except Exception as error:
        log.warning("Site media: the tidy-up failed: %s", error)


def _refused(error):
    return HTTPException(error.status, str(error))


def _etag(body):
    return 'W/"{}"'.format(hashlib.sha256(body).hexdigest()[:24])


def _matches(request, tag):
    asked = request.headers.get("if-none-match") or ""
    return any(t.strip() in (tag, tag[2:], "*") for t in asked.split(","))


# ---------------------------------------------------------------- public

@router.get("")
async def read_site_media(request: Request):
    """Every place with items, in order: what the landing and Home show. No sign-in; nothing of anyone's library."""
    data = await offload(site_media.load, request.app.state.db)
    body = json.dumps(site_media.public(data), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tag = _etag(body)
    headers = dict(LIST_HEADERS, ETag=tag)
    if _matches(request, tag):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


@router.get("/file/{name}")
async def site_media_file(name: str, request: Request):
    """A file of an item in the list, and nothing else: the name is looked up in the list, never joined to a path."""
    path = await offload(site_media.find_file, request.app.state.db, request.app.state.site_media_dir, name)
    if path is None:
        raise HTTPException(404, "No such file.", headers=NOT_THERE)
    return FileResponse(path, media_type=site_media.media_type(path), headers=FILE_HEADERS)


# ---------------------------------------------------------------- the console

def _console_view(request):
    return site_media.for_console(site_media.load(request.app.state.db))


@admin_router.get("")
async def console_site_media(request: Request, user: dict = Depends(admin_user)):
    return await offload(_console_view, request)


async def _received(request, asked):
    """Read the form and copy its file into the work folder. Returns (place, fields, kind, suffix, label, source)."""
    state = request.app.state
    form = await request.form(max_files=1, max_fields=10)
    try:
        upload = form.get("file")
        if not hasattr(upload, "filename"):
            raise HTTPException(400, "Choose a file to upload.")
        given = form.get("place")
        if asked is not None and isinstance(given, str) and given and given != asked:
            raise HTTPException(400, "The place was given twice, and differently.")
        place = asked if asked is not None else given if isinstance(given, str) else ""
        fields = {f: form.get(f) for f in site_media.FIELDS if isinstance(form.get(f), str)}
        if asked is None:   # named in the form only: its room is known now
            await offload(site_media.check_room, state.db, place)
        kind, suffix = site_media.kind_of(upload.filename)   # from the whole name; the label is only shown
        label = site_media.display_name(upload.filename)
        if (upload.size or 0) > site_media.most_bytes(kind):
            raise site_media.too_large(label, kind)
        source = await asyncio.to_thread(site_media.receive, upload.file, state.site_media_work, suffix,
                                         site_media.most_bytes(kind), label, kind)
        return place, fields, kind, suffix, label, source
    finally:
        await form.close()


@admin_router.post("")
async def upload_site_media(request: Request, user: dict = Depends(admin_user)):
    """Add an upload at the end of its place: converted first (a video made muted and web-ready, a picture a WebP).
    The place is named in the address, so a full or unknown one is refused before the body is read."""
    state = request.app.state
    asked = request.query_params.get("place")
    source = None
    try:
        if asked is not None:
            await offload(site_media.check_room, state.db, asked)
        try:
            length = int(request.headers.get("content-length") or "")
        except ValueError:
            raise HTTPException(411, "The upload's size was not given. Reload the page and try again.")
        if length > site_media.MAX_VIDEO_BYTES + FORM_SLACK:   # refused before a byte of it is read
            raise HTTPException(413, "This file is larger than {} MB, the most a video may be.".format(
                site_media.MAX_VIDEO_BYTES // site_media.MB))
        async with _receiving_gate():   # held while the bytes arrive, not while they are converted
            place, fields, kind, suffix, label, source = await _received(request, asked)
        made = await asyncio.to_thread(site_media.make, source, kind, suffix, label, state.site_media_dir,
                                       state.site_media_work)
        try:
            item = await offload(site_media.add, state.db, place, made, fields)
        except BaseException:
            await asyncio.to_thread(site_media.delete_files, state.site_media_dir, made)
            raise
        finally:
            site_media.made_listed(made["key"])
    except site_media.SiteMediaError as error:
        raise _refused(error)
    finally:
        if source is not None:
            await asyncio.to_thread(source.unlink, True)
    await offload(audit.record, request, user, "Added site media", place,
                  "{} ({}, {} × {}) as {}".format(item["name"], item["kind"], item["width"], item["height"], item["key"]))
    return await offload(_console_view, request)


@admin_router.put("/order")
async def order_site_media(request: Request, user: dict = Depends(admin_user), body: dict = Depends(json_object)):
    place = body.get("place")
    try:
        keys = await offload(site_media.order, request.app.state.db, place if isinstance(place, str) else "", body.get("keys"))
    except site_media.SiteMediaError as error:
        raise _refused(error)
    await offload(audit.record, request, user, "Reordered site media", place, " ".join(keys))
    return await offload(_console_view, request)


@admin_router.put("/{key}")
async def change_site_media(key: str, request: Request, user: dict = Depends(admin_user), body: dict = Depends(json_object)):
    if not site_media.KEY.fullmatch(key):
        raise HTTPException(404, "No such item in the site media.")
    try:
        was, now, changed = await offload(site_media.change, request.app.state.db, key, body)
    except site_media.SiteMediaError as error:
        raise _refused(error)
    if changed:
        await offload(audit.record, request, user, "Moved site media" if was != now else "Changed site media",
                      "{} → {}".format(was, now) if was != now else now, "{}: {}".format(key, ", ".join(changed)))
    return await offload(_console_view, request)


@admin_router.delete("/{key}")
async def delete_site_media(key: str, request: Request, user: dict = Depends(admin_user)):
    if not site_media.KEY.fullmatch(key):
        raise HTTPException(404, "No such item in the site media.")
    state = request.app.state
    try:
        place, item = await offload(site_media.remove, state.db, key)
    except site_media.SiteMediaError as error:
        raise _refused(error)
    # In the log first: out of the list, the item is gone for the pages, whatever happens to its files next.
    await offload(audit.record, request, user, "Removed site media", place, "{} ({})".format(item.get("name") or "", key))
    await asyncio.to_thread(site_media.delete_files, state.site_media_dir, item)   # one held open is left for tidy
    await tidy(state)
    return await offload(_console_view, request)
