"""Creating: workflows, estimates, jobs and the live event stream."""

import asyncio
import contextlib
import hashlib
import json
import logging
import math
import re
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect

from .. import payer as payer_lock
from .. import approval, final_prompt, guardrails, orgs, sharing, health, kit, media, memory, placement, runs
from ..db import as_everyone, offload
from ..catalog import KINDS
from ..comfy import workflows
from ..providers import workflows as provider_workflows
from ..references import REFERENCES, kept_reference, keep_reference, media_kind, owns_upload, read_upload, reference_name
from ..security import same_origin
from .deps import COOKIE, current_user, limited, uploading, user_for_token
from .deps import project_ref as project_number

router = APIRouter(prefix="/api", tags=["studio"])
log = logging.getLogger(__name__)
# A page of the studio as the browser names it: its address, "/canvas/PRJ.../module/MOD..." (or "#/canvas" from an older
# tab). Only its page part ("/canvas") is kept for the console's list of who is online; a canvas's ids are used only to
# count the user there (who's here), once the server has found them in that project.
PAGE = re.compile(r"^(?:#)?/([a-z][a-z-]{0,19})(?:/[A-Za-z0-9/]{0,80})?$")
CANVAS = re.compile(r"^/canvas/(PRJ[A-Za-z0-9]{13})(?:/module/(MOD[A-Za-z0-9]{13}))?$")
SESSION_CHECK = 30   # seconds: the live connection looks at its session at least this often (Task 36)
SILENT = 75   # seconds with nothing from a page (it pings every 20): a closed laptop's connection is closed
FULL_EVERY = 2   # seconds: the most often a page that saw a gap in its live messages is sent the whole message (Task 47)


def _place_of(db, user, path):
    """{"project", "module"} the canvas address names, when the user is in that project; else None."""
    found = CANVAS.match(path)
    if not found or user.get("viewing"):   # an admin's read-only view never counts as that user
        return None
    project_ref, module_ref = found.group(1), found.group(2)
    with as_everyone():
        row = db.one("SELECT p.id, p.parent_id, pp.ref AS parent_ref FROM projects p LEFT JOIN projects pp ON pp.id = p.parent_id "
                     "WHERE p.ref = ?", (module_ref or project_ref,))
    if row is None or (module_ref and row["parent_ref"] != project_ref) or (not module_ref and row["parent_id"]):
        return None
    try:
        here = sharing.require(db, user, row["id"], "viewer")
    except HTTPException:
        return None
    return {"project": here["top_id"], "module": row["id"]}


def current_announcement(db):
    try:
        found = json.loads(db.setting("announcement", "{}") or "{}")
    except ValueError:
        return {}
    if not found.get("text") or (found.get("until") and found["until"] < time.time()):
        return {}
    return {"text": found["text"], "level": found.get("level", "info"), "until": found.get("until")}


def by_source(wf):
    """Whether a job is as long as the video it is given, and billed by that: an upscale, and any workflow whose presets
    file says {"pricing": {"source": "video"}} (a lip sync)."""
    return wf["id"].startswith("upscaler/") or (wf["profile"].get("pricing") or {}).get("source") in ("video", "audio")


# Task 41 (38-price-shown-and-no-double-charge.md): the price shown is the price paid, and one click is one job.
SUBMISSION = re.compile(r"[A-Za-z0-9-]{8,64}")
SUBMISSION_ELSEWHERE = "This Generate was already sent with other settings. Press Generate again."


class PriceChanged(HTTPException):
    """The job costs more now than the page showed (`max_credits`): a 409 with X-Scene-Confirm: price-changed and
    {"detail", "credits": the price now, in stored units} (main._answer_errors). Nothing was made or charged."""

    def __init__(self, credits_now, shown):
        from .. import units
        super().__init__(409, "The price is now {}. It was {}.".format(units.credits_text(credits_now), units.shown(shown)),
                         headers={"X-Scene-Confirm": "price-changed"})
        self.credits = credits_now


def take_promise(settings):
    """(max_credits, submission) a page's request carries, taken out of the settings (never stored). max_credits: the
    credits the page showed (stored units, as /api/estimate gives them), or None; submission: the id of one press of
    Generate, or ''. A plan's step (already reserved and approved) carries neither."""
    shown = settings.pop("max_credits", None) if isinstance(settings, dict) else None
    submission = settings.pop("submission", None) if isinstance(settings, dict) else None
    from ..jobs import QUEUEING
    if QUEUEING.get() is not None:
        return None, ""
    if isinstance(shown, bool) or not isinstance(shown, (int, float)) or not math.isfinite(shown) or shown < 0:
        shown = None
    submission = submission if isinstance(submission, str) and SUBMISSION.fullmatch(submission) else ""
    return shown, submission


def check_shown(credits_now, shown):
    """Never more than the page showed: refused (PriceChanged) when the price is higher; a lower one goes through."""
    if shown is not None and credits_now > shown:
        raise PriceChanged(credits_now, shown)


def promise_digest(settings, files=()):
    """A hash of what one press sent: its settings as they arrived (without max_credits and submission) and the content
    of each file ((field, bytes' sha256) pairs). The same submission id with another digest is refused (409)."""
    text = json.dumps(settings, sort_keys=True, default=str, separators=(",", ":"))
    whole = hashlib.sha256(text.encode("utf-8"))
    for field, digest in sorted(files):
        whole.update("\n{}={}".format(field, digest).encode("utf-8"))
    return whole.hexdigest()[:64]


async def _file_digests(form):
    """(field, sha256 of its content) of each file in a job's form, read in pieces and put back at its start (the
    files are read again later). Nothing is stored."""
    out = []
    for key, upload in form.multi_items():
        if not key.startswith("ref:") or not hasattr(upload, "read"):
            continue
        sha = hashlib.sha256()
        while True:
            piece = await upload.read(1 << 20)
            if not piece:
                break
            sha.update(piece)
        await upload.seek(0)
        out.append((key, sha.hexdigest()))
    return out


async def repeated_answer(state, user, submission, workflow_ids, project_id, digest=None):
    """The answer to a request sent again with a submission that already made a job of this person's: that job's id
    and credits, "repeated": true (nothing is made or charged). None when it made none. The same submission for
    another model or project, or (`digest`, promise_digest) with other settings or files, is the page's fault: 409.
    `project_id` None: not compared (the page named none)."""
    from ..jobs import submission_job
    first = await offload(submission_job, state.db, user["id"], submission) if submission else None
    if first is None:
        return None
    if first["workflow"] not in workflow_ids or (project_id is not None and first["project_id"] != project_id):
        raise HTTPException(409, SUBMISSION_ELSEWHERE)
    if digest is not None and first.get("submission_hash") and first["submission_hash"] != digest:
        raise HTTPException(409, SUBMISSION_ELSEWHERE)
    return {"id": first["id"], "credits": first["cost"] or 0, "repeated": True}


def source_kind(wf):
    """The kind of file a job billed by its source is as long as: "audio" for a talking video made from a voice track
    (OpenRouter's HeyGen Avatar 6), else "video"."""
    return "audio" if (wf["profile"].get("pricing") or {}).get("source") == "audio" else "video"


