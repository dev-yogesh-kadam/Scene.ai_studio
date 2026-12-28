"""Sharing one video: its link for the people with access (/v/<public id>), and a public link that anyone with it can
watch without signing in, for a while (/s/<token>).

The Share dialog asks GET /api/library/{id}/share: the /v link ("watch") (anyone who sees the item may copy it) and, for people
in the project with the creator role or above, the public link's state and the download switch. Only they make a
public link (POST, which ends any link the video had), change its choices (PUT: how many days, whether its page shows
the prompt and the model; the address stays) or stop every link of the video, whoever made it (DELETE). Only the
token's hash is kept, so a copy of the database opens nothing and a link is shown once. A link stops when it runs out,
when it is turned off or replaced, when the item is deleted, or while share_days is 0.

/s/<token> is a small page of its own (no session, no sign-in): the same player as /v, from first-party files (the
Content-Security-Policy allows no inline script or style), a title that is the same for every link, noindex and
no-referrer. A view is counted when the video first plays (POST /api/shared/<token>/view), not when a chat app loads
the page for its preview."""

import html
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from .. import audit, core, orgs, sharing, watch
from ..db import as_everyone, offload
from ..references import safe_name
from ..security import token_hash
from .deps import current_user, limited
from .library import _own, current_titles

router = APIRouter(tags=["shares"])

DAY_CHOICES = (7, 30, 90)   # how long a public link may last; never "for ever"
PAGE_FILES = Path(__file__).resolve().parent.parent / "share_page"   # the public page's style and player
# What every public link's page and file is sent with: never kept, never indexed, and the address never passed on.
PUBLIC = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow"}


MOST_DAYS = 365   # the longest a link may last (shares.days CHECK): a larger share_days is taken as this


def _share_days(request):
    days = request.app.state.settings.share_days
    if days <= 0:
        raise HTTPException(403, "Share links are turned off on this studio.")
    return min(days, MOST_DAYS)


def _days(request, asked=None):
    """The days a public link lasts: 7, 30 or 90 (the studio's share_days when not chosen)."""
    default = _share_days(request)
    if asked in (None, ""):
        return default
    if isinstance(asked, bool) or not isinstance(asked, int) or asked not in (*DAY_CHOICES, default):
        raise HTTPException(400, "A public link lasts 7, 30 or 90 days.")
    return asked


def _role(db, user, row):
    """The person's role for sharing the item: its maker counts as its owner, except in an organization's project,
    where the project role decides (sharing.item_role)."""
    return sharing.item_role(db, user["id"], row)


def _links(db, item_id):
    with as_everyone():
        return db.all("SELECT * FROM shares WHERE item_id = ? AND expires > ? ORDER BY created DESC", (item_id, time.time()))


def link_info(request, user, row):
    """What the Share dialog shows for the item: the /v link for everyone who sees it; the public link's state (ends,
    views, its choices) and the download switch for people who may change them (creator and above); the people given
    this one video for the project's owner and managers."""
    db = request.app.state.db
    public_id = core.public_ids(db, "generations", [row["id"]])[row["id"]]
    role = _role(db, user, row)
    may_change = role is not None and sharing.RANK[role] >= sharing.RANK["creator"]
    # Who was let in, their emails and their requests: the project's owner and managers only, by their role in the
    # project (sharing.role_in), never because they made the video.
    project_role = sharing.role_in(db, user["id"], row["project_id"])[0] if row["project_id"] else None
    may_manage = project_role in ("manager", "owner")
    days = min(request.app.state.settings.share_days, MOST_DAYS)
    allowed = orgs.links_allowed(db, row["project_id"])   # its organization may forbid public links (orgs.set_public_links)
    if not allowed:
        days = 0
    found = {"watch": "/v/" + public_id, "public_id": public_id, "name": row["name"], "kind": row["kind"],
             "in_project": bool(row["project_id"]), "role": role, "may_change": may_change, "may_manage": may_manage}
    if may_change:
        links = _links(db, row["id"])
        newest = links[0] if links else None
        found.update(allow_download=bool(row["allow_download"]), public_links=days > 0, org_forbids=not allowed,
                     day_choices=sorted({*DAY_CHOICES, days}) if days > 0 else [], default_days=max(days, 0),
                     public=None if newest is None or days <= 0 else {
                         "expires": max(link["expires"] for link in links), "views": sum(link["views"] for link in links),
                         "days": newest["days"], "show_prompt": bool(newest["show_prompt"])})
    if may_manage:
        found["project_id"] = row["project_id"]   # its requests to watch it are the project's (Requests in the dialog)
        found["people"] = [{"user_id": p["user_id"], "name": p["name"], "email": p["email"], "added": p["created"]}
                           for p in watch.watchers(db, row["id"])]
    return found


