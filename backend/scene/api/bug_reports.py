"""Report a bug (bug_reports.py): the studio's form sends a report here, it is kept at once and answered with its number
(BUG-42), and the sender takes it to Slack after; Slack is never called inside the request. The admin console's System
section reads them (GET /api/admin/system/bug-reports), as the system area's rights allow; sending a test message and
sending a failed report again are for an admin only.

Task 33 part 3: the cards the agent offers (bug_offers.py). Nothing is sent without the person's click:
GET  /api/bug-offers?project=&tab=   the person's own cards in an agent tab (open and sent ones)
POST /api/bug-offers/{id}/send       Send report: the draft as it is, through the same checks, hourly limit, table and
                                     Slack sender as the form (a second click answers with the same number)
POST /api/bug-offers/{id}/dismiss    Not now
POST /api/bug-reports with "offer_id": the form opened from See what is sent, edited, files added: sends that card."""

import json
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import bug_offers, bug_reports as reports
from .. import sharing
from ..db import as_everyone, offload
from ..references import media_kind, read_upload
from ..security import is_https
from .deps import admin_user, current_user, limited, project_ref, uploading

router = APIRouter(prefix="/api", tags=["bug-reports"])
admin_router = APIRouter(prefix="/api/admin/system", tags=["admin"])

FORM_SLACK = 1024 * 1024   # the form's fields and the multipart's own bytes, beside the files
SHOWN = 20
TYPES_OF = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
            ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".mkv": "video/x-matroska"}


def _text(form, name, most, label, needed=True):
    value = form.get(name)
    value = value.strip() if isinstance(value, str) else ""
    if needed and not value:
        raise HTTPException(400, "{} is needed.".format(label))
    if len(value) > most:
        raise HTTPException(400, "{} can be {:,} characters at most.".format(label, most))
    return value


@router.get("/bug-reports/types")
async def form_facts(request: Request, user: dict = Depends(current_user)):
    """What the form offers and checks: the kinds of bug, and the limits on what is sent."""
    return {"types": reports.types(request.app.state), "title_most": reports.TITLE_MOST,
            "description_most": reports.DESCRIPTION_MOST, "max_files": reports.MAX_FILES, "max_total": reports.MAX_TOTAL}


def _where(db, user, project_id):
    """The names of the project (and module) a report came from, and what is on its canvas, once the user may see it."""
    place = sharing.require(db, user, project_id, "viewer")   # 404 for a project that is not theirs nor shared with them
    with as_everyone():
        parent = db.one("SELECT name FROM projects WHERE id = ?", (place["parent_id"],)) if place.get("parent_id") else None
    names = {"project": parent["name"], "module": place["name"]} if parent else {"project": place["name"], "module": ""}
    return dict(names, canvas=reports.canvas_counts(db, project_id))


def _too_many(db, user_id, now):
    return db.one("SELECT COUNT(*) AS n FROM bug_reports WHERE user_id = ? AND created >= ?", (user_id, now - 3600))["n"] >= reports.PER_HOUR


def _save_row(db, user, project_id, fields, details, files, now, offer_id=None):
    """The report, kept. With `offer_id` (an agent's card, Task 33): in one transaction with the card, which is locked
    first, so a double click (or two windows) sends once: a card already sent answers with its report's id."""
    if offer_id is None:
        return db.run(
            "INSERT INTO bug_reports (user_id, project_id, title, type, description, page, details, files, status, next_try, created) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)",
            (user["id"], project_id or None, fields["title"], fields["type"], fields["description"], fields["page"],
             json.dumps(details), json.dumps(files), now, now))
    with db.transaction():
        card = db.one("SELECT status, report_id FROM bug_offers WHERE id = ? AND user_id = ? FOR UPDATE", (offer_id, user["id"]))
        if card is None:
            raise HTTPException(404, "That report card is gone.")
        if card["status"] == "sent":
            return -(card["report_id"] or 0)   # sent already: nothing new is kept
        if _too_many(db, user["id"], now):
            raise HTTPException(429, TOO_MANY)
        report_id = db.run(
            "INSERT INTO bug_reports (user_id, project_id, title, type, description, page, details, files, status, next_try, created) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)",
            (user["id"], project_id or None, fields["title"], fields["type"], fields["description"], fields["page"],
             json.dumps(details), json.dumps(files), now, now))
        db.run("UPDATE bug_offers SET status = 'sent', report_id = ?, decided = to_timestamp(?) WHERE id = ?",
               (report_id, now, offer_id))
        return report_id