async def billed_seconds(state, wf, schema, settings, user_id=None):
    """The length of the result these settings ask for, which is what a per-second price is based on. None when
    the workflow does not say."""
    ctx = workflows.context(schema, settings)
    if ctx.get("duration"):
        return ctx["duration"] * ctx.get("clips", 1)
    # A workflow that always makes the same length says so in its presets file ({"pricing": {"fixed_seconds": 15}}).
    fixed = (wf["profile"].get("pricing") or {}).get("fixed_seconds")
    if isinstance(fixed, (int, float)) and not isinstance(fixed, bool) and fixed > 0:
        return float(fixed)
    # A workflow whose length is not a duration control names the control in its presets file.
    named = (wf["profile"].get("pricing") or {}).get("seconds")
    control = next((c for c in schema["controls"] if c["id"] == named), None)
    if control:
        try:
            return max(0.0, float((settings.get("values") or {}).get(control["id"], control["default"])))
        except (TypeError, ValueError):
            return None
    if not by_source(wf):
        return None
    # An upscale (or a lip sync) is as long as the video it is made from. For a file the user brought, the browser says how long
    # it is for the estimate, and the job is charged by what the server measures (see create_job).
    given = settings.get("source_seconds")
    if isinstance(given, (int, float)) and not isinstance(given, bool) and 0 < given < 86400:
        return float(given)
    parent = settings.get("parent")
    if user_id and isinstance(parent, int):
        # the video it is made from, as the person may open it (sharing.item_open): in an organization's project a
        # colleague's video too, so the card's price and the approval's are the same
        row = await offload(sharing.item_open, state.db, user_id, parent)
        row = row if row and row["kind"] == "video" else None
        if row:
            known = json.loads(row["context"] or "{}").get("duration")
            path = None if known else await offload(state.outputs.folder, row["user_id"]) / row["filename"]
            return float(known) if known else (await media.probe(path))["seconds"] if path.is_file() else None
    return None


def _history(state):
    """The earlier runs time estimates are made from (jobs.history: the last 500 of anyone's), read again only once
    something new was made: a plan of eight steps read all 500 eight times."""
    with as_everyone():
        last = (state.db.one("SELECT MAX(id) AS last FROM generations") or {}).get("last")
    kept = getattr(state, "estimate_history", None)
    if kept and kept[0] == last:
        return kept[1]
    found = state.jobs.history()
    state.estimate_history = (last, found)
    return found