@router.get("/api/library/{item_id}/share", dependencies=[limited("share-info", 240, 3600)])
async def share_info(item_id: int, request: Request, user: dict = Depends(current_user)):
    row = await offload(_own, request, user, item_id, "viewer")
    return await offload(link_info, request, user, row)


@router.post("/api/library/{item_id}/share", dependencies=[limited("share", 60, 3600)])
async def make_link(item_id: int, request: Request, user: dict = Depends(current_user)):
    """A new public link to the item ({"days", "show_prompt"}, both optional), which ends every link it had:
    {"path": "/s/<token>", "expires", ...the Share dialog's state}. The token is shown this once. The address in front
    of the path is the studio's, as whoever opens it reaches it (the public one, for someone else)."""
    row = await offload(_own, request, user, item_id, "creator")
    if not await offload(orgs.links_allowed, request.app.state.db, row["project_id"]):
        raise HTTPException(403, "This organization doesn't allow public links. Its Owner or an Admin can allow them.")
    body = await _body(request)
    days = _days(request, body.get("days"))
    show = bool(body.get("show_prompt"))
    token = secrets.token_urlsafe(18)
    now = time.time()
    expires = now + days * 86400
    db = request.app.state.db

    def replace():
        with db.transaction(), as_everyone():
            # the video's row locked first: two New links at once make one live link, never two
            db.one("SELECT id FROM generations WHERE id = ? FOR UPDATE", (row["id"],))
            ended = db.change("DELETE FROM shares WHERE item_id = ?", (row["id"],))
            db.run("INSERT INTO shares (token_hash, user_id, item_id, created, expires, days, show_prompt) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)", (token_hash(token), user["id"], row["id"], now, expires, days, show))
        return ended
    ended = await offload(replace)
    await offload(audit.record, request, user, "Shared a link", row["name"], "{} days{}{}".format(
        days, ", prompt shown" if show else "", ", ended {} older".format(ended) if ended else ""))
    return dict(await offload(link_info, request, user, row), path="/s/" + token, expires=expires)


@router.put("/api/library/{item_id}/share", dependencies=[limited("share-change", 120, 3600)])
async def change_link(item_id: int, request: Request, user: dict = Depends(current_user)):
    """Change the item's sharing: {"allow_download"} (people outside the project may download it), and for a public
    link that is on, {"days"} (counted again from today) and {"show_prompt"}. The link's address stays the same."""
    row = await offload(_own, request, user, item_id, "creator")
    body = await _body(request)
    db = request.app.state.db
    said = []
    if "days" in body or "show_prompt" in body:
        if not await offload(_links, db, row["id"]):
            raise HTTPException(409, "This video has no public link on. Make one first.")
        days = _days(request, body.get("days")) if "days" in body else None
    if "allow_download" in body:
        allow = bool(body["allow_download"])
        with as_everyone():
            await db.arun("UPDATE generations SET allow_download = ? WHERE id = ?", (allow, row["id"]))
        said.append("downloads " + ("on" if allow else "off"))
        row = dict(row, allow_download=allow)
    with as_everyone():
        if "days" in body:
            await db.arun("UPDATE shares SET days = ?, expires = ? WHERE item_id = ? AND expires > ?",
                          (days, time.time() + days * 86400, row["id"], time.time()))
            said.append("{} days from today".format(days))
        if "show_prompt" in body:
            show = bool(body["show_prompt"])
            await db.arun("UPDATE shares SET show_prompt = ? WHERE item_id = ? AND expires > ?", (show, row["id"], time.time()))
            said.append("prompt " + ("shown" if show else "hidden"))
    if said:
        await offload(audit.record, request, user, "Changed sharing", row["name"], ", ".join(said))
    return await offload(link_info, request, user, row)