TOO_MANY = "You have sent {} reports in the last hour. Wait a little and send this one then.".format(reports.PER_HOUR)


def _offer_id(value):
    try:
        found = int(str(value or "").strip())
    except ValueError:
        return None
    return found if 0 < found < 2 ** 62 else None


@router.post("/bug-reports", dependencies=[limited("bug-reports", 30, 3600), uploading])
async def send_report(request: Request, user: dict = Depends(current_user)):
    """Multipart: "title", "type", "description", "page" (the path), "build", "width", "height", "ping" (JSON
    {"p50", "p90", "p99", "count"} in ms, or nothing), "project_id" (the canvas, if any) and up to MAX_FILES "files"
    (images and videos, MAX_TOTAL together). Answers {"id", "number"} once the report and its files are kept."""
    state, db = request.app.state, request.app.state.db
    try:
        length = int(request.headers.get("content-length") or "")
    except ValueError:
        raise HTTPException(411, "The report's size was not given. Reload the page and try again.")
    if length > reports.MAX_TOTAL + FORM_SLACK:   # refused before a byte of it is read
        raise HTTPException(413, reports.TOO_LARGE)
    now = time.time()
    if await offload(_too_many, db, user["id"], now):
        # an agent's card sent already (from another window): its number, not the limit (?offer=, as the form sends it)
        sent = await offload(_sent_card, db, user["id"], _offer_id(request.query_params.get("offer")))
        if sent:
            return {"id": sent, "number": reports.number(sent)}
        raise HTTPException(429, TOO_MANY, headers={"Retry-After": "600"})
    form = await request.form(max_files=reports.MAX_FILES + 1, max_fields=21)
    offer_id = _offer_id(form.get("offer_id"))   # Task 33: sent from an agent's card's See what is sent
    fields = {"title": " ".join(_text(form, "title", reports.TITLE_MOST, "A title").split()),
              "type": _text(form, "type", 60, "The kind of bug"),
              "description": _text(form, "description", reports.DESCRIPTION_MOST, "A description"),
              "page": reports.page_path(_text(form, "page", 2000, "The page", needed=False))}
    if fields["type"] not in reports.types(state):
        raise HTTPException(400, "Pick what kind of bug it is from the list.")
    uploads = [f for f in form.getlist("files") if hasattr(f, "filename")]
    if len(uploads) > reports.MAX_FILES:
        raise HTTPException(400, "Attach {} files at most.".format(reports.MAX_FILES))
    if sum(f.size or 0 for f in uploads) > reports.MAX_TOTAL:
        raise HTTPException(413, reports.TOO_LARGE)
    for f in uploads:
        if media_kind(f.filename) not in ("image", "video"):
            raise HTTPException(400, "{} is not an image or a video.".format(f.filename or "A file"))
    project_id = project_ref(form.get("project_id"))
    where = await offload(_where, db, user, project_id) if project_id else {}

    host = request.headers.get("host", "")
    details = {"name": user["name"], "email": user["email"],
               "site": "{}://{}".format("https" if is_https(request) else "http", host) if host else "",
               "build": " ".join(str(form.get("build") or "").split())[:60],
               "browser": reports.browser_of(request.headers.get("user-agent")),
               "user_agent": str(request.headers.get("user-agent") or "")[:300],
               "window": reports.window_of(form.get("width"), form.get("height")),
               "ping": reports.ping_of(form.get("ping")),
               "project": where.get("project", ""), "module": where.get("module", ""), "canvas": where.get("canvas"),
               "failed_jobs": await offload(reports.failed_jobs, state, user["id"], now)}
    if offer_id is not None:   # "Reported with the agent" in the console and on Slack; failed jobs as the card shows them
        details.update(agent=True, offer=offer_id, failed_jobs=_classified(details["failed_jobs"]))

    store, folder, kept, total = state.storage, reports.new_folder(now), [], 0
    try:
        for n, upload in enumerate(uploads, 1):
            data = await read_upload(upload)   # refuses a program named .png; a HEIC photo comes back a JPEG
            total += len(data)
            if total > reports.MAX_TOTAL:
                raise HTTPException(413, reports.TOO_LARGE)
            name = Path(upload.filename).name[:120]
            key = "{}/{}{}".format(folder, n, Path(name).suffix.lower())   # named here: never the user's own name
            await offload(store.save, reports.KIND, key, data)
            kept.append({"key": key, "name": name, "size": len(data), "kind": media_kind(name)})
        report_id = await offload(_save_row, db, user, project_id, fields, details, kept, now, offer_id)
        if report_id < 0:   # the card was sent already (another click or window): its files are not kept
            raise _AlreadySent(-report_id)
    except _AlreadySent as sent:
        for f in kept:
            await offload(store.delete, reports.KIND, f["key"])
        return {"id": sent.report_id, "number": reports.number(sent.report_id)}
    except BaseException:
        for f in kept:   # the row was not kept: nor are its files
            try:
                await offload(store.delete, reports.KIND, f["key"])
            except Exception:
                pass
        raise
    sender = getattr(state, "bug_sender", None)
    if sender is not None:
        sender.wake()
    if offer_id is not None:
        await offload(_told_about, state, user["id"], offer_id)
    return {"id": report_id, "number": reports.number(report_id)}