async def price(state, wf, settings, user_id=None, history=None):
    """Time estimate and credit cost of a job with these settings. The cost follows what was asked for, not the time.
    A paid model (OpenRouter's) is priced only by its own price row: with none, it is refused, never priced at its
    kind's rate (far below what it costs the studio). `history`: the past jobs the estimate reads (_history), when a
    caller pricing many at once read them once."""
    if (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid"):
        own = await offload(state.credits.pricing, wf["id"]) or {}
        if own.get("credits_per_second") is None and own.get("base_credits") is None:
            raise HTTPException(400, "{} has no price of its own yet: an admin sets one in the console's Pricing.".format(
                (wf.get("profile") or {}).get("title") or wf["id"]))
    schema = workflows.describe(wf)
    estimate = workflows.estimate(wf, settings, history if history is not None else await offload(_history, state))
    estimate["seconds"] = await billed_seconds(state, wf, schema, settings, user_id)
    chosen = workflows.context(schema, settings)
    if (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("picture"):
        # A paid picture model: each picture given and each byte of the prompt may add to its price (credits.table_price)
        chosen.update(references=_pictures_given(schema, settings), prompt_bytes=_prompt_bytes(schema, settings))
    elif (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid"):
        # A paid video model: OpenRouter adds a price for each picture given, frames too (credits.PER_PICTURE, Task 9)
        chosen["pictures"] = _images_given(schema, settings)
    # What each other resolution and quality would cost, for the page to show beside them ("1080p · 200 cr"): priced
    # together, with the workflow's rates and factors read once.
    others = {"quality": [c["id"] for o in schema["options"] if o["id"] == "quality" for c in o["choices"]],
              "resolution": list(schema["resolutions"]) if "resolution" in chosen else []}
    if not others["resolution"]:   # a Resolution option (the generation workflows: 480p, 768p, 1080p) is priced the same way
        others["resolution"] = [c["id"] for o in schema["options"] if o["id"] == "resolution" for c in o["choices"]]
    asked = [(group, v) for group, values in others.items() for v in values]
    priced = await offload(state.credits.costs, wf["id"], estimate["seconds"], [chosen] + [dict(chosen, **{g: v}) for g, v in asked])
    if priced[0] is None:   # a paid picture model at a size or quality with no price of its own: refused, never guessed
        raise HTTPException(400, "{} has no price of its own at this size and quality yet: an admin sets one in the "
                                 "console's Pricing.".format((wf.get("profile") or {}).get("title") or wf["id"]))
    estimate["credits"] = priced[0]
    estimate["choices"] = {group: {str(v): cost for (g, v), cost in zip(asked, priced[1:]) if g == group and cost is not None}
                           for group, values in others.items() if values}
    limits = (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {})
    if limits.get("per_character") or limits.get("eleven_model"):
        await _priced_by_provider(state, wf, settings, estimate, limits, user_id)
    return await offload(guardrails.check_quote, state.db, estimate)   # a length or price that makes no sense is refused


def _pictures_given(schema, settings):
    """How many reference pictures a job gives (frames not counted)."""
    kinds = {r["id"]: r["kind"] for r in schema["refs"]}
    frames = {schema["slots"].get("first_frame"), schema["slots"].get("last_frame")} - {None}
    return sum(1 for slot, given in (settings.get("refs") or {}).items()
               if given and kinds.get(slot) == "image" and slot not in frames)


def _images_given(schema, settings):
    """How many pictures a job gives, frames included."""
    kinds = {r["id"]: r["kind"] for r in schema["refs"]}
    return sum(1 for slot, given in (settings.get("refs") or {}).items() if given and kinds.get(slot) == "image")


def _prompt_bytes(schema, settings):
    """The prompt's length in UTF-8 bytes: at least its tokens, for a model that bills them."""
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    if "prompt" not in roles:
        return 0
    words = (settings.get("values") or {}).get(roles["prompt"]["id"], roles["prompt"]["default"])
    return len(str(words or "").encode("utf-8"))


async def _priced_by_provider(state, wf, settings, estimate, limits, user_id):
    """A voiceover priced by its characters, not as 5 seconds whatever its length (credits.character_cost), refused past
    the most a job takes; and an ElevenLabs job refused before any Studio credit is taken when the plan's ElevenLabs
    credits left can't make it (admins are told the numbers and the reset date, members only that it is unavailable)."""
    from ..providers import elevenlabs
    graph, _ = workflows.build_prompt(wf, dict(settings, clips=1))
    sent = provider_workflows.provider_input(wf, graph)
    model = (wf["profile"].get("provider") or {}).get("model")
    if limits.get("per_character"):
        count = elevenlabs.characters(sent.get("text"))
        most = limits.get("characters")
        if isinstance(most, int) and count > most:
            raise HTTPException(400, elevenlabs.TOO_LONG.format(most=most, n=count))
        priced = await offload(state.credits.character_cost, wf["id"], count)
        if priced is not None:
            estimate["credits"] = priced
            estimate["characters"] = count
    if not limits.get("eleven_model") or state.router is None:
        return
    need = elevenlabs.eleven_credits(model, sent, limits)
    lefts = [(c["key"].get("info") or {}).get("eleven") or {} for c in await offload(state.router.candidates, model)]
    known = [e for e in lefts if isinstance(e.get("left"), (int, float))]
    if not known or any(e["left"] >= need for e in known):
        return   # not known yet (never checked): ElevenLabs itself says no with a 402
    estimate["eleven"] = {"need": need, "left": max(e["left"] for e in known)}
    user = await state.db.aone("SELECT role FROM users WHERE id = ?", (user_id,)) if user_id else None
    if (user or {}).get("role") == "admin":
        best = max(known, key=lambda e: e["left"])
        raise HTTPException(400, "Not enough ElevenLabs credits: this needs about {:,}, the plan has {:,} left{}.".format(
            need, int(best["left"]), " until it resets on " + best["resets"] if best.get("resets") else ""))
    raise HTTPException(400, elevenlabs.UNAVAILABLE if model == elevenlabs.SPEECH else elevenlabs.SOUND_UNAVAILABLE)


def switched_on(state, workflow_id, user):
    if not state.credits.enabled(workflow_id, user):
        raise HTTPException(400, "This model is switched off for now.")


def fit_resolution(state, schema, settings, used=None):
    """Make a job at a resolution an admin has not switched off (credits.fit_resolution): the one asked for, or the next
    one allowed, written back into the settings. Returns the note that says so ("" when nothing changed), which is also
    kept as settings["resolution_note"]. (`used`: the slots the job fills; kept for its callers.)"""
    settings.pop("resolution_note", None)
    note = _switched_off(state, schema, settings)
    if note:
        settings["resolution_note"] = note
    return note


def _switched_off(state, schema, settings):
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    option = schema.get("resolution_option")
    if option:   # a provider's model: its Resolution option, by the resolution each choice is
        options = settings["options"] = settings.get("options") if isinstance(settings.get("options"), dict) else {}
        default = next((o["default"] for o in schema["options"] if o["id"] == option["id"]), None)
        chosen = options.get(option["id"], default)
        asked = next((r for r, choice in option["by"].items() if choice == chosen), None)
        if asked is None:
            return ""
        try:
            used, note = state.credits.fit_resolution(schema["id"], asked, sorted(option["by"]))
        except ValueError as e:
            raise HTTPException(400, str(e))
        if note:
            options[option["id"]] = option["by"][used]
        return note
    if schema.get("size"):
        asked = settings.get("resolution") or schema["size"]["resolution"]
    elif "resolution" in roles:
        values = settings["values"] = settings.get("values") if isinstance(settings.get("values"), dict) else {}
        asked = values.get(roles["resolution"]["id"], roles["resolution"]["default"])
    else:
        return ""
    try:
        used, note = state.credits.fit_resolution(schema["id"], asked, schema["resolutions"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    if note:
        if schema.get("size"):
            settings["resolution"] = used
        else:
            settings["values"][roles["resolution"]["id"]] = used
    return note


@router.get("/status")
async def status(request: Request, user: dict = Depends(current_user)):
    """The version of the page files: a tab opened before a change offers to reload. Every open tab asks every 15 s."""
    return {"page": request.app.state.page_version()}


@router.get("/announcement")
async def announcement(request: Request, user: dict = Depends(current_user)):
    """The message an admin wants every user to see, while it lasts. Empty when there is none. Under maintenance, its
    message, in place of any other."""
    db = request.app.state.db
    closed = await offload(health.maintenance, db)
    if closed:
        return {"text": closed["text"], "level": "warning", "until": None, "maintenance": True}
    return await offload(current_announcement, db)


async def unreachable(state, rows):
    """{workflow id: why} of the providers' models no key could ever make now (the router says why not): offered
    nowhere, so none is picked only to fail at once."""
    found = {}
    router = getattr(state, "router", None)
    for w in rows:
        if w.get("provider") and router is not None:
            _, problem = await offload(router.pick, w["model"])
            if problem:
                found[w["id"]] = problem
    return found


def model_org(state, user, project=None, org_ref=None, refuse_viewer=False):
    """The organization whose model choice applies (Task 31, model_rules.py): the project's (the one that pays; the
    person must see it), else the organization named (they must be in it), else the only one they are in. None when
    there is none to tell (no organization yet, or several and none named): nothing is narrowed then, and nothing can be
    made either (orgs.pick refuses it at create)."""
    from .. import model_rules
    try:
        project_id = project_number(project) if project not in (None, "") else None
    except HTTPException:   # not a project id: as if none were named
        project_id = None
    if project_id:
        org = model_rules.org_of_project(state.db, project_id)
        if not org or (org.get("model_source") or "both") == "both":   # nothing narrowed: nothing to tell
            return org
        try:
            sharing.require(state.db, user, project_id)
        except HTTPException:   # not theirs: nothing told about it (a list or a price only; making it is refused anyway)
            return None
        return org
    try:
        org = orgs.pick(state.db, user, str(org_ref or "") or None)
    except HTTPException as refused:
        if refuse_viewer and refused.status_code == 403:   # a Viewer there (orgs.VIEW_ONLY, Task 32): priced nothing
            raise
        return None
    if "model_source" in org:   # orgs.pick read the whole row already: no second read
        return {k: org[k] for k in ("id", "ref", "name", "model_source")}
    return model_rules.org_by_id(state.db, org["id"])


def model_refusal(state, org, wf):
    """Raise 409 with the words for people when the organization may not use this model (model_rules.problem)."""
    from .. import model_rules
    problem = model_rules.problem(org, wf["id"], wf)
    if problem:
        raise HTTPException(409, problem)


def org_models(state, org, ids, lockable=(), user_id=None):
    """Of these workflow ids, the ones the organization may use, and {"org", "choice", "none_left": {group: words}} for
    the pickers: what to say for a kind it has no model of. Every id when it uses both kinds (as before).

    Task 34: of `lockable` (ids on for everyone, reachable now), the paid models an organization on "ComfyUI models
    only" may not use are `note["locked"]`, shown locked after the others; a kind with only those has the line
    `note["need_credits"][group]` ("These need purchased credits.") in place of its none_left words; and
    `note["purchase"]` holds the pop-up's words, for the Owner (`user_id`) or for the others."""
    from .. import model_rules
    choice = (org or {}).get("model_source") or "both"
    note = {"org": (org or {}).get("name"), "ref": (org or {}).get("ref"), "choice": choice, "none_left": {},
            "locked": [], "need_credits": {}}
    if choice == "both":
        return set(ids), note
    providers = getattr(state.catalog, "providers", None)

    def wf_of(wid):
        return providers.get(wid) if providers is not None else None
    found = {wid: wf_of(wid) for wid in ids}
    kept = model_rules.keep(choice, found)
    locked = [wid for wid in lockable if wid not in kept and model_rules.is_model(wid)
              and model_rules.locked(choice, model_rules.source_of(found[wid] if wid in found else wf_of(wid)))]
    note["locked"] = locked
    locked_groups = {model_rules.group_of(found.get(w) or wf_of(w), w) for w in locked}
    for group in {model_rules.group_of(wf, wid) for wid, wf in found.items() if model_rules.is_model(wid)}:
        if not any(model_rules.group_of(found[w], w) == group for w in kept if model_rules.is_model(w)):
            if group in locked_groups:
                note["need_credits"][group] = model_rules.NEED_CREDITS
            else:
                note["none_left"][group] = model_rules.none_left(org.get("name"), group)
    if choice == "comfyui":
        owner = bool(user_id and org.get("id")) and orgs.role_of(state.db, org["id"], user_id) == "owner"
        note["purchase"] = model_rules.purchase_words(org.get("name"), owner)
    return kept, note


@router.get("/workflows")
async def list_workflows(request: Request, project: str = "", org: str = "", user: dict = Depends(current_user)):
    """The models offered to this person: on for the whole Studio, reachable now, and (Task 31) allowed in the
    organization of the project named (`project`), else of the organization shown now (`org`). Task 34: for an
    organization on "ComfyUI models only", the paid models on for everyone follow, each `locked: "purchase"` (never a
    default; Task 31's refusal of them everywhere stays as it is)."""
    state = request.app.state
    every = await state.catalog.listing()
    on = await offload(state.credits.enabled_of, [w["id"] for w in every], user)
    away = await unreachable(state, every)
    listed = [w for w in every if w["id"] in on and w["id"] not in away]
    where = await offload(model_org, state, user, project, org)
    lockable = []
    if (where or {}).get("model_source") == "comfyui":   # only models on for everyone: an admins-only one stays hidden
        for_everyone = await offload(state.credits.enabled_of, [w["id"] for w in listed], None)
        lockable = [w["id"] for w in listed if w["id"] in for_everyone and not w.get("error")]
    kept, note = await offload(org_models, state, where, [w["id"] for w in listed], lockable, user["id"])
    locked = set(note["locked"])
    shown = [w for w in listed if w["id"] in kept] + [dict(w, locked="purchase") for w in listed if w["id"] in locked]
    default = state.catalog.current(state.settings.default_workflow)
    if note["choice"] != "both" and default not in kept:   # the Studio's default isn't allowed here: the first video model that is
        default = next((w["id"] for w in shown if w["kind"] == "video" and w["id"] in kept), "")
    return {"workflows": shown, "kinds": KINDS, "default": default, "models": note}


@router.get("/workflows/{kind}/{name}")
async def get_workflow(kind: str, name: str, request: Request, user: dict = Depends(current_user)):
    schema = workflows.describe(await request.app.state.catalog.load("{}/{}".format(kind, name)))
    # Only the resolutions an admin left on are offered; "resolutions_off" names the others, for a page to say so.
    allowed = await offload(request.app.state.credits.allowed_resolutions, schema["id"], schema["resolutions"])
    schema["resolutions_off"] = [r for r in schema["resolutions"] if r not in allowed]
    schema["resolutions"] = allowed
    return schema


@router.post("/estimate", dependencies=[limited("estimate", 120, 60)])
async def estimate(settings: dict, request: Request, user: dict = Depends(current_user)):
    state = request.app.state
    wf = await state.catalog.load(str(settings.get("workflow", "")))
    await offload(switched_on, state, wf["id"], user)
    named = project_number(settings.get("project_id"))
    if named:   # someone who only looks there (a viewer, an organization's Viewer: Task 32) is quoted nothing
        await offload(sharing.require, state.db, user, named, "creator")
    # no project: a Viewer of the organization chosen is quoted nothing either (Task 32), from the same read
    where = await offload(model_org, state, user, settings.get("project_id"), settings.get("org"), True)
    model_refusal(state, where, wf)   # not priced at all where the organization may not use it (Task 31)
    note = await offload(fit_resolution, state, workflows.describe(wf), settings)   # priced at the resolution it would be made at
    workflows.pin_options(workflows.describe(wf), settings, fresh=True)   # new work: today's defaults, as Generate makes it
    return dict(await price(state, wf, settings, user["id"]), resolution_note=note, **await payer_words(state, user, settings, where))


async def payer_words(state, user, settings, picked=None):
    """Who would pay, for a price shown before generating ("240 credits from North Films"): {"payer": the organization's
    name, "balance": its credits, "left_today", "left_month" (None: no limit)}, or {"payer": None, "balance": None} where
    nothing may be paid (no organization to make it in)."""
    try:
        project_id = project_number(settings.get("project_id"))
        if project_id:
            await offload(sharing.require_making, state.db, user, project_id)
            payer = await offload(state.credits.payer_for, user, project_id)
            org_id, name = payer.org_id, payer.org_name
        else:   # Quick creations of the organization chosen (not made for a price): read once (model_org read it)
            org = picked or await offload(orgs.pick, state.db, user, str(settings.get("org") or "") or None)
            org_id, name = org["id"], org["name"]
    except HTTPException:
        return {"payer": None, "balance": None}
    standing = await offload(state.credits.standing, org_id, user["id"])
    # the module's and the project's limits, where they have one (Task 14): {"module": {name, limit, left, ...}, "project"}
    from .. import module_limits
    limits = await offload(module_limits.here, state.db, user, project_id) if project_id else {}
    found = await offload(orgs.by_id, state.db, org_id)
    # payer_ref: the organization to ask for more when a limit stops the work (Task 6)
    return {"payer": name, "payer_ref": found["ref"] if found else None, "balance": standing["balance"], "left_today": standing["left_today"],
            "left_month": standing["left_month"], "month_resets": standing["month_resets"],
            "month_resets_words": standing["month_resets_words"],
            "payer_role": (await offload(orgs.acting_role, state.db, org_id, user["id"])),
            "module_limit": limits.get("module"), "project_limit": limits.get("project")}


@router.get("/jobs")
async def list_jobs(request: Request, user: dict = Depends(current_user)):
    return {"jobs": await offload(request.app.state.jobs.snapshot, user["id"])}


def prompt_facts(wf, schema, settings, ctx):
    """What the library's details panel shows later: the prompt and each named setting as it was used. A final prompt
    given (a skip marker: Make again, a re-run of the same words) is always the words the job sends (Task 63)."""
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    values = settings.get("values") or {}
    if "prompt" in roles:
        settings["prompt"] = str(values.get(roles["prompt"]["id"], roles["prompt"]["default"]) or "")
        if "final_prompt" in settings:
            settings["final_prompt"] = settings["prompt"]
        needs_caption(wf, settings, roles["prompt"]["id"])
    workflows.job_facts(schema, settings, ctx)   # details, the options that applied, the model's name


def needs_caption(wf, settings, prompt_id):
    """Some image models only work well with a structured JSON caption (a presets file says so with "caption"). A
    prompt in plain words is turned into one by the agent's model, with the instructions the workflow carries, when
    the job is about to render (see JobManager._captions): Generate does not wait for it, and the captions of the jobs
    waiting are written together, so the image model stays loaded between them. The plain prompt stays in
    settings["prompt"], which is what the library shows."""
    rule = wf["profile"].get("caption")
    plain = settings["prompt"].strip()
    if not rule or not plain:
        return
    try:
        if isinstance(json.loads(plain), dict):
            return   # already a caption
    except ValueError:
        pass
    node, _, name = str(rule.get("template", "")).rpartition(":")
    template = (wf["nodes"].get(node) or {}).get("inputs", {}).get(name)
    if not isinstance(template, str):
        raise HTTPException(400, "{}.studio.json names a caption template that is not in the workflow.".format(wf["id"]))
    values = settings.setdefault("values", {})
    ratio = str(values.get(rule.get("ratio")) or wf["nodes"].get(str(rule.get("ratio", "")).rpartition(":")[0], {})
                .get("inputs", {}).get(str(rule.get("ratio", "")).rpartition(":")[2]) or "auto").split(" ")[0]
    settings["caption"] = {"prompt": prompt_id, "template": template, "ratio": ratio}


async def _video_seconds(state, data, filename):
    """How long a video that arrived as bytes is, or None when it can't be read as one."""
    folder = state.storage_dir / "tmp"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "measure_{}{}".format(uuid.uuid4().hex, Path(filename or "").suffix[:8])
    try:
        path.write_bytes(data)
        return (await media.probe(path))["seconds"] or None
    except media.MediaError:
        return None
    finally:
        path.unlink(missing_ok=True)


@router.post("/jobs", dependencies=[limited("jobs", 30, 60), uploading])
async def create_job(request: Request, user: dict = Depends(current_user)):
    """Multipart form: "settings" (JSON) plus one file per filled reference slot, named "ref:<slot id>".

    A slot can instead reuse a file: {"comfy_name": ...} for one this user already added to a job,
    or {"asset_id": ...} for one of the user's saved assets.
    """
    state = request.app.state
    form = await request.form(max_files=32, max_fields=64)   # Seedance takes up to 30 reference pictures in one job
    try:
        settings = json.loads(form["settings"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(400, "Missing or broken settings.")
    if not isinstance(settings, dict):
        raise HTTPException(400, "Missing or broken settings.")
    # Task 41: what the page showed (never charged above it) and its id of this press of Generate (one job for it):
    # taken out here, never stored. A press sent again is answered with the job it made, before anything is stored.
    shown, submission = take_promise(settings)
    digest = promise_digest(settings, await _file_digests(form)) if submission else ""
    for said in final_prompt.OWN:   # Task 63: written by final_prompt.final only, never taken from the caller
        settings.pop(said, None)
    if submission:
        asked = str(settings.get("workflow", ""))
        try:
            loaded = (await state.catalog.load(asked))["id"]
        except (HTTPException, workflows.WorkflowError):
            loaded = asked
        again = await repeated_answer(state, user, submission, {asked, loaded}, project_number(settings.get("project_id")) or None,
                                       digest)
        if again is not None:
            return again
    wf = await state.catalog.load(str(settings.get("workflow", "")))
    await offload(switched_on, state, wf["id"], user)
    schema = workflows.describe(wf)
    settings["workflow"] = wf["id"]   # the id it goes by now, if it was asked for by the id of a workflow it replaced
    slots = workflows.refs_in_use(schema, settings)   # a file for a slot the chosen mode does not read is not sent on

    # Where it is made: a project of an organization where the user is a creator or more (an older project starts nothing:
    # sharing.OLDER), or, started outside a project (Home's quick bar, Create), their Quick creations project of the
    # organization they chose ("org": its ref; with none, the only one they are in). The project decides who pays.
    project_id = await offload(orgs.place_of_work, state.db, user, project_number(settings.get("project_id")),
                               str(settings.get("org") or "") or None)
    settings["project_id"] = project_id
    settings.pop("org", None)
    from .. import model_rules
    model_refusal(state, await offload(model_rules.org_of_project, state.db, project_id), wf)   # Task 31; jobs.add asks again

    # The library item this is made from, if any: the canvas puts the result on the same row. One the user made counts
    # only where they are still let in (in an organization's project the project role decides: sharing.item_role).
    parent = settings.get("parent")
    owned = isinstance(parent, int) and await offload(sharing.item_open, state.db, user["id"], parent)
    if owned and not await offload(sharing.source_fits, state.db, user["id"], owned, project_id):
        owned = None   # from another organization: it is not carried here (the result goes on no row of it)
    if isinstance(parent, int) and not owned and project_id:   # another member's frame in the same shared project
        with as_everyone():
            owned = await state.db.aone("SELECT 1 FROM generations WHERE id = ? AND project_id = ?", (parent, project_id))
    settings["parent"] = parent if owned else None
    if settings.get("continues") is not None:   # Task 50: the shot a step goes on from (plans.py; a retake keeps it)
        before = settings["continues"]
        if not (isinstance(before, int) and not isinstance(before, bool) and project_id
                and await offload(kit.item_in_module, state.db, user["id"], project_id, before)):
            settings.pop("continues")   # only a shot of this module this person may open
    # A result the agent planned as something to reuse is kept in shared memory when it is done: only a type and a name.
    settings["keep"] = memory.clean_keep(settings.get("keep"), wf["id"].split("/", 1)[0])
    settings["shot"] = memory.clean_shot(settings.get("shot"))
    # Where it goes on the canvas: the number of its shot, and a board of references or deliverables (placement.py).
    settings["shot_number"] = placement.clean_shot_number(settings.get("shot_number"))
    settings["board"] = placement.clean_board(settings.get("board"))
    settings["placement_group"] = placement.clean_group(settings.get("placement_group"))
    # Task 57B: an approved shot is never made again (a plan's step, a retake, Another take, the Director's) without a
    # person's yes on the card to that take: refused here, before any file is kept or anything is charged.
    await offload(approval.check_remake, state.db, project_id, settings, wf["id"])
    # The voice track has music or noise under it: the voice is taken out first, when the job runs (jobs._clean_voice).
    settings["clean_voice"] = settings.get("clean_voice") is True and bool(schema["slots"].get("voice_track"))

    # The length of a video the user brought to an upscaler or a lip sync, measured here: it is what the job is charged by.
    videos = {r["id"] for r in schema["refs"] if r["kind"] == source_kind(wf)} if by_source(wf) else set()
    settings.pop("source_seconds", None)
    # A provider's model that limits its reference videos' lengths: each one's length, for limits_problem.
    clip_limits = ((wf["profile"].get("provider") or {}).get("limits") or {}).get("reference_clips")
    measured = {r["id"] for r in schema["refs"] if r["kind"] == "video"} if clip_limits else set()
    video_seconds = {}

    async def measure(slot, data, filename):
        if slot in videos:
            settings["source_seconds"] = await _video_seconds(state, data, filename) or settings.get("source_seconds")
        if slot in measured:
            video_seconds[slot] = settings["source_seconds"] if slot in videos else await _video_seconds(state, data, filename)

    # @names of the project's kit in the prompt ("@Violet at @Bonfire Clearing") go into the free slots that fit them,
    # and the prompt calls them by the words the model ties to those slots.
    prompt_id = next((c["id"] for c in schema["controls"] if c["role"] == "prompt"), None)
    values = settings.get("values") if isinstance(settings.get("values"), dict) else {}
    if prompt_id and "@" in str(values.get(prompt_id) or ""):
        given = {s for s, r in (settings.get("refs") or {}).items() if r} | {k[4:] for k in form.keys() if k.startswith("ref:")}
        values[prompt_id], placed = kit.mentions(schema, values[prompt_id], await offload(kit.entries, state.db, user["id"], project_id), given, slots)
        settings["refs"] = {**(settings.get("refs") or {}), **{slot: {"asset_id": asset} for slot, asset in placed.items()}}

    refs = {}
    # Nothing is stored before the job is checked and priced (Task 41: a price higher than shown, or any refusal, leaves
    # nothing behind): the files are read and named now, kept just before the job is added.
    to_keep, dropped, used = [], [], []
    settings.pop("asset_versions", None)   # Task 52B: written here only, never taken from the caller
    for slot, ref in (settings.get("refs") or {}).items():
        if slot not in slots or not isinstance(ref, dict):
            continue
        if ref.get("asset_id"):
            keeper = await offload(kit.keeper_of, state.db, user["id"], project_id) if project_id else user["id"]   # a shared project's kit is its owner's
            with as_everyone() if keeper != user["id"] else contextlib.nullcontext():
                asset = await state.db.aone("SELECT * FROM assets WHERE id = ? AND user_id = ?", (ref["asset_id"], keeper))
            path = asset and state.assets_dir / str(keeper) / asset["filename"]
            if not asset or not path.is_file():
                raise HTTPException(400, "A saved asset used here no longer exists.")
            data = path.read_bytes()
            await measure(slot, data, asset["filename"])
            to_keep.append((asset["filename"], data))   # kept once the job is checked and priced (Task 41)
            refs[slot] = {"comfy_name": reference_name(asset["filename"], data), "name": asset["name"]}
            used.append({"asset": asset["id"], "version": asset.get("version") or 1, "file": asset["filename"],
                         "at": round(time.time(), 1)})   # Task 52B: the entry's picture it is made with (made_with.py)
        elif ref.get("comfy_name"):
            # Only a file this user added: another user's file name must not be usable.
            if not await offload(owns_upload, state.db, user["id"], ref["comfy_name"]):
                raise HTTPException(400, "A reference file used here is not one of yours. Add it again.")
            if slot in measured or slot in videos:   # a kept clip or voice track: its length, for limits and billing
                try:
                    data = await offload(state.storage.read_bytes, REFERENCES, str(ref["comfy_name"]))
                except (OSError, KeyError, ValueError):
                    data = None
                if data:
                    await measure(slot, data, str(ref["comfy_name"]))
            refs[slot] = {"comfy_name": str(ref["comfy_name"]), "name": str(ref.get("name", ""))[:200]}
    kinds = {r["id"]: r["kind"] for r in schema["refs"]}
    labels = {r["id"]: r["label"] for r in schema["refs"]}
    # A numbered reference picture past the list's end (the 31st of a model that takes 30) is refused, never dropped
    # unseen, before anything is stored or charged. (Other slots the model does not have are left out as before: a
    # form switched to another model keeps the files of the slots it had.)
    listed = [r["id"] for r in schema["refs"] if r.get("order")]
    numbered = {k[4:] for k in form.keys() if k.startswith("ref:") and re.fullmatch(r"ref_\d+", k[4:])}
    if listed and numbered - set(listed):
        raise HTTPException(400, "{} takes at most {} reference pictures; this job gives {}.".format(schema["title"], len(listed), len(numbered)))
    for key, upload in form.multi_items():
        if not key.startswith("ref:") or key[4:] not in slots or not hasattr(upload, "filename"):
            continue
        given, wanted = media_kind(upload.filename), kinds.get(key[4:])
        if wanted and given and given != wanted and not (wanted == "audio" and given == "video"):
            raise HTTPException(400, "{} is not {} file.".format(upload.filename, {"image": "an image", "video": "a video", "audio": "a sound"}[wanted]))
        data = await read_upload(upload)
        await measure(key[4:], data, upload.filename)
        to_keep.append((upload.filename, data))   # kept once the job is checked and priced (Task 41)
        refs[key[4:]] = {"comfy_name": reference_name(upload.filename, data), "name": upload.filename[:200]}
        # Shared memory keeps every file dropped into a job, as an upload of this project, so it can be used again by
        # name: once the job is made.
        dropped.append((upload.filename, data, given or wanted or "image", labels.get(key[4:], "")))
    settings["refs"] = refs
    if used:
        settings["asset_versions"] = used

    limits = (wf["profile"].get("provider") or {}).get("limits") or {}
    if limits.get("paid") and by_source(wf):
        # A paid model billed by its source's length (a voice track): measured here, never assumed. Rounded up to a whole
        # second, which is what is charged; one that can't be measured is refused before any credits are taken.
        measured_seconds = settings.get("source_seconds")
        if not isinstance(measured_seconds, (int, float)) or isinstance(measured_seconds, bool) or measured_seconds <= 0:
            raise HTTPException(400, "The {} could not be measured: add it again as an MP3, WAV or M4A file.".format(
                "voice track" if source_kind(wf) == "audio" else "video"))
        settings["source_seconds"] = float(math.ceil(round(measured_seconds, 3)))
    # every option written into the job (Task 9): a later change of a default never changes it. A plan's step (queued by
    # plans.py) is saved work that keeps what it was priced at; a page's request is new work, at today's defaults.
    from ..jobs import QUEUEING
    workflows.pin_options(schema, settings, fresh=QUEUEING.get() is None)
    resolution_note = await offload(fit_resolution, state, schema, settings)   # a resolution switched off is made at the next one allowed
    _, ctx = workflows.build_prompt(wf, dict(settings, clips=1))  # fails here, not in the queue, if a setting is wrong
    if wf["profile"].get("provider"):   # a provider's model: its limits, said now rather than by the provider in the queue
        problem = provider_workflows.limits_problem(wf, schema, settings, video_seconds)
        if problem:
            raise HTTPException(400, problem)
    ctx = dict(workflows.context(schema, settings), seed=ctx.get("seed"))
    prompt_facts(wf, schema, settings, ctx)
    quote = await price(state, wf, settings, user["id"])
    if limits.get("paid") and not quote["credits"] > 0:   # a paid model priced at 0: refused, never made for free
        raise HTTPException(400, payer_lock.NO_PRICE)
    check_shown(quote["credits"], shown)   # never more than the page showed (Task 41): 409, nothing made or charged
    name = str(settings.get("name") or wf["id"].split("/", 1)[1]).strip()[:80]
    # Who pays: the project's organization, for this person (never what the page says). Its limits and balance are an
    # early no here; the charge itself is made with the job, in one transaction (jobs.add).
    payer = await offload(state.credits.payer_for, user, project_id)
    # Task 63: words typed in the direct generator go as the final prompt Claude writes for this model (final_prompt.py):
    # asked only once everything else says yes, the payer having the job's price and the most the rewrite can cost.
    rewrite = await final_prompt.most(state, wf, schema, settings, refs)
    await offload(state.credits.check, payer, quote["credits"] + rewrite)
    run_of = settings.get("run_of") if isinstance(settings.get("run_of"), str) and runs.RUN.match(settings["run_of"]) else ""
    settings["run_of"] = run_of
    over = await offload(guardrails.run_problem, state.db, user["id"], run_of, quote["credits"])   # the most one run may use
    if over:
        raise HTTPException(429, over)
    if final_prompt.control_of(wf, schema, settings):
        typed = settings["values"][next(c["id"] for c in schema["controls"] if c["role"] == "prompt")]
        await final_prompt.final(state, wf, schema, settings, refs, payer)   # charged at once: a call answered is never free
        prompt_facts(wf, schema, settings, ctx)
        again = await price(state, wf, settings, user["id"])   # a paid picture model is priced by its prompt's bytes too
        if again["credits"] != quote["credits"]:
            if again["credits"] > quote["credits"] and (shown is not None and again["credits"] > shown):
                # the final prompt would cost more than the page showed: the words go as typed, at the price shown
                settings["values"][next(c["id"] for c in schema["controls"] if c["role"] == "prompt")] = typed
                final_prompt.typed_as_final(settings, typed)
                prompt_facts(wf, schema, settings, ctx)
            else:
                quote = again
                await offload(state.credits.check, payer, quote["credits"])
    for filename, data in to_keep:
        await keep_reference(state.storage, filename, data, db=state.db, user_id=user["id"])
    from ..jobs import Repeated
    try:
        job_id = await offload(state.jobs.add, user["id"], name, wf["id"], settings, workflows.summary(schema, ctx),
                                quote["minutes"] * 60 if quote["minutes"] else None, quote["credits"], project_id, quote["seconds"],
                                payer=payer, submission=submission, submission_hash=digest)
    except Repeated:   # the same press, sent twice at the same moment: this one was undone, its charge with it
        return await repeated_answer(state, user, submission, {wf["id"]}, None, digest)
    # The job is made and charged: from here it always answers with its id (a failure after it would make the page
    # drop the press, and Generate again would charge a second job). The NeuralCore copy is not the job's to fail on.
    for filename, data, kind, label in dropped:
        try:
            await offload(memory.keep_upload, state.db, state.assets_dir / str(user["id"]), user["id"], project_id, filename,
                          data, kind, label)
        except Exception as error:   # noqa: BLE001 (the job does not depend on the copy)
            log.warning("job %s: the NeuralCore copy of %s was not kept: %s", job_id, filename, error)
    return {"id": job_id, "credits": quote["credits"], "resolution_note": resolution_note}


@router.delete("/jobs/{job_id}")
async def delete_job(job_id: str, request: Request, confirm: bool = False, user: dict = Depends(current_user)):
    """Cancel a job, or take a finished one off the list. A paid model's clip that was sent is made and charged anyway:
    without `confirm` the answer is a 409 asking first (jobs.STILL_CHARGED); with it, the studio stops waiting for it."""
    from ..jobs import LET_GO, StillCharged
    job = await request.app.state.db.aone("SELECT project_id, user_id FROM jobs WHERE id = ? AND user_id = ?", (job_id, user["id"]))
    if job is not None and await offload(_lost_job, request.app.state.db, user, job):
        raise HTTPException(404, "No such job.")   # made in an organization they left: it finishes into the project
    try:
        if not await offload(request.app.state.jobs.remove, user["id"], job_id, confirm):
            raise HTTPException(404, "No such job.")
    except StillCharged as asked:
        raise HTTPException(409, str(asked), headers={"X-Scene-Confirm": "still-charged"})
    return {"ok": True, **({"words": LET_GO} if confirm else {})}


def _lost_job(db, user, job):
    """Whether a job of the user's is in an organization's project they are no longer let into."""
    return (bool(job["project_id"]) and sharing.in_org_project(db, job["project_id"])
            and sharing.role_in(db, user["id"], job["project_id"])[0] is None)


@router.get("/ref-preview")
async def ref_preview(name: str, request: Request, user: dict = Depends(current_user)):
    """Show a reference of this user's (used by "Re-run"): the studio's own copy."""
    state = request.app.state
    if not await offload(owns_upload, state.db, user["id"], name):
        raise HTTPException(404, "No such file.")
    if not await offload(kept_reference, state.storage, name):
        raise HTTPException(404, "This file is not kept any more: add it again.")
    return await offload(state.storage.response, REFERENCES, name)


@router.websocket("/events")
async def events(ws: WebSocket):
    state = ws.app.state
    token = ws.cookies.get(COOKIE)
    user = await offload(user_for_token, state.db, token, False, state.settings.idle_minutes)
    if user is None or not same_origin(ws):   # another site's page must not open a connection with the user's cookie
        await ws.close(code=4401)
        return
    await ws.accept()
    # Task 47: a page that says it knows small live messages ("?live=2") is sent only what changed, numbered (`seq`);
    # one opened before (no "live") is sent the whole message every time, as before
    small = ws.query_params.get("live") == "2"
    state.hub.add(user["id"], ws, small)

    async def whole():
        """The whole message, with the number of the user's last live message (read first: what comes after it is newer)."""
        seq = await state.hub.seq_now(user["id"]) if small else None
        return await state.db.offload(state.live_message, user["id"], False, seq)

    async def still_signed_in():
        """The session is checked again: one signed out, idle (Task 36), ended by an admin or of a disabled account
        stops here."""
        if await offload(user_for_token, state.db, token, False, state.settings.idle_minutes) is None:
            await ws.close(code=4401)
            return False
        return True
    try:
        await ws.send_text(await whole())
        heard = checked = time.monotonic()
        asked = 0.0   # when the page last asked for the whole message
        while True:
            # The page tells which part of the studio it shows, for the admin's list of who is online. It also asks
            # now and then whether the connection still works ("ping"), and is answered with where its jobs stand
            # (Task 47: a page that knows small messages, with the number of the last one; it asks for all on a gap).
            # The session is looked at again on every ping and at least every SESSION_CHECK seconds whatever is said.
            try:
                text = await asyncio.wait_for(ws.receive_text(), SESSION_CHECK)
            except asyncio.TimeoutError:
                if time.monotonic() - heard >= SILENT:
                    break
                checked = time.monotonic()
                if not await still_signed_in():
                    return
                continue
            heard = time.monotonic()
            try:
                said = json.loads(text)
                if said.get("ping") or heard - checked >= SESSION_CHECK:
                    checked = heard
                    if not await still_signed_in():
                        return
                if said.get("ping") and small:   # the number of the last message: a page that missed one asks for all
                    await ws.send_text(json.dumps({"pong": 1, "seq": await state.hub.seq_now(user["id"])}))
                    continue
                if said.get("ping") or (said.get("full") and small and heard - asked >= FULL_EVERY):
                    asked = heard   # an older tab's ping; a page that saw a gap (at most once per FULL_EVERY)
                    await ws.send_text(await whole())
                    continue
                if said.get("full"):
                    continue
                page = str(said.get("page", ""))
            except (ValueError, AttributeError):
                continue
            shown = PAGE.match(page)
            if shown:
                state.hub.set_page(ws, "/" + shown.group(1))
                state.hub.set_place(ws, user["id"], await offload(_place_of, state.db, user, page.lstrip("#")))
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    finally:
        state.hub.discard(user["id"], ws)


@router.post("/jobs/{job_id}/retry", dependencies=[limited("jobs", 30, 60)])
async def retry_job(job_id: str, request: Request, body: dict | None = Body(None), user: dict = Depends(current_user)):
    """Run one of the user's failed or cancelled jobs again with the same settings. Its first run was given back, so
    this is charged like a new job: {"id", "credits"}. Body (optional, Task 41): {"max_credits": what the page showed,
    "submission": the id of this press}, as POST /api/jobs takes them."""
    state = request.app.state
    body = dict(body or {})
    shown, submission = take_promise(body)
    digest = promise_digest({"retry": job_id, **body}) if submission else ""
    job = await state.db.aone("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user["id"]))
    if job is None or await offload(_lost_job, state.db, user, job):
        raise HTTPException(404, "No such job.")
    if job["status"] not in ("failed", "cancelled"):
        raise HTTPException(400, "Only a failed or cancelled job can be run again.")
    # Run again where it was made, if the user may still make things there (an older project starts nothing); one
    # made in no project (before organizations) is not run again: nothing is made outside a project.
    if not job["project_id"]:
        raise HTTPException(409, sharing.NO_PROJECT)
    again = await repeated_answer(state, user, submission, {job["workflow"]}, job["project_id"], digest)
    if again is not None:
        return again
    project_id = await offload(orgs.place_of_work, state.db, user, job["project_id"])
    cost = job["cost"] or 0
    old = json.loads(job["settings"]) if isinstance(job["settings"], str) else dict(job["settings"] or {})
    if old.get("stand_in") or old.get("made_on"):   # Task 54: made on a stand-in: run again on its own model, at its price
        old.pop("stand_in", None)
        old.pop("made_on", None)
        try:
            own_wf = await state.catalog.load(job["workflow"])
        except Exception:
            raise HTTPException(409, "This job's model can't be used now.")
        cost = (await price(state, own_wf, dict(old), user["id"]))["credits"]
    check_shown(cost, shown)
    payer = await offload(state.credits.payer_for, user, project_id)   # the project's organization pays, as for any job
    await offload(state.credits.check, payer, cost)
    from ..jobs import Repeated
    try:
        new_id = await offload(state.jobs.add, user["id"], job["name"], job["workflow"], dict(old, project_id=project_id),
                                job["summary"], job["est_seconds"], cost, project_id, job["seconds_requested"], payer=payer, note="Run again",
                                submission=submission, submission_hash=digest)
    except Repeated:
        return await repeated_answer(state, user, submission, {job["workflow"]}, None, digest)
    return {"id": new_id, "credits": cost}


@router.post("/jobs/{job_id}/stand-in", dependencies=[limited("jobs", 30, 60)])
async def make_on_stand_in(job_id: str, request: Request, body: dict | None = Body(None), user: dict = Depends(current_user)):
    """Task 54 (the user's answer: ask first): a failed job whose model's content filter refused it, offered a stand-in
    model (its provider note's "stand_in", jobs._offer_stand_in), is made again on that model only on this click: a NEW
    job, priced at the stand-in's own price now for the inputs it will get (never more than the card showed,
    {"max_credits"}), charged once like any job, its result saying "Made with X, because Y refused it". The stand-in
    must still be one (FILTER_STAND_IN), never a paid model, switched on and allowed in the project's organization. The
    offer is taken once (a conditional update): one job and one charge, however often it is sent. The only place a
    job's stand-in is set (jobs.add's made_on). Returns {"id", "credits"}."""
    from ..jobs import FILTER_STAND_IN, Repeated, note_of, stand_in_price
    from .. import model_rules
    state = request.app.state
    body = dict(body or {})
    shown, submission = take_promise(body)
    digest = promise_digest({"stand_in": job_id, **body}) if submission else ""
    job = await state.db.aone("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user["id"]))
    if job is None or await offload(_lost_job, state.db, user, job):
        raise HTTPException(404, "No such job.")
    note = note_of(job)
    offer = note.get("stand_in")
    if job["status"] != "failed" or not isinstance(offer, dict) or not isinstance(offer.get("model"), str):
        raise HTTPException(400, "This job has no other model offered.")
    if not job["project_id"]:
        raise HTTPException(409, sharing.NO_PROJECT)
    name = str(offer.get("title") or offer["model"])[:80]
    again = await repeated_answer(state, user, submission, {job["workflow"]}, job["project_id"], digest)
    if again is not None:
        return again
    if note.get("stand_in_taken"):
        raise HTTPException(409, "It was already made with {}.".format(name))
    try:
        wf = await state.catalog.load(job["workflow"])
    except Exception:
        raise HTTPException(409, "This job's model is no longer offered.")
    own = ((wf.get("profile") or {}).get("provider") or {})
    if offer["model"] not in FILTER_STAND_IN.get(own.get("model"), ()):
        raise HTTPException(409, "{} is no longer offered in its place.".format(name))
    other_id = provider_workflows.workflow_id(own.get("capability"), offer["model"])
    try:
        other = await state.catalog.load(other_id)
    except Exception:
        raise HTTPException(409, "{} can't be used now.".format(name))
    if (((other.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid"):
        raise HTTPException(409, "A paid model is never offered in another's place.")
    model_refusal(state, await offload(model_rules.org_of_project, state.db, job["project_id"]), other)
    if not await offload(state.credits.enabled, other["id"], user):
        raise HTTPException(400, "{} is switched off for now.".format(name))
    project_id = await offload(orgs.place_of_work, state.db, user, job["project_id"])
    settings = dict(json.loads(job["settings"]) if isinstance(job["settings"], str) else job["settings"], project_id=project_id)
    cost = await offload(stand_in_price, state.credits, wf, settings, other, job["seconds_requested"])
    check_shown(cost, shown)
    payer = await offload(state.credits.payer_for, user, project_id)
    await offload(state.credits.check, payer, cost)
    with as_everyone():   # taken once: a second press (or a page that sent it twice) finds it taken
        taken = await state.db.aone(
            "UPDATE jobs SET provider = provider || '{\"stand_in_taken\": true}'::jsonb WHERE id = ? "
            "AND COALESCE(provider->>'stand_in_taken', '') <> 'true' RETURNING id", (job_id,))
    if taken is None:
        raise HTTPException(409, "It was already made with {}.".format(name))
    try:
        new_id = await offload(state.jobs.add, user["id"], job["name"], job["workflow"], settings, job["summary"],
                               job["est_seconds"], cost, project_id, job["seconds_requested"], payer=payer,
                               note="Made with {} (the content filter refused it on {})".format(name, offer.get("refused")),
                               submission=submission, submission_hash=digest,
                               made_on={"model": offer["model"], "workflow": other["id"]})
    except Repeated:   # this press made its job already: the offer stays taken
        return await repeated_answer(state, user, submission, {job["workflow"]}, None, digest)
    except BaseException:
        with as_everyone():   # nothing was made: the offer stays open
            await state.db.arun("UPDATE jobs SET provider = provider - 'stand_in_taken' WHERE id = ?", (job_id,))
        raise
    return {"id": new_id, "credits": cost}