@router.delete("/api/library/{item_id}/share", dependencies=[limited("share-change", 120, 3600)])
async def stop_links(item_id: int, request: Request, user: dict = Depends(current_user)):
    """Turn off every public link to the item, whoever made it (creator and above)."""
    row = await offload(_own, request, user, item_id, "creator")
    with as_everyone():
        ended = await request.app.state.db.achange("DELETE FROM shares WHERE item_id = ?", (row["id"],))
    await offload(audit.record, request, user, "Turned off the public links", row["name"], "{} ended".format(ended or 0))
    return {"ok": True}


@router.delete("/api/library/{item_id}/access/{person}", dependencies=[limited("share-change", 120, 3600)])
async def remove_watcher(item_id: int, person: int, request: Request, user: dict = Depends(current_user)):
    """Stop someone watching this one video (given by an approved request), for the project's owner and managers."""
    state = request.app.state
    row = await offload(_own, request, user, item_id, "viewer")
    if not row["project_id"]:
        raise HTTPException(404, "They don't have access to this video.")
    await offload(sharing.require, state.db, user, row["project_id"], "manager")
    if not await offload(watch.take_back, state.db, row["id"], person):
        raise HTTPException(404, "They don't have access to this video.")
    await offload(audit.record, request, user, "Removed access to a video", row["name"], "user {}".format(person))
    state.notify(person, library_changed=True)
    return await offload(link_info, request, user, row)


async def _body(request):
    """The JSON object sent with the request, or {} for none."""
    if not (await request.body()).strip():
        return {}
    try:
        found = await request.json()
    except ValueError:
        raise HTTPException(400, "Send a JSON object.")
    if not isinstance(found, dict):
        raise HTTPException(400, "Send a JSON object.")
    return found


def _shared(request, token):
    """The link and the item it opens, or a 404 that says nothing about why."""
    db = request.app.state.db
    with as_everyone():
        link = db.one("SELECT * FROM shares WHERE token_hash = ? AND expires > ?", (token_hash(token), time.time()))
        row = link and db.one("SELECT * FROM generations WHERE id = ?", (link["item_id"],))
    if not link or not row or request.app.state.settings.share_days <= 0 or not orgs.links_allowed(db, row["project_id"]):
        # also: its organization forbids public links now, or was deleted (its links stop, the ones made before too)
        raise HTTPException(404, "This link doesn't work any more.", headers=PUBLIC)
    return link, row


# The page's look and its player, as files of their own: the studio's Content-Security-Policy allows styles and scripts
# only from the site's files (style-src 'self', script-src 'self'), so a <style> or <script> in the page would not run.
SHARE_CSS = (PAGE_FILES / "share.css").read_text(encoding="utf-8")
PLAYER_JS = (PAGE_FILES / "player.js").read_text(encoding="utf-8")


@router.get("/s/share.css", include_in_schema=False)
async def shared_page_style():
    """Before /s/{token}: a token never has a dot in it (token_urlsafe), so this path is never a link's."""
    return Response(SHARE_CSS, media_type="text/css", headers={"Cache-Control": "no-cache"})


@router.get("/s/player.js", include_in_schema=False)
async def shared_page_player():
    return Response(PLAYER_JS, media_type="text/javascript", headers={"Cache-Control": "no-cache"})