class _AlreadySent(Exception):
    def __init__(self, report_id):
        super().__init__(report_id)
        self.report_id = report_id


# ---------------------------------------------------------------- the agent's cards (Task 33)

def _card_of(db, user_id, offer_id):
    """The person's own card (own rows: someone else's is not found), with its project's names, or 404."""
    row = db.one("SELECT * FROM bug_offers WHERE id = ? AND user_id = ?", (offer_id, user_id))
    if row is None:
        raise HTTPException(404, "That report card is gone.")
    return row


def _sent_card(db, user_id, offer_id):
    """The report a card of this person became, when it was sent already; else None."""
    if not offer_id:
        return None
    row = db.one("SELECT report_id FROM bug_offers WHERE id = ? AND user_id = ? AND status = 'sent'", (offer_id, user_id))
    return row["report_id"] if row else None


def _classified(jobs):
    """The failed jobs a card sends: id, model, time and a fixed classification of the error, never its words."""
    return [{"id": j["id"], "model": j["model"], "at": j["at"], "error": bug_offers.classify(j.get("error"))} for j in jobs]


async def _card_facts(request, user, project_id, now):
    """What the server adds to a card's report, the same for Send report and See what is sent (read only there):
    who, the page, the browser, the project and its canvas, and the failed jobs of the last hour, classified."""
    state, db = request.app.state, request.app.state.db
    where = {}
    if project_id:
        try:
            where = await offload(_where, db, user, project_id)
        except HTTPException:   # no longer theirs to see: sent without its names
            project_id = None
    host = request.headers.get("host", "")
    details = {"name": user["name"], "email": user["email"],
               "site": "{}://{}".format("https" if is_https(request) else "http", host) if host else "",
               "build": "", "browser": reports.browser_of(request.headers.get("user-agent")),
               "user_agent": str(request.headers.get("user-agent") or "")[:300], "window": "", "ping": None,
               "project": where.get("project", ""), "module": where.get("module", ""), "canvas": where.get("canvas"),
               "failed_jobs": _classified(await offload(reports.failed_jobs, state, user["id"], now))}
    return project_id, details


def _told_about(state, user_id, offer_id):
    row = state.db.one("SELECT project_id, tab FROM bug_offers WHERE id = ?", (offer_id,))
    if row:
        bug_offers.tell(state, user_id, row["project_id"], row["tab"])


@router.get("/bug-offers")
async def offers_in_tab(request: Request, project: int = 0, tab: str = "", user: dict = Depends(current_user)):
    """The person's own cards in one agent tab, the oldest first: {"offers": [{"id", "status", "turn", "plan", "number",
    "title", "type", "description"}]}. Another member's cards are never listed."""
    if project:
        await offload(sharing.require, request.app.state.db, user, project, "viewer")
    return {"offers": await offload(bug_offers.listed, request.app.state.db, user["id"], project or None, tab[:100])}


@router.post("/bug-offers/{offer_id}/send", dependencies=[limited("bug-reports", 30, 3600)])
async def send_offer(offer_id: int, request: Request, user: dict = Depends(current_user)):
    """Send report: the card's draft as the server made it, as the form would send it (the same checks, hourly limit,
    table and Slack sender), marked as reported with the agent. A card sent already answers with its number. Answers
    {"id", "number"}; at the hourly limit, 429 and the draft is kept."""
    state, db = request.app.state, request.app.state.db
    row = await offload(_card_of, db, user["id"], offer_id)
    if row["status"] == "sent" and row["report_id"]:
        return {"id": row["report_id"], "number": reports.number(row["report_id"])}
    draft = row["draft"] if isinstance(row["draft"], dict) else json.loads(row["draft"] or "{}")
    now = time.time()
    if await offload(_too_many, db, user["id"], now):
        raise HTTPException(429, TOO_MANY, headers={"Retry-After": "600"})
    project_id, details = await _card_facts(request, user, row["project_id"], now)
    details.update(agent=True, offer=offer_id)
    type_ = draft.get("type") if draft.get("type") in reports.types(state) else "Other"
    fields = {"title": " ".join(str(draft.get("title") or "A problem in the agent chat").split())[:reports.TITLE_MOST],
              "type": type_, "description": str(draft.get("description") or "")[:reports.DESCRIPTION_MOST] or "No description.",
              "page": "/canvas"}
    report_id = await offload(_save_row, db, user, project_id, fields, details, [], now, offer_id)
    if report_id < 0:
        return {"id": -report_id, "number": reports.number(-report_id)}
    sender = getattr(state, "bug_sender", None)
    if sender is not None:
        sender.wake()
    await offload(_told_about, state, user["id"], offer_id)
    return {"id": report_id, "number": reports.number(report_id)}


@router.get("/bug-offers/{offer_id}/facts")
async def offer_facts(offer_id: int, request: Request, user: dict = Depends(current_user)):
    """See what is sent: what the server adds to the card's report, shown read only beside the editable form, so what
    is shown is what is sent: {"name", "email", "page", "browser", "project", "module", "canvas", "failed_jobs"}."""
    row = await offload(_card_of, request.app.state.db, user["id"], offer_id)
    _, details = await _card_facts(request, user, row["project_id"], time.time())
    return {k: details[k] for k in ("name", "email", "browser", "project", "module", "canvas", "failed_jobs")}


@router.post("/bug-offers/{offer_id}/dismiss")
async def dismiss_offer(offer_id: int, request: Request, user: dict = Depends(current_user)):
    """Not now: the card goes, and the same problem in the same project is not offered again for a day."""
    db = request.app.state.db
    row = await offload(_card_of, db, user["id"], offer_id)
    if row["status"] == "offered":
        await db.arun("UPDATE bug_offers SET status = 'dismissed', decided = to_timestamp(?) WHERE id = ? AND status = 'offered'",
                      (time.time(), offer_id))
    await offload(_told_about, request.app.state, user["id"], offer_id)
    return {"ok": True}


# ---------------------------------------------------------------- the console

def _admin_only(user):
    if user["role"] != "admin":
        raise HTTPException(403, "Only an admin can do this.")


def _listed(row):
    files = row["files"]
    return {"id": row["id"], "number": reports.number(row["id"]), "title": row["title"], "type": row["type"],
            "status": row["status"], "created": row["created"], "sent": row["sent"], "attempts": row["attempts"],
            "last_error": reports.plain(row["last_error"]) if row["last_error"] and row["status"] != "sent" else "",
            "email": row["details"].get("email", ""), "name": row["details"].get("name", ""),
            "files": len(files), "agent": bool(row["details"].get("agent"))}