def _length(seconds):
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds <= 0:
        return ""
    whole = int(round(seconds))
    return "{}:{:02d}".format(whole // 60, whole % 60)


def _size(size):
    size = size or 0
    if size >= 1e9:
        return "{:.1f} GB".format(size / 1e9)
    if size >= 1e6:
        return "{:.1f} MB".format(size / 1e6)
    return "{} KB".format(round(size / 1e3))


def _date(seconds):
    return time.strftime("%d %B %Y", time.gmtime(seconds)).lstrip("0")


HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer"><title>Shared video · Scene.ai</title>
<meta property="og:title" content="Shared video · Scene.ai"><meta property="og:description" content="Open the link to watch.">
<meta property="og:image" content="{logo}"><meta name="twitter:card" content="summary"><meta name="twitter:image" content="{logo}">
<link rel="icon" href="/img/logo.svg"><link rel="stylesheet" href="/s/share.css">"""
TOP = '<header class="top"><img src="/img/logo.svg" alt="" width="20" height="20"><span>Scene.ai</span></header>'
ENDED_PAGE = "</head><body>" + TOP + """<main class="ended"><h1>This link doesn't work any more.</h1>
<p>It may have run out, or the person who sent it turned it off. Ask them for a new one.</p></main></body></html>"""


def _head(request):
    """The page's head, the same for every link. A preview's picture is the studio's logo, at a full address (the
    public one when set), so a chat app never falls back to a picture of its own choosing from the page."""
    from urllib.parse import urlsplit
    public = request.app.state.settings.public_url
    base = public.rstrip("/") if urlsplit(public).scheme in ("http", "https") else str(request.base_url).rstrip("/")
    return HEAD.replace("{logo}", html.escape(base + "/img/logo.svg"))


@router.get("/s/{token}", response_class=HTMLResponse, dependencies=[limited("shared", 120, 60, by="address")])
async def shared_page(token: str, request: Request):
    """The public link's page. Its title is the same for every link: a chat app's preview never shows the video's
    name or picture. Nothing plays by itself."""
    try:
        link, row = await offload(_shared, request, token)
    except HTTPException:
        return HTMLResponse(_head(request) + ENDED_PAGE, status_code=404, headers=PUBLIC)
    shown = await offload(watch.public_details, request.app.state.db, row, link, await offload(current_titles))
    e = html.escape
    src = "/s/{}/file".format(e(token))
    media = {"video": '<div class="player" data-player><video src="{0}" controls playsinline preload="metadata" '
                      'aria-label="{1}"></video></div>',
             "audio": '<div class="player" data-player><audio src="{0}" controls preload="metadata" '
                      'aria-label="{1}"></audio></div>',
             "image": '<img class="picture" src="{0}" alt="{1}">'}.get(
                 row["kind"], '<a class="btn" href="{0}?download=1">Download the file</a>')
    facts = [("Length", _length(shown.get("duration"))), ("Size", _size(shown.get("size"))),
             ("Date", _date(shown["created"])), ("Shared by", shown.get("shared_by") or "")]
    if shown.get("models"):
        facts.append(("Model" if len(shown["models"]) == 1 else "Models", ", ".join(shown["models"])))
    rows = "".join("<dt>{}</dt><dd>{}</dd>".format(e(k), e(v)) for k, v in facts if v)
    prompt = '<h2>Prompt</h2><p class="prompt">{}</p>'.format(e(shown["prompt"])) if shown.get("prompt") else ""
    download = '<a class="btn" href="{}?download=1" download>{}</a>'.format(
        src, "Download video" if row["kind"] == "video" else "Download") if shown["download"] else ""
    page = _head(request) + '<script src="/s/player.js" defer></script></head><body>' + TOP + """
<main class="watch"><section class="stage">{media}</section>
<aside class="details"><h1>{name}</h1><dl>{rows}</dl>{prompt}
<div class="actions"><button class="btn" type="button" data-share>Share</button>{download}</div>
<p class="said" data-said aria-live="polite"></p>
<input class="link-field" type="text" readonly aria-label="Link to this video" data-link hidden></aside></main>
</body></html>""".format(media=media.format(src, e(row["name"])), name=e(row["name"]), rows=rows, prompt=prompt,
                         download=download)
    return HTMLResponse(page, headers=PUBLIC)


@router.get("/s/{token}/file", dependencies=[limited("shared-file", 600, 60, by="address")])
async def shared_file(token: str, request: Request, download: bool = False):
    _, row = await offload(_shared, request, token)
    if download and not row["allow_download"]:
        raise HTTPException(403, "Downloads of this video are turned off.", headers=PUBLIC)
    path = request.app.state.outputs.folder(row["user_id"]) / row["filename"]
    if not path.is_file():
        raise HTTPException(404, "The file is missing from storage.", headers=PUBLIC)
    name = safe_name(row["name"])[:80] + path.suffix.lower() if download else None
    return FileResponse(path, filename=name, headers=PUBLIC)


@router.post("/api/shared/{token}/view", dependencies=[limited("shared-view", 30, 3600, by="address")])
async def count_view(token: str, request: Request):
    """The public page's video started playing for the first time: one view. A preview that only loads the page counts
    none. The same answer for a link that doesn't work."""
    try:
        link, _ = await offload(_shared, request, token)
    except HTTPException:
        return Response(status_code=204)
    with as_everyone():
        await request.app.state.db.arun("UPDATE shares SET views = views + 1 WHERE token_hash = ?", (link["token_hash"],))
    return Response(status_code=204)