def _card(db, settings):
    with as_everyone():
        rows = [reports._row(r) for r in db.all(
            "SELECT id, title, type, status, created, sent, attempts, last_error, details, files FROM bug_reports "
            "ORDER BY created DESC, id DESC LIMIT ?", (SHOWN,))]
        waiting = db.one("SELECT COUNT(*) AS n, MIN(created) AS oldest FROM bug_reports WHERE status = 'waiting'")
        failed = db.one("SELECT COUNT(*) AS n FROM bug_reports WHERE status = 'failed'")["n"]
        last = db.one("SELECT last_error FROM bug_reports WHERE status <> 'sent' AND last_error <> '' "
                      "ORDER BY next_try DESC LIMIT 1")
    problem = reports.problem_of(db)
    code = (problem or {}).get("code") or (last or {}).get("last_error") or ""
    return {"connected": reports.connected(settings), "channel": settings.slack_bug_channel if reports.connected(settings) else "",
            "waiting": waiting["n"], "oldest_waiting": waiting["oldest"], "failed": failed,
            "problem": reports.plain(code) if reports.connected(settings) else reports.plain("not_connected"),
            "reports": [_listed(r) for r in rows]}


@admin_router.get("/bug-reports")
async def card(request: Request, user: dict = Depends(admin_user)):
    """The console's Bug reports card: whether Slack is set up, how many wait, the last problem in plain words, and
    the newest SHOWN reports."""
    return dict(await offload(_card, request.app.state.db, request.app.state.settings), may_send=user["role"] == "admin")


def _one(db, report_id):
    with as_everyone():
        row = db.one("SELECT * FROM bug_reports WHERE id = ?", (report_id,))
    if row is None:
        raise HTTPException(404, "No such report.")
    return reports._row(row)


@admin_router.get("/bug-reports/{report_id}")
async def read_report(report_id: int, request: Request, user: dict = Depends(admin_user)):
    """One report whole: what the user wrote, what came with it, its files, and the message Slack gets."""
    state = request.app.state
    row = await offload(_one, state.db, report_id)
    files = [{"n": n, "name": f["name"], "size": f["size"], "kind": f["kind"], "removed": bool(f.get("removed")),
              "url": "" if f.get("removed") else "/api/admin/system/bug-reports/{}/files/{}".format(report_id, n)}
             for n, f in enumerate(row["files"], 1)]
    details = {k: v for k, v in row["details"].items() if k != "user_agent"}
    return dict(_listed(row), description=row["description"], page=row["page"], details=details, files=files,
                user_agent=row["details"].get("user_agent", ""), message=reports.message(row, state.settings))


@admin_router.get("/bug-reports/{report_id}/files/{n}")
async def report_file(report_id: int, n: int, request: Request, user: dict = Depends(admin_user)):
    """A report's file, for the console only: its type from the checked name, never sniffed, kept out of caches,
    sandboxed should it be opened on its own."""
    state = request.app.state
    row = await offload(_one, state.db, report_id)
    if not 1 <= n <= len(row["files"]) or row["files"][n - 1].get("removed"):
        raise HTTPException(404, "That file is gone.")
    f = row["files"][n - 1]
    kind = TYPES_OF.get(Path(f["key"]).suffix.lower())
    if kind is None:
        raise HTTPException(404, "That file is gone.")
    response = state.storage.response(reports.KIND, f["key"], headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox", "Content-Disposition": "inline"})
    response.media_type = kind
    response.headers["content-type"] = kind
    return response


@admin_router.post("/bug-reports/test")
async def send_test(request: Request, user: dict = Depends(admin_user)):
    """A test message to the channel, at once: {"ok": true}, or what Slack said, in plain words."""
    _admin_only(user)
    state = request.app.state
    code = await reports.test_message(state)
    if code:
        raise HTTPException(400, reports.plain(code))
    sender = getattr(state, "bug_sender", None)
    if sender is not None:   # it works: reports held back by a problem go now
        sender.paused_until = 0
        sender.wake()
    return {"ok": True}


@admin_router.post("/bug-reports/{report_id}/send-again")
async def send_again(report_id: int, request: Request, user: dict = Depends(admin_user)):
    """A report that failed, put back in line at once."""
    _admin_only(user)
    state = request.app.state
    row = await offload(_one, state.db, report_id)
    if row["status"] != "failed":
        raise HTTPException(400, "Only a report that failed can be sent again.")
    await state.db.arun("UPDATE bug_reports SET status = 'waiting', attempts = 0, next_try = ?, last_error = '' "
                        "WHERE id = ?", (time.time(), report_id))
    sender = getattr(state, "bug_sender", None)
    if sender is not None:
        sender.wake()
    return {"ok": True}
