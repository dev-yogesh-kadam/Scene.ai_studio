"""The canvas and the agent: arranging finished work, queueing edits and motion graphics, and planning new work."""

import asyncio
import contextlib
import json
import hashlib
import math
import random
import re
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .. import payer as payer_lock
from .. import batch as batches, brand as brands, film_templates, layers, org_skills, project_assets, retouch
from .. import aftercare, agent, camera, canvas_marks, claude, claude_accounts, claude_takeover, content_check, conversations, core, craft_library, credits, edits, guardrails, internals, kit, library, media, memory, motion, orgs, phonetic, preferences, presets, recall, review, \
    pages, runs, placement, sessions, sharing, sight, skills, sound, traces, turns, user_skills, web
from .. import shot_check   # Task 50: the review of a shot, against what it was made with
from .. import board_versions   # Task 40B: earlier versions of a canvas
from .. import skill_stats   # Task 37E: which skill each turn used, for the console
from .. import model_cards   # Task 39: the question cards offer only the models usable here
from .. import rules_on_demand   # Task 39C: rules that come with the work
from .. import turn_targets   # Task 58B: soft targets for each kind of turn
from .. import steps as agent_steps   # the module: `steps` is a plan's steps in this file
from .. import units as credit_units   # Task 8: credits as people (and the model) read them
from ..db import as_everyone, offload
from ..comfy import workflows
from ..security import LIMITS
from .agent_threads import (  # noqa: F401 (the names are workspace's too: tests and plans.py use them here)
    OVERLOADED_WAITS, THREAD_NOT_KEPT, AccountOut, _hosted_claude, _keep_thread, _keep_unanswered, _missed_text,
    _said, _session_of, _skill_sending, _skill_sent, _account_out, _thread, _thread_run, chat_account, compact,
    forget_sessions, row_model)
from .film_ops import (  # noqa: F401 (the names are workspace's too: plans.py and the tests use them here)
    BUILD_BRIEF_CHARS, BUILD_FILES_CHARS, BUILD_GUIDE_CHARS, BUILD_GUIDES, BUILD_PICTURES, FFMPEG_FIELDS, FILM_WAIT, MAX_CLIPS, MOTION_WORKFLOW,
    RENDER_FIELDS, _builder_guides, _finished, _motion_review, _hyperframes_guide, _motion_price, _motion_seconds, _named_videos, _ending_video, add_sound,
    assemble, export_timeline, motion_estimate, motion_render, motion_scenes, motion_templates)
from .deps import COOKIE, allowed as within_limit, costly, current_user, limited, project_ref, refuse_over, user_for_token
from .studio import fit_resolution, price, unreachable
from . import step_card

LOOK_PICTURES = {"grade": 1, "hide": 3}   # the film ops whose pictures come back with their result (shown_looks)

router = APIRouter(prefix="/api", tags=["workspace"])

# canvas: where frames sit. canvas-marks: the frames moved freely (canvas_marks.py). agent: its tabs. cast: the
# project's pinned references.
KINDS = ("canvas", canvas_marks.KIND, "agent", "cast")
CANVAS_KINDS = ("canvas", canvas_marks.KIND)   # saved with a version (rev): two people on one canvas
OPINION_FILE = "second-opinion.md"   # a motion film's second opinion, kept in its project; there once a film
SHOT_LENGTHS = list(range(4, 16))
# agent-<id>: the conversation of one agent tab. The "agent" board lists the tabs: their names, ids and credits.
AGENT_TAB = re.compile(r"^agent-[a-z0-9]{1,16}$")


def _board_kind(kind):
    if kind not in KINDS and not AGENT_TAB.match(kind):
        raise HTTPException(404, "No such board.")   # the lengths a shot can be given on an approval card, in seconds
MAX_BOARD_BYTES = 2_000_000   # a canvas layout or a tab index
MAX_TAB_BYTES = 16_000_000    # an agent tab keeps its whole conversation (a film's plans, prompts and checks): kept per turn
CHECKED_SKILL = 4_000        # a skill longer than this, or one the user named with /command, is checked before the agent plans


def _added_part(added, replaced, stopped, agreed):
    """The message's part for the skills no Studio admin read: the user's own framed as theirs (user_skills.framed),
    an organization's in their own frame, shared by a member and approved by the organization (org_skills.framed,
    Task 37D). The limits are the same for both."""
    own = [s for s in added if not s.get("org_skill")]
    shared = [s for s in added if s.get("org_skill")]
    return "\n\n".join(part for part in (
        user_skills.framed(own, replaced, [(t, w) for _, t, w in stopped], agreed if own or not shared else ""),
        org_skills.framed(shared, replaced, agreed if shared and not own else "")) if part)


def _long(skill):
    """A skill that is a whole procedure a run follows: longer than CHECKED_SKILL, or a Studio header skill (stage
    "header": Script to Video, Ad film, Reel, Image set, however short its text)."""
    return len(skill["text"]) > CHECKED_SKILL or (skill.get("stage") == "header" and not skill.get("private"))
STATE_PAGE = 25          # leaves of a run's state the agent is given at a time
READ_REPEATS = ("state_read", "read_skill", "workflow_info", "craft_search", "preset_search")   # Task 58A (find_assets, look: renders land)
STATE_PATHS = 8           # Task 39B: paths state_read reads in one call ("paths")
FOLDER_WHOLE = 8000       # Task 39B: a folder state_read gives whole up to this (agent.TOOL_RESULT, where it was cut); past it, its names first
LIVE_EVERY = 1.0         # seconds between looks at what the agent's tools did while it works
# A proxy in front of the studio (the Cloudflare tunnel) closes a request that sends nothing for 100 seconds, and a
# Claude can be quiet longer than that (reading a long skill, many tool calls in one turn). So a slow answer
# sends a sign of life every KEEP_ALIVE seconds; one that comes within PATIENT seconds is sent as it is.
RUN_STOPPED = "I stopped before I planned the next step (what I was thinking is above). Say “go” and I will carry on from there."
KEEP_ALIVE = 15
PATIENT = 20
SLASH = re.compile(r"(?:^|(?<=\s))/([a-z0-9][a-z0-9-]*)(?=\s|$)")   # a /skill-id standing on its own, anywhere in a message
RUN_ITEMS = 5000         # library items a long run's steps may name by id
MAX_SELECTION = 24       # attached items read with one message (a long skill takes a cast, props and places at once)
TEXT_OPENING = 400       # characters of an attached text shown with it, so it can be told for what it is
TEXT_PAGE = 6000         # characters of a document the agent reads at a time
# What the studio can do beside its workflows, for the check of a skill before it starts.
STUDIO_ABILITY = (
    "Editing: trim, split, join, sound on a video, the finished cut (assemble). Motion graphics and titles drawn in the studio. "
    "Frame-exact film operations on this machine, free, as the agent's \"film\" tool: a reference image at 1500 px, a slice of an "
    "audio by frames, a timing track video of blocks, a clip trimmed or stretched to an exact frame count, a clip retimed so lips meet "
    "the master's words, proof sheets, subtitles burned in (house style), clips joined on the master audio, and the spans where speech "
    "is heard in a voice track. A run state store (state_read, state_write, state_check) kept per conversation, written a leaf or a "
    "whole folder at a time. Reading a transcript (a transcription workflow's JSON, or an .srt the user uploads) into the state with "
    "its times exact, and working out every shot's frames from it (transcript, timing). Bringing pictures, clips and sounds in from "
    "links on other sites (import_url). Reading a script or document the user attached (read_text; Word files arrive as "
    "their text). Questions to the user with two to four buttons; tables of pictures in a reply. A run goes on "
    "by itself when its steps are made. A permission under the Agent box lets plans run "
    "without waiting for Approve. Looking at pictures and "
    "clips, reviewing results, remembering assets. HyperFrames: motion graphics pages the agent designs itself (the render_html "
    "tool: titles, kinetic type, explainers, captions, stat and chart cards, lower thirds, end cards, layouts over "
    "pictures and clips, see-through overlays), drawn to video on this machine, free, a whole motion graphics video with no "
    "script needed. ffmpeg commands the agent writes itself (the ffmpeg tool: any cut, join, transition, grade, "
    "speed, punch-in, overlay, mix, duck, caption or measurement). An asset sheet (CSV of names and image links) attached is "
    "brought into NeuralCore by itself. NeuralCore, the project's memory, is read and kept by the agent: its brand (the brand "
    "tool, op show), its saved people, places, products and logos (find_assets, book_save) and notes (save_note). A shot list "
    "is checked and priced before anything is made (check_shots), and a plan shows its price before it runs. "
    "Websites read (web_fetch) and captured (site_capture). Studio's own craft skills and guides that a skill lists in its "
    "\"uses\" (the script writer, the Director, the asset designer, the prompters, review, sound, captions...) are loaded "
    "with read_skill when their stage comes. Not here: other programs or scripts than these, other models than the workflows listed.")


def _usd(state, model, tokens, account=None):
    """What an answer cost the studio at Anthropic, in US dollars (the console's real cost), or None. Only on an API key
    (billed per token): a turn on a subscription (a flat plan) costs nothing more per message, so 0."""
    if account is not None and account.get("kind") != claude.KEY:
        return 0.0
    usd = state.credits.token_usd(model, tokens) if tokens else None   # a turn's sum: Haiku's lower price (credits.token_usd)
    return None if usd is None else round(usd, 6)


def _project_id(request, user, project, need="creator", making=False):
    """0 stands for "no project"; any other id must be a project of the user's, or one shared with them where their
    role allows `need` (most of what is done here makes something: a creator). `making`: work that costs (a message to
    the agent, a storyboard, a step priced): only in an organization's project, a creator or more there
    (sharing.require_making); an older project opens but starts nothing."""
    project = project_ref(project)
    if not project and making:   # work that costs starts only in a project of an organization (file 8, section 1)
        raise HTTPException(409, sharing.NO_PROJECT)
    if not project:
        return 0
    if making:
        return sharing.require_making(request.app.state.db, user, project)["id"]
    return sharing.require(request.app.state.db, user, project, need)["id"]


def _board_owner(request, user, project, kind, need):
    """(project id, whose board it is). A project's canvas and cast are its owner's, which everyone in a shared
    project opens; an agent tab is the user's own."""
    project_id = _project_id(request, user, project, need)
    if not project_id or AGENT_TAB.match(kind) or kind == "agent":
        return project_id, user["id"]
    return project_id, sharing.require(request.app.state.db, user, project_id, need)["owner_id"]


@router.get("/boards/{kind}")
async def get_board(kind: str, request: Request, project: int = 0, user: dict = Depends(current_user)):
    """The saved canvas layout of one project (or of the items in no project)."""
    _board_kind(kind)
    project_id, owner = await offload(_board_owner, request, user, project, kind, "viewer")
    if AGENT_TAB.match(kind):   # an agent tab's conversation, kept in rows of its own (conversations.py)
        return {"data": await offload(conversations.read, request.app.state.db, owner, project_id, kind[len("agent-"):]) or {}}
    with as_everyone():   # the owner's board of a shared project, now that the user is found to be in it
        row = await request.app.state.db.aone("SELECT data, rev FROM boards WHERE user_id = ? AND project_id IS NOT DISTINCT FROM NULLIF(?, 0) AND kind = ?", (owner, project_id, kind))
    return {"data": json.loads(row["data"]) if row else {}, "rev": row["rev"] if row else 0}


def _on_canvas(db, owner, project_id):
    """(library item ids, NeuralCore file ids) on a canvas: a place of anything else is not kept (canvas_marks.py). The
    canvas of work in no project shows the owner's items in no project (as canvas_placement lists them) and no NeuralCore."""
    with as_everyone():
        if project_id:
            items = {r["id"] for r in db.all("SELECT id FROM generations WHERE project_id = ?", (project_id,))}
            files = {r["id"] for r in db.all("SELECT id FROM assets WHERE project_id = ?", (project_id,))}
        else:
            items = {r["id"] for r in db.all("SELECT id FROM generations WHERE user_id = ? AND project_id IS NULL", (owner,))}
            files = set()
    return items, files


async def tell_canvas(request, project_id, kind, rev):
    """Everyone in the project: this canvas board is at `rev` now (live.ts: the open canvas loads it)."""
    said = "canvas_changed" if kind == "canvas" else "canvas_marks_changed"
    for person in await offload(sharing.people_of, request.app.state.db, project_id):
        request.app.state.say(person, {said: project_id, "rev": rev})


@router.put("/boards/{kind}")
async def save_board(kind: str, body: dict, request: Request, user: dict = Depends(current_user)):
    _board_kind(kind)
    # the right first: a viewer or someone outside is answered 403 or 404 whatever was sent
    project_id, owner = await offload(_board_owner, request, user, body.get("project"), kind, "creator")
    data = conversations.clean(body.get("data") or {})
    if kind == canvas_marks.KIND:   # checked before it is kept (canvas_marks.py)
        try:
            data = canvas_marks.clean(data, *await offload(_on_canvas, request.app.state.db, owner, project_id))
        except canvas_marks.Refused as refused:
            raise HTTPException(refused.status, str(refused))
        # its size as the page counts it (UTF-8 bytes of compact JSON): Hindi is 3 bytes a letter, not 6
        data = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
        if len(data.encode()) > MAX_BOARD_BYTES:
            raise HTTPException(413, "This canvas is too large to save.")
    else:
        data = json.dumps(data)
    if AGENT_TAB.match(kind) and len(data) > MAX_TAB_BYTES:
        raise HTTPException(413, "This conversation is too large to save. Fold it (/compact) or start a new one.")
    if not AGENT_TAB.match(kind) and len(data) > MAX_BOARD_BYTES:
        raise HTTPException(413, "This canvas is too large to save." if kind in CANVAS_KINDS
                            else "This conversation is too large to save. Fold it (/compact) or start a new one.")
    if AGENT_TAB.match(kind):
        try:
            await offload(conversations.write, request.app.state.db, owner, project_id, kind[len("agent-"):], body.get("data") or {})
        except conversations.Stale as stale:   # an older copy: the page loads the kept one instead (409)
            return JSONResponse({"detail": str(stale), "rev": stale.rev, "writer": stale.writer}, status_code=409)
        return {"ok": True}
    db = request.app.state.db
    if kind in CANVAS_KINDS:
        # Two people on one canvas: written only when the copy it started from (`rev`) is still the kept one, the row
        # locked meanwhile; a newer kept copy is answered 409 and nothing changes (the page merges and saves again).
        # The copy it replaces is kept as an earlier version of the canvas (board_versions.py, Task 40B).
        rev = body.get("rev")
        if rev is not None:
            try:
                rev = int(rev)
            except (TypeError, ValueError):
                raise HTTPException(400, "rev must be a number.")
        saved = await offload(board_versions.save, db, owner, project_id, kind, data, rev, user["id"])
        if saved is None:
            with as_everyone():
                kept = await db.aone("SELECT rev FROM boards WHERE user_id = ? AND project_id IS NOT DISTINCT FROM NULLIF(?, 0) AND kind = ?",
                                     (owner, project_id, kind))
            return JSONResponse({"detail": "The canvas was changed by someone else. Load it again.", "rev": kept and kept["rev"]},
                                status_code=409)
        if project_id and rev is not None:
            # the layout, or the frames moved freely: each its own message (a page from before free frames reads only
            # the first) and its own rev
            await tell_canvas(request, project_id, kind, saved)
        return {"ok": True, "rev": saved} if rev is not None else {"ok": True}
    with as_everyone():
        await db.arun(
            "INSERT INTO boards (user_id, project_id, kind, data, updated, rev) VALUES (?, NULLIF(?, 0), ?, ?, ?, 1) "
            "ON CONFLICT(user_id, project_id, kind) DO UPDATE SET data = excluded.data, updated = excluded.updated, "
            "rev = boards.rev + 1",
            (owner, project_id, kind, data, time.time()))
    return {"ok": True}


@router.delete("/boards/{kind}")
async def delete_board(kind: str, request: Request, project: int = 0, user: dict = Depends(current_user)):
    """Forget the conversation of an agent tab the user deleted, its turn (stopped) and its Claude sessions. Other boards are not deleted
    this way."""
    if not AGENT_TAB.match(kind):
        raise HTTPException(404, "No such board.")
    state = request.app.state
    project_id = await offload(_project_id, request, user, project, "viewer")
    # Its turn stopped and its rows gone. A state without the turns (a test's own, a caller without the full app):
    # its rows are still deleted (a Turns with nothing running here only deletes).
    held = getattr(state, "turns", None) or turns.Turns(state.db)
    await held.forget_tab(user["id"], project_id, kind[len("agent-"):])
    await offload(conversations.delete, state.db, user["id"], project_id, kind[len("agent-"):])
    await forget_sessions(state, user, kind[len("agent-"):])   # its Claude sessions (agent_threads.py)
    return {"ok": True}


@router.post("/agent/fork")
async def fork_conversation(body: dict, request: Request, user: dict = Depends(current_user)):
    """Fork one of the user's agent tabs (the fork button in the history menu). Body: {"project", "from", "to"}: the
    tab copied and the new tab's id (the page made it, as it makes every tab's). The copy holds the whole conversation,
    the run's state and its Claude session (forked on its first message, claude.py), and goes on by itself; the original
    is not changed. Returns {"ok", "turns"}.

    "owner" (optional): the tab is another member's in this shared project (the read-only conversations): the copy is
    the user's own tab, to go on in; its Claude session is not copied (it is the owner's), the turns go as history."""
    source, target = str(body.get("from") or ""), str(body.get("to") or "")
    if not AGENT_TAB.match("agent-" + source) or not AGENT_TAB.match("agent-" + target) or source == target:
        raise HTTPException(400, "Fork needs the tab to copy and a new tab's id.")
    try:
        owner = int(body.get("owner") or 0) or None
    except (TypeError, ValueError):
        raise HTTPException(400, "owner must be a user id.")
    if owner == user["id"]:
        owner = None
    state = request.app.state
    project_id = await offload(_project_id, request, user, body.get("project"), "creator")
    if owner and not project_id:
        raise HTTPException(404, "That conversation has nothing to fork yet.")   # others' work outside a project: none
    # Someone else's chat is copied as the user may read it (internals.Reader: Task 7), never as its owner saw it.
    shown = (await offload(_reader, state.db, user, owner, project_id)).conversation if owner else None
    try:
        data = await offload(conversations.copy, state.db, user["id"], project_id, source, target, owner, shown)
    except ValueError as error:
        raise HTTPException(409, str(error))
    if data is None:
        raise HTTPException(404, "That conversation has nothing to fork yet.")
    await offload(runs.copy, state.db, user["id"], source, target, owner)
    return {"ok": True, "turns": len(data.get("runs") or [])}


def _reader(db, reader, owner_id, project_id=0):
    """The filter of `reader` on the agent work of `owner_id` (internals.Reader): another person's private skills
    named "a private skill", and the rest as the reader's role may see it. Task 37D: for a reader outside the
    project's organization (a guest), its /org- skills too (org_skills.hidden_names)."""
    if owner_id == reader["id"]:
        return internals.Reader(reader, owner_id, ())
    names = set(internals.private_names(db, owner_id)) | set(org_skills.hidden_names(db, reader["id"], project_id))
    return internals.Reader(reader, owner_id, tuple(sorted((n for n in names if len(n) > 1), key=len, reverse=True)))


@router.get("/agent/others")
async def others_conversations(request: Request, project: int = 0, user: dict = Depends(current_user)):
    """The agent conversations the other people in a shared project had in it (this project or module), for everyone
    in it to read: {"people": [{"user_id", "name", "email", "tabs": [{"id", "name", "updated", "turns", "running"}]}]}.
    A tab whose first message is still being answered is listed too ("running"). The emails go only to those who
    manage the people (_sees_emails): everyone else reads each person's name."""
    project_id = await offload(_project_id, request, user, project, "viewer")
    if not project_id:
        return {"people": []}
    return {"people": await offload(conversations.of_others, request.app.state.db, project_id, user["id"],
                                    await offload(_sees_emails, request.app.state.db, user, project_id))}


def _sees_emails(db, user, project_id):
    """Who reads the emails of a project's people beside their names: in an organization's project its Owner (or a
    Studio admin) and Managers, who add and manage people (Task 32); in an older project a Studio admin, as before."""
    top, _ = sharing.top_of(db, project_id)
    if top and top.get("org_id"):
        return orgs.acting_role(db, top["org_id"], user["id"]) in ("owner", "manager")
    return user.get("role") == "admin"


@router.get("/agent/others/{owner}/{tab}")
async def others_conversation(owner: int, tab: str, request: Request, project: int = 0, user: dict = Depends(current_user)):
    """One conversation of someone else in a shared project, to read only: {"data": {...}} as /api/boards gives it,
    filtered for the reader (internals.Reader): a normal user reads an admin's chat as a user reads it."""
    if not AGENT_TAB.match("agent-" + tab):
        raise HTTPException(404, "No such conversation.")
    project_id = await offload(_project_id, request, user, project, "viewer")
    found = await offload(conversations.read_others, request.app.state.db, owner, project_id, tab) if project_id else None
    if found is None:
        raise HTTPException(404, "No such conversation.")
    return {"data": (await offload(_reader, request.app.state.db, user, owner, project_id)).conversation(found)}


def _still_signed_in(db, token, user_id, idle_minutes):
    """Whether the session of a page following a turn is still this user's: not signed out, expired, idle or disabled."""
    with as_everyone():
        found = user_for_token(db, token, idle_minutes=idle_minutes)
    return found is not None and found["id"] == user_id


def _session_check(request, user):
    """For a long stream of the user's own (a turn, a plan): whether their session still holds (Task 36: not signed
    out, idle or disabled), asked now and then while it runs (turns.SESSION_CHECK)."""
    db, token, idle = request.app.state.db, request.cookies.get(COOKIE), request.app.state.settings.idle_minutes

    async def check():
        return await offload(_still_signed_in, db, token, user["id"], idle)
    return check


@router.get("/agent/others/{owner}/{tab}/watch", dependencies=[limited("others-watch", 120, 600)])
async def follow_others_turn(owner: int, tab: str, request: Request, project: int = 0, user: dict = Depends(current_user)):
    """The turn someone else's chat in a shared project is answering now, followed read only (Task 7), as NDJSON:
    {"type": "turn", "instruction", "parts", "auto", "started"}, then its lines as the reader may see them (the same
    as /api/agent/turns/{id}/watch), or the one line {"type": "none"} when no turn runs there. For a viewer or above in
    the project, checked as /api/agent/others/... checks it; anyone else is told there is no such conversation (404).
    It never starts, stops, keeps or charges anything, and does not count as watching the turn. Access taken away
    while it runs ends it within seconds ({"type": "closed"}), at once when it is taken here (Turns.close_followers)."""
    if not AGENT_TAB.match("agent-" + tab) or owner == user["id"]:
        raise HTTPException(404, "No such conversation.")
    db = request.app.state.db
    try:
        project_id = await offload(_project_id, request, user, project, "viewer")
    except HTTPException:
        raise HTTPException(404, "No such conversation.")
    if not project_id:
        raise HTTPException(404, "No such conversation.")
    held = getattr(request.app.state, "turns", None)
    row = await held.running_of(owner, project_id, tab) if held is not None else None
    if row is None:
        return _ndjson(_one({"type": "none"}))
    view = (await offload(_reader, db, user, owner, project_id)).view

    token = request.cookies.get(COOKIE)

    async def allowed():   # every turns.ACCESS_CHECK seconds: still in the project, still signed in, not disabled
        try:
            await offload(sharing.require, db, user, project_id, "viewer")
        except HTTPException:
            return False
        return await offload(_still_signed_in, db, token, user["id"], request.app.state.settings.idle_minutes)
    return _ndjson(held.follow(row, KEEP_ALIVE, view, allowed, user["id"]))


async def _one(line):
    yield line


@router.post("/agent/session/compact", dependencies=[costly("agent")])
async def compact_session(body: dict, request: Request, user: dict = Depends(current_user)):
    """Compact an agent tab's Claude session now (the user's "Compact now"): Claude Code sums up the conversation so far
    and goes on from that, in the same session. Body: {"run", "project_id"}. Returns {"context"} as a plan gives it."""
    return await _patient(_compact_session(body, request, user))


async def _compact_session(body, request, user):
    project = await offload(_project_id, request, user, body.get("project_id"), making=True)
    return await compact(request.app.state, user, body, project)


# ---------------------------------------------------------------- the cast of a project

@router.get("/cast")
async def get_cast(request: Request, project: int = 0, workflow: str = "", user: dict = Depends(current_user)):
    """The always-on entries of a project's kit (what the cast was), and, for a workflow, which of its reference slots
    they fill: [{"asset", "name", "slot", "label", "kind", "role", "item_kind", "said_as"}]."""
    state = request.app.state
    on = await offload(kit.always, state.db, user["id"], await offload(_project_id, request, user, project) or None)
    found = {"always": [memory.kit_row(e) for e in on], "fills": []}
    if workflow and on:
        found["fills"] = kit.fills(workflows.describe(await state.catalog.load(workflow)), on)
    return found


# ---------------------------------------------------------------- motion graphics


# ---------------------------------------------------------------- agent

@router.get("/agent/account")
async def agent_account(request: Request, run: str = "", project_id: int = 0, user: dict = Depends(current_user)):
    """The Claude account of a chat (a tab, in a module) and the ones its person may switch it to, for the model
    picker's second line: {"account": {"id", "kind", "label"} | None, "accounts": [...], "default": id | None}. A member
    with no choice is told no account names (both empty). Never a key or a folder."""
    state = request.app.state
    project = await offload(_project_id, request, user, project_id or None) if project_id else 0
    body = {"run": run} if runs.RUN.match(run or "") else {}
    usable = await offload(claude_accounts.usable, state.db, state.settings, user)
    account, _, _ = await offload(chat_account, state, user, project, body)
    default = await offload(claude_accounts.default_for, state.db, state.settings, user, usable)
    shown = claude_accounts.picker(account, usable)
    return dict(shown, default=default["id"] if default and shown["accounts"] else None)


@router.put("/agent/account/default")
async def agent_default_account(body: dict, request: Request, user: dict = Depends(current_user)):
    raise HTTPException(410, "Studio uses one Claude account.")


@router.get("/agent/status")
async def agent_status(request: Request, user: dict = Depends(current_user)):
    try:
        # "model" is the one used when the user has not picked another; "models" is what they can pick from.
        brain = request.app.state.agent
        models = await brain.offered()
        credits = request.app.state.credits
        prices = await offload(credits.llm_prices)
        return {"online": True, "model": await brain.pick_model(), "models": models, "hosted": [{"id": s["id"], "name": s["name"]} for s in brain.services.values()] + ([{"id":"chatgpt", "name":"ChatGPT"}] if any(m.startswith("chatgpt/") for m in models) else []),
                "prices": {m: prices[m] for m in models if m in prices},   # credits per message; a model not listed is free
                "by_tokens": [m for m in models if m not in prices and credits.token_prices(m)],   # charged by the tokens they use
                # the effort levels each Claude model takes, and the one it uses when none is picked
                "efforts": {m: dict(zip(("levels", "default"), claude.efforts(m) if m.startswith("claude/") else brain.chatgpt.efforts(m)))
                            for m in models if m.startswith("claude/") or (m.startswith("chatgpt/") and brain.chatgpt is not None)},
                # a ChatGPT model's card: its own words and context window (Claude's are known on the page)
                "details": {m: {k: v for k, v in (brain.chatgpt.info.get(m) or {}).items() if k in ("about", "context")}
                            for m in models if m.startswith("chatgpt/") and brain.chatgpt is not None}}
    except agent.AgentError as error:
        return {"online": False, "detail": str(error)}


def _model(body):
    """The model the user picked in the agent panel, as a keyword for the agent's calls; nothing when they picked none."""
    picked = body.get("model")
    return {"model": picked[:120]} if isinstance(picked, str) and picked.strip() else {}


def _structured(value, empty="{}"):
    """A tool's field of structured data (an object or a list): as the model gives it now, or as JSON text, which the
    tools took before they had typed schemas (a session begun then still sends it). Raises ValueError."""
    return value if isinstance(value, (dict, list)) else json.loads(value or empty)


def _project_name(state, project):
    """"Film › Episode 1" for a module, "Film" for a project, "" for all work."""
    if not project:
        return ""
    with as_everyone():
        row = state.db.one("SELECT p.name, pp.name AS parent FROM projects p LEFT JOIN projects pp ON pp.id = p.parent_id WHERE p.id = ?",
                           (project,))
    return "" if row is None else "{} › {}".format(row["parent"], row["name"]) if row["parent"] else row["name"]


def _soon(work):
    """Run `work` (a coroutine) beside the request; a failure is printed, never raised."""
    async def run():
        try:
            await work
        except Exception as error:
            print("Not done beside the request: {}".format(error))
    asyncio.get_running_loop().create_task(run())


def _looks(state, body):
    """The models that look at pictures for a message: {"describe", "review"}. The Claude model the user picked looks
    itself, its quick one describing; with none picked, the agent's usual ones do."""
    picked = _model(body).get("model")
    if not picked:
        return {"describe": None, "review": None}
    return {"describe": state.agent.helper(picked), "review": picked}


# ---------------------------------------------------------------- shared memory

@router.get("/memory")
async def get_memory(request: Request, project: int = 0, user: dict = Depends(current_user)):
    """A project's kit, as the panel of before read it ({"assets": the kit's entries, "uploads": []}); the kit's own
    endpoints are /api/kit. The agent's model first looks at a few pictures it has not described."""
    state = request.app.state
    project = await offload(_project_id, request, user, project)
    # the model looks only where work is paid, and never for an admin viewing the studio as this person (read only)
    if project and not user.get("viewing") and await offload(sharing.may_make, state.db, user["id"], project):
        await payer_lock.use(state, user, project)
        await memory.describe_missing(state, user["id"], await offload(memory.book, state.db, user["id"], project), limit=6)
    found = await offload(memory.panel, state.db, user["id"], project or None)
    found["skills"] = [{"id": s["id"], "title": s["title"], "version": s["version"]} for s in skills.shown_to_users()]
    return found


@router.get("/skills")
async def list_skills(request: Request, user: dict = Depends(current_user)):
    """Every skill the agent can use for this user, with its recipe, for the Skills page and the picker: the user's own
    first (user_skills.py: "mine", "status", "admin_note", "blocked"; a blocked one is shown, never offered), then the
    studio's (files on the server, changed in the admin console).

    A skill is used only when the user picks it (/<id> in a message, or the picker), apart from the studio's defaults
    (a video asked for with none picked gets skills.DEFAULT). An admin viewing as this user sees the names of their own
    skills, not their text.

    A studio skill comes as its name and description only (STUDIO_FIELDS): its text, trigger words, hand-ons and craft
    mark are the studio's own, and are read in the admin console (/api/admin/skills), never here."""
    own = await offload(user_skills.mine, request.app.state.db, user["id"])
    shared = await offload(org_skills.listed, request.app.state.db, user["id"])   # Task 37D: my organizations' (/org-…), names only
    return {"skills": [user_skills.shown(r, with_text=not user.get("viewing")) for r in own] + shared + [
        dict({k: s[k] for k in STUDIO_FIELDS}, mine=False, aka=skills.aka(s["id"])) for s in skills.shown_to_users()]}


ORG_GONE = "it is no longer an approved skill of this project's organization"   # an /org- skill withdrawn, removed or off (Task 37D)
STUDIO_FIELDS = ("id", "title", "version", "desc")   # what GET /api/skills says of a studio skill (with "mine": False)
# and "aka": the other names the menu finds it by (its title before 27 December, its old ids: skills.aka)

# Which skill a message uses, and why, as its one step in the chat says it (Task 29 Fix 14), the skill's name first:
# "Script to Video · you picked it". The steps a skill loads on its way follow it ("Loaded the skill “Craft Director”").
PICKED = "you picked it"
CARRIED = "carried on from before in this conversation"
DEFAULT_VIDEO = "chosen by Studio, the default for making a video"
DEFAULT_MOTION = "chosen by Studio, the default for a brand's motion graphics"
AUTO = "chosen by Studio, for multi-shot story work"
CHOSEN = "chosen by Studio"
FITTED = "chosen by the agent: it fits what you asked"   # Task 37B: picked by its "Use when" description
NO_SKILL = "No skill used"


COPY_CHECKED_TOOLS = ("state_write", "book_save", "book_import", "save_note", "memory", "page_write", "page_build",
                      "page_change", "skill_draft", "motion_template", "motion_batch")
COPIED_WRITE = ("Not written: it holds Studio's own skill text (its steps, headings or mark). Write your own words and the "
                "results of the work; a skill's text never goes into the run state, NeuralCore, memory, a page or a draft.")


async def _can_spend(state, payer):
    """Whether the payer may spend a credit now (credits.check: balance, limits, organization), before the skill pick
    calls a model (Task 37B). The message's own check, later, says why not."""
    try:
        await offload(state.credits.check, payer, 1)
    except Exception:
        return False
    return True


def _texts_of(value):
    """Every piece of text in a tool call's fields (strings in lists and objects too), for the copy check."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            if key != "tool":
                yield from _texts_of(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _texts_of(inner)


def _copy_checked(tool, noted_ok, no, why=None):
    """A write tool that first refuses a call holding a Studio skill's text (skills.studio_overlap, Task 37B). `why`:
    the call's own reason, added to the refusal (skill_draft: user_skills.studio_copy, Task 37C)."""
    async def checked(call):
        texts = list(_texts_of(call))
        if texts and skills.studio_overlap("\n".join(texts))["copies"]:
            noted_ok("skip", "Not written: it held Studio's own skill text")
            reason = await offload(why, call) if why else None
            return no("{} {}".format(COPIED_WRITE, reason) if reason else COPIED_WRITE)
        return await tool(call)
    return checked


def _skill_draft_why(call):
    """Why a skill_draft call can't be kept, in the words a skill saved on the Skills page is refused with (Task 37C)."""
    return user_skills.studio_copy(call.get("value"), call.get("text"), call.get("query"))


def skill_name(skill):
    """A skill's name in a step: its title (a motion skill's before " — "). A skill a user uploaded is quoted, so that
    to anyone but its owner it reads "a private skill" (internals.py names a private skill only where it is quoted)."""
    title = str(skill["title"]).split(" — ")[0]
    return "“{}”".format(title) if skill.get("private") else title


def skill_step(skill, why):
    return "{} · {}".format(skill_name(skill), why)


ENTRY_FIELDS = ("look_of", "variant", "from_scene", "palette", "relations")   # book_save's JSON fields of an entry (kit.update)
SCRIPT_CHARS = 200_000   # the most of a script book_save keeps from text, as one typed into NeuralCore (api/kit.SCRIPT_CHARS)


def _is_admin(user):
    return str(user.get("role") or "") == "admin" and not user.get("viewing")


@router.get("/skills/drafts")
async def list_skill_drafts(user: dict = Depends(current_user)):
    """The skills drafted in chats that wait for an admin: an admin sees every one, anyone else their own. They are
    published in the admin console (POST /api/admin/skills/drafts/{id}/publish), never here."""
    found = skills.drafts()
    if _is_admin(user):
        return {"drafts": found, "can_publish": False}
    studio = skills.studio_text()   # every Studio skill's text and mark, the hidden ones too (Task 37A review)
    return {"drafts": [dict(d, text=skills.without_copied(d["text"], studio)) for d in found if d["by"] == user["id"]],
            "can_publish": False}


@router.post("/skills/drafts/{draft_id}/publish")
async def publish_skill_draft(draft_id: str, user: dict = Depends(current_user)):
    """Refused on the studio's site: a published skill changes what the agent does for everyone, so it is an admin's
    change, made in the admin console, which asks for its own sign-in (and two-step sign-in, when the studio asks it of
    admins) and writes it in the audit log."""
    raise HTTPException(403, "Skills are published in the admin console (Skills, Drafts)." if _is_admin(user)
                        else "Only an admin can publish a skill.")


@router.delete("/skills/drafts/{draft_id}")
async def discard_skill_draft(draft_id: str, user: dict = Depends(current_user)):
    """Throw a draft away: an admin, or whoever drafted it."""
    draft = next((d for d in skills.drafts() if d["id"] == draft_id), None)
    if draft is None:
        raise HTTPException(404, "No such draft.")
    if not _is_admin(user) and draft["by"] != user["id"]:
        raise HTTPException(403, "Only an admin or whoever drafted it can throw it away.")
    skills.discard(draft_id)
    return {"ok": True}


@router.get("/agent/preferences")
async def agent_preferences(request: Request, user: dict = Depends(current_user)):
    """The user's own settings of the agent: {"retry_once": a failed shot is made again once by itself (off by default),
    "model" (null: the studio's default), "effort": {model: level}, "permission": "all", "videos" or "always" (whether
    a plan runs without Approve; the server holds an automatic approval to it), "explain": {conversation: bool}, and "mode"
    ("lite", "pro", "ultra" or "custom") when one was chosen}."""
    db = request.app.state.db
    return {"retry_once": await offload(aftercare.retry_on, db, user["id"]), **await offload(preferences.agent, db, user["id"])}


@router.put("/agent/preferences")
async def save_agent_preferences(body: dict, request: Request, user: dict = Depends(current_user)):
    """Any of the fields GET gives; the others stay as they are."""
    db = request.app.state.db
    if isinstance(body.get("retry_once"), bool):
        await offload(aftercare.set_retry, db, user["id"], body["retry_once"])
    try:
        kept = await offload(preferences.set_agent, db, user["id"], body) if set(body) - {"retry_once"} else await offload(preferences.agent, db, user["id"])
    except ValueError as error:
        raise HTTPException(400, str(error))
    return {"retry_once": await offload(aftercare.retry_on, db, user["id"]), **kept}


@router.get("/preferences")
async def studio_preferences(request: Request, user: dict = Depends(current_user)):
    """The user's choices in the studio's pages: {"workflows": {kind: workflow id used last}, "kind": the kind Create
    showed last, "project": the project Create used last (null: none), "skills": the skills used lately, newest first,
    "seen": the one-time tips already shown, such as the canvas's first tip}."""
    return await offload(preferences.studio, request.app.state.db, user["id"])


@router.put("/preferences")
async def save_studio_preferences(body: dict, request: Request, user: dict = Depends(current_user)):
    """Any of the fields GET gives; a workflow per kind is added to those kept."""
    try:
        return await offload(preferences.set_studio, request.app.state.db, user["id"], body)
    except ValueError as error:
        raise HTTPException(400, str(error))


# ---------------------------------------------------------------- review

@router.post("/agent/review", dependencies=[costly("agent")])
async def agent_review(body: dict, request: Request, user: dict = Depends(current_user)):
    return await _patient(_agent_review(body, request, user))


async def _agent_review(body, request, user):
    return await shot_check.agent_review(request.app.state, user, body)


@router.post("/agent/review/answer")
async def agent_review_answer(body: dict, request: Request, user: dict = Depends(current_user)):
    """The user's answer to a clear problem under a shot (Task 50): {"item", "answer": "keep" | "retake"}. Kept with the
    verdict, so the note is not shown, nor raised by the agent, again. "retake" is said when the priced retake is
    queued (the browser queues it: nothing starts here). A viewer answers nothing."""
    state = request.app.state
    item = await offload(_answerable, state, user, body.get("item"))
    if body.get("answer") not in ("keep", "retake"):
        raise HTTPException(400, "The answer is keep or retake.")
    verdict = await offload(shot_check.answer, state.db, user["id"], item, body["answer"])
    if verdict is None:
        raise HTTPException(409, "That result has no problem to answer.")
    return {"verdict": verdict}


@router.post("/agent/review/reference")
async def agent_review_reference(body: dict, request: Request, user: dict = Depends(current_user)):
    """"Use as new reference" (Task 50), after the user's yes: {"item", "asset"}. The result (a picture) becomes the
    picture of the NeuralCore entry it was compared with; the old picture stays, as an entry of its own."""
    state = request.app.state
    item = await offload(_answerable, state, user, body.get("item"))
    try:
        done = await offload(shot_check.use_as_reference, state, user["id"], item["project_id"], item, body.get("asset"))
    except ValueError as error:
        raise HTTPException(409, str(error))
    verdict = await offload(shot_check.answer, state.db, user["id"], item, "reference")
    state.notify(user["id"])
    return {**done, "verdict": verdict}


def _answerable(state, user, item_id):
    """A result of this module that this person may answer a note on: one they may open, in a module where they may
    make things (a creator or more; a viewer sees the note without buttons)."""
    db = state.db
    row = None
    if isinstance(item_id, int) and not isinstance(item_id, bool):
        with as_everyone():
            row = db.one("SELECT * FROM generations WHERE id = ?", (item_id,))
    if row is None or not row["project_id"] or sharing.item_role(db, user["id"], row) is None:
        raise HTTPException(404, "No such item.")
    sharing.require_making(db, user, row["project_id"])
    row = kit.item_in_module(db, user["id"], row["project_id"], row["id"])   # of this module, as the agent reads it
    if row is None:
        raise HTTPException(404, "No such item.")
    return row


def _made_here(state, user, item_id):
    """A result a review or a retake may work on: any of the module's, whoever made it, when this person's project role
    lets them make things (31 Dec, the user's rule: inside a module nothing is personal; sharing.module_item), in a
    project where they may make things now (an older project starts nothing: sharing.OLDER)."""
    db = state.db
    row = sharing.module_item(db, user["id"], item_id) if isinstance(item_id, int) and not isinstance(item_id, bool) else None
    if row is None:
        raise HTTPException(404, "No such item.")
    if not row["project_id"]:   # an older item in no project: nothing is made for it there
        raise HTTPException(409, sharing.NO_PROJECT)
    sharing.require_making(db, user, row["project_id"])
    return row


async def _retake_refused(state, item):
    """Why a retake of this item can't be made in its organization (Task 31: its model isn't allowed there now), in the
    words for people, or None."""
    from .. import model_rules
    try:
        wf = await state.catalog.load(item["workflow"])
    except (workflows.WorkflowError, HTTPException):
        return None
    return await offload(model_rules.problem_for_project, state.db, item.get("project_id"), wf["id"], wf)


async def _retake(state, user, item, verdict, previous):
    """The job settings of a retake of a failed item: the same workflow and settings with the fixed prompt and a new
    seed, priced. None when the item was not made by a workflow with a prompt, or the review gave no new prompt."""
    fix = verdict.get("fix") or {}
    if not fix.get("prompt"):
        return None
    try:
        wf = await state.catalog.load(item["workflow"])
        schema = workflows.describe(wf)
    except (workflows.WorkflowError, HTTPException):
        return None
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    if "prompt" not in roles:
        return None
    from .. import model_rules   # Task 31: no retake on a model the item's organization may no longer use (never swapped)
    if await offload(model_rules.problem_for_project, state.db, item.get("project_id"), wf["id"], wf):
        return None
    settings = json.loads(item["settings"] or "{}")
    workflows.pin_options(schema, settings)   # a retake is made as its item was (Task 9: a default changed since is not taken)
    settings["values"] = dict(settings.get("values") or {}, **{roles["prompt"]["id"]: fix["prompt"]})
    settings.update(workflow=schema["id"], seed_mode="random", parent=item["id"], project_id=item["project_id"],
                    name=(item["name"].removesuffix(" · retake") + " · retake")[:80])   # a retake of a retake is not named twice
    shot = settings.get("shot")
    if isinstance(shot, dict) and shot.get("id"):
        settings["shot"] = {"id": shot["id"], "take": int(shot.get("take") or 1) + 1}
    start = None
    first_frame = (schema.get("slots") or {}).get("first_frame")
    if fix.get("start_from_previous") and previous and first_frame:
        start = {"id": previous["id"], "name": previous["name"], "slot": first_frame}   # the browser fills the slot on Approve
    try:
        quote = await price(state, wf, settings, user["id"])
    except (workflows.WorkflowError, HTTPException, ValueError, KeyError):
        return None
    return {"settings": settings, "credits": quote["credits"], "time": quote["text"], "prompt": fix["prompt"],
            "why": fix.get("why") or "", "start": start,
            "workflow_title": schema["title"], "model_name": _model_name_of(schema, settings)}


def _model_name_of(schema, settings):
    """The plain name of the model a planned step uses (workflows.schema_model_name), shown on its card."""
    try:
        return workflows.schema_model_name(schema, workflows.context(schema, settings))
    except (workflows.WorkflowError, ValueError, KeyError):
        return workflows.plain_model_name(schema["title"])


@router.post("/agent/compact", dependencies=[costly("agent")])
async def agent_compact(body: dict, request: Request, user: dict = Depends(current_user)):
    return await _patient(_agent_compact(body, request, user))


async def _agent_compact(body, request, user):
    """Fold a conversation into the Direction, the durable notes the agent reads in place of old turns.
    Body: {"history": [...as for plan], "direction"?: the notes so far, "project_id"}. Returns {"direction"}. Nothing is
    queued. It asks the agent's model: only in a project of an organization, as a creator or more."""
    project = await offload(_project_id, request, user, body.get("project_id"), making=True)
    await payer_lock.use(request.app.state, user, project)
    turns = agent.past_turns(body.get("history"))
    if not turns and not body.get("direction"):
        raise HTTPException(400, "There is nothing to fold yet.")
    try:
        text = await request.app.state.agent.compact(turns, str(body.get("direction") or ""), **_model(body))
    except agent.AgentError as e:
        raise HTTPException(502, str(e))
    return {"direction": text}


STILL_WORKFLOWS = ("flux2_klein_9b", "krea2_turbo")   # cheap picture workflows, in the order the storyboard prefers them


async def _org_kept(state, project, ids):
    """Of these workflow ids, those the organization of the project may use (Task 31, model_rules.py): all of them in
    no project, or where it uses both kinds."""
    from .. import model_rules
    from .studio import org_models
    org = await offload(model_rules.org_of_project, state.db, project) if project else None
    return (await offload(org_models, state, org, list(ids)))[0]


async def _still_workflow(state, user, project=None):
    """The workflow that draws a storyboard still: a cheap picture workflow that is switched on, and allowed in the
    project's organization (Task 31). None when there is none."""
    every = await state.catalog.listing()
    on = await offload(state.credits.enabled_of, [w["id"] for w in every], user)
    on = await _org_kept(state, project, on)
    found = [w for w in every if w["kind"] == "image" and not w.get("error") and w["id"] in on]
    for word in STILL_WORKFLOWS:
        for w in found:
            if word in w["id"]:
                return w["id"]
    return found[0]["id"] if found else None


def _proposals(shots):
    """The shots of a staged plan as sent by the browser: [(shot id, the model's proposal for it, the shot)], the usable ones."""
    out = []
    for shot in (shots if isinstance(shots, list) else [])[:agent.MAX_STEPS]:
        proposal = shot.get("proposal") if isinstance(shot, dict) else None
        ident = memory.clean_shot({"id": shot.get("shot_id")}) if isinstance(shot, dict) else None
        if isinstance(proposal, dict) and ident and proposal.get("tool", "generate") == "generate" \
                and str(proposal.get("workflow") or "").startswith("video/"):
            out.append((ident["id"], proposal, shot))
    return out


def _as_shot(step, shot_id):
    step["shot_id"] = shot_id
    step["settings"]["shot"] = {"id": shot_id, "take": 1}
    return step


@router.post("/agent/storyboard", dependencies=[costly("agent")])
async def agent_storyboard(body: dict, request: Request, user: dict = Depends(current_user)):
    """Stage one of a long film: a cheap still for each planned video shot, to look at before any clip is made.
    Body: {"shots": [{"shot_id", "proposal"}], "project_id"?}. Returns {"steps": [...], "dropped": [...], "total"};
    nothing is queued or charged: the browser queues the stills on Approve, as for any plan."""
    state = request.app.state
    project = await offload(_project_id, request, user, body.get("project_id"), making=True)
    wanted = _proposals(body.get("shots"))
    if not wanted:
        raise HTTPException(400, "There are no video shots to draw first.")
    still = await _still_workflow(state, user, project or None)
    if not still:
        raise HTTPException(400, await _none_left(state, project, "image") or "No picture model is switched on to draw the stills with.")
    schemas = {still: workflows.describe(await state.catalog.load(still))}
    pinned, menu = await offload(kit.always, state.db, user["id"], project or None), await _menu(state, user, project or None)
    steps, dropped = [], []
    for shot_id, proposal, _ in wanted:
        card = {key: proposal.get(key) for key in ("prompt", "orientation", "shot_size", "angle", "end_state", "shot_number")}
        card.update(tool="generate", workflow=still, name="Still · " + str(proposal.get("name") or "shot")[:70])
        before = len(steps)
        reason = await _plan_step(state, card, "", steps, {}, schemas, {}, {}, [], pinned, project or None, {}, [], menu,
                                  await offload(core.Core, state.db, user["id"], "", project))
        if len(steps) == before:
            dropped.append((proposal.get("name") or "a shot", reason or "it could not be drawn"))
            continue
        _as_shot(steps[-1], shot_id)
        steps[-1].update(stage="still", proposal=proposal)   # the video proposal travels with the still, to animate it later
    return {"steps": steps, "dropped": dropped, "total": sum(s["credits"] for s in steps)}


@router.post("/agent/animate", dependencies=[costly("agent")])
async def agent_animate(body: dict, request: Request, user: dict = Depends(current_user)):
    """Stage two: each approved still becomes the first frame of its clip. Body: {"shots": [{"shot_id", "item", "proposal"}],
    "project_id"?}, item being the library id of the still. Returns {"steps", "dropped", "total"}, not queued."""
    state = request.app.state
    project = await offload(_project_id, request, user, body.get("project_id"), making=True)
    steps, dropped, names, kinds, shapes, schemas, wanted = [], [], {}, {}, {}, {}, []
    for shot_id, proposal, shot in _proposals(body.get("shots")):
        row = await offload(kit.item_in_module, state.db, user["id"], project, shot.get("item"), "image")
        if row is None:
            dropped.append((proposal.get("name") or "a shot", "its still is not there"))
            continue
        made = json.loads(row["context"] or "{}")
        names[row["id"]], kinds[row["id"]] = row["name"], {"name": row["name"], "kind": "image"}
        if made.get("width") and made.get("height"):
            shapes[row["id"]] = [made["width"], made["height"]]
        wanted.append((shot_id, proposal, row["id"]))
        # Langfuse: the still was approved (a still made again instead is "approved" 0, see agent_reroll)
        await offload(state.traces.langfuse.item_score, row["id"], "approved", 1, "approved-{}".format(row["id"]))
        if proposal["workflow"] not in schemas:
            try:
                schemas[proposal["workflow"]] = workflows.describe(await state.catalog.load(proposal["workflow"]))
            except (workflows.WorkflowError, HTTPException):
                pass
    pinned, menu = await offload(kit.always, state.db, user["id"], project or None), await _menu(state, user, project or None)
    kept = await _org_kept(state, project or None, schemas)   # Task 31: a model the organization may not use isn't planned
    for shot_id, proposal, item in wanted:
        if proposal["workflow"] in schemas and proposal["workflow"] not in kept:
            from .. import model_rules
            org = await offload(model_rules.org_of_project, state.db, project)
            dropped.append((proposal.get("name") or "a shot", model_rules.not_here((org or {}).get("name"))))
            continue
        before = len(steps)
        reason = await _plan_step(state, dict(proposal, start_from=item, after=0, uses=[]), "", steps, {}, schemas, names, kinds, [],
                                  pinned, project or None, shapes, [], menu, await offload(core.Core, state.db, user["id"], "", project))
        if len(steps) == before:
            dropped.append((proposal.get("name") or "a shot", reason or "it could not be planned"))
            continue
        _as_shot(steps[-1], shot_id)
    return {"steps": steps, "dropped": dropped, "total": sum(s["credits"] for s in steps)}


@router.post("/agent/reroll", dependencies=[costly("agent")])
async def agent_reroll(body: dict, request: Request, user: dict = Depends(current_user)):
    """Another take of a finished shot: the same prompt and settings with a new seed, priced and not queued.
    Body: {"item", "prompt"?}. Returns {"retake"}, as the review does for a failed shot."""
    state = request.app.state
    item = await offload(_made_here, state, user, body.get("item"))
    try:
        schema = workflows.describe(await state.catalog.load(item["workflow"]))
    except (workflows.WorkflowError, HTTPException):
        raise HTTPException(400, "The model that made this is gone.")
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    made_with = (json.loads(item["settings"] or "{}").get("values") or {}).get((roles.get("prompt") or {}).get("id"))
    prompt = str(body.get("prompt") or "").strip() or str(made_with or "")
    retake = await _retake(state, user, item, {"fix": {"prompt": prompt, "why": "Another take of the same shot."}}, None) if prompt else None
    if retake is None:
        refused = await _retake_refused(state, item)   # Task 31: its model isn't allowed in the organization now
        raise HTTPException(409 if refused else 400, refused or "This one cannot be made again.")
    from .. import approval   # Task 57B: an approved shot asks first on the card; the yes goes with the job (approval.YES)
    hit = await offload(approval.remake_hit, state.db, item["project_id"], retake["settings"], retake["settings"].get("workflow"))
    if hit is not None:
        retake.update(ask=approval.ask_words(hit), approved=hit["id"])
    await offload(state.traces.langfuse.item_score, item["id"], "approved", 0, "approved-{}".format(item["id"]))   # Langfuse: asked to redo it
    return {"retake": retake}


def _model_note(state, org, every_workflow, usable_ids, refused_here, locked_ids=(), named_locked=(), owner=False):
    """What the agent is told of the organization's model choice (Task 31), "" where it uses both: which kinds it may
    use, what to say for another model, and the kinds it has none of.

    Task 34, "ComfyUI models only": the paid models (`locked_ids`) are never named to it, so it never brings them up.
    For a kind with only paid models it says they need purchased credits. For each locked model the user named in this
    message (`named_locked`, ids) it is told the pop-up's words and a ComfyUI model of the same kind to offer, if any."""
    from .. import model_rules
    if not org or (org.get("model_source") or "both") == "both":
        return ""
    providers = getattr(state.catalog, "providers", None)

    def group(w):
        return model_rules.group_of(providers.get(w["id"]) if providers is not None else None, w["id"])
    groups_on = {group(w) for w in every_workflow if w["id"] in usable_ids}
    groups_all = {group(w) for w in every_workflow if w["id"] in usable_ids or w["id"] in refused_here}
    groups_locked = {group(w) for w in every_workflow if w["id"] in locked_ids}
    lines = ["Models in this project: its organization, {}, may use {} (the Studio admin's choice). \"Workflows\" lists "
             "only those. If the user asks for another model, say in plain words: \"{}\" and suggest one of the same kind "
             "from \"Workflows\"; never plan a step on another model.".format(
                 org["name"], model_rules.WORDS[org["model_source"]].lower(), model_rules.not_here(org["name"]))]
    if locked_ids:
        lines.append("Paid models need purchased credits here: never bring one up yourself.")
    for g in sorted(groups_all - groups_on):
        words = model_rules.GROUP_WORDS.get(g, g)
        if g in groups_locked:
            lines.append("It has no {} model it can use now: the {} models need purchased credits. If the user wants "
                         "one, say \"{}\"".format(words, words, model_rules.ask_line(org["name"], owner)))
        else:
            lines.append("It has no {} model: if the user wants one, say \"{}\"".format(words, model_rules.none_left(org["name"], g)))
    for wid in named_locked:
        w = next((x for x in every_workflow if x["id"] == wid), None)
        if w is None:
            continue
        instead = next((x for x in every_workflow if x["id"] in usable_ids and group(x) == group(w)), None)
        offer = ("then offer {} (a ComfyUI model that makes the same kind of thing) instead".format(instead["title"]) if instead
                 else "and say there is no ComfyUI {} model to use instead".format(model_rules.GROUP_WORDS.get(group(w), group(w))))
        lines.append("The user named {}: \"{} {}\" Say this in plain words, {}, and never plan a step on it.".format(
            w["title"], model_rules.purchase_text(w["title"], org["name"]), model_rules.ask_line(org["name"], owner), offer))
    return "\n".join(lines)


async def _none_left(state, project, group):
    """The words when the project's organization has no model of this group ("North Films has no image model
    available. Ask the Studio admin."), or None."""
    from .. import model_rules
    org = await offload(model_rules.org_of_project, state.db, project) if project else None
    if not org or org.get("model_source", "both") == "both":
        return None
    return model_rules.none_left(org["name"], group)


async def _menu(state, user, project=None):
    """The workflows an approval card can switch a step to: every readable one that is switched on, that some key
    could make now (a provider model no key reaches is not offered, as for planning), and that the project's
    organization may use (Task 31)."""
    every = await state.catalog.listing()
    on = await offload(state.credits.enabled_of, [w["id"] for w in every], user)
    on -= set(await unreachable(state, every))
    usable = await _org_kept(state, project, on)
    shown = [{"id": w["id"], "title": w["title"], "kind": w["kind"]} for w in every
             if w["kind"] in ("video", "image", "audio") and not w.get("error") and w["id"] in usable]
    # Task 34: on "ComfyUI models only", the paid models on for everyone follow, locked (shown, never chosen: choosing
    # one on the card is refused as Task 31 refuses it)
    locked = await _org_locked(state, project, [w["id"] for w in every if w["id"] in on - usable and not w.get("error")])
    return shown + [{"id": w["id"], "title": w["title"], "kind": w["kind"], "locked": "purchase"} for w in every
                    if w["kind"] in ("video", "image", "audio") and w["id"] in locked]


async def _org_locked(state, project, ids):
    """Of these workflow ids (on for this person, not allowed in the project's organization), the paid models shown
    locked there (Task 34): only on "ComfyUI models only", and only those on for everyone."""
    from .. import model_rules
    from .studio import org_models
    org = await offload(model_rules.org_of_project, state.db, project) if project else None
    if not ids or (org or {}).get("model_source") != "comfyui":
        return set()
    for_everyone = await offload(state.credits.enabled_of, list(ids), None)
    return set((await offload(org_models, state, org, [], [w for w in ids if w in for_everyone]))[1]["locked"])


@router.post("/agent/step", dependencies=[costly("agent")])
async def agent_step(body: dict, request: Request, user: dict = Depends(current_user)):
    """Change one step of a plan on its approval card: the model, the exact ratio ("4:3"; "orientation" from an older
    page), the sound ("on", "off", "own_voice"), the resolution, the length or the prompt (step_card.rebuilt). The step
    is built again with the same checks as a planned one and priced, its menu's other models too. Nothing is queued or
    charged. A change that would drop a reference the user gave is refused by name; what the new model can't do as
    asked is the nearest it can, said in "adjusted". Fields the server set on the planned step are kept."""
    state = request.app.state
    step, change = body.get("step") or {}, body.get("change") or {}
    old = step.get("settings") if isinstance(step, dict) else None
    if not isinstance(old, dict) or not old.get("workflow") or not isinstance(change, dict):
        raise HTTPException(400, "Only a generation can be changed here.")
    project = await offload(_project_id, request, user, old.get("project_id"), making=True)
    pinned = await offload(kit.always, state.db, user["id"], project or None)
    wf, schema, settings, uses, start, after, adjusted = await step_card.rebuilt(state, project, pinned, step, change)
    if not await offload(state.credits.enabled, schema["id"], user):
        raise HTTPException(400, "This model is switched off for now.")
    from .studio import model_refusal
    from .. import model_rules
    model_refusal(state, await offload(model_rules.org_of_project, state.db, project) if project else None, wf)
    try:
        shown = await _shown_step(state, schema, settings, await _menu(state, user, project or None), uses, start, after, step.get("why") or "",
                                  user["id"])
    except workflows.WorkflowError as e:
        raise HTTPException(400, str(e))
    for key in step_card.CARD_KEPT:   # what the server set on the planned step stays with it
        if key in step and key not in ("shot_number", "board"):
            shown[key] = step[key]
    for key in ("shot_number", "board"):
        if key in settings:
            shown[key] = settings[key]
    shown["adjusted"], shown["adjusted_by"] = list(adjusted.values()), adjusted
    await step_card.greyed_menu(state, project, pinned, shown)   # its prices when the model menu is opened (/step/menu)
    return shown


@router.post("/agent/step/menu", dependencies=[limited("step-menu", 120, 300)])   # prices only: no model is asked
async def agent_step_menu(body: dict, request: Request, user: dict = Depends(current_user)):
    """The model menu of a step on its approval card, opened: {"models": {workflow id: {"credits"} or {"why"}}}, each
    model priced for the step as it is now, as approving it would charge it, or why it can't make it. Nothing is
    changed, queued or charged."""
    state = request.app.state
    step = body.get("step") or {}
    old = step.get("settings") if isinstance(step, dict) else None
    if not isinstance(old, dict) or not old.get("workflow"):
        raise HTTPException(400, "Only a generation can be changed here.")
    # the same answer as /agent/step: priced only in a project of an organization, as a creator or more there
    project = await offload(_project_id, request, user, old.get("project_id"), making=True)
    pinned = await offload(kit.always, state.db, user["id"], project or None)
    kind = str(old["workflow"]).split("/", 1)[0]
    shown = dict(step, menu={"workflows": [w for w in await _menu(state, user, project or None) if w["kind"] == kind]})
    return {"models": await step_card.menu_of(state, project, pinned, shown, user["id"], prices=True)}


@router.post("/agent/plan")
async def agent_plan_route(body: dict, request: Request, user: dict = Depends(current_user)):
    """Ask the agent for a plan (agent_plan). A message sent again with the same turn id watches the turn it already is,
    and one sent while another turn runs on its tab is refused (409, with that turn's id): neither is counted against
    the "agent" rate limit, which every other message is, as costly("agent") counts it."""
    turn_id = _turn_id(body, request)
    if turn_id:
        joined = await _joined(request, user, body, turn_id)
        if joined is not None:
            return joined
    await refuse_over(request, "agent", user["id"])
    return await agent_plan(body, request, user)


async def agent_plan(body: dict, request: Request, user: dict):
    """Ask the agent for a plan. Each step comes back as checked, priced job settings; nothing is queued or charged.

    Asked with "Accept: application/x-ndjson", it answers as it works: one JSON line per thing it does ("status" while
    it is busy, "activity" and "thought" for its log, "draft" with the reply so far while it is written, never kept:
    drafts.py), then the plan ({"type": "plan", ...}) or {"type": "error"}.
    Otherwise it answers once, with the plan and its log. The Director calls this directly (api/director.py), with
    no rate limit and no turn.

    A turn (the Agent tab's): NDJSON with "turn", an id the page made. The message then runs in a task of its own
    (turns.py) and this request only watches it: the page may go away and come back (GET /api/agent/turns, GET
    /api/agent/turns/{id}/watch). The body may say what the page shows of the message ("shown", "parts", "auto",
    "changes": the `at` of the plan it changes); it is kept with the turn."""
    instruction = str(body.get("instruction") or "").strip()[:2000]
    if not instruction:
        raise HTTPException(400, "Write a message for the agent.")
    await offload(guardrails.turn_check, request.app.state.db)   # the studio's stop; the agent's limits read again
    project = await offload(_project_id, request, user, body.get("project_id"), making=True)
    # Who pays for this message: the project's organization, for this person, fixed now and saved with the turn. Every
    # charge of the turn uses it, even after its page closed, the project moved or the person left.
    payer = await offload(request.app.state.credits.payer_for, user, project)
    turn_id = _turn_id(body, request)
    if turn_id:
        return await _start_turn(request, user, body, instruction, project, turn_id, payer)
    # What the agent's work says of how the studio is built (skills, NeuralCore, its session, tokens) is put in plain
    # words for someone who may not see it (internals.py).
    events = internals.for_user(_kept_alive(_planning(request, user, body, instruction, project, payer)), user)
    if "application/x-ndjson" in request.headers.get("accept", ""):
        async def lines():
            sent = []   # the rows sent, so the steps still running when it fails end as stopped
            try:
                async for event in events:
                    if event.get("type") == "activity":
                        sent.append(event)
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            except Exception as error:   # the stream has started: the error goes in it, not in the status code
                for stopped in turns.unfinished(sent):
                    yield json.dumps(stopped, ensure_ascii=False) + "\n"
                # an account out with nothing taking over (AccountOut): which, when it is back, the key offered; any
                # other failure in the studio's own words for a user (turns.error_line), as the reader may see it
                yield json.dumps(internals.viewer(user)(turns.error_line(error)), ensure_ascii=False) + "\n"
        return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
    plan = None
    async for event in events:
        if event["type"] == "plan":
            plan = event
    return {k: v for k, v in plan.items() if k != "type"}


def _turn_id(body, request):
    """The turn id a message was sent with, when it runs as a turn (NDJSON only); None otherwise."""
    turn_id = body.get("turn")
    if turn_id is None or "application/x-ndjson" not in request.headers.get("accept", ""):
        return None
    if not isinstance(turn_id, str) or not turns.TURN_ID.match(turn_id):
        raise HTTPException(400, "turn must be 8 to 64 letters, digits, - or _.")
    return turn_id


def _turn_tab(body):
    """The agent tab a turn is in: its id ("run"), or "main", as the agent's threads say (agent_threads.py)."""
    run = body.get("run")
    return run if isinstance(run, str) and runs.RUN.match(run) else "main"


def _ndjson(events):
    return StreamingResponse((json.dumps(event, ensure_ascii=False) + "\n" async for event in events),
                             media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def _busy(busy):
    return JSONResponse({"detail": "The agent is still answering your last message in this conversation. Wait for it, "
                                   "or stop it.", "turn": busy.running}, status_code=409)


async def _joined(request, user, body, turn_id):
    """A message whose turn id is a turn already: that turn, watched (it is not run again, nor charged). One sent while
    another turn runs on its tab: 409 with that turn's id, for the page to watch. None: it may start."""
    project = await offload(_project_id, request, user, body.get("project_id"))
    try:
        found = await request.app.state.turns.existing(user["id"], project, _turn_tab(body), turn_id)
    except turns.Busy as busy:
        return _busy(busy)
    if found is None:
        return None
    return _ndjson(request.app.state.turns.watch(turn_id, KEEP_ALIVE, signed_in=_session_check(request, user)))


async def _start_turn(request, user, body, instruction, project, turn_id, payer):
    """Start the turn (its row, then its task) and watch it. The events kept are the ones the user may see."""
    state = request.app.state
    try:
        # The turn keeps its events whole, in server memory only: each watcher is sent them through their own filter
        # (internals.Reader), the owner as they may see them, a colleague as they may (Task 7).
        await state.turns.begin(user["id"], project, _turn_tab(body), turn_id, turns.message_of(body, instruction),
                                lambda: _planning(request, user, body, instruction, project, payer), own=internals.viewer(user),
                                org_id=payer.org_id)
    except turns.Busy as busy:
        return _busy(busy)
    except turns.Taken:
        raise HTTPException(404, "No such turn.")
    return _ndjson(state.turns.watch(turn_id, KEEP_ALIVE, signed_in=_session_check(request, user)))


async def _own_turn(request, turn_id):
    """The user's turn (the request acts for them), or 404: someone else's id is not found."""
    row = await request.app.state.turns.row(turn_id)
    if row is None or (row["project_id"] and await offload(_turn_shut_out, request.app.state.db, row["project_id"])):
        raise HTTPException(404, "No such turn.")   # one in an organization they left is not theirs to open
    return row


def _turn_shut_out(db, project_id):
    """Whether the person this request acts for is no longer let into the organization's project a turn is in."""
    from ..db import ACTING
    user_id = int(ACTING.get()) if ACTING.get().isdigit() else None
    return bool(user_id) and sharing.in_org_project(db, project_id) and sharing.role_in(db, user_id, project_id)[0] is None


@router.get("/agent/turns")
async def open_turn(request: Request, project_id: int = 0, run: str = "", user: dict = Depends(current_user)):
    """The tab's turn the page has not kept yet (the newest), or {"turn": null}: {"turn": {"id", "state", "instruction",
    "parts", "auto", "changes", "started", "finished", "kept", and "answer" when done, "error" and "out" when it failed}}.
    The page asks after loading the conversation: a turn still running is watched, a finished one added and kept."""
    project = await offload(_project_id, request, user, project_id, "viewer")
    row = await request.app.state.turns.open_of(user["id"], project, _turn_tab({"run": run}))
    return {"turn": turns.shown(row) if row else None}


@router.get("/agent/turns/{turn_id}")
async def one_turn(turn_id: str, request: Request, user: dict = Depends(current_user)):
    """One of the user's turns, as GET /api/agent/turns gives it ({"turn": ...}); 404 when it is not theirs or not
    known (a message the page sent that never reached the studio)."""
    return {"turn": turns.shown(await _own_turn(request, turn_id))}


@router.get("/agent/turns/{turn_id}/watch")
async def watch_turn(turn_id: str, request: Request, user: dict = Depends(current_user)):
    """A turn as NDJSON: every line so far, then the live ones, with the same pings and the same last line as
    POST /api/agent/plan; a stopped or interrupted turn ends on {"type": "stopped"} or {"type": "interrupted"}. One
    another process runs ends on {"type": "held_elsewhere", "again": seconds}: ask again then. Never charged, never
    counted against the rate limit."""
    await _own_turn(request, turn_id)
    return _ndjson(request.app.state.turns.watch(turn_id, KEEP_ALIVE, signed_in=_session_check(request, user)))


@router.post("/agent/turns/{turn_id}/stop")
async def stop_turn(turn_id: str, request: Request, user: dict = Depends(current_user)):
    """Stop a turn (the Stop button): {"state"}: "stopped", or what it had come to already ("done": its answer is
    shown)."""
    await _own_turn(request, turn_id)
    return {"state": await request.app.state.turns.stop(turn_id)}


@router.post("/agent/turns/{turn_id}/kept")
async def keep_turn(turn_id: str, request: Request, user: dict = Depends(current_user)):
    """The page has kept the turn in its saved conversation: {"first": true} only the first time, so of two windows
    only one carries its plan on by itself. 409 while it still runs."""
    await _own_turn(request, turn_id)
    first = await request.app.state.turns.keep(turn_id)
    if first is None:
        raise HTTPException(409, "The agent is still working on that message.")
    return {"first": first}


async def _patient(work):
    """The answer of `work` (a coroutine that gives a dict). One that comes within PATIENT seconds is sent as it is,
    errors with their status. A slower one is sent as a space every KEEP_ALIVE seconds and then the answer (JSON allows
    spaces before it); the status is sent by then, so an error comes as {"detail", "failed": its status}."""
    task = asyncio.ensure_future(work)
    done, _ = await asyncio.wait([task], timeout=PATIENT)
    if done:
        return task.result()

    async def slowly():
        try:
            while not task.done():
                done, _ = await asyncio.wait([task], timeout=KEEP_ALIVE)
                if not done:
                    yield b" "
            try:
                answer = task.result()
            except HTTPException as error:
                answer = {"detail": error.detail, "failed": error.status_code}
                if getattr(error, "limit", None):   # credits.OverCap: which limit stopped it (Task 6)
                    answer["limit"] = error.limit
            except Exception as error:   # the status is sent already: the error goes in the answer
                answer = {"detail": str(error) or type(error).__name__, "failed": 500}
            yield json.dumps(answer, ensure_ascii=False).encode("utf-8")
        finally:
            if not task.done():
                task.cancel()
    return StreamingResponse(slowly(), media_type="application/json", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


async def _kept_alive(events):
    """The events of a plan, with signs of life ({"type": "ping"}) while nothing happens for KEEP_ALIVE seconds (a long
    call). The plan runs in a task of its own; this generator passes on what it does."""
    queue, end = asyncio.Queue(), object()

    async def work():
        try:
            async for event in events:
                await queue.put(event)
            await queue.put(end)
        except Exception as error:
            await queue.put(error)

    task = asyncio.ensure_future(work())
    getter = None
    try:
        while True:
            getter = getter or asyncio.ensure_future(queue.get())
            done, _ = await asyncio.wait([getter], timeout=KEEP_ALIVE)
            if not done:
                yield {"type": "ping"}
                continue
            event, getter = getter.result(), None
            if event is end:
                return
            if isinstance(event, Exception):
                raise event
            yield event
    finally:
        for waiting in (getter, task):
            if waiting is not None and not waiting.done():
                waiting.cancel()


def paid_line(state, listed):
    """One paid model (OpenRouter's) the agent is not given: {"title", "id", "price"}. Only its name goes in every message
    (agent.paid_part); its price, credits a second at each of its resolutions, when workflow_info asks for it."""
    own = state.credits.pricing(listed["id"]) or {}
    table = state.credits.image_table(listed["id"])
    if table is not None:   # a picture model: credits a picture at each size and quality, and what a picture given adds
        prices = table.get("prices") or {}
        each = ["{} at {}".format(credit_units.shown(v, 2), " ".join(x for x in k.split("|") if x) or "its size") for k, v in prices.items()]
        given = table.get("per_reference")
        given = max(given.values(), default=0) if isinstance(given, dict) else given
        price = "credits a picture: " + ", ".join(each) + ("; +{} for each picture given".format(credit_units.shown(given, 2)) if given else "")
        return {"title": listed["title"], "id": listed["id"], "price": price, "family": agent.paid_family(listed["title"])}
    per_second = own.get("credits_per_second")
    if per_second is None:
        price = "no price set yet"
    else:
        tiers = state.credits.factors(listed["id"])["resolution"]
        mine = state.credits._json(own.get("factors") or "{}").get("resolution") or {}
        each = ["{} at {}p".format(credit_units.shown(per_second * tiers[t], 2), t) for t in ("480", "720", "1080") if t in mine]
        price = "{} a second".format(credit_units.credits_text(per_second, 2)) + (" ({})".format(", ".join(each)) if each else "")
    return {"title": listed["title"], "id": listed["id"], "price": price, "family": agent.paid_family(listed["title"])}


def _part_read(skill, query):
    """The row of read_skill reading a part of a skill or a guide: the part's name when it has one ("Read “Brand
    colours” of the guide “HyperFrames”"), else the guide or the skill ("Read the guide “HyperFrames”"), never the
    number the model asked for."""
    kind = "guide" if skill.get("guide") else "skill"
    title = str(skill["title"]).split(" — ")[0]
    wanted = " ".join(str(query or "").split()).lower()
    found = skills.parts(skill["text"])
    heading = ""
    if skill.get("private"):   # a skill a user uploaded: its headings are its text, never in a row
        pass
    elif wanted.isdigit() and int(wanted) < len(found):
        heading = found[int(wanted)][0]
    elif wanted:
        heading = next((h for h, _ in found if h and wanted in h.lower()), "")
    if heading:
        return "Read “{}” of the {} “{}”".format(heading[:60], kind, title)
    return "Read the {} “{}”".format(kind, title)


def _step_read(skill, query):
    """The row of read_skill reading a step of a header skill given by its stages (Task 58B item 6): the step's
    heading, else what _part_read says."""
    said = re.fullmatch(r"(?:step\s*)?(\d+)\.?", " ".join(str(query or "").split()).lower())
    found = skills.cut_steps(skill["text"]) if said else None
    heading = next((h for n, h, _ in found[1] if n == int(said.group(1))), "") if found else ""
    if heading:
        return "Read “{}” of the skill “{}”".format(heading[:60], str(skill["title"]).split(" — ")[0])
    return _part_read(skill, query)


JOB_LOOK = 1.0   # seconds between looks at a film operation's job while its step shows where it is


async def _follow_job(state, job_id, step, running):
    """A film operation's step while its job is under way: waiting in the queue (its place among the edits ahead of
    it), then rendering, with the job's own progress when it reports one (jobs.py `live`: an edit reports none, so no
    number is made up). Ends by itself once the job has; cancelled when the tool has its answer."""
    said = None
    while True:
        job = await state.db.aone("SELECT status, created FROM jobs WHERE id = ?", (job_id,))
        if job is None or job["status"] not in ("queued", "running"):
            return
        if job["status"] == "queued":
            with as_everyone():   # the place in the queue counts everyone's edits ahead of it
                ahead = await state.db.aone("SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'running') "
                                            "AND workflow LIKE 'edit/%' AND created < ?", (job["created"],))
            words = "{}: waiting in the queue, number {}".format(running, int(ahead["n"] if ahead else 0) + 1)
        else:
            live = (getattr(getattr(state, "jobs", None), "live", None) or {}).get(job_id) or {}
            words = running + (": step {} of {}".format(live["step"], live["steps"]) if live.get("steps") else "")
        if words != said:
            step.running(words, True)   # the studio's own words: a place in the queue, a step count
            said = words
        await asyncio.sleep(JOB_LOOK)


async def _planning(request, user, body, instruction, project, payer):
    """_planned's events, and how the turn ended for its skills' uses (skill_stats.py, Task 37E): done when it ended
    (its plan, or an early answer such as a skill's readiness check asking for more), failed when an error ended it. A
    refusal (HTTPException: no credits, a module that can't be used) is not the skill's failure: its rows stay open."""
    db = request.app.state.db
    try:
        async with contextlib.aclosing(_planned(request, user, body, instruction, project, payer)) as events:
            async for event in events:
                yield event
    except HTTPException:
        raise
    except Exception:
        await offload(skill_stats.finish, db, traces.RUN.get(), "failed")
        raise
    await offload(skill_stats.finish, db, traces.RUN.get(), "done")


async def _planned(request, user, body, instruction, project, payer):
    """The work behind a plan, as events: what the agent does, as it does it, and at the end the plan. `payer`: who pays
    for it (credits.Payer, fixed when the message was sent)."""
    state = request.app.state
    claude.PAYER.set(payer)   # every Claude call of this message, its small jobs too, for this payer (payer.py)
    started, started_wall = time.monotonic(), time.time()   # (the wall clock: Task 39B compares it with a plan's "created")
    log = []   # what the user sees of the work afterwards: {"type": "activity" | "thought", ...}
    turn_stats = {"sent_back": [], "rounds_sent_back": 0, "compacted": None}
    turn_stats["repeats"] = 0   # Task 58A: reads asked again in this message, answered without doing them again
    repeat_seen = {}             # a read's name and arguments -> the number of its first call (cleared by any write)
    repeat_count = [0]

    # 31 Dec: a file a tool refused (not here, another module's, only to look at) is never tried again and again: the
    # second refusal of the same file in a message tells the model to stop and say so, and a message with two or more
    # such refusals and nothing made is "blocked": it is not asked again, and a run does not go on by itself after it.
    refused_files = {}   # library id -> how many times a tool refused it in this message
    blocked = [False]

    def refusal_checked(name, call, result):
        if not isinstance(result, agent_steps.Failed) or not REFUSED_FILE.search(str(result)):
            return result
        ids = _item_ids(call) or [0]
        again = []
        for item_id in ids:
            refused_files[item_id] = refused_files.get(item_id, 0) + 1
            if refused_files[item_id] >= 2:
                again.append(item_id)
        if sum(refused_files.values()) >= 2:
            blocked[0] = True
        if again:
            return agent_steps.Failed("{} Refused again: stop trying {} in this message, by its id or any other way. "
                                      "Plan nothing that needs it; say in your reply, in plain words, which file can't be "
                                      "used here and why.".format(str(result), ", ".join("item {}".format(i) for i in again if i)
                                                                   or "this"), result.why)
        return result

    def repeat_checked(name, tool):
        """Task 58A: a read (READ_REPEATS) with the same name and arguments as one earlier in this message is answered
        "Same as your call N", until a tool that changes anything runs (then every read counts as new)."""
        async def run(call):
            repeat_count[0] += 1
            if name not in READ_REPEATS or (name == "read_skill" and str(call.get("op") or "").strip() in rules_on_demand.IDS):
                repeat_seen.clear()
                return refusal_checked(name, call, await tool(call))
            key = name + json.dumps(call, sort_keys=True, default=str, ensure_ascii=False)
            if key in repeat_seen:
                turn_stats["repeats"] += 1
                noted_ok("check", "Asked again for {}: given call {}'s answer".format(name, repeat_seen[key]))
                return "Same as your call {} in this turn; its result is above.".format(repeat_seen[key])
            number = repeat_count[0]
            result = refusal_checked(name, call, await tool(call))
            if not isinstance(result, agent_steps.Failed):   # a read that failed may be tried again
                repeat_seen[key] = number
            return result
        return run
    turn_rounds = []   # Task 58A: every call to the session this message made, with its rounds (agent.round_details)
    turn_compactions = [0]   # the session's compactions when this message was sent (workflow_info)   # Task 39B: the send-backs of this message (each a full read), a compaction
    # How hard Claude thinks over this message, as the user picked it for the model (claude.EFFORT); the model's own
    # default when it was not picked or the model does not take it.
    # The effort is read for the model the message runs on: a model that is not offered (a Fable id from an old chat)
    # gives way to the studio's default (pick_model), and the effort is that one's.
    try:
        effort_model = await state.agent.pick_model(body.get("model"))
    except agent.AgentError:
        effort_model = body.get("model") or state.agent.model or ""
    claude.EFFORT.set(claude.chosen_effort(effort_model, body.get("effort")))
    if str(effort_model).startswith("chatgpt/") and state.agent.chatgpt is not None:   # ChatGPT's own levels
        from .. import chatgpt
        chatgpt.EFFORT.set(state.agent.chatgpt.chosen(effort_model, body.get("effort")))
    # The Claude account this chat runs on (claude_accounts.py): its own, the one the person picked for it now, or their
    # default. Every call of this message, its small jobs too, runs on it (claude.ACCOUNT).
    try:
        account, account_changed, account_before = await offload(chat_account, state, user, project, body)
    except PermissionError as error:
        raise HTTPException(403, str(error))
    if not str(effort_model).startswith("chatgpt/") and account.get("id") is not None and claude_takeover.resting(account):
        await _account_out(state, account, account.get("rest_reason") or "resting", None, rest=False)
    claude.ACCOUNT.set(account)

    # Every step of the work, live (steps.py): each row has an id, and is sent again with it whenever it changes.
    tracker = agent_steps.Steps(log, started)
    this_turn = uuid.uuid4().hex   # a batch goes on to its next stage only in a later message (batch.advance)
    batch_card = {}   # the card a batch stage shows this turn (batch.card): it is the turn's question
    tracker.asked = instruction   # its drafts never show cost talk the user didn't ask about (agent.no_costs_draft)
    claude.STEPS.set(tracker.heard)   # Claude Code's own web searches and compactions, as they happen

    def logged(event):
        event["at"] = round(time.monotonic() - started, 1)
        log.append(event)
        return event

    def activity(icon, text, safe=None, kind=None):
        """A finished row, yielded here at once (not through the tracker's queue). A user reads `safe` (steps.row):
        "Worked on it" unless the words are marked safe."""
        return dict(tracker.row(kind or icon, icon, text, safe=safe, send=False))

    def activity_ok(icon, text, kind=None):
        """activity() whose words are the studio's own, with names and counts only: a user reads them too."""
        return activity(icon, text, agent_steps.SAFE, kind)

    def status(text):   # what it is doing right now; shown while it works, not kept
        return {"type": "status", "text": text}

    selection, shapes = [], {}   # shapes: item id -> [width, height], for shots that start on an item
    chosen = (body.get("selection") or [])[:MAX_SELECTION] if agent.points_at_selection(instruction) else []
    # A run that follows a long skill keeps every file attached to it: "go", and every message after the one the files
    # came with, still has them, whether or not the model saved them itself. The files of this message come first, so
    # the @1, @2 the user wrote are theirs; the earlier ones follow, in the order they were attached.
    run_id = body.get("run") if isinstance(body.get("run"), str) and runs.RUN.match(body["run"]) else ""
    if run_id.startswith("ep-") and run_id[3:].isdigit():
        raise HTTPException(400, "Module memory cannot be used as a conversation ID.")
    tagged = len(chosen)   # the files the message's own @1, @2 … stand for
    if run_id and await offload(runs.kept_skill, state.db, user["id"], run_id, project):
        earlier = await offload(runs.kept_attached, state.db, user["id"], run_id, project)
        given = [i for i in body.get("selection") or [] if isinstance(i, int)]
        chosen = (given + [i for i in earlier if i not in given])[:MAX_SELECTION]
        tagged = len(given)
    elsewhere = []   # attached here but of another module or project: never read, and the user is told
    others_made = set()   # attached items a colleague made: the page offers maker-only actions on the person's own alone
    for item_id in chosen:
        row = await offload(kit.item_in_module, state.db, user["id"], project, item_id)
        if row is None and await offload(kit.refusal, state.db, user["id"], item_id, ""):
            elsewhere.append(item_id)
        if row:
            # The tag is what the user calls the item in the instruction: the first one attached is @1.
            selection.append({"tag": "@{}".format(len(selection) + 1), "id": row["id"], "kind": row["kind"], "name": row["name"],
                              "prompt": str(json.loads(row["settings"]).get("prompt") or "")[:300]})
            others_made.discard(row["id"]) if row["user_id"] == user["id"] else others_made.add(row["id"])
            if row["about"]:   # what the agent's model saw in it, when it has looked
                selection[-1]["shows"] = row["about"]
            made = json.loads(row["context"] or "{}")
            if made.get("width") and made.get("height"):
                shapes[row["id"]] = [made["width"], made["height"]]
            path = await offload(state.outputs.folder, row["user_id"]) / row["filename"]
            if row["kind"] in ("video", "audio") and path.is_file():   # the length is what the editing tools cut by
                selection[-1]["seconds"] = round((await media.probe(path))["seconds"], 2)
            elif row["kind"] == "text" and path.is_file():   # a script or a document: how long it is, and how it begins
                words = path.read_text(encoding="utf-8-sig", errors="replace")
                selection[-1]["characters"] = len(words)
                selection[-1]["begins"] = " ".join(words[:TEXT_OPENING].split())
    if selection:
        yield activity_ok("attach", "Read what you attached: " + ", ".join(s["name"] for s in selection))
    if elsewhere:
        yield activity_ok("skip", "{} ({} attached)".format(kit.ELSEWHERE, len(elsewhere)))
    # An asset sheet attached (a CSV of type, name, image link and notes a row) is this module's references: its rows
    # come into the module's NeuralCore before anything is planned, whatever the message says, and the agent is told so.
    for found in await _bring_in_sheets(state, user, project, body.get("selection") or [], selection):
        yield activity_ok("book", found)

    # What was made lately here, so "the music you just made" can be put on "this video" without attaching either.
    # The whole films come first, those a long run made too (its other working files are left out).
    films, lately = await offload(_made_lately, state.db, user["id"], project)
    recent = [{"id": r["id"], "kind": r["kind"], "name": r["name"]}
              for r in films + [r for r in lately if r["id"] not in {f["id"] for f in films}]]
    # "mine": the page offers what only the maker may do (Export for Premiere) on their own items alone
    known = {s["id"]: {"name": s["name"], "kind": s["kind"], "mine": s["id"] not in others_made} for s in selection}
    known.update({r["id"]: {"name": r["name"], "kind": r["kind"]} for r in recent if r["id"] not in known})

    # Every skill this message may use, built once (user_skills.lookup): the studio's and this user's own active ones.
    # Every skill looked up below goes through it, so another user's skill is found no more than one that doesn't exist.
    # Task 37D: and the skills approved for the project's organization (org_skills.py), for someone who makes things there
    lookup = await offload(org_skills.lookup, state.db, user["id"], project)
    conversation = user_skills.run_of(run_id, "", project)   # the conversation its marks are kept under (NO_RUN without an id)
    had = await offload(user_skills.used, state.db, user["id"], conversation, project)   # the uploaded skills it has had
    # The user can name a skill with /<id> anywhere in the message (at its start, after the files they attached, at its
    # end), or the panel can pass skill ids; those are always used. The rest are picked by what the message says.
    # Task 37A: a craft skill, a scene note or a guide (skills.hidden) is the agent's only: a user naming one by /id or
    # passing its id from the panel gets what any unknown skill gets. Only the Studio admin may call one by id.
    staff = _is_admin(user)

    def pickable(wanted):
        found = lookup.find(wanted)
        return found if found and (staff or not skills.hidden(found)) else None

    forced = [f for f in (body.get("skills") or []) if isinstance(f, str) and pickable(f)]
    # Why each skill of this message is used, for its one step in the chat (Task 29 Fix 14): the skill's name first.
    why = {f: PICKED for f in forced}
    instruction = re.sub(r"(@\d+)(?=/)", lambda m: m.group(1) + " ", instruction)   # a command typed straight after an attached file (@1/skill)
    for match in reversed(list(SLASH.finditer(instruction))):
        if lookup.find(match.group(1)) and not pickable(match.group(1)):
            # a hidden skill's /id (or an old id of one) typed by a user: taken out quietly, no skill, no step
            instruction = (instruction[:match.start()] + " " + instruction[match.end():]).strip()
            continue
        if pickable(match.group(1)):
            forced.insert(0, pickable(match.group(1))["id"])   # /director (an old name) is shot-planner here
            why[forced[0]] = PICKED
            # the /command is an instruction to the agent, not shot text
            instruction = (instruction[:match.start()] + " " + instruction[match.end():]).strip()
    instruction = re.sub(r"[ \t]{2,}", " ", instruction)
    # Task 38: stop means stop. A message that stops the asking by words the studio knows (stop, rehne do, every answer of
    # a card "stop", the card closed with Skip) is answered here in one line, before any model call: nothing is made,
    # nothing is charged, no card comes, and the run is not pushed on. The Claude session hears of it with the next
    # message (agent_threads: the turns after its last reply go along). Any other wording is the model's to read
    # ("stopped").
    if agent.stop_asked(instruction):
        yield activity_ok("skip", "Stopped asking", kind="question")
        yield {"type": "plan", "reply": agent.STOPPED_REPLY, "thought": "", "activity": log, "seconds": round(time.monotonic() - started, 1),
               "chips": {}, "direction": body.get("direction") or "", "steps": [], "total": 0, "llm": {"credits": 0},
               "balance": await offload(state.credits.balance_of, payer.org_id), "payer": payer.org_name,
               "question": None, "questions": [], "stopped": True}
        return
    # A long run follows the skill its first message named until another is named: "go" and every message after it
    # carry on with that skill, rather than skills picked afresh from their words.
    carried = await offload(runs.kept_skill, state.db, user["id"], run_id, project) if run_id else None   # the skill this run follows already
    # as it is named now (a run that kept "brand-motion" follows motion-graphics); a hidden skill a run kept from before
    # Task 37A (a craft skill once picked by /id) is not carried for anyone but the Studio admin
    carried = (pickable(carried) or {}).get("id") if carried else None
    if run_id and not any(lookup.find(f) for f in forced):
        kept = carried
        if kept and lookup.find(kept):
            forced.append(kept)
            why[kept] = CARRIED
    # Task 37B: with no skill picked or carried, the agent picks one by the skills' "Use when" descriptions, in any
    # language, or none (a greeting, a question). No "use this skill?" card: it is used as if the user had named it.
    # A message's words never pick a skill (skills.pick); the English rules below are only the fallback for a message
    # the model was not asked about (it could not be reached).
    fitted = None   # the id the agent picked, "" for none, None when the model was not asked
    if not any(lookup.find(f) for f in forced) and body.get("tools", True) is not False:
        choices = skills.by_description(lookup.studio)
        kinds = [s["kind"] for s in selection]
        if choices and skills.small_talk(instruction) and not any(k in skills.MATERIAL for k in kinds):
            fitted = ""   # a greeting, thanks or a small question: none, without asking
        elif choices and not await _can_spend(state, payer):
            fitted = None   # someone who can't spend never triggers a pick call: the message is refused below anyway
        elif choices:
            yield status("Choosing a skill…")
            try:
                fitted = await state.agent.pick_skill(instruction, choices, kinds, agent.past_turns(body.get("history")), **_model(body))
            except Exception as error:   # a pick that can't be made must not cost the message: the fallback decides
                print("The skill could not be picked by its description: {}".format(error))
                fitted = None
    if fitted:
        forced.append(fitted)
        why[fitted] = FITTED
    elif fitted is None and not any(lookup.find(f) for f in forced) and lookup.find(skills.DEFAULT) and skills.wants_video(
            instruction, body.get("history"), [s["kind"] for s in selection]):
        forced.append(skills.DEFAULT)
        why[skills.DEFAULT] = DEFAULT_VIDEO
    elif fitted is None and not any(lookup.find(f) for f in forced) and lookup.find(skills.MOTION_DEFAULT) and skills.wants_motion(instruction, body.get("history")):
        forced.append(skills.MOTION_DEFAULT)
        why[skills.MOTION_DEFAULT] = DEFAULT_MOTION
    why = {(lookup.find(f) or {}).get("id", f): said for f, said in why.items()}
    forced = [(lookup.find(f) or {}).get("id", f) for f in forced]   # an old skill name (kept by a run) as it is now
    picked = lookup.pick(instruction, body.get("history"), force=forced)
    # A long skill the user named is the whole procedure: no other skill picked by the message's words goes beside it.
    if any(s["id"] in forced and _long(s) for s in picked):
        picked = [s for s in picked if s["id"] in forced]
    # A skill the user uploaded (user_skills.py) is instructions no admin has read: it goes in the message, framed, never
    # in the system prompt, and while one has been in this conversation the limits are on (no plan starts by itself,
    # web_fetch and import_url reach only links the user typed). One deleted or turned off is stopped: the model is told
    # once, and so is the user.
    stopped = user_skills.gone_from(had, lookup.find, await offload(user_skills.mine, state.db, user["id"])) if had else []
    stopped = [(cmd, title, ORG_GONE if cmd.startswith(skills.ORG) else why) for cmd, title, why in stopped]   # Task 37D
    for _, title, why in stopped:
        yield activity_ok("skip", "Stopped following “{}”: {}".format(title, why))
    added = [s for s in picked if s.get("private")]
    replaced = await offload(user_skills.mark_used, state.db, user["id"], conversation, project, added,
                             [cmd for cmd, _, _ in stopped]) if added or stopped else []
    limited_turn = bool(had or added)   # the limits of an uploaded skill, for the whole conversation
    typed_links = await offload(user_skills.remember_links, state.db, user["id"], conversation, project, [instruction] + [
        str(t.get("instruction") or "") for t in (body.get("history") or []) if isinstance(t, dict)]) if limited_turn else []
    # A run keeps its long skill, named or picked by the message's words, and the files attached to it: the messages
    # that follow carry on with both. Without them a "continue" has no sound attached, and the workflows that work on
    # one (transcribe, separate a voice) are not offered.
    # The director, come on its own for multi-shot story work (skills.wants_directing), is a craft beside the work: never
    # the run's skill, never checked before it starts, and never what makes the message a long run.
    following = next((s["id"] for s in picked if _long(s) and not s.get("auto")), None)
    if run_id and following:
        await offload(runs.keep_skill, state.db, user["id"], run_id, project, following)
        await offload(runs.keep_attached, state.db, user["id"], run_id, project, [s["id"] for s in selection])
    for skill in picked:
        yield activity_ok("skill", skill_step(skill, why.get(skill["id"]) or (AUTO if skill.get("auto") else CHOSEN)))
    if not picked:
        yield activity_ok("skill", NO_SKILL)
    # A long skill asks the user which models to use, so it is shown every one; and a model named anywhere in the
    # conversation (the message, its notes, the turns before) stays offered for the rest of it.
    long_skill = any(_long(s) and not s.get("auto") for s in picked)
    said = " ".join([instruction, str(body.get("direction") or "")] + [
        "{} {}".format(t.get("instruction") or "", t.get("reply") or "") for t in (body.get("history") or [])[-agent.MAX_HISTORY:]
        if isinstance(t, dict)]).lower()
    # What this turn is, for Langfuse (traces.TURN): every call made for it, and every render it queues, is in one trace
    # with this name, tagged with the skills it follows.
    with as_everyone():   # a project shared with this user is another's row
        where = await state.db.aone("SELECT ref FROM projects WHERE id = ?", (project,)) if project else None
    turn = {"name": "Film run" if run_id and long_skill else "Agent turn", "tags": [s["id"] for s in picked],
            "metadata": {"project": project or None, "project_ref": where["ref"] if where else None,
                         "skills": [s["id"] for s in picked], "film_run": bool(run_id and long_skill), "run": run_id or None}}
    traces.TURN.set(turn)
    # Task 37E: the skills this turn follows, for the console's Agent section (never their text; a user's own as a group)
    use_of = (traces.RUN.get(), user["id"], project or None, getattr(payer, "org_id", None))
    await offload(skill_stats.record, state.db, *use_of, picked)

    schemas = {}
    default = state.catalog.current(state.settings.default_workflow)
    menu = await _menu(state, user, project or None)
    # The models the user pinned for this chat (the panel's choice, kept with the tab): of a kind they pinned (video,
    # image, audio, upscale), only those are offered, unless the message names another. (A pin of the generation
    # server's time, "<workflow id>#<model>", names no model now: it is left out.)
    every_workflow = await state.catalog.listing()
    usable_ids = await offload(state.credits.enabled_of, [w["id"] for w in every_workflow], user)   # one query, not one a workflow
    usable_ids -= set(await unreachable(state, every_workflow))   # a model no key in use could ever make now
    usable_ids -= {w["id"] for w in every_workflow if w.get("error")}
    # Task 31: only the models the project's organization may use (model_rules.py), whoever asks, admins too
    from .. import model_rules
    model_org = await offload(model_rules.org_of_project, state.db, project) if project else None
    model_choice = (model_org or {}).get("model_source") or "both"
    allowed_ids = await _org_kept(state, project or None, usable_ids)
    refused_here = usable_ids - allowed_ids
    usable_ids = allowed_ids
    # Task 39: every model of the catalogue by title and id, for the check of the agent's question cards (model_cards)
    # (the video and picture models only: a tool's plain title, "Music", "Lip sync", "Upscale", is no model choice)
    card_providers = getattr(getattr(state.catalog, "providers", None), "found", None) or {}   # read only, never copied
    card_models = [{"id": w["id"], "title": w["title"], "kind": w["kind"]} for w in every_workflow
                   if w.get("kind") in model_cards.CARD_KINDS and w.get("title")
                   and model_cards.capability(card_providers.get(w["id"])) not in model_cards.NOT_MODELS]
    # Task 39 fix 5: the user answered a card with a model this project cannot use (the agent offered it)
    own_wrong_offer = model_cards.picked_unusable(instruction, card_models, usable_ids)
    pin_values = [w for w in body.get("workflows") or [] if isinstance(w, str)][:40] if isinstance(body.get("workflows"), list) else []
    # Task 33: one model a kind: of several pins of one kind (an older chat, or a page that sends more) the last one
    # counts, before anything else reads them, so an older pin it replaced is never said again (the notes below).
    pin_values = one_pin_per_kind(w for w in pin_values if "#" not in w)
    # A pin to a model no longer offered (a retired ComfyUI workflow, a model switched off) is left out, so its kind is
    # not narrowed to nothing: the agent selects that kind again. Likewise a default video model that is not offered.
    chat_pins = [w for w in pin_values if w in usable_ids]
    pinned_kinds = {w.split("/", 1)[0] for w in chat_pins if w.split("/", 1)[0] in PINNABLE}
    if default not in usable_ids:
        default = ""
    for w in dict.fromkeys(pin_values):   # a pinned model the organization may not use: said, never swapped silently
        if w in refused_here:
            title = next((x["title"] for x in every_workflow if x["id"] == w), w)
            yield activity_ok("plan", "{}: {}".format(title, model_rules.not_here(model_org["name"])))
    # Task 34: the paid models shown locked here (never offered to the agent), and those the user named in this message
    locked_here = await _org_locked(state, project or None, refused_here) if model_choice == "comfyui" else set()
    named_locked = sorted(agent.named_models(" ".join([instruction] + pin_values),
                                             [{"id": w["id"], "title": w["title"]} for w in every_workflow if w["id"] in locked_here]))
    # Task 37B: nor do the craft skills' descriptions name one: the prompters of a locked model are left out
    locked_crafts = skills.locked_prompters(
        lookup.studio, [w["id"] + " " + w["title"] for w in every_workflow if w["id"] in locked_here],
        # Task 39: the model prompters write clips, so only a usable VIDEO model keeps one (a ComfyUI "FLUX 3 Image
        # Klein" never keeps the paid FLUX Video's prompter)
        [w["id"] + " " + w["title"] for w in every_workflow if w["id"] in usable_ids and w.get("kind") == "video"])         if locked_here else set()
    if locked_here:   # Task 39: nor do the skills' tables (a model -> its prompter): the rows of locked models are left out
        locked_titles = [w["title"] for w in every_workflow if w["id"] in locked_here and w["id"] not in named_locked]
        usable_titles = [w["title"] for w in every_workflow if w["id"] in usable_ids]
        lookup.hide_locked(locked_titles, usable_titles, locked_crafts)
        picked[:] = skills.without_locked(picked, locked_titles, usable_titles, locked_crafts)
    owner = bool(model_org) and await offload(orgs.role_of, state.db, model_org["id"], user["id"]) == "owner"
    model_note = await offload(_model_note, state, model_org, every_workflow, usable_ids, refused_here, locked_here,
                               named_locked, owner)
    named_here = instruction.lower()
    held_paid = []   # the paid models offered to this person but not named or pinned: their names, for the agent
    # The models named in the conversation, the longest name only ("Veo 3.1 Fast" never unlocks Veo 3.1 as well)
    paid_named = agent.named_models(said, [{"id": w["id"], "title": w["title"]} for w in every_workflow])
    for listed in every_workflow:
        if listed.get("error") or listed["id"] not in usable_ids:
            continue
        if listed["kind"] in pinned_kinds and listed["id"] not in chat_pins and listed["title"].lower() not in named_here \
                and listed["id"].lower() not in named_here:
            continue
        # Video is made with the default workflow, which has the cast's slots and the quality choices; the other video
        # workflows are for the Create page, and the agent uses one only when the conversation names it (or a long skill
        # has the user choose).
        if listed["kind"] == "video" and default.startswith("video/") and listed["id"] != default and not long_skill \
                and listed["title"].lower() not in said and listed["id"].lower() not in said and listed["id"] not in chat_pins:
            continue
        loaded = await state.catalog.load(listed["id"])
        if (((loaded.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid") \
                and listed["id"] not in chat_pins and listed["id"] not in paid_named and model_choice != "paid":
            # (an organization that may use paid API models only has nothing else: they are offered as any other)
            # A paid model (OpenRouter's) costs real money on every clip: used only when the person names or pins it,
            # never as a default or in place of a model that failed. The agent may mention it, with its price.
            held_paid.append(await offload(paid_line, state, listed))
            continue
        schema = workflows.describe(loaded)
        if schema["resolutions"]:   # only the resolutions an admin left on are offered (credits.allowed_resolutions)
            allowed = await offload(state.credits.allowed_resolutions, schema["id"], schema["resolutions"])
            if not allowed:
                continue
            schema = dict(schema, resolutions=allowed)
        schemas[listed["id"]] = schema
    # Every model offered to this person, by kind, and the chat models of the picker: what the agent answers from when
    # asked which models it uses or has ("Workflows" above stays the list it plans on)
    overview_providers = getattr(state.catalog, "providers", None)
    overview = []
    for listed in every_workflow:
        locked = listed["id"] in locked_here or listed["id"] in refused_here   # shown, marked, never used
        if listed["id"] not in usable_ids and not locked:
            continue
        wf = overview_providers.get(listed["id"]) if overview_providers is not None else None
        overview.append({"title": listed["title"], "group": model_rules.group_of(wf, listed["id"]),
                         "paid": bool(((((wf or {}).get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid")),
                         "default": listed["id"] == default and not locked, "locked": locked})
    try:
        assistant_models = await state.agent.offered()
    except Exception:   # no chat model listed (a test's agent): the kinds alone
        assistant_models = []
    if chat_pins:
        yield activity_ok("plan", "Uses the models chosen for this chat: {}".format(
            ", ".join(schemas[w]["title"] for w in chat_pins if w in schemas)
            or "none of them is switched on now"))
    # The pictures the user names in the message ("Maya - @3", "location - Bonfire Clearing - @10") are kept in the
    # project's kit under those names: every agent tab knows them from then on, by name and by id.
    folder, outputs = state.assets_dir / str(user["id"]), state.outputs   # files in their makers' folders
    said_names = memory.named_in(instruction, selection[:tagged])
    named = await offload(memory.keep_named, state.db, folder, outputs, user["id"], said_names, project or None)
    if named:
        yield activity_ok("book", "Kept in NeuralCore: " + ", ".join("{} ({})".format(n["name"], n["type"]) for n in named))
    # A long run that starts with pictures nobody named keeps them too, without a name: the agent asks who they are.
    if run_id and long_skill and not carried:
        said_items = {n["item"] for n in said_names}
        unnamed = await offload(memory.keep_unnamed, state.db, folder, outputs, user["id"], project or None,
                                      [s["id"] for s in selection[:tagged] if s["kind"] == "image" and s["id"] not in said_items])
        if unnamed:
            yield activity_ok("book", "Kept {} picture{} without a name in NeuralCore".format(len(unnamed), "" if len(unnamed) == 1 else "s"))
    pinned = await offload(kit.always, state.db, user["id"], project or None)
    # NeuralCore: what the agent knows of the project by name. Pictures it has not looked at yet are described now.
    book = await offload(memory.book, state.db, user["id"], project, pinned)
    if book:
        yield activity_ok("book", "Opened NeuralCore: {} {}".format(len(book), "entry" if len(book) == 1 else "entries"))
    yield status("Looking at new pictures…")
    looked = await memory.describe_missing(state, user["id"], book, model=_looks(state, body)["describe"])
    if looked:
        yield activity_ok("look", "Looked at {} new {}".format(looked, "picture" if looked == 1 else "pictures"))
    book_items, book_assets = memory.lookup(book)
    # A workflow that must be given reference files can run when something is attached or the book has a picture.
    can_fill = bool(selection) or any(entry["kind"] in ("image", "video") for entry in book)
    offers = [o for o in (agent.offer(schema, can_fill) for schema in schemas.values()) if o]
    if not offers:
        raise HTTPException(400, "There is no model the agent can use yet.")
    hears = agent.takes_sound(offers)   # the workflows that work on a sound file (separate a voice, transcribe)
    # A message costs what the chosen model costs: the user must have it before the model is asked. A Claude model is
    # priced by the tokens it uses, known only once it has answered: the user must have some credits to ask it at all.
    chosen_model = body.get("model") or state.agent.model or ""
    reachable = True
    try:
        chosen_model = await state.agent.pick_model(body.get("model"))
    except agent.AgentError as error:
        if str(chosen_model).startswith("chatgpt/"):
            raise HTTPException(400, str(error))
        reachable = False   # the model is asked below, and that says what is wrong (nothing paid is sent)
    # Something must be left before the message (the flat price, or a credit for a model priced by its tokens): of the
    # person's day and month in the organization, and of its balance. A model with no price is refused, never free.
    price = await offload(state.credits.llm_cost, chosen_model)
    reachable = reachable and bool(getattr(state.agent, "services", True))   # no model service at all: said below
    if reachable and not price and state.credits.token_prices(chosen_model) and await offload(lambda: state.credits.inr_per_1000) <= 0:
        raise HTTPException(400, "Messages can't be priced now (a credit has no value set). An admin sets it in the console's Pricing.")
    if reachable and not price and not state.credits.token_prices(chosen_model):
        raise HTTPException(400, "{} has no price yet, so it can't be used. An admin sets one in the console's Pricing.".format(chosen_model))
    await offload(state.credits.check, payer, price or 1)
    charged = {"credits": 0, "model": chosen_model}
    # A skill is given whole up to skills.MAX_CHARS; a longer one as its opening and a list of its parts, which the
    # model reads with read_skill as it comes to them. A skill is never cut, whatever its length.
    limit = skills.MAX_CHARS
    for skill in picked:
        if len(skill["text"]) > limit:
            yield activity_ok("skill", "“{}” is long ({:,} characters): the model reads its opening, and each of its {} parts as it "
                                    "comes to them".format(skill["title"], len(skill["text"]), len(skills.parts(skill["text"])) - 1))
    guided = [s for s in picked if not s.get("private")]
    guides = skills.guide(guided, limit)
    staged_now = set()   # Task 58B item 6: the header skill given by its stages in this message's system prompt (plan)
    added_agreed = ""   # what the skill check agreed for an uploaded skill: in its own framed part, never the system prompt
    # A skill the user named, or a long one (they are written by people, and say what they need first), is checked before
    # anything is planned: what it requires that is not here, and what it names that this studio cannot do, is said at once.
    adaptation = ""
    for skill in picked:
        if not (skill["id"] in forced or _long(skill)) or skill.get("auto"):
            continue
        if skill["id"] == carried:
            continue   # checked when its run began: the run goes on, with what that message had
        yield status("Checking what the skill needs…")
        ability = "\n".join(["Workflows: " + "; ".join("{} ({})".format(o["id"], o.get("title") or o["id"]) for o in offers),
                             STUDIO_ABILITY])
        # What is attached, then what shared memory holds by name (characters, locations, props kept from any tab),
        # then how many other files the project has.
        kept = [e for e in book if "asset" in e]
        others = {}
        for e in book:
            if "asset" not in e:
                others[e["kind"]] = others.get(e["kind"], 0) + 1
        attached = "\n".join([attachment_line(s) for s in selection]
                             + ["in shared memory: {} ({} {})".format(e["name"], e.get("type") or "other", e["kind"]) for e in kept]
                             + ["in the project: {} {}".format(n, k) for k, n in sorted(others.items())]) if selection or book else ""
        try:
            verdict = await state.agent.preflight(skill, instruction, attached, ability, agent.past_turns(body.get("history")), **_model(body))
        except agent.AgentError:
            continue   # a check that cannot run is not a reason to refuse
        # What the check calls missing while the user attached a file of that kind (a sound for "the audio", a text for
        # "the script") is set aside: a model may doubt a file it cannot open, and a run blocked for nothing is worse than
        # one whose skill asks again at its first step.
        covered = [m for m in verdict["missing"] if attached_kind(m, selection)]
        if covered:
            verdict = dict(verdict, missing=[m for m in verdict["missing"] if m not in covered])
            yield activity("check", "Set aside what the check called missing but you attached: {}".format("; ".join(covered)),
                           "Set aside what the check called missing but you attached")
            if not verdict["missing"] and not verdict["unsupported"]:
                verdict = dict(verdict, ready=True)
        if verdict["ready"]:
            if skill.get("private"):
                added_agreed = verdict["adaptation"] or added_agreed
            else:
                adaptation = verdict["adaptation"] or adaptation
            continue
        written = verdict["message"] if not covered else ""   # its message was about the files: it no longer stands
        said = written or "Before I start “{}”, {}:\n{}".format(
            skill["title"], "I need" if verdict["missing"] else "this studio cannot do what it asks here",
            "\n".join("- " + m for m in verdict["missing"] or verdict["unsupported"]))
        # one short step: what is missing is in the reply only, never repeated here
        yield activity_ok("skip", "{} {}".format(skill_name(skill), "needs more from you" if verdict["missing"]
                                                 else "cannot be run as written here"))
        yield {"type": "plan", "reply": said, "thought": "", "activity": log, "seconds": round(time.monotonic() - started, 1), "chips": {},
               "direction": body.get("direction") or "", "steps": [], "total": 0, "llm": charged,
               "balance": await offload(state.credits.balance_of, payer.org_id), "payer": payer.org_name}
        return
    if adaptation:
        guides = (guides + "\n\n" if guides else "") + "Agreed with the user about this skill: " + adaptation
    # every prompt follows the studio's one prompt structure
    guides = (guides + "\n\n" if guides else "") + agent.STRUCTURE_GUIDE.format(structure=agent.PROMPT_STRUCTURE)
    names = {s["id"]: s["name"] for s in selection}
    # The items a step may put in its reference slots: the attached ones, and the project's pictures in the book.
    # A long run keeps its state under the conversation's id (see runs.py).
    run = body.get("run") if isinstance(body.get("run"), str) and runs.RUN.match(body["run"]) else ""
    # NeuralCore's memory: the module's own (the module or project this tab is open in), its cast and its catalogue.
    shared = await offload(core.Core, state.db, user["id"], run, project)
    await offload(shared.adopt)   # a run a tab kept for itself before episodes shared theirs carries on in the episode
    kinds = {**book_items, **{s["id"]: {"name": s["name"], "kind": s["kind"], "mine": s["id"] not in others_made} for s in selection}}
    if run:   # a long run names its references by library id from its state: any of the module's items, whoever made
        # them (31 Dec, the user's rule: inside a module nothing is personal; a fork goes on with its owner's files)
        kinds = {**{r["id"]: {"name": r["name"], "kind": r["kind"]} for r in await offload(_run_items, state.db, user["id"], project, run)},
                 **kinds}
    videos = [s for s in selection if s.get("seconds")]

    with_tools = body.get("tools", True) is not False
    # A long run (a long skill) keeps its state under the conversation's id and works in many more tool calls; motion
    # work (a motion skill, or a message asking for motion graphics) gets room to write, render, look, fix and render again.
    motion_work = any(s["id"] in agent.MOTION_SKILLS for s in picked) or bool(
        skills.MOTION_GRAPHICS.search(instruction) or skills.BRAND_MOTION.search(instruction))
    rounds = agent.RUN_ROUNDS if run and long_skill else agent.MOTION_ROUNDS if motion_work else agent.TOOL_ROUNDS
    # The finished work of the tools only (steps.Step.finish): what a turn cut off had done already
    # (claude_takeover.continuing). A running or failed step, or a row said outside a tool, is never in it.
    tools_said = tracker.said
    no = agent_steps.Failed   # a tool's answer that says it did not work: the same words for the model, and why

    def noted(glyph, text, safe=None, state="done", why=None, kind="note"):
        """Inside a tool: that tool's finished words (a second one is a row of its own). Outside one: a row. A user
        reads `safe`: when it is not given, the tool's own finished words (steps.WORDS) or "Worked on it", never `text`."""
        return agent_steps.note(tracker, glyph, text, safe, state, why, kind)

    def noted_ok(glyph, text, kind="note"):
        """noted() whose words are the studio's own, with names, counts and file names inside the project only."""
        return noted(glyph, text, agent_steps.SAFE, kind=kind)

    def begin(kind, icon, text, safe=None):
        """Work inside a tool as a step of its own (a review); outside a tool, a running row of its own."""
        parent = agent_steps.current(tracker)
        if parent is not None:
            return parent.child(kind, icon, text, safe)
        return agent_steps.Step(tracker, tracker.row(kind, icon, text, state="running", safe=safe))
    saved_direction = []
    pictures_given = [0]   # pictures the agent was given to see in this message (guardrails.pictures_allowed)

    def entry_of(call):
        return next((e for e in book if (call.get("item") and e.get("item") == call["item"])
                     or (call.get("asset") and e.get("asset") == call["asset"])), None)

    async def entry_found(call):
        """(the book's entry of call's item or asset, or None; the words when there is none). The book was read when the
        message began: an item made since (a render, its stills and sheets) is read now, if it is one this module may
        read (kit.item_in_module), and kept in the book for the rest of the message."""
        entry = entry_of(call)
        if entry is not None:
            return entry, ""
        item = call.get("item")
        if isinstance(item, int) and not isinstance(item, bool) and item > 0:
            row = await offload(kit.item_in_module, state.db, user["id"], project, item)
            if row is None:
                return None, await offload(kit.refusal, state.db, user["id"], item, "That id is not in NeuralCore.")
            entry = memory.item_entry(row)
            book.append(entry)
            return entry, ""
        return None, "That id is not in NeuralCore."

    async def pictures_of(entries, times=None):
        """What the agent sees of these entries, within the picture limits: (pictures, the words for any left out).
        A picture is itself; a clip is its frames at `times`, or VIDEO_FRAMES spread over it."""
        def wanted(entry):
            return 1 if entry["kind"] == "image" else len(sight.moments(times, 1e9)) or sight.VIDEO_FRAMES
        total = sum(wanted(e) for e in entries)
        allowed, said = await offload(guardrails.pictures_allowed, total, pictures_given[0], state.db)
        pictures, left = [], allowed
        for entry in entries:
            if left <= 0:
                break
            path = await offload(memory.path_of, state, user["id"], entry)
            label = ("item {} “{}”".format(entry["item"], entry["name"]) if entry.get("_table") == "generations"
                     else "NeuralCore entry {} “{}”".format(entry.get("asset"), entry["name"]))
            try:
                if entry["kind"] == "image":
                    pictures.append(await sight.of_image(path, label))
                else:   # a finished cut with no times asked: its ending's frames too (Task 59)
                    found = await sight.of_video(path, label, times, count=min(sight.VIDEO_FRAMES, left),
                                                 **({"ending_at": entry["_ending_at"]} if "_ending_at" in entry else {}))
                    pictures.extend(found[:left])
            except (OSError, ValueError, media.MediaError) as error:
                said = (said + " " if said else "") + "{} could not be opened: {}.".format(label, error)
            left = allowed - len(pictures)
        pictures_given[0] += len(pictures)
        return pictures, said

    async def find_assets(call):
        query = " ".join(str(call.get("query") or "").lower().split())
        words = query.split()
        hits = [e for e in memory.book_for_model(book) if all(w in json.dumps(e, ensure_ascii=False).lower() for w in words)][:8]
        noted_ok("book", "Looked in NeuralCore for “{}”: {}".format(query, "{} found".format(len(hits)) if hits else "nothing"))
        return "\n".join(json.dumps(e, ensure_ascii=False) for e in hits) or "Nothing in NeuralCore matches. Make it from words."

    async def look(call):
        op = str(call.get("op") or "").strip().lower()
        if op == "see":   # the pictures themselves, to judge with its own eyes
            return await see(call)
        entry, refused = await entry_found(call)
        if entry is None:
            return no(refused)
        if op == "deep":   # a close study, for an edit or shots that must keep it
            try:
                found = await memory.analyse(state, user["id"], entry, model=_looks(state, body)["describe"])
            except (agent.AgentError, OSError) as error:
                return no("It could not be studied: {}".format(error), "read" if isinstance(error, OSError) else "other")
            noted_ok("look", "Studied “{}” closely".format(entry["name"]))
            return agent.fit_result(json.dumps(found, ensure_ascii=False), agent.TOOL_RESULT)
        if not entry["shows"]:
            await memory.describe_missing(state, user["id"], [entry], limit=1, model=_looks(state, body)["describe"])
        noted_ok("look", "Looked at “{}”".format(entry["name"]))
        return entry["shows"] or no("It could not be looked at (the model cannot see it, or the file is gone).", "read")

    async def see(call):
        """look's "see": the pictures themselves come back to the agent (sight.py), of one item or several ("items"), a
        clip's frames at "times" or spread over it. Only items this module may read; never a sound or a text. With
        "library": the stills of ready-made items of the motion library (motion_find's names), to choose by eye."""
        if call.get("library"):
            return await see_library(call.get("library"))
        asked = [i for i in (call.get("items") if isinstance(call.get("items"), list) else []) if isinstance(i, int) and not isinstance(i, bool)]
        asked = list(dict.fromkeys(([call["item"]] if isinstance(call.get("item"), int) and not isinstance(call.get("item"), bool) else []) + asked))
        entries, words = [], []
        if call.get("asset") and not asked:
            entry, refused = await entry_found({"asset": call["asset"]})
            (entries.append(entry) if entry else words.append(refused))
        for item in asked[:sight.MOST_TIMES]:
            entry, refused = await entry_found({"item": item})
            if entry is None:
                words.append("{}: {}".format(item, refused))
            elif entry["kind"] not in ("image", "video"):
                words.append("{}: it is {}, not a picture or a clip: there is nothing to see.".format(
                    item, {"audio": "a sound", "text": "a text"}.get(entry["kind"], "a " + str(entry["kind"]))))
            else:
                entries.append(entry)
        if len(asked) > sight.MOST_TIMES:
            words.append("Only the first {} items were shown: ask for the rest in another call.".format(sight.MOST_TIMES))
        if not entries:
            return no(" ".join(words) or "Name the item to see (\"item\", or several in \"items\").")
        cuts = await finished_cuts(entries) if not sight.moments(call.get("times"), 1e9) else []
        pictures, said = await pictures_of(entries, call.get("times"))
        if said:
            words.append(said)
        if cuts and pictures and any(s["id"] in agent.ENDING_SKILLS for s in picked):   # Task 59: an ad's last look
            words.append(agent.CUT_LOOK)
        noted_ok("look", "Saw {} picture{} of {}".format(len(pictures), "" if len(pictures) == 1 else "s",
                                                       ", ".join("“{}”".format(e["name"]) for e in entries)))
        head = "You see {} picture{}.".format(len(pictures), "" if len(pictures) == 1 else "s") if pictures else "No pictures."
        text = " ".join([head, *words])
        return sight.Seen(text + ("\n" + sight.framed_notes(pictures, agent.external) if pictures else ""), pictures)

    async def finished_cuts(entries):
        """Task 59: which of these entries are finished cuts (edit/assemble, or the agent's own ffmpeg cut on Final video
        or that kept its ending): each is marked with where its ending starts ("_ending_at", None for a cut made before
        it was kept: its last 3 s), for its frames. Returns their ids."""
        ids = [e["item"] for e in entries if e.get("_table") == "generations" and e["kind"] == "video"]
        if not ids:
            return []
        with as_everyone():   # entry_found let this module read them
            rows = await state.db.aall("SELECT id, workflow, settings, context FROM generations WHERE workflow IN (?, ?) AND id IN ({})".format(
                ", ".join("?" * len(ids))), (edits.ASSEMBLE, edits.FILM["ffmpeg"][0], *ids))
        found = {}
        for row in rows:
            context = row["context"] if isinstance(row["context"], dict) else json.loads(row["context"] or "{}")
            if row["workflow"] != edits.ASSEMBLE and "ending_at" not in context and "ending_route" not in context:
                settings = row["settings"] if isinstance(row["settings"], dict) else json.loads(row["settings"] or "{}")
                if placement.clean_board(settings.get("board")) != placement.FINAL_VIDEO:
                    continue   # an ffmpeg command that is not a final cut
            found[row["id"]] = context.get("ending_at")
        for entry in entries:
            if entry.get("_table") == "generations" and entry.get("item") in found:
                entry["_ending_at"] = found[entry["item"]]
        return list(found)

    async def see_library(names):
        """look "see" of library items: each item's still (made by the library's test here), as pictures."""
        names = names if isinstance(names, list) else re.split(r"[,\s]+", str(names or ""))
        names = [str(n).strip() for n in names if str(n).strip()][:4]
        words, shown = [], []
        for name in names:
            item = (await offload(library.catalogue)).get(name)
            path = await offload(library.still_of, name) if item is not None and library.offered(item, user_words()) else None
            if path is None:
                words.append("{}: no such item to see (find one with motion_find).".format(name[:60]))
                continue
            shown.append((name, path))
        allowed, said = await offload(guardrails.pictures_allowed, len(shown), pictures_given[0], state.db)
        if said:
            words.append(said)
        pictures = [await sight.of_image(path, "library item “{}” (its still with its own words)".format(name)) for name, path in shown[:allowed]]
        pictures_given[0] += len(pictures)
        if not pictures:
            return no(" ".join(words) or "Name the library items to see.")
        noted_ok("look", "Looked at {} ready-made {}".format(len(pictures), "style" if len(pictures) == 1 else "styles"))
        text = " ".join(["You see {} picture{}.".format(len(pictures), "" if len(pictures) == 1 else "s"), *words])
        return sight.Seen(text + "\n" + sight.framed_notes(pictures, agent.external), pictures)

    async def check_shots(call):
        built, left = await build(call.get("steps"))
        noted_ok("plan", "Checked {} {}{}".format(len(built), "step" if len(built) == 1 else "steps", ", {} left out".format(len(left)) if left else ""))
        lines = ["Step {}: {} on {}, {}{}{}".format(n, s["name"], s["workflow_title"], credit_units.credits_text(s["credits"]),
                                                           " (variation {n} of {of})".format(**s["variation"]) if s.get("variation") else "",
                                                           " ({})".format(s["resolution_note"]) if s.get("resolution_note") else "")
                 for n, s in enumerate(built, start=1)]
        lines += ["Left out “{}”: {}".format(name, reason) for name, reason in left]
        return "\n".join(lines + ["Total {}.".format(credit_units.credits_text(sum(s["credits"] for s in built)))])

    async def review_it(call):
        return await shot_check.review_tool(state, user, project, call, _looks(state, body)["review"], noted_ok)

    async def save_note(call):
        text = agent.clean_direction(call.get("text"))
        if text:
            saved_direction[:] = [text]
            noted_ok("book", "Updated the direction")
        return "Saved." if text else "Nothing to save."

    async def book_save(call):
        name, said_type = kit.clean_name(call.get("text")), str(call.get("op") or "").strip().lower()
        if not project:
            return no("There is no NeuralCore here: it belongs to a project, and this message is in no project. Say so to the user.")
        if isinstance(call.get("from_assets"), str) and call["from_assets"].strip():
            # one of the project's assets, by name: a copy in this module's NeuralCore, as the picker takes it (free;
            # the same asset taken twice is the copy the module has)
            try:
                entry, fresh, called = await offload(project_assets.take_by_name, state.db, state.assets_dir, user["id"], project,
                                                     call["from_assets"])
            except HTTPException as refused:
                return no(str(refused.detail))
            if fresh:
                noted_ok("book", "Took “{}” from the project's assets into NeuralCore".format(called))
            return json.dumps({"asset": entry, "name": called, "copied": fresh, "there_already": not fresh})
        if not name:
            return no("Give the entry its name in text.")
        how = "{" if isinstance(call.get("settings"), dict) else str(call.get("settings") or "").strip().lower()
        fields = {}   # "settings" may be an object of the entry's fields (look_of, variant, from_scene, palette, relations)
        if how.startswith("{"):
            try:
                given = _structured(call.get("settings"))
            except ValueError:
                return no("settings must be the word always or a JSON object of the entry's fields.")
            if not isinstance(given, dict):
                return no("settings must be a JSON object of the entry's fields.")
            how = "always" if given.get("always") is True else str(given.get("how") or "").strip().lower()
            fields = {k: given[k] for k in ENTRY_FIELDS if k in given}
        always_on = how == "always"
        about = str(call.get("value") or "").strip()
        folder = state.assets_dir / str(user["id"])
        if call.get("asset") and not any(e["id"] == call["asset"] for e in await offload(kit.entries, state.db, user["id"], project)):
            return no("There is no NeuralCore entry {} in this module.".format(call["asset"]))   # another module's is never this one's
        if call.get("asset"):
            changes = {"name": name, "type": said_type, **({"about": about} if about else {}), **({"always": True} if always_on else {})}
            found = await offload(kit.update, state.db, user["id"], call["asset"], changes)
            if not found:
                return no("There is no NeuralCore entry {}.".format(call["asset"]))
            asset = found["id"]
        elif call.get("item"):
            if await offload(kit.item_in_module, state.db, user["id"], project, call["item"]) is None:
                return no(await offload(kit.refusal, state.db, user["id"], call["item"], "There is no library item {}.".format(call["item"])))
            asset = await offload(kit.add_item, state.db, folder, state.outputs, user["id"], project or None, call["item"],
                                 name, kit.tag_of(said_type), always_on, True, about)
            if not asset:
                return no("There is no library item {}.".format(call["item"]))
            await offload(kit.update, state.db, user["id"], asset, {"name": name, "type": said_type, **({"about": about} if about else {})})
        elif kit.tag_of(said_type) == "script" and about:
            # A script written here (a story a skill wrote): "value" is its text, or "$state:/path" for the text kept there.
            try:
                words = await offload(shared.fill_text, about) if about.startswith("$state:") else about
            except runs.RunError as error:
                return no(str(error))
            asset = await offload(kit.add, state.db, folder, user["id"], project or None, words.strip()[:SCRIPT_CHARS].encode("utf-8"), name + ".txt",
                            "text", name, "script", always_on)
            if not asset:
                return no("There is no NeuralCore here: it belongs to a project.")
            noted_ok("book", "Kept the script “{}” in NeuralCore".format(name))
            return json.dumps({"asset": asset, "name": name, "type": "script", "characters": len(words.strip())})
        else:
            return no("Give the library id of what to keep in item, or NeuralCore entry to change in asset.")
        if fields:
            try:
                await offload(kit.update, state.db, user["id"], asset, fields)
            except ValueError as error:   # a value kit cannot take: the model is told why, in words
                return no(str(error))
        noted_ok("book", "Kept “{}” ({}) in NeuralCore".format(name, kit.TYPES.get(kit.tag_of(said_type), "other")))
        return json.dumps({"asset": asset, "name": name, "type": kit.TYPES.get(kit.tag_of(said_type), "other"), "always": always_on})

    reminded = []   # the run was reminded once to save its work
    checked_write = [None]   # Task 58A: state_write as the tool runs it (copy-checked), for the answer's "save"

    async def answer_saves(answer):
        """Task 58A: the answer's "save" ({path, value}, at most agent.SAVE_MOST), each written as state_write writes it,
        once an answer. Returns what could not be written, as "<path>: why"."""
        given = answer.get("save")
        if answer.get("_saved") or not isinstance(given, list):
            return []
        answer["_saved"] = True
        failed = []
        repeat_seen.clear()   # a read after a save is a new read
        writer = checked_write[0] or state_write   # the copy-checked one (Task 37B), as the tool is
        for one in [g for g in given if isinstance(g, dict) and str(g.get("path") or "").strip()][:agent.SAVE_MOST]:
            said = await writer({"path": one["path"], "value": one.get("value")})
            if not str(said).startswith(("Written", "Unchanged")):
                failed.append("{}: {}".format(str(one["path"])[:80], " ".join(str(said).split())[:160]))
        return failed
    stalled = []    # the model was told once that it announced work it did not do
    since = time.time()   # what the run saved during this message is newer than this

    async def finishing(answer):
        """A hint when the steps it finishes with cannot all run, so the model puts them right; nothing when they can.
        A long skill's run that would finish with nothing saved is reminded once: the next message only knows what
        the run state holds."""
        not_saved = await answer_saves(answer)   # Task 58A: what the answer keeps, written first (state_write's rules)
        if answer.get("stopped") is True:   # Task 38: the user stopped the asking: no hint, no push, nothing made
            return None
        asked_now = agent.clean_questions(answer.get("questions")) or [q for q in [agent.clean_question(answer.get("question"))] if q]
        stray = agent.stray_questions(answer.get("reply"), asked_now) if asked_now else []
        back = []   # Task 39: what the card needs put right goes back in ONE message (each kind of note once a message)
        if not_saved:
            back.append("Not saved from your answer's \"save\": {}. Save it again, or with state_write.".format("; ".join(not_saved)))
            turn_stats["sent_back"].append("save failed")
        if "model card" not in hinted:   # a card that offers a model not usable here, or asks the model in a skill's run
            said_back = model_cards.send_back(answer, card_models, usable_ids, offers,
                                              model_cards.in_skill_run(picked, run, long_skill), body.get("direction") or "", chat_pins)
            if said_back:
                hinted.add("model card")
                turn_stats["sent_back"].append("model card")
                noted("question", "The card offered a model this project cannot use, or asked the model inside a skill's run, "
                      "so the model was asked to correct it", agent_steps.Quiet("Preparing the questions"), kind="question")
                back.append(said_back)
        if stray and "one place" not in hinted:   # a card, and a question in the reply's own words beside it: sent back once
            hinted.add("one place")
            turn_stats["sent_back"].append("one place")
            noted("question", "The reply asked a question beside its card, so the model was asked to keep the questions on the card",
                  agent_steps.Quiet("Preparing the questions"), kind="question")
            back.append(agent.ONE_PLACE.format(said="; ".join("“{}”".format(q[:120]) for q in stray[:3]), most=agent.MAX_QUESTIONS))
        card_back = bool(back)
        built, left = await build(answer.get("steps"))
        # Task 39B: every note that applies goes back in ONE message (each a full read of the conversation), never one
        # round each: the card's, the steps that cannot run, saving first, doing what it said, the creative notes.
        if left:
            noted("retry", "A step could not run, so the model was asked to fix it: {}".format("; ".join(r for _, r in left)[:160]),
                  agent_steps.Quiet("Fixing a step that could not run"), kind="retry")
            back.append("These steps cannot run: {}. Fix them or leave them out, and finish again.".format(
                "; ".join("“{}”: {}".format(name, reason) for name, reason in left)))
            turn_stats["sent_back"].append("steps that cannot run")
        # Task 59: in an Ad film or Reel run, a cut that ends (or opens) on the built-in card goes back once a turn, unless
        # the user asked for a plain card (now or earlier, or said yes when asked) or the brief says Draft
        designed = next((s["id"] for s in picked if s["id"] in agent.ENDING_SKILLS), None)
        said_before = body.get("history") if isinstance(body.get("history"), list) else []
        if designed and "plain card" not in hinted and agent.built_in_card(answer.get("steps")) \
                and not agent.plain_card_asked(instruction, said_before) \
                and not any([agent.is_draft(await state_value(path)) for path in ("/brief", "/ad/brief", "/reel/brief")]):
            hinted.add("plain card")
            turn_stats["sent_back"].append("plain card")
            noted("retry", "The cut ended on the plain built-in card, so the model was asked to design the ending or ask the user",
                  agent_steps.Quiet("Designing the ending, not a plain card"), kind="retry")
            back.append(agent.ENDING_NOTE.format(path=agent.ENDING_SKILLS[designed]))
        # Task 38: a turn that only asks (a card, or one plain question, and no steps) has nothing to save yet: the skill
        # saves the answers. Reminding it would cost a round before the first question.
        only_asks = not answer.get("steps") and bool(asked_now or agent.stray_questions(answer.get("reply"), []))
        if not left and run and long_skill and not reminded and not only_asks and not await offload(shared.saved_any):
            reminded.append(True)
            noted("retry", "Nothing of the run was saved yet, so the model was asked to save its work first", agent_steps.Quiet("Saving the work so far"))
            back.append(agent.SAVE_FIRST)
            turn_stats["sent_back"].append("save first")
        reply = str(answer.get("reply") or "")
        if not left and run and long_skill and not stalled and not answer.get("steps") and not asked_now \
                and agent.ABOUT_TO.search(reply) and not await offload(shared.saved_since, since):
            # A long run's turn that only says what it will do (no steps, no question, nothing saved) does nothing.
            stalled.append(True)
            noted("retry", "The model said what it would do but did not do it, so it was asked to", agent_steps.Quiet("Carrying on with the work"))
            back.append(agent.SAID_NOT_DONE.format(" ".join(reply.split())[:300]))
            turn_stats["sent_back"].append("said, not done")
        if not left and not card_back:   # never spend the once-a-run notes (or a second opinion) on a plan being redone
            notes = await creative(answer, built)
            if notes:
                back.append(notes)
                turn_stats["sent_back"].append("creative notes")
        if back:
            turn_stats["rounds_sent_back"] += 1   # each send-back is one more full read, whatever it carries
        return "\n\n".join(back) if back else None

    hinted = set()   # the creative hints given in this message, each once: "brief", "notes"
    opinions = []    # the automatic second opinion: asked at most once a message
    big_limit = await offload(guardrails.limit, state.db, "creative_big_job_credits")

    async def kept(path):
        """What the memory keeps at a path, or None: nothing there, or a conversation that keeps no memory."""
        if not shared.keeps_state:
            return None
        try:
            found = await offload(shared.read, path)
        except runs.RunError:
            return None
        return None if found.get("missing") else found.get("value", found)

    async def creative(answer, built):
        """The creative process's hints for a plan whose steps can all run (docs/creative-director.md), each given once
        a message, never a block. A big job (agent.big_job) with no brief is sent back to ask one first. Then, once, the
        studio's notes in one hint: the concept a big job lacks, its stills first, the quality gates of any plan
        (guardrails.quality_hints), and a senior creative director's review (the automatic second opinion). A long
        skill's run goes through in_run: the skill keeps its own stages and questions, and the process fits into them."""
        if long_skill:
            return await in_run(answer, built)
        if not built:
            return None
        big = agent.big_job(built, instruction, body.get("history"), big_limit)
        if big and "brief" not in hinted:
            # the brief is the module's /brief, or a "Brief:" line of the direction (as it was outside a project, which
            # since organizations the agent never is: the direction still counts there)
            briefed = "brief:" in "{} {}".format(answer.get("direction") or "", body.get("direction") or "").lower()
            if not briefed and shared.keeps_state:
                briefed = await kept("/brief") is not None
            if not briefed:
                hinted.add("brief")
                shots, total = len(agent.generated(built)), sum(s.get("credits") or 0 for s in built)
                noted("question", "A big job ({} shots, {}) with no brief yet, so the model was asked to ask for one first".format(shots, credit_units.credits_text(total)),
                      agent_steps.Quiet("Preparing the questions"))
                return agent.BRIEF_FIRST.format(why="{} generate steps, {}".format(shots, credit_units.credits_text(total)), most=agent.MAX_QUESTIONS)
        if "notes" in hinted:
            return None
        hinted.add("notes")
        notes = []
        if big and not agent.clean_concept(answer.get("concept")):
            notes.append(agent.CONCEPT_MISSING)
        if big and agent.stills_wanted(built, book, instruction, body.get("history")):
            notes.append(agent.STILLS_FIRST)
        notes += guardrails.quality_hints(answer.get("steps"), instruction, book)   # every plan, small or big
        if big:
            critique = await auto_opinion(answer)
            if critique:
                notes.append(agent.OPINION_HINT.format(critique=critique))
        if not notes:
            return None
        noted("retry", "The studio gave the model its notes on the plan, once: {}".format(
            ", ".join(n.split(":")[0].split(".")[0][:40] for n in notes)), agent_steps.Quiet("Checking the plan"))
        return agent.CREATIVE_NOTES.format(notes="\n".join("- " + n for n in notes))

    async def run_marked(name):
        """What the studio marked once in this run (runs.marked), or, in a conversation that keeps no run, this message."""
        if run:
            try:
                return await offload(runs.marked, state.db, user["id"], run, project, name)
            except runs.RunError:
                return None
        return True if name in hinted else None

    async def mark_run(name, value=True):
        hinted.add(name)
        if run:
            try:
                await offload(runs.mark, state.db, user["id"], run, project, name, value)
            except runs.RunError:
                pass

    async def in_run(answer, built):
        """The creative process inside a long skill's run, fitted to the skill's own stages, each hint once a run:
        - the brief: while /brief is empty, the skill's setup card asks the brief's fields too (folded into that card,
          never a second one), and once the user answered, the answers go to /brief;
        - the concept: asked before the shot plan is first written (state_write), and before a plan of shots is offered;
        - the review: the automatic second opinion of the skill's shot plan, once the run has one (once a run);
        - stills first only for a big job whose skills make no anchors or key stills themselves;
        - and the quality gates, as outside a run. The notes go as one hint, once a message."""
        asked = agent.clean_questions(answer.get("questions")) or [q for q in [agent.clean_question(answer.get("question"))] if q]
        briefed = await kept("/brief") is not None
        # Only a run's setup card takes the brief: a card of the message that starts the skill, or of a run that has
        # saved nothing yet. A question further on ("Which take?") is the skill's own, left alone.
        setup = bool(asked) and (not carried or not await offload(shared.saved_any))
        # Task 38: a Studio skill whose first card is its brief (Ad film, Reel, Image set, Motion graphics) keeps its card
        # as it is and writes /brief itself after the answers: no fold, and no reminder to save the brief
        own_card = any(s["id"] in agent.OWN_BRIEF_CARD for s in picked)
        if own_card:
            pass
        elif not briefed and setup:
            missing = agent.brief_missing(asked)
            if len(missing) <= 1:
                await mark_run("brief_asked")
            elif not await run_marked("brief_folded"):
                await mark_run("brief_folded")
                noted("question", "The run has no brief yet, so the model was asked to fold its fields into the setup card",
                      agent_steps.Quiet("Preparing the questions"))
                return agent.BRIEF_IN_SETUP.format(missing=", ".join(missing), most=agent.MAX_QUESTIONS)
            else:
                await mark_run("brief_asked")   # it kept its card as it was: the user answers what it asks
        elif not briefed and await run_marked("brief_asked") and not await run_marked("brief_saved"):
            await mark_run("brief_saved")
            noted("book", "The setup card was answered and /brief is empty, so the model was asked to save the brief", agent_steps.Quiet("Saving the brief"))
            return agent.BRIEF_SAVE
        if "notes" in hinted:
            return None
        notes = []
        shots = [s for s in agent.generated(built) if s.get("kind") == "video"]   # the shots, not a skill's sheets
        if shots and await kept("/concept") is None and not await run_marked("concept"):
            await mark_run("concept")
            notes.append(agent.CONCEPT_MISSING)
        if built and agent.big_job(built, instruction, body.get("history"), big_limit) and not agent.makes_stills(picked) \
                and agent.stills_wanted(built, book, instruction, body.get("history")):
            notes.append(agent.STILLS_FIRST)
        notes += guardrails.quality_hints(answer.get("steps"), instruction, book)
        plan_path = await run_marked("shot_plan")
        if plan_path and not await run_marked("auto_opinion"):
            critique = await auto_opinion(answer, plan_path)
            if critique:
                notes.append(agent.OPINION_HINT.format(critique=critique))
        if not notes:
            return None
        hinted.add("notes")
        noted("retry", "The studio gave the model its notes on the run's plan, once: {}".format(
            ", ".join(n.split(":")[0].split(".")[0][:40] for n in notes)), agent_steps.Quiet("Checking the plan"))
        return agent.CREATIVE_NOTES.format(notes="\n".join("- " + n for n in notes))

    async def auto_opinion(answer, plan_path=None):
        """The second opinion the studio asks for itself, at most once a message: on a big job's plan, or (plan_path) on
        a long skill's shot plan, once a run (marked "auto_opinion" with its model, so it never runs twice). The same
        call as the tool's, written down as agent.AUTO_OPINION, with the run, and in the session's story. None when it
        could not be had."""
        if opinions:
            return None
        opinions.append(True)
        if await offload(guardrails.choice, state.db, "creative_auto_review") == "off":
            noted("skip", "The automatic review is switched off (Guardrails)", agent_steps.Quiet("Skipped the automatic review"))
            return None
        reviewing = begin("review", "bulb", "A senior creative director is reviewing the {}".format("run's shot plan" if plan_path else "plan"),
                          agent_steps.SAFE)
        shot_plan = None
        if plan_path:
            try:
                found = await offload(shared.read, plan_path)
                shot_plan = {leaf["path"]: leaf["value"] for leaf in found["leaves"]} if found.get("folder") else found.get("value")
            except runs.RunError:
                shot_plan = None
        about = agent.plan_outline(answer.get("steps"), agent.clean_concept(answer.get("concept")) or await kept("/concept") or "",
                                   await kept("/brief"), shot_plan)
        try:
            found = await ask_opinion(about, None, agent.AUTO_OPINION)
        except agent.AgentError as error:
            reviewing.finish("failed", why="other", text="No automatic second opinion this time: {}".format(str(error)[:120]))
            return None
        except BaseException:
            reviewing.finish("stopped")
            raise
        if plan_path:
            await mark_run("auto_opinion", {"model": found["model"], "at": time.time()})
        reviewing.finish("done", text="A senior creative director ({}) reviewed the {}".format(
            str(found["model"] or "a stronger model").split("/")[-1], "run's shot plan" if plan_path else "plan"), safe=agent_steps.SAFE)
        if threaded and threaded[0].get("record"):
            await offload(threaded[0]["record"], "note", "Second opinion (auto): " + found["critique"],
                          {"model": found["model"], "auto": True, "run": run or None})
        return found["critique"]

    def no_run():
        return "This conversation keeps no state: open a project, or start the skill again from the Agent tab."

    def value_of(call):
        """The value to keep: any JSON as the model gives it. Text is read as JSON when it is JSON (what the tool took
        before it had a typed schema: '"the chase"', '{"a": 1}'), else kept as the words it is."""
        value = call.get("value")
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value or "null")
        except ValueError:
            return value

    async def state_read(call):
        # Task 39B: several paths in one call ("paths", up to 8: a clip's inputs), each under its own heading
        paths = [str(p) for p in call.get("paths") or [] if isinstance(p, str) and p.strip()][:STATE_PATHS] \
            if isinstance(call.get("paths"), list) else []
        if paths:
            said, paths = [], list(dict.fromkeys(paths))
            room = agent.TOOL_RESULT // len(paths) - 40   # the result's room shared: a part cut says how to read it whole
            for path in paths:
                text = await state_read_one(dict(call, path=path, offset=0), many=True)
                if len(text) > room:   # cut as any result is cut: a framed outside text keeps its frame
                    text = agent.fit_result(text, room, "state_read") + "\n(read {} alone for the rest)".format(path)
                said.append("=== {} ===\n{}".format(path, text))
            return "\n\n".join(said)
        if not call.get("path"):
            return no("Give the path to read, or several in paths.")
        return await state_read_one(call)

    async def state_read_one(call, many=False):
        if not shared.keeps_state and not str(call.get("path") or "").startswith(core.CATALOGUE):
            return no_run() if many else no(no_run())
        try:
            found = await offload(shared.read, call.get("path"), call.get("offset") or 0, STATE_PAGE)
        except runs.RunError as error:
            return str(error) if many else no(str(error))
        noted_ok("book", "Read {} of the {}".format(found["path"], found.get("scope") or "run"))
        if found.get("folder"):
            shown = found["offset"] + len(found["leaves"])
            more = "" if shown >= found["total"] else "\n({} of {} shown: call again with offset {}.)".format(shown, found["total"], shown)
            whole = guardrails.framed_state(found, agent.external, more)
            if len(whole) <= FOLDER_WHOLE:
                return whole
            # Task 39B: a large folder comes as its names first (each value's size and its start); the values the
            # step needs are read by path, several in one call
            return guardrails.folder_names(found, FOLDER_WHOLE) + more
        return guardrails.framed_state(found, agent.external)   # a transcript or a file kept here: framed as outside text

    async def state_write(call):
        path = str(call.get("path") or "")
        if not shared.keeps_state and not path.startswith(core.CATALOGUE):
            return no(no_run())
        bare = (path[:-2] if path.endswith("/*") else path).strip().lower()
        plan_path = bare if agent.SHOT_PLAN.match(bare) and runs.PATH.match(bare) else None
        if plan_path and long_skill and not await run_marked("shot_plan"):
            # A skill's first shot plan: the concept comes first (sent back once a run), and the run now has a plan to review
            if await kept("/concept") is None and not await run_marked("concept_first"):
                await mark_run("concept_first")
                noted("retry", "The shot plan came before the concept, so the model was asked to write /concept first", agent_steps.Quiet("Writing the concept first"))
                return no(agent.CONCEPT_FIRST.format(path=plan_path))
        if not path.endswith("/*") and shared.keeps_state:   # Task 58A: the value already there is not written again
            try:
                there = await offload(shared.read, path)
            except runs.RunError:
                there = None
            new_value = value_of(call)
            if there and not there.get("folder") and not there.get("missing") and type(there.get("value")) is type(new_value) \
                    and there.get("value") == new_value:
                turn_stats["repeats"] += 1
                noted_ok("book", "{} already holds that value: unchanged".format(path))
                return "Unchanged: {} already holds that value.".format(path)
        try:
            if path.endswith("/*"):   # every leaf of a folder at once
                written = await offload(shared.write_many, path[:-2], value_of(call), "agent")
                noted_ok("book", "Wrote {} leaves under {}".format(written["written"], written["path"]))
                return "Written: {} leaves under {}".format(written["written"], written["path"])
            written = await offload(shared.write, path, value_of(call), "agent")
        except (runs.RunError, ValueError) as error:
            return no("Not written: {}".format(error))
        noted_ok("book", "Wrote {} of the {}".format(written["path"], written.get("scope") or "run"))
        if plan_path and long_skill and not await run_marked("shot_plan"):
            await mark_run("shot_plan", "/" + plan_path.split("/")[1])   # its folder: the whole plan is reviewed
        return "Written: {}".format(written["path"])

    async def craft_search(call):
        query = " ".join(str(call.get("query") or "").split())
        tags = [str(t) for t in call.get("tags") or [] if isinstance(t, str)][:8] if isinstance(call.get("tags"), list) else []
        found = craft_library.search(query, tags)
        noted_ok("bulb", "Read the craft notes for “{}”: {}".format(query[:60], ", ".join(n["title"] for n in found) or "none fits"))
        return agent.fit_result(craft_library.for_tool(query, tags), agent.TOOL_RESULT, "craft_search")

    async def voices_tool(call):
        found, words = await state.router.voices(call.get("query"), call.get("language"))
        query = " ".join(str(call.get("query") or "").split())
        noted_ok("bulb", "Looked up voices{}: {}".format(" for “{}”".format(query[:60]) if query else "", len(found) if found else "none"))
        if not found:
            return words or "No voice fits: try other words, or none."
        return agent.fit_result(json.dumps(found, ensure_ascii=False), agent.TOOL_RESULT, "voices")

    async def preset_search(call):
        query = " ".join(str(call.get("query") or "").split())
        noted_ok("bulb", "Looked up presets for “{}”".format(query))
        return presets.for_tool(query, call.get("op"))

    async def memory_tool(call):
        op = str(call.get("op") or "").strip().lower()
        if not project:   # memory belongs to a module: a conversation in none keeps none, and reads none
            return no(recall.NO_MODULE)
        try:
            if op == "remember":
                kept = await offload(recall.remember, state.db, user["id"], project, call.get("path"), call.get("value"))
                noted_ok("book", "Saved to memory: {}".format(kept["key"]))
                return "Remembered {}: {}".format(kept["key"], kept["value"])
            if op == "forget":
                gone = await offload(recall.forget, state.db, user["id"], project, call.get("path"))
                noted_ok("book", "Forgot {}".format(call.get("path")))
                return "Forgotten." if gone else "There was nothing at {}.".format(call.get("path"))
            if op == "recall":
                found = await offload(recall.recall, state.db, user["id"], project, call.get("value") or call.get("path"))
                return "\n".join("{}: {}".format(e["key"], e["value"]) for e in found) or "Nothing remembered like that."
        except recall.RecallError as error:
            return no(str(error))
        return no("op is remember, recall or forget.")

    # A skill is sent once. The model has those given whole with the message (in the system prompt while a long skill
    # runs), the ones read_skill gave it in this message, and, in its Claude session, those it gave it in the earlier
    # ones (_skill_sent).
    prompted = {s["id"] for s in picked if len(s["text"]) <= skills.MAX_CHARS} if long_skill else set()
    sent_now = set()

    def loaded(skill):
        """What the model is told when it asks for a skill it has: where that skill is, not the skill again."""
        noted_ok("skill", "“{}” is loaded already in this conversation: not sent again".format(skill["title"]))
        turn_stats["repeats"] += 1   # Task 58A
        if skill["id"] in prompted:
            return loaded_where(skill)
        return "Already loaded above (version {}). ".format(skill.get("version")) + loaded_where(skill)

    def loaded_where(skill):
        if skill["id"] in prompted:
            return "“{}” is given to you whole, with the messages of this conversation: there is nothing more of it to read. " \
                   "Follow it as given.".format(skill["title"])
        if len(skill["text"]) <= skills.READ_WHOLE:
            return "“{}” is loaded already: read_skill gave it to you whole earlier in this conversation, and it is still " \
                   "there. Follow that copy; a skill is sent once.".format(skill["title"])
        return "“{}” is loaded already: its opening and the list of its parts are earlier in this conversation. Read a " \
               "part you have not read with its number in \"query\".".format(skill["title"])

    async def read_skill(call):
        named = str(call.get("op") or "").strip()
        if named in rules_on_demand.IDS:   # Task 39C: a rule that comes with the work, read by the agent itself
            noted_ok("skill", "Read the rule “{}”".format(rules_on_demand.TITLES[named]))
            for thread in threaded:
                thread["rules_given"] = [r for r in rules_on_demand.IDS if r in set(thread.get("rules_given") or []) | {named}]
            rules_read.append(named)
            return rules_on_demand.part(named)[1]
        find = lambda wanted: usable(lookup.find(wanted))
        whole = " ".join(str(call.get("query") or "").split()) in ("", "0")   # the skill, not one of its parts
        thread = threaded[0] if threaded else None
        skill = next((s for s in picked if s["id"] in (named, skills.canonical(named))), None)
        if skill is None and named and find(named) and find(named)["guide"]:
            # a tool's guide (how to write an ffmpeg command, a HyperFrames project): read whenever the work needs it,
            # beside whatever skill is in use, and never the run's own
            skill = find(named)
            picked.append(skill)
            noted_ok("skill", "Read the guide “{}”".format(skill["title"].split(" — ")[0]))
            whole = whole or len(skill["text"]) <= skills.READ_WHOLE
        elif skill is None and named and find(named):   # a skill of the catalogue, loaded now: it is followed from here
            skill = find(named)
            # A skill mid-way is not left for another unless the user asks for it, or it hands on to it or calls on a craft.
            under_way = find(carried) if carried else next((s for s in picked if s["id"] in forced and _long(s)), None)
            handed = bool(under_way) and skill["id"] in under_way["next"]
            # A message's skill was picked before it was asked (by the user, the run, or the agent by its description).
            # Another is loaded when the user names it, or a skill in use hands on to it or calls for it (a craft skill).
            # Task 37A: a craft skill or a scene note only for a skill in use that lists it in "uses" (skills.may_read:
            # a scene note only through narrative), or when the Studio admin names it.
            # Task 37B: with no skill in use (a guide is none), a finishing craft skill (skills.on_its_own) may also be
            # loaded for work the user asks for exactly, by its description (craft_catalogue); never a scene note. A user's own skill in use reaches
            # the Studio skills it names (skills.names_in), "only: user" ones too: its owner named them.
            working = [s for s in picked if not s.get("guide")]
            by_description = skills.on_its_own(skill) and not working and not carried
            if skills.hidden(skill) and not skills.may_read(skill, picked, lookup.studio) and not asked_for(skill) \
                    and not by_description:
                # the chat names a craft skill only while it is used: a refused one is not named there
                noted_ok("skip", "Did not load a craft skill: no skill in use calls for it")
                return no("“{}” is loaded only by a skill in use that lists it in its “uses”, and none does now. Go on without it."
                          .format(skill["id"]))
            called = any((skill.get("only") != "user" or s.get("private"))
                         and (skill["id"] in s["next"] or skill["id"] in (s.get("uses") or [])) for s in picked) \
                or (skills.hidden(skill) and (bool(picked) or by_description))
            if not picked and not asked_for(skill) and not by_description:
                noted_ok("skip", "Did not load “{}”: no skill was picked for this message".format(skill["title"]))
                return no("No skill was picked for this message: its description did not fit what the user asked. Do the work "
                          "without one, or ask the user whether to use “{}”.".format(skill["title"]))
            if not handed and not called and not asked_for(skill):
                in_use = under_way or picked[0]
                noted_ok("skip", "Did not load “{}”: “{}” is under way".format(skill["title"], in_use["title"]))
                return no("“{}” is in use. Do not load another skill in the middle of it unless the user asks for it or it calls "
                          "for it: finish its steps first, or ask the user whether to switch to “{}”.".format(in_use["title"], skill["title"]))
            # the run carries on with the skill it was handed to; a craft skill is a part of the one in use, which stays the run's
            if handed and run and _long(skill) and not skill["craft"]:
                await offload(runs.keep_skill, state.db, user["id"], run, project, skill["id"])
                noted_ok("skill", "Handed on from “{}” to “{}”".format(under_way["title"], skill["title"]))
            picked.append(skill)
            turn["tags"].append(skill["id"])   # Langfuse's trace says it too, from the next call on
            await offload(skill_stats.record, state.db, *use_of, [skill])
            whole = whole or len(skill["text"]) <= skills.READ_WHOLE
            if whole and _skill_sent(thread, skill["id"]):   # sent in an earlier message of this session: not again
                sent_now.add(skill["id"])
                return loaded(skill)
            noted_ok("skill", "Loaded the skill “{}”".format(skill["title"]))
            if whole:
                # whole when it fits in one result, else its opening and its parts, each read when its step comes
                sent_now.add(skill["id"])
                _skill_sending(thread, skill["id"])
                return skills.guide([skill], skills.READ_WHOLE)
            # a part of a long skill loaded in an earlier message: that part, now that the skill is loaded again
        skill = skill or (picked[0] if len(picked) == 1 else None)
        if skill is None:
            return no("Name the skill in op: {}.".format(", ".join(s["id"] for s in picked) or "no skill is in use"))
        if skill["id"] in staged_now:
            # Task 58B item 6: a header skill given by its stages: any step at any moment, or the whole skill ("0")
            if whole:
                noted_ok("skill", "Read the skill “{}” whole".format(skill["title"]))
                return skills.guide([skill], skills.READ_WHOLE)
            text, problem = skills.read_step(skill, call.get("query"), call.get("offset") or 0)
            if problem:
                return no(problem)
            noted_ok("skill", _step_read(skill, call.get("query")))
            return text
        if skill["id"] in prompted or (skill["id"] in sent_now and (whole or len(skill["text"]) <= skills.READ_WHOLE)):
            return loaded(skill)
        text, problem = skills.read_part(skill, call.get("query"), call.get("offset") or 0)
        if problem:
            return no(problem)
        noted_ok("skill", _part_read(skill, call.get("query")))
        return text

    def usable(skill):
        """A skill read_skill may load: any studio skill; one the user uploaded only once picked in this message or run."""
        if skill is not None and skill.get("private") and skill["id"] not in set(had) | {s["id"] for s in added}:
            return None
        return skill

    def asked_for(skill):
        """Whether the user's message names this skill: by its id or its title. Its trigger words are not enough: a
        message that only fits a skill has not picked it. A hidden skill (craft, scene note, guide) is asked for only by
        the Studio admin (Task 37A): a user naming one is not asking for anything they may have."""
        if skills.hidden(skill) and not staff:
            return False
        said = " ".join(instruction.lower().replace("-", " ").split())
        short = skill["title"].split(" — ")[0].lower()   # "Brand motion — logo reveals, ..." is asked for as "brand motion"
        return skill["id"].replace("-", " ") in said or short in said or skill["title"].lower() in said

    async def state_value(path):
        """The run state at a path as one value (skills.value_of), or None: nothing there, or no state kept here."""
        if not shared.keeps_state:
            return None
        try:
            return skills.value_of(await offload(shared.read, path, 0, STATE_PAGE))
        except runs.RunError:
            return None

    async def run_stage():
        """Task 39B: the stage number a header skill's run stands at (skills.STAGE_PATHS), or None."""
        header = next((s for s in picked if s["id"] in skills.STAGE_PATHS and _long(s) and not s.get("private")), None)
        return skills.where_run_stands(await state_value(skills.STAGE_PATHS[header["id"]]))[0] if header else None

    async def card_open(thread):
        """Task 39B: whether the user is answering a card now (a card's answers, or any words after a turn that asked),
        or an approval card the last turn showed is still open (no plan was approved in this tab since)."""
        if agent.card_answers(instruction):
            return True
        last = thread.get("card") or {}
        if last.get("asked"):
            return True
        if not last.get("steps"):
            return False
        with as_everyone():
            approved = await state.db.aone(
                # (any tab of the module: a plan's "tab" is the page's board, which the message does not carry)
                "SELECT id FROM agent_plans WHERE user_id = ? AND project_id IS NOT DISTINCT FROM ? AND created >= ? LIMIT 1",
                (user["id"], project or None, float(last.get("at") or 0)))
        return approved is None

    async def resume_after_compaction(thread, steps=None):
        """Task 37B: what a message after a compaction opens with while a header skill runs (skills.resume_note): the
        status path and where the run stands, then the craft skills of that stage again, whole, and no other. They count
        as sent to the session, so read_skill does not send them twice. "" when no header skill runs."""
        header = next((s for s in picked if s["id"] in skills.STATUS_PATHS and _long(s) and not s.get("private")), None)
        if header is None:
            return ""
        path = skills.STATUS_PATHS[header["id"]]
        stage_path = skills.STAGE_PATHS.get(header["id"])   # Task 38: Ad film and Reel keep theirs at /ad/stage, /reel/stage
        stage, clip = skills.where_run_stands(await state_value(stage_path)) if stage_path else (None, None)
        setup = None
        if stage == 8 and header["id"] in skills.SETUP_PATHS:
            setup = await state_value(skills.SETUP_PATHS[header["id"]])
        elif stage == 8 and header["id"] in skills.PROMPTER_PATHS:
            setup = {"prompter": await state_value(skills.PROMPTER_PATHS[header["id"]])}
        crafts = skills.stage_crafts(header, stage, setup, lookup.studio)
        for craft in crafts:
            if craft["id"] not in {s["id"] for s in picked}:
                picked.append(craft)
            sent_now.add(craft["id"])
            _skill_sending(thread, craft["id"])
        noted_ok("skill", "Went on from {}{}".format(
            "stage {}".format(stage) if stage is not None else "the run's state",
            ", clip {}".format(clip) if clip is not None else ""))
        note = skills.resume_note(header, path, stage, clip, crafts, steps if header["id"] in staged_now else None)
        return note + ("\n\n" + skills.guide(crafts, skills.READ_WHOLE) if crafts else "")

    def pages_here():
        return pages.root(state.assets_dir.parent, user["id"], project or 0)

    def changes_here():   # page_change's undo history of this module's projects (retouch.py)
        return retouch.history_root(state.assets_dir.parent, user["id"], project or 0)

    async def page_write(call):
        """A file of a motion project (pages.py), written whole as it is given. The project's page_change history is
        forgotten: its undo would no longer describe the files."""
        try:
            name = pages.split(call.get("path"))[0]
            async with retouch.lock_for(pages_here(), name):
                done = pages.write(pages_here(), call.get("path"), call.get("value") if isinstance(call.get("value"), str) else "")
                retouch.forget(changes_here(), name)
        except pages.PageError as error:
            return no("Not written: {}".format(error))
        noted_ok("code", "Wrote {}/{}".format(done["project"], done["path"]))
        return json.dumps(done)

    async def page_build(call):
        """A motion project's files written by the page writer (agent.build_pages) from the director's brief, in a call
        of its own: only what it wrote, the quick check and its notes come back here."""
        if not await within_limit(state, "page_build", user["id"]):
            return no("Not built: the page writer's limit ({} an hour) is reached; go on without it or wait."
                      .format(LIMITS["page_build"][0]), "limit")
        try:
            name, _ = pages.split(call.get("path"))
        except pages.PageError as error:
            return no("Not built: {}".format(error))
        brief = str(call.get("text") or "").strip()
        if not brief:
            return no("Not built: write the brief in text (the files, the scenes and their times, the look, the words, the assets).")
        here = agent_steps.current(tracker)
        if here is not None:   # who writes them, while they are written (the page writer may take many minutes)
            try:
                writer = str(await state.agent.builder(_model(body).get("model")) or "")
            except Exception:   # the words only: the writing goes on
                writer = ""
            here.running("{} is writing the pages of {}".format(claude.label(writer) or "The page writer", name),
                         agent_steps.SAFE)
        base = pages_here()
        folder = base / name
        extra, missing = [], []
        for path in [p.strip() for p in re.split(r"[,\n]", str(call.get("query") or "")) if p.strip()][:BUILD_GUIDES]:
            words = await offload(_hyperframes_guide, path)
            if isinstance(words, str):
                extra.append("## {}\n\n{}".format(path, words[:BUILD_GUIDE_CHARS]))
            else:
                missing.append(path)
        have, room, listed = [], BUILD_FILES_CHARS, []
        for inner in await offload(pages.files, base, name):
            text = await offload((folder / inner).read_text, encoding="utf-8", errors="replace")
            if len(text) <= room:
                have.append("=== {} ===\n{}".format(inner, text))
                room -= len(text)
            else:
                listed.append(inner)
        # The render as it is now, for a fix: stills or review sheets of this module, sent to the writer as pictures.
        shown, unseen = [], []
        for item in [i for i in (call.get("pictures") if isinstance(call.get("pictures"), list) else [])
                     if isinstance(i, int) and not isinstance(i, bool)][:BUILD_PICTURES]:
            entry, refused = await entry_found({"item": item})
            if entry is None or entry["kind"] != "image":
                unseen.append("{} ({})".format(item, refused or "not a still or a sheet"))
                continue
            try:
                shown.append(await sight.of_image(await offload(memory.path_of, state, user["id"], entry),
                                                  "item {} “{}”".format(item, entry["name"])))
            except OSError as error:
                unseen.append("{} ({})".format(item, error))
        mounted = await offload(library.writer_part, folder)   # the library items it uses: mounts as they are, markup to put in
        module_brand = await offload(brands.of_module, state.db, user["id"], project, state.assets_dir) if project else None
        if module_brand:   # the module's brand goes with every brief (brand.py); the render puts it in
            mounted = "\n\n".join(filter(None, [mounted, brands.brief(module_brand)]))
        message = "The project: {}\n\nThe brief:\n{}\n\n{}{}{}{}{}".format(
            name, brief[:BUILD_BRIEF_CHARS], "Its files now:\n\n" + "\n\n".join(have) if have else "It has no files yet.",
            "\n\n" + mounted if mounted else "",
            "\n\nIts other files, too long to show here (leave them as they are unless the brief names them): " + ", ".join(listed)
            if listed else "", "\n\nMore guides to follow:\n\n" + "\n\n".join(extra) if extra else "",
            "\n\nThe pictures with this brief, the render as it is now, in order:\n" + "\n".join(
                "{}. {}".format(n, p["note"]) for n, p in enumerate(shown, start=1)) if shown else "")
        try:
            found = await state.agent.build_pages(await offload(_builder_guides), message, **_model(body),
                                                  pictures=[p["data"] for p in shown])
        except agent.AgentError as error:
            return no("Not built: {}".format(error))
        # Written on the user's behalf in their turn: charged as a message to that model is, by its tokens.
        cost = await offload(state.credits.message_cost, found["model"], found["tokens"])
        if cost:
            charged["credits"] += await offload(state.credits.charge_up_to, payer, cost, "agent", note="{} · pages".format(found["model"]),
                                                model=found["model"], cost_usd=_usd(state, found["model"], found["tokens"], account))
        agent.add_tokens(tokens, found["tokens"])
        wrote, refused, removed = [], [], []
        retouch.forget(changes_here(), name)   # the writer rewrites pages: page_change's undo no longer applies
        for f in found["files"]:
            try:
                done = await offload(pages.write, base, "{}/{}".format(name, f["path"].strip("/")), f["text"])
                wrote.append({"path": done["path"], "characters": done["characters"]})
            except pages.PageError as error:
                refused.append("{}: {}".format(f["path"][:80], error))
        for path in found["remove"]:
            try:
                inner = pages.split("{}/{}".format(name, path.strip("/")))[1]
                if inner:
                    await offload(pages.remove, base, "{}/{}".format(name, inner))
                    removed.append(inner)
            except pages.PageError as error:
                refused.append("{}: {}".format(path[:80], error))
        try:
            width, height, seconds, needed = await offload(motion.quick_check, folder, module_brand)
            checked = "passed: {}x{}, {:g} s{} (HyperFrames' whole check runs at the render)".format(
                width, height, seconds, "; give these as the render's media: " + ", ".join(needed) if needed else "")
        except motion.MotionError as error:
            checked = str(error)
        noted_ok("code", "{} wrote {} file{} of {}".format(claude.label(found["model"]) or "The page writer",
                                                     len(wrote), "" if len(wrote) == 1 else "s", name))
        return json.dumps({"project": name, "wrote": wrote, "removed": removed, "not_written": refused, "check": checked,
                           "notes": found["notes"], "guides_not_found": missing, "pictures_seen": len(shown),
                           **({"pictures_not_seen": unseen} if unseen else {})}, ensure_ascii=False)

    async def page_read(call):
        """A file of a motion project, a project's files, or (under @hyperframes/) one of HyperFrames' own guides,
        presets and examples, read only."""
        path, offset = str(call.get("path") or "").strip(), max(0, int(call.get("offset") or 0))
        if path.startswith("@hyperframes"):
            words = await offload(_hyperframes_guide, path)
            if words is None:
                return no("There is no {} among HyperFrames' guides, or it is not text.".format(path), "read")
            if isinstance(words, list):
                return json.dumps(words)
        else:
            try:
                what, found = pages.read(pages_here(), path)
            except pages.PageError as error:
                return no(str(error), "read")
            if what == "project":
                return json.dumps({"project": path.strip("/"), "files": found})
            words = found
        part = words[offset:offset + TEXT_PAGE]
        more = "" if offset + len(part) >= len(words) else "\n[{:,} of {:,} characters shown: call again with offset {}.]".format(
            offset + len(part), len(words), offset + len(part))
        return part + more

    def user_words():
        """What the user said in this message and the one before: another company's look is offered only when they name it."""
        earlier = [str(t.get("instruction") or "") for t in (body.get("history") or [])[-1:] if isinstance(t, dict)] \
            if isinstance(body.get("history"), list) else []
        return " ".join([instruction, *earlier])

    async def motion_find(call):
        """Ready-made items of the motion library (library.find) that fit some words: at most 8, each in one line."""
        words = " ".join(str(call.get("query") or "").split())[:200]
        kind = str(call.get("kind") or "").strip().lower()[:20]
        shape = str(call.get("shape") or "").strip().lower()[:20]
        shape = shape if shape in ("landscape", "portrait", "square") else library.shape_asked(shape)   # "9:16" too
        # family (or a motion plan's purpose: ending, title...) and fits (the product's subject), Task 61
        family = " ".join(str(call.get("family") or call.get("purpose") or "").split())[:80]
        fits = " ".join(str(call.get("fits") or call.get("subject") or "").split())[:80]
        there = await offload(library.health)
        if not there["ready"]:
            noted_ok("skip", "The library of ready-made items isn't installed here")
            return "{} Build it yourself (page_build).".format(there["detail"])
        found = await offload(library.find, words, kind, shape, user_words(), library.FIND_MOST, family, fits)
        everything = library.catalogue()
        noted_ok("look", agent_steps.found_words(len(found), kind, [library.kind_of(everything[f["name"]]) for f in found if f["name"] in everything]))
        if not found:
            return "Nothing in the library fits. Build it yourself (page_build)."
        return "\n".join(json.dumps(f, ensure_ascii=False) for f in found)

    async def motion_use(call):
        """A library item put in one of this module's motion projects with the user's values (library.use): the studio
        writes its line in the project's library.json (and a page with the user's media in its slots); the item's own
        files come in at the render. Only the mount line and the media it needs come back."""
        try:
            name, _ = pages.split(call.get("project"))
        except pages.PageError as error:
            return no("Not used: {}".format(error))
        base = pages_here()

        def write(rel, text):
            pages.write(base, "{}/{}".format(name, rel), text, library_file=rel == library.PROJECT_FILE)
            retouch.forget(changes_here(), name)

        def structured(key):
            value = call.get(key)
            if isinstance(value, str) and value.strip().startswith("{"):
                try:
                    value = json.loads(value)
                except ValueError:
                    return None
            return value if isinstance(value, dict) else ({} if value in (None, "") else None)

        more = structured("more") or {}   # track, width, height, beats_from: details kept out of the tool's schema
        call = {**{k: v for k, v in more.items() if k in ("track", "width", "height", "beats_from")}, **call}
        values, slots, texts = structured("values"), structured("slots"), structured("texts")
        if values is None or slots is None or texts is None:
            return no("Not used: values, slots and texts are objects ({\"title\": \"...\"}).")
        if call.get("beats_from"):   # a beats analysis (the film tool's beats op): the item's beat grid from the music
            row = await offload(kit.item_in_module, state.db, user["id"], project, call.get("beats_from"), "text")
            path = await offload(state.outputs.folder, row["user_id"]) / row["filename"] if row else None
            try:
                found = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else None
            except ValueError:
                found = None
            item = library.catalogue().get(str(call.get("item") or ""))
            if not isinstance(found, dict) or not isinstance(found.get("beats"), list) or item is None:
                return no("Not used: beats_from is the id of a beats result (the film tool's beats op) in this module.")
            start = call["start"] if isinstance(call.get("start"), (int, float)) and not isinstance(call.get("start"), bool) else 0.0
            length = call["duration"] if isinstance(call.get("duration"), (int, float)) and call.get("duration") else None
            values = dict(sound.beats_values(item, found, float(start), length), **values)
        item_now = library.catalogue().get(str(call.get("item") or ""))
        module_brand = await offload(brands.of_module, state.db, user["id"], project, state.assets_dir) if project and item_now else None
        branded = brands.item_values(item_now, module_brand, values) if module_brand else {}
        values = dict(branded, **values)   # the agent's own values win
        try:
            number = lambda key: float(call[key]) if isinstance(call.get(key), (int, float)) and not isinstance(call.get(key), bool) else None
            done = await offload(library.use, base / name, str(call.get("item") or ""), values, slots, number("start") or 0.0,
                                 number("duration"), int(number("track") or 1), number("width"), number("height"), user_words(), write,
                                 True, texts)
        except (library.LibraryError, pages.PageError) as error:
            return no("Not used: {}".format(error))
        noted_ok("code", "Put your words in “{}”".format(item_now["title"] if item_now else done["item"]))
        if branded:
            done["brand"] = "took the module's brand: " + ", ".join("{}={}".format(k, v) for k, v in branded.items())
        return json.dumps(done, ensure_ascii=False)

    async def book_import(call):
        """An asset sheet (sheet.py) brought into this module's NeuralCore: each row's picture fetched from its link."""
        from .. import sheet
        if not project:
            return no("There is no NeuralCore here: it belongs to a project, and this message is in no project. Say so to the user.")
        if isinstance(call.get("item"), int) and call["item"]:
            row = await offload(kit.item_in_module, state.db, user["id"], project, call["item"], "text")
            path = await offload(state.outputs.folder, row["user_id"]) / row["filename"] if row else None
            if not path or not path.is_file():
                return no(await offload(kit.refusal, state.db, user["id"], call["item"], "That is not a sheet in the library: give the id "
                                        "of the CSV the user attached, or the sheet's text in value."), "read")
            text, called = path.read_text(encoding="utf-8-sig", errors="replace"), row["name"]
        else:
            text, called = str(call.get("value") or ""), "the sheet"
            # a sheet the agent wrote itself fetches its links: while an uploaded skill is in use, only links the user typed
            if limited_turn and not all(user_skills.link_allowed(u, typed_links) for u in user_skills.links_in(text)):
                return no(user_skills.ASK_FOR_LINK + " (A sheet written here may hold only links the user typed; a sheet the user attached is brought in with \"item\".)", "limit")
        try:
            rows, left = sheet.parse(text)
        except sheet.SheetError as error:
            return no("Not brought in: {}".format(error), "read")
        keeper = await offload(kit.keeper_of, state.db, user["id"], project)
        with core.as_everyone() if keeper != user["id"] else contextlib.nullcontext():
            done = await sheet.bring_in(state.db, state.assets_dir / str(keeper), keeper, project, rows)
        new = sum(1 for a in done["added"] if a["new"])
        noted_ok("book", "Brought {} entr{} into NeuralCore from {}{}".format(new, "y" if new == 1 else "ies", called,
                                                                          ", {} failed".format(len(done["failed"])) if done["failed"] else ""))
        return json.dumps({"added": [{k: a[k] for k in ("asset", "name", "type")} for a in done["added"] if a["new"]],
                           "there_already": [{k: a[k] for k in ("asset", "name")} for a in done["added"] if not a["new"]],
                           "looks_linked": done["looks"], "failed": done["failed"], "rows_left_out": left}, ensure_ascii=False)

    async def read_text(call):
        from_core = isinstance(call.get("asset"), int) and bool(call["asset"])
        if from_core:   # a script kept in this module's kit
            row = await offload(kit.entry_in_module, state.db, user["id"], project, call["asset"], "text")
            path = state.assets_dir / str(row["user_id"]) / row["filename"] if row else None
        else:
            row = await offload(kit.item_in_module, state.db, user["id"], project, call.get("item"), "text")
            path = await offload(state.outputs.folder, row["user_id"]) / row["filename"] if row else None
        if not path or not path.is_file():
            return no("That is not a text in this module's library or NeuralCore." if from_core else await offload(
                kit.refusal, state.db, user["id"], call.get("item"), "That is not a text in the library or NeuralCore."), "read")
        words = path.read_text(encoding="utf-8-sig", errors="replace")
        if call.get("path"):
            try:
                await offload(shared.write, call["path"], words, "read_text")
            except runs.RunError as error:
                return no("Not kept: {}".format(error))
            noted_ok("book", "Kept “{}” in {} ({:,} characters)".format(row["name"], call["path"], len(words)))
        offset = max(0, int(call.get("offset") or 0))
        page = words[offset:offset + TEXT_PAGE]
        noted_ok("book", "Read “{}”".format(row["name"]))
        more = "" if offset + len(page) >= len(words) else "\n[{:,} of {:,} characters shown: call again with offset {}.]".format(
            offset + len(page), len(words), offset + len(page))
        # a file in the library came from someone (an upload, a link, a transcription): framed as outside text. A script
        # in NeuralCore was written here.
        return (page if from_core else agent.external(page, "file")) + more

    async def read_transcript(call):
        if not shared.keeps_state:
            return no(no_run())
        from .. import transcript
        if not call.get("item") and call.get("value"):   # who speaks each line, from the script: only the speakers change
            try:
                names = _structured(call["value"])
                if not isinstance(names, dict):
                    raise ValueError
                lines = dict(await offload(shared.leaves, call.get("path")))
                changed = {}
                for n, who in names.items():
                    if isinstance(lines.get(str(n)), dict):
                        changed[str(n)] = dict(lines[str(n)], speaker=" ".join(str(who).split())[:60])
                if not changed:
                    return no("None of those lines is at {}.".format(call.get("path")))
                await offload(shared.write_many, call.get("path"), changed, "speakers")
            except ValueError:
                return no("value must be JSON text of {\"<line number>\": \"<speaker>\"}.")
            except runs.RunError as error:
                return no("Not written: {}".format(error))
            noted_ok("book", "Named the speakers of {} lines".format(len(changed)))
            return json.dumps({"named": len(changed), "speakers": sorted({l["speaker"] for l in changed.values()})}, ensure_ascii=False)
        row = await offload(kit.item_in_module, state.db, user["id"], project, call.get("item"), "text")
        path = await offload(state.outputs.folder, row["user_id"]) / row["filename"] if row else None
        if not path or not path.is_file():
            return no(await offload(kit.refusal, state.db, user["id"], call.get("item"), "That item is not a transcript in the library."), "read")
        try:
            lines = transcript.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
            written = await offload(shared.write_many, call.get("path"), {str(n): l for n, l in enumerate(lines, start=1)}, "transcript", replace=True)
        except (transcript.TranscriptError, runs.RunError) as error:
            return no("Not read: {}".format(error), "read")
        noted_ok("book", "Read {} lines of “{}” into {}".format(len(lines), row["name"], written["path"]))
        speakers = sorted({l["speaker"] for l in lines})
        return agent.external(json.dumps({"written": len(lines), "path": written["path"], "speakers": speakers, "first": lines[:3],
                                          "last": lines[-1]}, ensure_ascii=False), "transcript")

    async def timing(call):
        if not shared.keeps_state:
            return no(no_run())
        from .. import transcript
        try:
            asked = _structured(call.get("settings"))
            length = float(asked["length"])
            units = [dict(value, id=name) for name, value in await offload(shared.leaves, asked["units"]) if isinstance(value, dict)]
            lines = {int(n): v for n, v in await offload(shared.leaves, asked["lines"]) if n.isdigit() and isinstance(v, dict)}
            speech = {int(n): v for n, v in shared.leaves(asked["speech"]) if n.isdigit()} if asked.get("speech") else {}
        except (ValueError, KeyError, TypeError) as error:
            return no("settings must be JSON text with units, lines, length and save_to ({}).".format(type(error).__name__))
        except runs.RunError as error:
            return no(str(error))
        if not units or not lines:
            return no("No units or no lines were found at those paths.")
        frames, problems = transcript.grid(units, lines, speech, length)
        if frames:
            try:
                await offload(shared.write_many, asked.get("save_to") or "", frames, "timing", replace=True)
            except runs.RunError as error:
                return no("Not written: {}".format(error))
        noted_ok("clock", "Timed {} shots{}".format(len(frames), ", {} to fix".format(len(problems)) if problems else ""))
        return json.dumps({"timed": len(frames), "frames": sum(f["f_out"] - f["f_in"] for f in frames.values()),
                           "problems": problems[:40]}, ensure_ascii=False)

    async def state_check(call):
        if not shared.keeps_state:
            return no(no_run())
        try:
            found = await offload(shared.coverage, call.get("path"), call.get("against"))
        except runs.RunError as error:
            return no(str(error))
        noted_ok("check", "Checked {} against {}: {}".format(call.get("path"), call.get("against"),
                                                         "complete" if found["ok"] else "{} missing".format(len(found["missing"]))))
        return json.dumps(found, ensure_ascii=False)

    async def film_op(call):
        """One film operation, queued and waited for (they are quick, free and made on this machine). html and ffmpeg
        are tools of their own now (render_html, ffmpeg); a session begun before still names them here: they still run,
        and the answer says which tool to call next time. An op there is not gets the list, and those two tools named."""
        op = call.get("op")
        if op not in edits.FILM:
            return no(agent.film_op_unknown(op))
        if op == "capture":   # a web page: only through site_capture, which keeps the link rules of the turn
            return no("A page is captured with the site_capture tool, not the film tool.")
        try:
            settings = _structured(call.get("settings"))
            if not isinstance(settings, dict):
                raise ValueError
        except ValueError:
            return no("settings must be an object of the operation's fields.")
        if op == "html" and not settings.get("html"):   # the page came as it is in "value", not inside the JSON
            settings["html"] = call.get("value") or ""
        made = []
        done = await film_done(op, settings, made)
        if op in LOOK_PICTURES and not getattr(done, "failed", False):
            return await shown_looks(op, made, done, settings)
        if op not in agent.FILM_MOVED:
            return done
        moved = done + agent.FILM_MOVED_NOTE.format(op=op, tool=agent.FILM_MOVED[op])
        return no(moved, done.why) if getattr(done, "failed", False) else moved

    async def render_html(call):
        """A page or a motion project drawn by HyperFrames: the film tool's html op. What it made comes back with its
        pictures (shown_render), so the agent judges the render with its own eyes without being asked to look."""
        made = []
        done = await film_done("html", {k: call[k] for k in RENDER_FIELDS if call.get(k) not in (None, "")}, made)
        return await shown_render(made, done, str(call.get("project") or "")) if made else done

    async def motion_opinion(film, sheets):
        """A second pair of eyes on a motion film, once a film, after its first whole render: its review sheets and its
        spec.md to a motion director (agent.MOTION_REVIEW with HyperFrames' review.md), who gives only P0 and P1 faults,
        each with its time and the exact change. The studio's own review: it follows the automatic review switch
        (creative_auto_review), and the studio pays for it, never the user (agent.AUTO_OPINION). Kept in the project as
        second-opinion.md, which also marks it done. Returns the critique, or "" when there is none."""
        try:
            name = pages.split(film)[0]
        except pages.PageError:
            return ""
        base = pages_here()
        if (base / name / OPINION_FILE).is_file():
            return ""
        if await offload(guardrails.choice, state.db, "creative_auto_review") == "off":
            noted("skip", "The automatic review is switched off (Guardrails)", agent_steps.Quiet("Skipped the automatic review"))
            return ""
        try:
            spec = (await offload(pages.read, base, "{}/spec.md".format(name)))[1]
        except pages.PageError:
            spec = "(the film has no spec.md)"
        pictures = []
        for entry in sheets[:BUILD_PICTURES]:
            try:
                pictures.append(await sight.of_image(await offload(memory.path_of, state, user["id"], entry),
                                                     "item {} “{}”".format(entry["item"], entry["name"])))
            except OSError:
                continue
        if not pictures:
            return ""
        about = "The film: {}\n\nIts spec.md:\n{}".format(name, str(spec)[:BUILD_BRIEF_CHARS])
        reviewing = begin("review", "bulb", "A motion director is reviewing the film's first render", agent_steps.SAFE)
        try:
            found = await state.agent.second_opinion(about, [p["data"] for p in pictures], [p["note"] for p in pictures],
                                                     purpose=agent.AUTO_OPINION, metadata={"charged": False, "run": run or ""},
                                                     system=await offload(_motion_review), most=agent.MOTION_REVIEW_CHARS,
                                                     **_model(body))
        except agent.AgentError as error:
            reviewing.finish("failed", why="other", text="No second opinion on the film this time: {}".format(str(error)[:120]))
            return ""
        except BaseException:
            reviewing.finish("stopped")
            raise
        await offload(pages.write, base, "{}/{}".format(name, OPINION_FILE),
                      "# Second opinion (a motion director, {}), after the first whole render\n\n{}\n".format(
                          str(found["model"] or "").split("/")[-1], found["critique"]))
        reviewing.finish("done", text="A motion director ({}) reviewed the film's first render".format(
            str(found["model"] or "a stronger model").split("/")[-1]), safe=agent_steps.SAFE)
        if threaded and threaded[0].get("record"):
            await offload(threaded[0]["record"], "note", "Second opinion on the film (auto): " + found["critique"],
                          {"model": found["model"], "auto": True, "run": run or None})
        return found["critique"]

    async def shown_render(made, done, film=""):
        """A render's result with its pictures: a project's stills; else its review sheets (a project's video); else a
        video's frames spread over it (a single page); else the picture it made (a PNG). The ids it made come first,
        whole, so cutting the result to its size never loses them; then what HyperFrames said; then the pictures."""
        is_ = lambda row, word: row["kind"] == "image" and str(row["name"]).startswith(word)
        stills = [r for r in made if is_(r, "Style frame")]
        sheets = [r for r in made if is_(r, "Review sheet")]
        videos = [r for r in made if r["kind"] == "video"]
        chosen = stills or sheets or videos or [r for r in made if r["kind"] == "image"]
        entries = []
        for row in chosen:
            entry, _ = await entry_found({"item": row["id"]})
            if entry is not None:
                entries.append(entry)
        pictures, said = await pictures_of(entries) if entries else ([], "")
        what = "stills" if stills else "review sheets" if sheets else "frames" if videos else "picture"
        head = "Made: {}.".format("; ".join("item {} ({}, “{}”)".format(r["id"], r["kind"], r["name"]) for r in made))
        opinion = await motion_opinion(film, entries) if film and sheets and videos else ""
        tail = " ".join(filter(None, [
            "Its {} come with this result: look at them, and fix what is wrong before you show it.".format(what) if pictures else "",
            ("A motion director looked at these sheets and the spec (once a film; the studio pays). Fix these with your "
             "own findings in your one fix pass:\n" + opinion[:agent.MOTION_REVIEW_CHARS] + "\n") if opinion else "",
            said, sight.framed_notes(pictures, agent.external) if pictures else ""]))
        room = max(400, agent.TOOL_RESULT - len(head) - len(tail) - 4)
        noted_ok("look", "Saw {} {} of the render".format(len(pictures), what if len(pictures) != 1 else what.rstrip("s")))
        return sight.Seen("\n".join(filter(None, [head, agent.fit_result(done, room), tail])), pictures)

    async def shown_looks(op, made, done, settings=None):
        """A look's result with the pictures the agent chooses or checks with: the grades compared in one picture, or a
        hidden face's or plate's three check frames (the first, middle and last moment), and what to do with them."""
        rows = [r for r in made if r["kind"] == "image"]
        if not rows:   # a grade laid on a clip: its id is the answer (look, "see", shows its frames)
            return done
        entries = []
        for row in rows[:LOOK_PICTURES[op]]:
            entry, _ = await entry_found({"item": row["id"]})
            if entry is not None:
                entries.append(entry)
        pictures, said = await pictures_of(entries) if entries else ([], "")
        head = "Made: {}.".format("; ".join("item {} ({}, “{}”)".format(r["id"], r["kind"], r["name"]) for r in made))
        # the compare wording only for grades compared in one picture; one graded picture is just looked at
        seen = agent.LOOK_SEEN["grade" if (settings or {}).get("compare") else "graded"] if op == "grade" else agent.LOOK_SEEN[op]
        tail = " ".join(filter(None, [seen if pictures else "", said,
                                      sight.framed_notes(pictures, agent.external) if pictures else ""]))
        noted_ok("look", "Saw {} picture{} of the {}".format(len(pictures), "" if len(pictures) == 1 else "s", op))
        room = max(400, agent.TOOL_RESULT - len(head) - len(tail) - 4)
        return sight.Seen("\n".join(filter(None, [head, agent.fit_result(done, room), tail])), pictures)

    async def ffmpeg_job(call):
        """The agent's own ffmpeg command: the film tool's ffmpeg op, checked by ffjob.check when it is queued."""
        return await film_done("ffmpeg", {k: call[k] for k in FFMPEG_FIELDS if k in call})

    async def film_done(op, settings, made_out=None):
        """A film operation queued and waited for: the library ids of what it made, as the model is told them.
        made_out: a list given the rows it made ({"id", "kind", "name", "context"}), for render_html."""
        from .film import queue as film_queue   # film.py builds on this module
        if op == "capture" and limited_turn and not user_skills.link_allowed(settings.get("url"), typed_links):
            noted_ok("skip", "Did not capture a link the user didn't give (a skill that isn't approved yet is in use)")
            return no(user_skills.ASK_FOR_LINK, "limit")
        try:
            settings = await offload(shared.resolve_all, settings) if shared.keeps_state else settings
            if settings.get("save_to"):   # the speech spans are kept where save_to points: the episode, most often
                place = shared._writable(settings["save_to"])
                settings = dict(settings, save_to=place.path, **({"state_run": place.run} if place.run != run else {}))
            queued = await offload(film_queue, request, user, dict(settings, op=op, run=run, project_id=project or None), module=project or 0)
        except runs.RunError as error:
            return no(str(error))
        except HTTPException as error:
            return no("Not done: {}".format(error.detail), "limit" if error.status_code in (402, 429) else "other")
        here = agent_steps.current(tracker)   # the tool's step follows the job: waiting in the queue, rendering, done or failed
        running = agent_steps.film_words(op, settings)[0] if op in agent_steps.FILM_WORDS else "Rendering"
        if queued.get("expected"):   # a heavy film says its expected time before it starts (Part 1's measurements)
            running += " ({} expected)".format(library.said_time(queued["expected"]))
        following = asyncio.ensure_future(_follow_job(state, queued["job"], here, running)) if here is not None else None
        try:
            job = await _finished(state, queued["job"])
        finally:
            if following is not None:
                following.cancel()
        if job["status"] != "done":
            return no("The {} failed: {}".format(op, job.get("error") or job["status"]), "render")
        noted_ok("wrench", agent_steps.film_words(op, settings)[1] if op in agent_steps.FILM_WORDS else edits.FILM[op][1])
        made = await state.db.aall("SELECT id, kind, name, context FROM generations WHERE job_id = ? ORDER BY id", (queued["job"],))
        made_now.extend(r["id"] for r in made)   # made in this message by the agent's own tools, no step needed
        if made_out is not None:
            made_out.extend(made)
        return agent.fit_result(json.dumps([{"item": r["id"], "kind": r["kind"], "name": r["name"], **json.loads(r["context"] or "{}")}
                                            for r in made], ensure_ascii=False), agent.TOOL_RESULT)

    def research_net(result):
        """Task 39C safety net: a page read in a conversation that was not given the research rules gets them with the
        page, once a session (and they count as given from then on)."""
        given = "research" in rules_now or "research" in rules_read or any("research" in (th.get("rules_given") or []) for th in threaded)
        if given or not isinstance(result, str):
            return result
        rules_read.append("research")
        for th in threaded:
            th["rules_given"] = [r for r in rules_on_demand.IDS if r in set(th.get("rules_given") or []) | {"research"}]
        noted_ok("skill", "Gave the research rules with the page (they had not come with the message)")
        return result + "\n\n" + rules_on_demand.part("research")[1]

    async def web_fetch(call):
        return research_net(await web_fetch_page(call))

    async def web_fetch_page(call):
        if limited_turn and not user_skills.link_allowed(call.get("text"), typed_links):
            noted_ok("skip", "Did not read a link the user didn't give (a skill that isn't approved yet is in use)")
            return no(user_skills.ASK_FOR_LINK, "limit")
        try:
            found = await web.page(call.get("text"))
        except web.WebError as error:
            return no("Not read: {}".format(error), "read")
        noted_ok("search", "Read “{}” on the web".format((found["title"] or found["url"])[:80]))
        offset = max(0, int(call.get("offset") or 0))
        page = found["text"][offset:offset + TEXT_PAGE]
        more = "" if offset + len(page) >= len(found["text"]) else "\n[{:,} of {:,} characters shown: call again with offset {}.]".format(
            offset + len(page), len(found["text"]), offset + len(page))
        head = json.dumps({"url": found["url"], "title": found["title"], "date": found["date"] or "undated"}, ensure_ascii=False)
        return agent.external("{}\n{}".format(head, page or "(the page has no words to read)"), "web", found["url"]) + more

    async def skill_draft(call):
        # Task 37C: "make this a skill" makes the user's own private skill (/my-<name>) at once, no admin; it is checked
        # like one written on the Skills page (a Studio skill's mark or text is refused, user_skills.studio_copy)
        if not user_skills.asks_for_skill(instruction):   # never on the words of a page, a file or a skill
            return no(user_skills.NOT_ASKED)
        if not await within_limit(state, "skill_upload", user["id"]):
            return no("Not made: you made many skills in the last hour. Try again later.", "limit")
        try:
            parsed = user_skills.written({"title": call.get("text"), "desc": call.get("query"), "text": call.get("value"),
                                          "slug": call.get("op")}, user_skills.MADE_IN_CHAT)
            row = await offload(user_skills.create, state.db, user["id"], parsed, {}, True)
        except user_skills.UploadError as error:
            return no("Not made: {}".format(error))
        made = {"id": user_skills.command(row), "row": row["id"], "title": row["title"]}
        drafted.append(made)
        noted_ok("skill", "Made your skill “{}” (/{}): it is on the Skills page to edit".format(made["title"], made["id"]))
        return json.dumps({"skill": "/" + made["id"], "title": made["title"], "private": True,
                           "edit": "the user edits or deletes it on the Skills page, under My skills"}, ensure_ascii=False)

    async def ask_opinion(about, item=None, purpose="second_opinion"):
        """A second opinion on `about` (and the frames of library item `item`). The second_opinion tool's is charged to
        the user as a message to that model is; the studio's own (purpose agent.AUTO_OPINION) never is: its tokens are
        written down with "charged": False and the run, and left out of the user's count. Returns
        agent.second_opinion's answer; raises agent.AgentError."""
        auto = purpose == agent.AUTO_OPINION
        pictures, labels = [], []
        row = await offload(kit.item_in_module, state.db, user["id"], project, item)
        if row and row["kind"] in ("image", "video") and (await offload(state.outputs.folder, row["user_id"]) / row["filename"]).is_file():
            try:
                for label, picture in (await review.result_frames(await offload(state.outputs.folder, row["user_id"]) / row["filename"], row["kind"]))[:SECOND_OPINION_FRAMES]:
                    pictures.append(picture)
                    labels.append(label)
            except (review.ReviewError, media.MediaError):
                pass
        found = await state.agent.second_opinion(about, pictures, labels, **({"purpose": purpose, "metadata": {"charged": False, "run": run or ""}}
                                                                            if auto else {}), **_model(body))
        if auto:   # the studio's own review: the studio pays
            return found
        # Asked on the user's behalf in their turn: charged as a message to that model is, by its tokens.
        cost = await offload(state.credits.message_cost, found["model"], found["tokens"])
        if cost:
            charged["credits"] += await offload(state.credits.charge_up_to, payer, cost, "agent", note="{} · second opinion".format(
                found["model"]), model=found["model"], cost_usd=_usd(state, found["model"], found["tokens"], account))
        agent.add_tokens(tokens, found["tokens"])
        return found

    async def second_opinion(call):
        about = str(call.get("text") or "").strip()[:8000]
        if not about:
            return no("Say in text what the second opinion is about.")
        if call.get("item") and await offload(kit.item_in_module, state.db, user["id"], project, call["item"]) is None:
            return no(await offload(kit.refusal, state.db, user["id"], call["item"], "No such item."))
        try:
            found = await ask_opinion(about, call.get("item"))
        except agent.AgentError as error:
            return no("No second opinion this time: {}".format(error))
        noted_ok("bulb", "Asked {} for a second opinion".format(str(found["model"] or "a stronger model").split("/")[-1]))
        return found["critique"]

    async def workflow_info(call):
        held = agent.paid_info(held_paid, call.get("op"))   # a paid model held back: its price, never its settings
        if held:
            return held
        given = {o["prompt_guide"] for o in offers if o.get("prompt_guide") and (detailed is None or o["makes"] in detailed)}
        if threaded and (threaded[0].get("compacted") or 0) != turn_compactions[0]:
            given = set()   # compacted during this turn: the message's guides are only in a summary now
        found = agent.workflow_info(offers, call.get("op"), given)   # Task 39B: a guide the message holds is not sent again
        if not found.startswith("{"):
            return no(found)   # no such workflow here
        noted_ok("plan", "Read the workflow {}".format(str(call.get("op")).strip()))
        return found

    async def import_url(call):
        from .. import fetch
        from .library import IMPORTED, _file_in   # library.py files what is brought in
        url = str(call.get("text") or "").strip()
        if limited_turn and not user_skills.link_allowed(url, typed_links):
            noted_ok("skip", "Did not bring in a link the user didn't give (a skill that isn't approved yet is in use)")
            return no(user_skills.ASK_FOR_LINK, "limit")
        try:
            data, kind, final = await fetch.fetch(url)
        except fetch.FetchError as error:
            return no("Not brought in: {}".format(error), "read")
        made = await _file_in(request, user, data, fetch.filename_for(final, kind, data), kind, project or None, "Brought in from a link",
                              workflow=IMPORTED, name=" ".join(str(call.get("query") or "").split())[:80], source=url)
        noted_ok("attach", "Brought in “{}” from a link".format(made["name"]))
        return agent.external(json.dumps({"item": made["id"], "kind": kind, "name": made["name"], **made["context"]}, ensure_ascii=False),
                              "link", final)

    # ------------------------------------------------------------ Task 21 Part 5: brand, templates, many versions, capture

    def storage_root():
        return state.assets_dir.parent


    async def brand_tool(call):
        """The module's brand in its NeuralCore (brand.py): shown, or kept (colours, fonts by name, rules, a logo)."""
        if not project:
            return no("There is no brand here: a brand belongs to a module, and this message is in no project.")
        op = str(call.get("op") or "show")
        if op == "save":
            try:
                if call.get("logo"):
                    row = await offload(kit.item_in_module, state.db, user["id"], project, call.get("logo"), "image")
                    if row is None:
                        return no(await offload(kit.refusal, state.db, user["id"], call.get("logo"),
                                                "The logo is a picture of this module: give its library id."))
                    await offload(brands.mark_logo, state.db, state.assets_dir, await offload(state.outputs.folder, row["user_id"]),
                                  user["id"], project, row)
                given = {k: call.get(k) for k in ("colours", "fonts", "rules", "ground", "text") if call.get(k) is not None}
                if given:
                    await offload(brands.save, state.db, state.assets_dir, user["id"], project, given.get("colours"), given.get("fonts"),
                                  given.get("rules"), given.get("ground"), given.get("text"))
            except brands.BrandError as error:
                return no("Not kept: {}".format(error))
            noted_ok("book", "Kept the brand in NeuralCore")
        found = await offload(brands.of_module, state.db, user["id"], project, state.assets_dir)
        return json.dumps(brands.shown(found), ensure_ascii=False)

    def find_item(said, kind):
        """A picture or clip of this module named by its library id or its name (kit.item_in_module's check)."""
        number = re.fullmatch(r"[#@]?(\d{1,12})", str(said).strip())
        if number:
            return kit.item_in_module(state.db, user["id"], project, int(number.group(1)), kind)
        keeper = kit.keeper_of(state.db, user["id"], project)
        with as_everyone() if keeper != user["id"] else contextlib.nullcontext():
            rows = state.db.all("SELECT id FROM generations WHERE project_id = ? AND user_id IN (?, ?) AND kind = ? AND lower(name) = lower(?) "
                                "ORDER BY created DESC LIMIT 2", (project, user["id"], keeper, kind, str(said).strip()[:120]))
        if len(rows) != 1:
            return None
        return kit.item_in_module(state.db, user["id"], project, rows[0]["id"], kind)

    async def module_role():
        return (await offload(sharing.role_in, state.db, user["id"], project))[0]

    async def motion_template(call):
        """A finished film of this module kept as a template (film_templates.py), the module's templates listed, or one
        removed. Keeping one under a name another person's template has, or removing one, is for the module's owner (its
        keeper) or the person who kept it; neither while a batch of it is still being made."""
        if not project:
            return no("Templates belong to a module, and this message is in no project.")
        keeper = await offload(kit.keeper_of, state.db, user["id"], project)
        op = str(call.get("op") or "list")
        try:
            if op == "list":
                return json.dumps(await offload(film_templates.listing, storage_root(), keeper, project), ensure_ascii=False)
            if op not in ("keep", "remove"):
                return no("op is keep, list or remove.")
            name = film_templates.clean_name(call.get("name"))
            there = await offload(film_templates.read, storage_root(), keeper, project, name, True)
            if there is not None:
                if user["id"] not in (keeper, there.get("by")) and await module_role() != "owner":
                    return no("“{}” is a template someone else kept: {} it is for them or the module's owner. Keep yours "
                              "under another name.".format(name, "changing" if op == "keep" else "removing"))
                if await offload(batches.running_on, storage_root(), project, name, state.db):
                    return no("A batch of “{}” is still being made: wait for it, or cancel it first.".format(name))
            if op == "remove":
                if there is None:
                    return no("This module has no template “{}”.".format(name))
                await offload(film_templates.remove, storage_root(), keeper, project, name)
                noted_ok("code", "Removed the template {}".format(name))
                return "Removed."
            film = await offload(kit.item_in_module, state.db, user["id"], project, call.get("film"), "video")
            if film is None or film["workflow"] != "edit/html":
                return no(await offload(kit.refusal, state.db, user["id"], call.get("film"),
                                        "film is the library id of a finished motion film of this module (render_html of a project)."))
            made = json.loads(film["settings"]) if isinstance(film["settings"], str) else (film["settings"] or {})
            context = json.loads(film["context"]) if isinstance(film["context"], str) else (film["context"] or {})
            if not made.get("project"):
                return no("That film was a single page, not a project: only a project's film can be kept as a template.")
            outputs = await offload(state.outputs.folder, film["user_id"])
            source = layers.rendered_dir(outputs, film["id"])
            if not (source / "index.html").is_file():
                source = pages.root(state.assets_dir.parent, film["user_id"], project) / pages.split(made["project"])[0]
            media_used = []
            for m in made.get("media") or []:
                if await offload(kit.item_in_module, state.db, user["id"], project, m.get("item")):
                    media_used.append(m)
            parts = call.get("parts")
            if isinstance(parts, str):
                parts = json.loads(parts)
            spec = await offload(film_templates.keep, storage_root(), keeper, project, name, source, parts, film["id"],
                                 media_used, (context.get("width"), context.get("height"), context.get("duration"), made.get("fps", 30)),
                                 film.get("seconds") or 0, user["id"])
        except (film_templates.TemplateError, pages.PageError, ValueError) as error:
            return no("Not kept: {}".format(error))
        noted_ok("code", "Kept {} as a template with {} part{} that change".format(spec["name"], len(spec["variables"]),
                                                                                "" if len(spec["variables"]) == 1 else "s"))
        return json.dumps({"template": spec["name"], "variables": [{k: v[k] for k in ("id", "kind", "label", "default")} for v in spec["variables"]],
                           "notes": spec["notes"]}, ensure_ascii=False)

    def batch_media_ok(spec):
        """The template's own media, each reached through this module's access check for this user (an editor running the
        owner's template reaches the owner's files of the module, never anything else)."""
        return all(kit.item_in_module(state.db, user["id"], project, m.get("item")) for m in spec.get("media") or [])

    def row_notes(job_ids):
        """{job id: HyperFrames' contrast warnings} of the rows made (kept in each video's context)."""
        if not job_ids:
            return {}
        rows = state.db.all("SELECT job_id, context FROM generations WHERE job_id = ANY(?) AND kind = 'video'", (list(job_ids),))
        out = {}
        for r in rows:
            context = json.loads(r["context"]) if isinstance(r["context"], str) else (r["context"] or {})
            said = [n for n in context.get("notes") or [] if re.search(r"contrast", str(n), re.IGNORECASE)]
            if said:
                out[r["job_id"]] = said[:3]
        return out

    async def motion_batch(call):
        """Many versions of a template from a sheet (batch.py): plan (the table in the card), samples, rest, status, cancel.
        Samples and rest go on only on the user's own yes on the card, in a later message (batch.advance). One call at a
        time for each batch (batch.lock_for): two yeses at once never both queue its rows."""
        if not project:
            return no("A batch belongs to a module, and this message is in no project.")
        if str(call.get("op") or "") == "plan":
            return await batch_call(call)
        async with batches.lock_for(user["id"], project, call.get("batch")):
            return await batch_call(call)

    async def batch_call(call):
        op = str(call.get("op") or "")
        found = None
        keeper = await offload(kit.keeper_of, state.db, user["id"], project)
        director = hasattr(request, "director_outputs")
        try:
            if op == "plan":
                spec = await offload(film_templates.read, storage_root(), keeper, project, call.get("template"))
                if not await offload(batch_media_ok, spec):
                    return no("The template's own pictures aren't all in this module any more: keep it again from its film.")
                if call.get("sheet"):
                    row = await offload(kit.item_in_module, state.db, user["id"], project, call.get("sheet"), "text")
                    path = await offload(state.outputs.folder, row["user_id"]) / row["filename"] if row else None
                    if not path or not path.is_file():
                        return no(await offload(kit.refusal, state.db, user["id"], call.get("sheet"), "sheet is the library id of a CSV of this module."))
                    text = path.read_text(encoding="utf-8-sig", errors="replace")
                else:
                    text = str(call.get("table") or "")
                planned = await offload(batches.plan, spec, text, find_item)
                made = await offload(batches.new, storage_root(), user["id"], project, spec, planned, this_turn)
                batch_card.clear()
                batch_card.update(batches.card(made, "planned"))
                await offload(batches.save, storage_root(), made)   # with the card it showed (its yes)
                noted_ok("plan", "Planned {} videos from {}".format(len(made["rows"]), spec["name"]))
                low = [r["n"] for r in made["rows"] if r.get("contrast") and r["contrast"] < batches.GOOD_CONTRAST]
                return json.dumps({"batch": made["id"], "rows": len(made["rows"]), "per_row_seconds": made["per_row"],
                                   **({"hard_to_read_rows": low} if low else {}),
                                   "shown": "The table of what will be made is in the card above the message box, with its time. "
                                            "Ask nothing else; make the samples when the user answers yes."}, ensure_ascii=False)
            found = await offload(batches.load, storage_root(), user["id"], project, call.get("batch"))
            loaded_jobs = dict(found["jobs"])
            if op == "status":
                status = await offload(batches.status, state.db, found)
                warned = await offload(row_notes, list(found["jobs"].values()))
                status["contrast_warnings"] = [{"row": int(n), "said": warned[j]} for n, j in found["jobs"].items() if j in warned]
                return json.dumps(dict(status, stage=found["stage"]), ensure_ascii=False)
            if op == "cancel":
                stopped = await offload(batches.cancel, state.jobs, state.db, found)
                await offload(batches.save, storage_root(), found)
                noted_ok("skip", "Cancelled the batch ({} stopped)".format(stopped))
                return json.dumps({"cancelled": stopped}, ensure_ascii=False)
            if op not in ("samples", "rest"):
                return no("op is plan, samples, rest, status or cancel.")
            batches.advance(found, op, this_turn, instruction, director)
            spec = await offload(film_templates.read, storage_root(), keeper, project, found["template"])
            if not await offload(batch_media_ok, spec):
                return no("The template's own pictures aren't all in this module any more: keep it again from its film.")
            if spec.get("made") != found.get("template_made"):   # kept again since the plan: every row checked again
                found["rows"] = await offload(batches.recheck, spec, found, find_item)
                found["template_made"] = spec.get("made")
            if op == "rest":
                rows = [r for r in found["rows"] if str(r["n"]) not in found["jobs"]]
                queued = await offload(batches.queue, state.jobs, spec, found, rows, project, batches.ROW_PRIORITY, state.db, payer)
                unpaid = found.get("unpaid")
                if unpaid:   # the rows that can't be paid are not queued: the same yes on the card queues them later
                    found["stage"], found["turns"]["sampled"] = "sampled", this_turn
                    batch_card.clear()
                    batch_card.update(batches.card(found, "sampled"))
                else:
                    found["stage"], found["turns"]["rest"] = "running", this_turn
                    found.pop("card", None)
                await offload(batches.save, storage_root(), found)
                if unpaid:
                    noted_ok("skip", "Queued {} of the other {} videos".format(len(queued), len(rows)))
                    return no("Not done for row{} {}: {}{}".format(
                        "s" if len(unpaid["rows"]) > 1 else "", ", ".join(str(n) for n in unpaid["rows"]), unpaid["why"],
                        " ({} other row{} queued, one job each.)".format(len(queued), "" if len(queued) == 1 else "s") if queued else ""),
                        "limit")
                noted_ok("plan", "Queued the other {} videos, one job each".format(len(rows)))
                return json.dumps({"queued": len(rows), "note": "Each row is its own job in the queue, with its progress; "
                                   "call status for how far it is."}, ensure_ascii=False)
            return await make_samples(found, spec, payer)   # the turn's payer (the module's organization) pays each row
        except (film_templates.TemplateError, batches.BatchError) as error:
            return no("Not done: {}".format(error))
        except HTTPException as error:   # a row refused as any render is (the organization, maintenance)
            return no("Not done: {}".format(error.detail), "limit" if error.status_code in (402, 429) else "other")
        finally:
            # rows queued (and charged) before anything stopped the call are kept with the batch, whatever ended it: the
            # next yes never queues them again
            if found is not None and op in ("samples", "rest") and found["jobs"] != loaded_jobs:
                await offload(batches.save, storage_root(), found)

    async def make_samples(found, spec, payer):
        """The first rows made as ordinary jobs (the user waits for them) and waited for together, within the tool's own
        time. Each is charged as any row is (batch.queue). The stage always ends right (finally): sampled when one was
        made, sampling while one still runs (asked again, nothing is queued twice), planned when none is left."""
        rows = found["rows"][:batches.SAMPLES]
        await offload(batches.queue, state.jobs, spec, found, rows, project, batches.SAMPLE_PRIORITY, state.db, payer)
        unpaid = found.get("unpaid")
        if unpaid and not any(str(r["n"]) in found["jobs"] for r in rows):   # none could be paid: nothing was made
            found["stage"] = "planned"
            batch_card.clear()
            batch_card.update(batches.card(found, "planned"))   # the same yes as before brings them once they can be paid
            await offload(batches.save, storage_root(), found)
            return no("Not done: {}".format(unpaid["why"]), "limit")
        found["stage"] = "sampling"
        await offload(batches.save, storage_root(), found)
        waiting = [found["jobs"][str(r["n"])] for r in rows if str(r["n"]) in found["jobs"]]
        timed_out = False
        try:
            try:
                await asyncio.wait_for(asyncio.gather(*(_finished(state, j) for j in waiting)), SAMPLE_WAIT)
            except asyncio.TimeoutError:
                timed_out = True
        finally:
            states = {r["id"]: r["status"] for r in await state.db.aall("SELECT id, status FROM jobs WHERE id = ANY(?)", (waiting,))} \
                if waiting else {}
            done_ids = [j for j in waiting if states.get(j) == "done"]
            if done_ids:
                found["stage"], found["turns"]["sampled"] = "sampled", this_turn
            elif any(states.get(j) in ("queued", "running") for j in waiting):
                found["stage"] = "sampling"
            else:
                found["stage"] = "planned"
                batches.card(found, "planned")   # the same yes as before brings them again
            await offload(batches.save, storage_root(), found)
        if timed_out and not done_ids:
            return no("The samples are still being made (they are in the queue): ask again with op samples in a moment.")
        made = await state.db.aall("SELECT id, kind, name, job_id FROM generations WHERE job_id = ANY(?) AND kind = 'video'", (done_ids,)) \
            if done_ids else []
        row_of = {j: n for n, j in found["jobs"].items()}
        done = [dict(r, row=int(row_of[r["job_id"]])) for r in made]
        if not done:
            return no("Neither sample was made: {}".format(json.dumps((await offload(batches.status, state.db, found))["failures"])))
        made_now.extend(r["id"] for r in done)
        batch_card.clear()
        batch_card.update(batches.card(found, "sampled"))
        await offload(batches.save, storage_root(), found)
        warned = await offload(row_notes, done_ids)
        entries = [e for e in [(await entry_found({"item": r["id"]}))[0] for r in done] if e is not None]
        pictures, said = await pictures_of(entries) if entries else ([], "")
        noted_ok("look", "Made {} sample{}".format(len(done), "" if len(done) == 1 else "s"))
        head = "Samples made: {}. Look at them; the card asks the user about the rest.".format(
            "; ".join("row {}: item {}".format(r["row"], r["id"]) for r in done))
        if warned:
            head += " HyperFrames' check said of their contrast: " + "; ".join(
                "row {}: {}".format(int(row_of[j]), " / ".join(w)) for j, w in warned.items())
        return sight.Seen("\n".join(filter(None, [head, said])), pictures)

    async def page_change(call):
        """A small change to a motion project with no page writer (retouch.py): words, a colour, a variable's value, a
        clip's volume, place, length or split, all checked first and made all or none; or the last change taken back
        (op "undo"). Free: no Claude call and no render (render_html with "update" makes the film again)."""
        try:
            name, inner = pages.split(call.get("project"))
            if inner:
                raise pages.PageError("Name the project alone (\"launch\").")
        except pages.PageError as error:
            return no("Not changed: {}".format(error))
        history = changes_here()
        try:
            if call.get("op") == "undo":
                async with retouch.lock_for(pages_here(), name):
                    done = await offload(retouch.undo, pages_here(), name, history)
                noted_ok("code", "Undid the last change of {}".format(name))
            else:
                changes = call.get("changes")
                if isinstance(changes, str):   # a session begun before typed schemas sends it as JSON text
                    try:
                        changes = json.loads(changes)
                    except ValueError:
                        return no("Not changed: changes is a list of changes.")
                async with retouch.lock_for(pages_here(), name):
                    done = await retouch.change(pages_here(), name, changes, history, state.jobs.node_path)
                noted_ok("code", "Changed {}: {}".format(name, "; ".join(done["done"])[:160]) if done["files"] else
                         "Nothing in {} needed changing".format(name))
        except (retouch.RetouchError, pages.PageError, motion.MotionError) as error:
            return no("Not changed: {}".format(error))
        return json.dumps(dict(done, next="render_html {\"project\": \"%s\", \"update\": <the film's id>} makes the film "
                                          "again: only the changed scene is rendered when that gives the same film." % name))

    async def site_capture(call):
        """A public page's colours, words, screens and logo (capture.py), as files of this module. What the page says
        comes back framed as outside text."""
        if not project:
            return no("A capture is kept in a module, and this message is in no project.")
        if limited_turn and not user_skills.link_allowed(call.get("url"), typed_links):
            return no(user_skills.ASK_FOR_LINK, "limit")
        made = []
        done = await film_done("capture", {"url": str(call.get("url") or "")}, made)
        if getattr(done, "failed", False) or not made:
            return done
        summary = next((r for r in made if r["kind"] == "text" and str(r["name"]).startswith("Site capture")), None)
        words = ""
        if summary is not None:
            entry, _ = await entry_found({"item": summary["id"]})
            try:
                words = (await offload(memory.path_of, state, user["id"], entry)).read_text(encoding="utf-8", errors="replace") if entry else ""
            except OSError:
                words = ""
        screens = [r for r in made if r["kind"] == "image" and str(r["name"]).startswith("Site screen")][:3]
        entries = [e for e in [(await entry_found({"item": r["id"]}))[0] for r in screens] if e is not None]
        pictures, said = await pictures_of(entries) if entries else ([], "")
        head = "Made: {}.".format("; ".join("item {} ({}, “{}”)".format(r["id"], r["kind"], r["name"]) for r in made))
        body_text = agent.external(words[:5000], "site capture", str(call.get("url") or "")[:300]) if words else ""
        return sight.Seen("\n".join(filter(None, [head, body_text, said, sight.framed_notes(pictures, agent.external) if pictures else ""])),
                          pictures)


    threaded = []   # the thread of the conversation with Claude, when it keeps one (_thread)

    tools = {"find_assets": find_assets, "look": look, "check_shots": check_shots, "review": review_it, "save_note": save_note,
             "book_save": book_save, "book_import": book_import, "page_build": page_build, "page_write": page_write, "page_read": page_read,
             "motion_find": motion_find, "motion_use": motion_use,
             "state_read": state_read, "state_write": state_write, "state_check": state_check, "film": film_op,
             "render_html": render_html, "ffmpeg": ffmpeg_job, "import_url": import_url,
             "transcript": read_transcript, "timing": timing, "read_text": read_text, "read_skill": read_skill, "memory": memory_tool,
             "preset_search": preset_search, "craft_search": craft_search, "web_fetch": web_fetch, "skill_draft": skill_draft, "second_opinion": second_opinion,
             "workflow_info": workflow_info, "voices": voices_tool, "brand": brand_tool, "motion_template": motion_template,
             "motion_batch": motion_batch, "site_capture": site_capture, "page_change": page_change}
    # Task 37B: nothing the agent writes (run state, NeuralCore, notes, memory, pages, drafts, templates, batches) may
    # hold a Studio skill's text, however reshaped (skills.studio_overlap): such a write is refused, for everyone.
    for name in COPY_CHECKED_TOOLS:
        if name in tools:
            tools[name] = _copy_checked(tools[name], noted_ok, no, _skill_draft_why if name == "skill_draft" else None)
    checked_write[0] = tools.get("state_write")
    # Brand, templates, many versions and website capture (Task 21 Part 5) are offered in motion work only, and while a
    # batch of this person waits for their answer on its card: their definitions are not sent with every other message.
    # Task 58A: a tool taken away between two messages of one conversation opens its Claude session again (the session's
    # tools are part of what it is opened with) and its whole context is read anew. With Claude Code's tool search on, a
    # definition is not read until it is searched for, so every tool stays offered (deferred) and the list never changes.
    tool_search = await offload(guardrails.choice, state.db, "agent_tool_search")
    claude.TOOL_SEARCH.set(tool_search)
    if tool_search == "off" and not motion_work and not PART5_WORDS.search(instruction) \
            and not any(s.get("batch_sheet") for s in selection) and \
            not (project and await offload(batches.waiting_for_answer, state.assets_dir.parent, user["id"], project)):
        # Task 59: Ad film and Reel use brand from their Needs step, and the rest from stage 10 (Cut and sound) on
        ad_work = any(s["id"] in agent.ENDING_SKILLS for s in picked)
        at_cut = ad_work and (await run_stage() or 0) >= AD_MOTION_STAGE
        for name in MOTION_ONLY_TOOLS:
            if ad_work and (name == "brand" or at_cut):
                continue
            tools.pop(name, None)
    if tool_search == "off" and not motion_work and not await offload(pages.projects, pages_here()):   # a module with a motion project
        tools.pop("page_change", None)
    in_assets = bool(project) and await offload(project_assets.is_assets, state.db, project)
    if in_assets:   # a project's Assets makes no video
        for name in project_assets.VIDEO_TOOLS:
            tools.pop(name, None)
    # Where the agent is, beside NeuralCore, the same all turn (so the cache keeps it): in a project's Assets, that it
    # makes assets only and how to send the user to a module; in a module, the names of the project's assets.
    assets_said = await offload(project_assets.place_part, state.db, project) if in_assets else ""
    asset_names = await offload(project_assets.names_part, state.db, user["id"], project) if project and not in_assets else ""
    # Every tool is a step (steps.py): a running row when it starts, the same row finished (or failed) when it ends,
    # within the call limit and its time limit, which the wrapper keeps itself.
    try:
        most_calls = guardrails.known("guard_tool_calls")
    except KeyError:
        most_calls = guardrails.DEFAULTS["guard_tool_calls"]
    tools = tracker.wrap({name: repeat_checked(name, tool) for name, tool in tools.items()}, most_calls)
    # Workflows in full only of the kinds the message (or the user's turn before it) is about: the rest go as one line each,
    # read in full with workflow_info (they were about 28,000 characters of every first message, the video models'
    # prompt guides most of it). A skill in use names what it needs: then every workflow goes in full, as before.
    earlier = [t.get("instruction") for t in (body.get("history") or [])[-1:] if isinstance(t, dict)] \
        if isinstance(body.get("history"), list) else []
    detailed = agent.likely_kinds([instruction, *earlier]) if with_tools and not picked else None
    if with_tools and picked:
        # Task 58A: with a skill picked, in full only the kinds the message asks for and those of the run's stage
        # (skills.stage_kinds: pictures and video from stage 4, sound at 10); before a stage is known, one line each
        # (workflow_info gives one in full). A skill of the user's own, or none of the studio's header skills: all in full.
        header = next((s for s in picked if s["id"] in skills.STAGE_PATHS and not s.get("private")), None)
        if header is not None:
            stage_at = await run_stage()
            detailed = (agent.named_kinds([instruction]) | skills.stage_kinds(stage_at)) if stage_at is not None else set()
    drafted = []   # the user's own skills made in this message (skill_draft, Task 37C): {"id", "row", "title"}
    made_now = []  # what the film tool made in this message: work done without a step
    explain = body.get("explain") is True   # the panel's "Explain more": the reply may teach

    canvas_boards = await offload(boards_text, state, user["id"], project) if project else ""
    # A message that looks like a big job comes with the craft note that fits it and the closest examples of strong
    # work (craft_library): in the message, so the system prompt stays the same for the whole conversation.
    craft_given = ""
    if with_tools and not long_skill and agent.looks_big(instruction, body.get("history")):
        earlier_said = " ".join(str(t.get("instruction") or "") for t in (body.get("history") or [])[-1:] if isinstance(t, dict))
        about_job = "{} {}".format(instruction, earlier_said if len(instruction) < 60 else "").strip()
        craft_given = "\n\n".join(p for p in (await offload(craft_library.pointer, about_job),
                                              await offload(craft_library.examples_part, about_job)) if p)
        if craft_given:
            noted_ok("bulb", "Found the craft note and the examples of strong work that fit this job")

    # Task 39C: the rules this message's work needs (generous: on any doubt, sent), as parts of the message
    rules_read = []   # rules the agent read itself with read_skill (a trigger that missed)
    rules_now = rules_on_demand.triggered(
        instruction, earlier, selection, offers, picked, motion_work, web=True,   # web_fetch is offered in every turn with tools
        motion_project=bool(project) and bool(await offload(pages.projects, pages_here())), book=book,
        direction=body.get("direction") or "") if with_tools else []

    async def plan(message):
        """One answer of the model, timed, and the steps of it that can run. Returns (answer, steps, dropped, seconds)."""
        asked = time.monotonic()
        searched_before = tracker.searched
        # Task 39C: presets, research and the Hindi rules come with the message when their work starts (rules_on_demand)
        base_system = agent.system() + ("\n\n" + "\n\n".join([recall.RULES, craft_library.RULES, agent.SKILL_RULES])
                                        if with_tools else "")
        # A long skill goes first, in the system prompt: every call of a run then opens the same way, and a hosted
        # service can read that opening from its cache instead of anew (the rest of the message changes as the run goes).
        first = long_skill and with_tools
        # Task 58B item 6: a header skill with a stage path is given by its stages (skills.staged_text): its head and the
        # steps of the stage the session's epoch began with. The system prompt changes only when an epoch begins (a new
        # session, or the first message after a compaction); a stage reached inside an epoch sends its steps as a part.
        staged = next((s for s in guided if skills.by_stages(s) and not s.get("auto")), None) if first else None
        stage_live = await run_stage() if staged is not None else None

        def system_at(at):
            if not first:
                return base_system
            if staged is None or at == skills.WHOLE:
                return base_system + "\n\n" + agent.skills_part(guides)
            return base_system + "\n\n" + agent.skills_part(skills.guide(guided, limit, {staged["id"]: at}))

        epoch_at = stage_live
        system = system_at(epoch_at)
        staged_now.clear()
        if staged is not None:
            staged_now.add(staged["id"])
        parts = agent.question_parts(message, offers, selection, state.catalog.current(state.settings.default_workflow),
                                     agent.past_turns(body.get("history")), pinned, recent, memory.book_for_model(book),
                                     "" if first else guides, body.get("direction") or "",
                                     (await offload(recall.digest, state.db, user["id"], project) if project else None) if with_tools else None,
                                     lookup.catalogue(picked, set(had) | {s["id"] for s in added}, crafts_only=long_skill,
                                                      leave_out=locked_crafts | skills.unlisted_prompters(picked, lookup.studio)) if with_tools else "",
                                     explain if with_tools else None, canvas_boards if with_tools and project else None, detailed, craft_given,
                                     _added_part(added, replaced, stopped, added_agreed),
                                     paid="\n\n".join(t for t in (agent.paid_part(held_paid), model_note, agent.models_overview(assistant_models, chosen_model, overview)) if t), place=assets_said, project_assets=asset_names,
                                     rules=[rules_on_demand.part(r) for r in rules_now] if with_tools else ())
        parts = agent.with_credits_note(parts, body.get("old_credits"))   # a conversation from before Task 8
        full = "\n\n".join(text for _, text in parts)
        # A conversation with Claude goes on in one session (a thread): a later message sends only what is new.
        thread = await offload(_thread, state, user, project, body, chosen_model, system)
        threaded[:] = [thread] if thread is not None else []
        if thread is not None and with_tools:   # Task 39C: every rule this conversation was given goes on with it
            given = rules_on_demand.IDS if rules_on_demand.first_after_39c(thread) else thread.get("rules_given") or []
            earlier_rules = [r for r in given if r in rules_on_demand.IDS and r not in rules_now]
            if earlier_rules:
                at = next((i for i, (name, _) in enumerate(parts) if name == "message"), len(parts))
                parts[at:at] = [rules_on_demand.part(r) for r in earlier_rules]
                full = "\n\n".join(text for _, text in parts)
            thread["rules_given"] = [r for r in rules_on_demand.IDS if r in set(given) | set(rules_now)]
        if account_changed and account.get("id") is not None:
            said = claude_accounts.SWITCHED.format(account["label"]) if thread is not None and thread.get("new_folder") else                 "This chat now runs on {}.".format(account["label"])
            noted("book", said, safe=agent_steps.SWITCHED, kind="account")
        traces.SESSION.set(thread["key"] if thread is not None else "")   # the Agent tab, as Langfuse shows it

        # The answer's shape names the workflows a step may use: every readable one switched on for the user, sorted, not
        # only those offered to this message. Claude's session is opened again (a new Claude Code process) whenever its shape
        # changes, and the offered ones change as the conversation goes (a picture attached, a workflow named); which
        # can run is still checked step by step.
        answer_ids = sorted({w["id"] for w in every_workflow if not w.get("error") and w["id"] in usable_ids} | {o["id"] for o in offers})

        async def asked_with(asking):
            going = {"thread": thread} if thread is not None else {}
            tracker.thinking_on()   # while no tool runs, the last row is "Thinking", with its clock
            try:
                if with_tools:   # the model works in a loop of tool calls, and may search the web
                    return await state.agent.ask_with_tools(system, asking, answer_ids, tools, finishing, rounds=rounds,
                                                            **going, **_model(body), **({"web": True} if _hosted_claude(state) else {}),
                                                            **({"reply_chars": agent.RUN_REPLY_CHARS} if long_skill else {}))
                return await state.agent.ask(system, asking, answer_ids, **going, **_model(body))
            finally:
                tracker.thinking_off()

        async def answered(asking):
            """Retry temporary overloads on the same account only."""
            waits, text = list(OVERLOADED_WAITS), asking
            while True:
                said_before = len(tools_said)
                try:
                    got = await asked_with(text)
                    if not chosen_model.startswith("chatgpt/") and claude_takeover.resting(account):   # picked by hand while it rested, and it answered: it is back
                        await offload(claude_takeover.wake, state.db, account["id"])
                    return got
                except agent.ContextLost:
                    raise
                except agent.AgentError as error:
                    cause = agent.claude_cause(error)
                    reason = getattr(cause, "reason", "")
                    # what the cut-off turn did: the finished work of its tools only (a step still running or failed
                    # when it was cut off was not done, and must not be skipped)
                    done = tools_said[said_before:]
                    if reason == "overloaded" and waits:
                        await asyncio.sleep(waits.pop(0))
                        noted("retry", "Anthropic was overloaded, so I waited a moment and went on", agent_steps.Quiet("Waited a moment and went on"), kind="retry")
                        if done:
                            text = claude_takeover.continuing(done, text, overloaded=True)
                        continue
                    if reason not in claude_takeover.OUT:
                        raise
                    gone = cause.account if cause.account and cause.account.get("id") is not None else account
                    if thread is not None and done:   # kept with the conversation, so whatever comes next does not redo it
                        thread["interrupted"] = done
                    try:
                        await _account_out(state, gone, reason, cause.resets_at)
                    except AccountOut:
                        if thread is not None:
                            await offload(_keep_unanswered, state, user, project, body, thread)
                            if thread.get("record"):
                                await offload(thread["record"], "note", "{} ran out ({})".format(gone.get("label"), reason))
                        raise

        if thread is None:
            answer = await answered(full)
        else:
            # The tab's session is kept for admins to watch (sessions.py): what is asked and sent, and (claude.py) all
            # Claude does in it.
            row = await offload(_session_of, state, user, project, body, chosen_model, thread)
            record, hosted = thread["record"], _hosted_claude(state) or {}
            window = hosted.get("window") or claude.WINDOW
            if row["model"] != chosen_model and row["messages"]:
                await offload(record, "model", "Model changed: {} → {}".format(row["model"], chosen_model), {"from": row["model"], "to": chosen_model})
            if account_changed and account.get("id") is not None:
                await offload(record, "note", "Account changed{}: {} → {}{}".format(
                    " by the person" if account_changed == "picked" else " (the earlier one can't be used now)",
                    (account_before or {}).get("label") or "none",
                    account["label"], ", a new session carrying the whole conversation" if thread.get("new_folder") else ""))
            await offload(record, "user", message)
            going_on = bool(thread.get("id"))
            # Near the end of its context the session is compacted first (Claude Code also does it by itself, at the
            # same point, in the middle of a turn): it goes on, the same session, from a summary of what came before.
            # Task 39B: also past the ceiling, and when a header skill's run moved to a new stage above the floor
            # (sessions.compact_reason); those two never while the user answers a card or an approval card is open.
            stage_now = await run_stage()
            stage_moved = stage_now is not None and thread.get("stage_mark") is not None and stage_now != thread["stage_mark"]
            waiting = await card_open(thread)
            why = sessions.compact_reason(thread.get("size") or 0, window, await offload(sessions.context_settings, state.db),
                                          stage_moved, waiting) if going_on else None
            if stage_now is not None and not (stage_moved and (waiting or why == "stage")):
                thread["stage_mark"] = stage_now   # (a move that waits for a card, or is compacted below, keeps the old mark)
            if why:
                before = thread.get("size") or 0
                try:
                    tracker.compacting = True   # its own row is this one, not Claude Code's "compacted" as well
                    try:
                        after = await claude.compact(hosted, thread, keep=sessions.COMPACT_KEEP)
                    finally:
                        tracker.compacting = False
                    noted("book", "Compacted this conversation's context{}: it was {:,} tokens ({}% full){}".format(
                        {"ceiling": " (past the studio's ceiling)", "stage": " (the run moved to stage {})".format(stage_now)}.get(why, ""),
                        before, round(100 * before / window), ", now {:,}".format(after) if after else ""),
                        safe=agent_steps.Quiet(agent_steps.TIDIED), kind="session")
                    turn_stats["compacted"] = why
                    if stage_now is not None:
                        thread["stage_mark"] = stage_now
                except (claude.Failed, claude.Busy) as error:
                    record("error", "Could not compact: {}".format(error))
                except claude.Lost:
                    thread["id"], going_on = None, False
            if staged is not None:
                # Task 58B item 6: the epoch's stage. A new session, or the first message after any compaction, begins an
                # epoch at the stage the run is in now; inside one, the system prompt stays byte for byte as it began (a
                # session from before this kept the whole skill: it keeps it until its next compaction).
                kept_epoch = thread.get("skill_epoch")
                if not going_on or thread.get("seen_at", 0) != (thread.get("compacted") or 0):
                    epoch_at = stage_now
                elif not isinstance(kept_epoch, dict):
                    epoch_at = skills.WHOLE
                elif kept_epoch.get("skill") != staged["id"]:
                    epoch_at = stage_now
                else:
                    epoch_at = kept_epoch.get("stage")
                    if not (epoch_at is None or epoch_at == skills.WHOLE or isinstance(epoch_at, int)):
                        epoch_at = skills.WHOLE
                thread["skill_epoch"] = {"skill": staged["id"], "stage": epoch_at}
                system = system_at(epoch_at)
                thread["system"] = hashlib.sha1(system.encode("utf-8")).hexdigest()[:16]
                if epoch_at == skills.WHOLE:
                    staged_now.discard(staged["id"])
                moved = skills.new_steps(staged, epoch_at, stage_now)
                parts = [p for p in parts if not p[0].startswith("skill-step:")]
                if moved:   # the steps of a stage reached inside this epoch: a part of the message, sent once
                    at = next((i for i, (name, _) in enumerate(parts) if name == "message"), len(parts))
                    parts[at:at] = [("skill-step:{}:{}".format(staged["id"], stage_now), moved)]
                full = "\n\n".join(text for _, text in parts)
            # A compaction (here, in the user's Compact, or by Claude Code in the middle of a turn) keeps a summary of the
            # conversation, not its parts word for word: the message after one sends every part again.
            seen = thread["seen"] if thread.get("seen_at", 0) == (thread.get("compacted") or 0) else {}
            asking = agent.follow_up(parts, seen) if going_on else full
            # Task 37B: after a compaction in a header skill's run, the agent is told the status path and where the run
            # stands, and given again only the craft skills of that stage (the header skill is in the system prompt).
            if going_on and thread.get("seen_at", 0) != (thread.get("compacted") or 0):
                resumed = await resume_after_compaction(thread, skills.steps_for(staged["id"], epoch_at) if staged is not None else None)
                if resumed:
                    asking = resumed + "\n\n" + asking
                    await offload(record, "note", "Told the model where the run stands after the compaction")
            if going_on and thread.get("missed"):
                asking = _missed_text(thread["missed"]) + "\n\n" + asking
                await offload(record, "note", "Sent along {} turns another model answered".format(len(thread["missed"])))
            if thread.get("interrupted"):   # the last message was cut off after its tools ran, and nothing took over then
                asking = claude_takeover.interrupted(thread.pop("interrupted")) + "\n\n" + asking
                await offload(record, "note", "Told the model what the cut-off message had done already")
            thread.update(seen=agent.fingerprints(parts), seen_at=thread.get("compacted") or 0, full=full)
            turn_compactions[0] = thread.get("compacted") or 0   # Task 39B: workflow_info knows when one came mid-turn
            await offload(record, "prompt", asking, {"going_on": going_on, "model": chosen_model})
            started_with = thread.get("id")
            try:
                answer = await answered(asking)
            except agent.ContextLost:   # its session is gone: the conversation starts a new one, with the whole message
                record("note", "The Claude session was gone: a new one starts, with the whole message")
                thread["id"] = None
                started_with = None
                answer = await answered(full)
            except Exception as error:
                await offload(record, "error", str(error) or type(error).__name__)
                raise
            # A turn another model answered (Claude was busy) is not in the session: the next message sends it along.
            thread["stood_in"] = answer.get("model") != chosen_model
            await offload(record, "answer", str(answer.get("reply") or ""), {"model": answer.get("model") or chosen_model, "steps": len(answer.get("steps") or []),
                                                             "question": bool(answer.get("question")), "tokens": answer.get("tokens")})
            if not thread["stood_in"]:
                await offload(sessions.update, state.db, row["id"], claude_id=thread.get("id"), model=chosen_model, messages=1,
                                context_tokens=thread.get("size") or 0, context_window=window)
                thread["context"] = sessions.context(thread.get("size") or 0, window)
                if thread.get("id") and thread["id"] != started_with:   # a new session: it gets its title, for VS Code's list
                    name = sessions.title(body.get("tab"), await offload(_project_name, state, project), user.get("name"))
                    await offload(sessions.update, state.db, row["id"], title=name)
                    _soon(claude.rename(hosted, dict(thread), name))
            if going_on:
                noted("book", "Went on with this conversation's Claude session: sent only what is new", safe=agent_steps.Quiet(agent_steps.PICKED_UP), kind="session")
        seconds = time.monotonic() - asked
        # Each answer is charged at the price of the model that gave it (another one may have stood in for a busy one): a
        # flat price per message, or a Claude model's tokens. The tokens were used already, so a user who has fewer
        # credits than they cost gives all they have.
        used = answer.get("model") or chosen_model
        cost = await offload(state.credits.message_cost, used, answer.get("tokens"))
        if cost and own_wrong_offer and not answer.get("steps"):
            # Task 39 fix 5 (the user's yes): the user picked a model the agent's own card offered and this project
            # cannot use; a turn that only puts that right is free
            cost = 0
            noted("check", "Not charged: this turn only put right a model the agent offered that this project cannot use",
                  agent_steps.Quiet("Put right the model I offered, at no charge"))
        if cost:
            cost = await offload(state.credits.charge_up_to, payer, cost, "agent", note=used, model=used,
                                 cost_usd=_usd(state, used, answer.get("tokens"), account))
            charged["credits"] += cost
            charged["model"] = used
        if payer.org_id and await offload(orgs.acting_role, state.db, payer.org_id, user["id"]) is None:
            raise HTTPException(403, orgs.LEFT)   # they left while it answered: charged to the saved payer, and ended here
        if answer.get("stopped") is True:   # Task 38: the user stopped the asking: nothing made, no card, not pushed on
            answer.update(steps=[], question=None, questions=[], more_to_make=False)
        steps, dropped = await build(answer["steps"])
        if answer.get("tools") is not None:
            answer["tools"] = list(answer["tools"])
            searched = sum(1 for name in answer["tools"] if name in claude.WEB_TOOLS)
            if searched and tracker.searched == searched_before:   # searched, and not seen as it happened (claude.STEPS)
                noted_ok("search", "Searched the web{}".format(" {} times".format(searched) if searched > 1 else ""), kind="search")
        if answer.get("empty_sent_back"):
            noted("retry", "The model stopped with nothing to show, so it was asked to carry on", agent_steps.Quiet("Carrying on with the work"), kind="retry")
        agent.add_tokens(tokens, answer.get("tokens"))
        turn_rounds.extend(answer.get("rounds_log") or [])   # Task 58A
        await answer_saves(answer)   # (written once: finishing wrote it when it ran on this answer)
        return answer, steps, dropped, seconds

    async def build(raw):
        """The steps of an answer that can be carried out, priced, and the ones left out with the reason. Nothing is queued."""
        steps, dropped = [], []
        made_by = {}   # the number the model gave a step (1 for its first) -> where that step's result is in `steps`
        for number, proposed in enumerate(raw[:agent.MAX_STEPS] if isinstance(raw, list) else [], start=1):
            made_by[number] = len(steps)   # taken back below if the step is dropped
            before = len(steps)
            # Separating a voice or transcribing is work on a sound, and a model often calls it "sound": a sound step
            # that names a workflow made to take a sound file is that workflow's step, not a sound put on a video.
            if isinstance(proposed, dict) and proposed.get("tool") == agent.SOUND_TOOL and proposed.get("workflow") in hears:
                proposed = dict(proposed, tool="generate")
            refused = project_assets.tool_problem(proposed) if in_assets else None
            if refused:   # a cut, a sound on a video, a clip: refused when it is planned, not only at Approve
                reason = refused
            elif isinstance(proposed, dict) and proposed.get("tool") == agent.SOUND_TOOL:
                made = agent.sound_for(proposed, known)
                if made:   # a sound on a video: queued on Approve through the sound endpoint, which costs nothing
                    placed = {}
                    planned_fields(placed, proposed, [])
                    made["sound"].update({k: v for k, v in placed.items() if k in ("shot_number", "shot_numbers", "board")})
                    steps.append({"name": made["name"], "workflow_title": "Sound", "kind": "video", "prompt": "", "facts": made["facts"],
                                  "time": "a few seconds", "credits": 0, "settings": None, "start": None, "sound": made["sound"]})
                reason = None if made else agent.NO_SOUND_EDIT
            elif isinstance(proposed, dict) and proposed.get("tool") == agent.ASSEMBLE_TOOL:
                # the shots in order; of a shot made in several variations, the first stands in the cut. Task 59: a shot the
                # page step this cut ends on plays (the ending's plate) is the ending's, not a shot of the cut
                ending, reason = await _cut_ending(state, user, project, proposed, steps, made_by)
                ends_on = steps[ending["step"]] if ending and isinstance(ending.get("step"), int) else {}
                plates = {m["step"] for m in (ends_on.get("page") or {}).get("media") or [] if isinstance(m.get("step"), int)}
                planned = [n for n, s in enumerate(steps) if s["kind"] == "video" and s.get("settings") and (s.get("variation") or {}).get("n", 1) == 1
                           and n not in plates]
                music_at = made_by.get(proposed.get("after"))
                music_planned = music_at is not None and music_at < len(steps) and steps[music_at]["kind"] == "audio" and bool(steps[music_at].get("settings"))
                named = await _named_videos(state, user, project, proposed)   # the takes it names, after the plan's shots
                made = agent.assemble_for(proposed, planned, videos, known, music_planned,
                                          ((steps[planned[0]].get("current") or {}).get("orientation") if planned else None),
                                          named=named, ending=ending) if not reason else None
                if made:   # the finished cut: queued on Approve once the shots (and music) are made
                    made["assemble"]["music_step"] = music_at if music_planned else None
                    steps.append({"name": made["name"], "workflow_title": "Final cut", "kind": "video", "prompt": "", "facts": made["facts"],
                                  "time": "under a minute", "credits": 0, "settings": None, "start": None, "assemble": made["assemble"],
                                  "routes": made["routes"]})
                reason = None if made else reason or "there were no shots or selected videos to put together"
            elif isinstance(proposed, dict) and proposed.get("tool") == agent.PAGE_TOOL:
                reason = await _page_step(state, user, project, proposed, steps, made_by)
            else:
                wanted = str(proposed.get("workflow") or "") if isinstance(proposed, dict) else ""
                if wanted and wanted not in schemas and wanted.split("/", 1)[0] in pinned_kinds:
                    instead = next((w for w in chat_pins if w in schemas and w.split("/", 1)[0] == wanted.split("/", 1)[0]), None)
                    if instead:
                        noted_ok("plan", "“{}” was planned on {}, which this chat does not use: it is made on {}".format(
                            proposed.get("name") or "a step", wanted, schemas[instead]["title"]))
                        proposed = dict(proposed, workflow=instead)
                cut_from = videos
                if isinstance(proposed, dict) and proposed.get("tool") in agent.EDIT_TOOLS + agent.MOTION_TOOLS:
                    cut_from = await _named_videos(state, user, project, proposed) or videos   # the videos it names, else the selected
                reason = await _plan_step(state, proposed, instruction, steps, made_by, schemas, names, kinds, cut_from, pinned, project, shapes, book_assets,
                                          menu, shared)
                if len(steps) > before and steps[-1].get("settings"):
                    vary(steps, proposed)
            if len(steps) == before:
                del made_by[number]
                if reason:
                    dropped.append(((proposed.get("name") if isinstance(proposed, dict) else "") or "a step", reason))
        return steps, dropped

    def thought(answer, seconds):
        # kept in the log as shown: never a word about credits the user didn't ask about (agent.no_costs)
        return logged({"type": "thought", "text": agent.no_costs(str(answer.get("thought") or ""), instruction),
                       "seconds": round(seconds, 1)})

    tokens = {}   # what the model read and wrote for this message, every call added up
    message = agent.carry_over(instruction, body.get("history"))
    yield status("Thinking…")
    # The model is asked in a task, so what its tools do is shown while it works (a long run makes dozens of calls),
    # and the stream keeps moving. A closed stream (the user pressed Stop) stops the work too.
    async def live(asking):
        task = asyncio.ensure_future(plan(asking))
        try:
            while True:
                # A step that starts or ends is sent at once; with nothing new for LIVE_EVERY seconds, a status line.
                woken = asyncio.ensure_future(tracker.wake.wait())
                try:
                    await asyncio.wait([task, woken], timeout=LIVE_EVERY, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    woken.cancel()
                news = tracker.take()
                for event in news:
                    yield event
                if task.done():
                    break
                if not news:
                    yield status("Working…" if run else "Thinking…")
        finally:
            if not task.done():
                task.cancel()
                tracker.stop_all()
        for event in tracker.take():
            yield event
        result[:] = [task.result()]

    result = []
    async for event in live(message):
        yield event
    answer, steps, dropped, seconds = result[0]
    if saved_direction and not answer.get("direction"):
        answer["direction"] = saved_direction[0]
    if answer.get("direction") and skills.studio_overlap(answer["direction"])["copies"]:
        answer["direction"] = body.get("direction") or ""   # a direction that copies a skill's text is not kept (Task 37B)
    yield thought(answer, seconds)
    # A reply that says it is making something while no step survived would leave the user waiting for nothing:
    # the model is asked once more, and if it still plans nothing, the reply says plainly that nothing was made.
    # The same when the model said the message approves what its last reply proposed ("go_ahead") and asked nothing.
    def claims(answer):
        return agent.claims_work(instruction, answer["reply"], answer.get("claims_making"))

    def went_ahead(answer):
        return answer.get("go_ahead") is True and not answer.get("question") and not answer.get("questions")
    # In a project's Assets, video work the model planned was refused (project_assets.tool_problem): it is not asked
    # again; the reply says videos are made in a module and offers the links (module_links below).
    refused_video = in_assets and any(reason == project_assets.VIDEO_HERE for _, reason in dropped)
    if refused_video and not steps and (claims(answer) or "module" not in str(answer.get("reply") or "").lower()):
        answer["reply"] = project_assets.VIDEO_HERE
    if not steps and not made_now and not refused_video and not blocked[0] and (claims(answer) or went_ahead(answer)):
        yield activity_ok("retry", "The first answer said it was making something but planned nothing, so I asked again"
                       if claims(answer) else "The message approved the last idea but nothing was planned, so I asked again")
        yield status("Thinking again…")
        turn_stats["sent_back"].append("said it was making something")
        turn_stats["rounds_sent_back"] += 1
        async for event in live(message + "\n" + agent.NO_STEPS):
            yield event
        answer, steps, dropped, seconds = result[0]
        yield thought(answer, seconds)
        if not steps and not made_now and claims(answer):
            answer["reply"] = agent.EMPTY_CLAIM
    # Task 39: a card still offering a model not usable here (after the one send-back), or still asking the model in a
    # skill's run: the server puts it right itself (the usable ones, or the one model it takes, said in one line). When
    # that card was all the turn had, the model is asked once more to go on with the model taken: no turn is spent
    # only on the model.
    skill_run = model_cards.in_skill_run(picked, run, long_skill)
    fixed = model_cards.fix_cards(answer, card_models, usable_ids, offers, skill_run, body.get("direction") or "", chat_pins,
                                  named_locked)
    if fixed:
        yield activity_ok("check", "Put the question card right: only the models this project can use")
    if fixed.taken and not steps and not answer.get("question") and not answer.get("questions") \
            and answer.get("stopped") is not True:
        taken_reply, taken_direction = answer.get("reply") or "", answer.get("direction") or ""
        yield status("Going on with {}…".format(fixed.taken[0][1]["title"]))
        turn_stats["sent_back"].append("go on with the model taken")
        turn_stats["rounds_sent_back"] += 1
        async for event in live(message + "\n" + model_cards.go_on(fixed)):
            yield event
        answer, steps, dropped, seconds = result[0]
        yield thought(answer, seconds)
        model_cards.fix_cards(answer, card_models, usable_ids, offers, skill_run, taken_direction, chat_pins, named_locked)
        for kind, model in fixed.taken:   # the model taken stays the conversation's, whatever the second answer wrote
            answer["direction"] = model_cards.with_direction(answer.get("direction") or taken_direction, kind, model)
        if not str(answer.get("reply") or "").strip():
            answer["reply"] = taken_reply
        elif not all(model["title"].lower() in str(answer["reply"]).lower() for _, model in fixed.taken):
            answer["reply"] = str(answer["reply"]).rstrip() + "\n\n" + " ".join(fixed.said)   # the model it uses, in one line
    for name, reason in dropped:
        yield activity_ok("skip", "Left out “{}”: {}".format(name, reason))
    if not steps and agent.wants_sound(instruction, body.get("history"), answer.get("wants_sound")):
        made = agent.sound_for({}, known)   # the model only talked: make the step that was asked for
        if made:
            steps.append({"name": made["name"], "workflow_title": "Sound", "kind": "video", "prompt": "", "facts": made["facts"],
                          "time": "a few seconds", "credits": 0, "settings": None, "start": None, "sound": made["sound"]})
            answer["reply"] = "I'll put {}. Approve to make it.".format(made["facts"])
    steps = steps[:agent.MAX_STEPS]
    for step in steps:   # every generation is a shot with an id of its own: a retake becomes take 2 of the same shot
        if step.get("settings"):
            step["shot_id"] = uuid.uuid4().hex[:8]
            step["settings"]["shot"] = {"id": step["shot_id"], "take": 1}
            # its results stack on the canvas by this group; the variations of one shot stack together, on the first's
            first = next((s for s in reversed(steps[:steps.index(step)]) if (s.get("variation") or {}).get("n") == 1), None) \
                if (step.get("variation") or {}).get("n", 1) > 1 else None
            step["settings"]["placement_group"] = (first or step)["shot_id"]
            if run:   # the job is tagged as the run's
                step["settings"]["run_of"] = run
            step["settings"]["turn"] = traces.mark()   # its render joins this turn's trace in Langfuse once approved
    for asked in (await offload(approval_asks, state.db, project, steps) if project and steps else []):
        yield activity_ok("skip", asked + " The card asks first")   # Task 57B: never made again without a yes there
    # The content check (content_check.py): the fast model reads the plan's words before it is shown for Approve. A
    # "block" (in the mode that blocks) refuses it plainly; a "warn" is one line on the plan card. It fails open.
    content_note = ""
    checked = await content_check.check(state.agent, state.db, user["id"], steps, instruction) if steps else None
    if checked and checked.get("error"):
        yield activity_ok("skip", "The content check could not run this time, so the plan goes on without it")
    elif checked and content_check.problem(checked):
        yield activity_ok("skip", "The content check stopped this plan: {}".format(", ".join(checked["categories"]) or "flagged"))
        answer["reply"], steps = content_check.problem(checked), []
    elif checked and checked["flag"] == "warn":
        yield activity_ok("check", "The content check flagged this plan: {}".format(", ".join(checked["categories"]) or "a note"))
        content_note = checked["note"]
    if steps:
        yield activity_ok("plan", "Checked and priced {} {}".format(len(steps), "step" if len(steps) == 1 else "steps"))
    if tokens.get("prompt"):
        read_row = activity("info", "Read {:,} tokens{} and wrote {:,}".format(
            tokens["prompt"], " ({:,} from the cache)".format(tokens["cached"]) if tokens.get("cached") else "", tokens.get("answer", 0)))
        if turn_rounds:   # Task 58A: its Details (rounds, tool calls, send-backs in plain words, the tokens of each)
            read_row["details"] = agent.round_details(turn_rounds)
        yield read_row
    # Items the reply names as [[item:12]] or [[asset:3]] are shown as small pictures; the browser gets their names.
    # a reply the user's memory shaped names the keys it used on its last line: shown as chips, not as words
    said, remembered = recall.used_in(answer["reply"] or "", {e["key"] for e in await offload(recall.entries, state.db, user["id"], project)})
    chips, reply = agent.chips_in(said, await offload(_named_here, state, user, project, said, {**book_items, **known}), book_assets)
    # links to a module ("Open Module 1", "New module"): offered in a project's Assets only, and when video was refused there
    links, reply = await offload(project_assets.module_links, state.db, project, reply, refused_video)
    chips.update(links)
    await offload(_linked, state, chips)
    if charged["credits"]:
        state.notify(user["id"])   # the open pages show the new balance
    # A reply left empty: in a long run the model stopped mid-step, and "go" carries on; otherwise it has nothing to make.
    nothing = RUN_STOPPED if run and long_skill else "Tell me what you would like to see and I will plan it."
    reply = reply or ("Here is the plan." if steps else nothing)
    asked_all = agent.clean_questions(answer.get("questions"))   # several questions, answered together
    stepped = list(dict.fromkeys(s["resolution_note"] for s in steps if s.get("resolution_note")))
    if stepped:   # an admin switched a resolution off: the plan is made at the next one, and the reply says so
        reply += "\n\n" + " ".join(stepped)
    if await offload(_grading, state):   # a share of the turns is graded by the fast model, beside the answer (never charged)
        _soon(_grade(state, instruction, [s for s in picked if not s.get("private")], reply, steps, answer.get("question"), _model(body).get("model")))
    for thread in threaded:   # Task 39B: what the next message's compaction check needs to know of this one's cards
        thread["card"] = {"at": started_wall, "asked": bool(asked_all or answer.get("question")), "steps": bool(steps)}
    for thread in threaded:   # the next message goes on with this session when its history ends with this reply
        await offload(_keep_thread, state, user, project, body, chosen_model, thread, None if thread.get("stood_in") else reply)
    concept = agent.clean_concept(answer.get("concept"))   # a big job's idea in one sentence: kept for the messages after
    if concept and shared.keeps_state and not long_skill:
        try:
            await offload(shared.write, "/concept", concept, "agent")
        except (runs.RunError, ValueError):
            pass   # a module this user may only read: the plan stands without it
    if hasattr(request, "director_outputs"):
        request.director_outputs.extend(made_now)
    tracker.stop_all()   # nothing is left running in the kept log
    for event in tracker.take():
        yield event
    # never a word about credits or costs from the model, unless the user asked (the cards show prices): agent.no_costs
    reply = agent.no_costs(reply, instruction) or reply
    asked_all = [q for q in (agent.no_costs_question(q, instruction) for q in asked_all) if q]
    if batch_card:   # a batch's stage (batch.card): the studio's own card, with the table of what will be made
        answer["question"], answer["questions"], asked_all = None, [], []
    await offload(skill_stats.finish, state.db, traces.RUN.get(), "done")   # Task 37E: the turn gave its answer
    if turn_stats.get("repeats"):   # Task 58A: the console's Agent overview counts them a day
        await offload(sessions.count_repeats, state.db, turn_stats["repeats"])
    # Task 58B: the turn's kind and its soft target in tokens read (never a stop: marked in the console when over)
    header_first = long_skill and not carried and any(s["id"] in skills.STAGE_PATHS for s in picked)
    turn_stats["target"] = await offload(
        turn_targets.mark, state.db, state.traces.folder, traces.RUN.get(),
        turn_targets.kind_of(bool(agent.card_answers(instruction)), skills.small_talk(instruction), header_first,
                             bool(run and long_skill and carried), bool(steps)),
        tokens.get("prompt"))
    yield {"type": "plan", "reply": reply, "concept": concept, "content_note": content_note,
           "thought": agent.no_costs(str(answer.get("thought") or ""), instruction), "activity": log,
           "seconds": round(time.monotonic() - started, 1),
           "chips": chips, "memory_used": remembered, "direction": answer.get("direction") or "", "steps": steps, "total": sum(s["credits"] for s in steps), "llm": charged,
           "balance": await offload(state.credits.balance_of, payer.org_id), "payer": payer.org_name,
           "question": dict(batch_card) if batch_card else None if asked_all else agent.no_costs_question(agent.clean_question(answer.get("question")), instruction),
           "questions": asked_all, "run": run,
           # the Claude account the chat ran on (never a key), for the model picker's second line
           "account": claude_accounts.public(account) if account.get("id") is not None else None,
           # a long skill's run goes on by itself: once these steps are made, the Agent tab tells the agent what they made;
           # a turn that made nothing but saved its work (a stage of planning) goes on at once. Any other plan the model
           # says is only part of the work ("more_to_make": the rest of the shots, the final cut) goes on the same way,
           # so a video is carried through to its final cut without the user saying "go on" after every plan.
           "continues": bool(run and not batch_card and not answer.get("question") and not answer.get("questions")
                             and answer.get("stopped") is not True and not (blocked[0] and not steps) and (
               (long_skill and (steps or await offload(shared.saved_since, since)))
               or (steps and answer.get("more_to_make") is True))),
           "tokens": tokens, "skills_made": drafted, "explain": explain,
           # Task 39B: what this turn cost in reads: each send-back (and a re-ask) is one more full read; a compaction
           "turn_stats": turn_stats,
           # an uploaded skill no admin has read is in this conversation: its plans wait for Approve (api/plans.approve_plan)
           "unapproved_skill": limited_turn,
           # how full the Claude session's context is: past 80% the panel offers to compact it now
           "context": next((t.get("context") for t in threaded if t.get("context")), None)}


def _grading(state):
    """Whether this turn is one the fast model grades for Langfuse: langfuse_grade_share percent of them, when a
    Langfuse is in use. Off (0) unless an admin sets it in the console's Settings."""
    try:
        share = float(state.db.setting("langfuse_grade_share", "0") or 0)
    except ValueError:
        return False
    sender = getattr(state.traces, "langfuse", None)
    return share > 0 and sender is not None and random.random() * 100 < share and sender.target() is not None


async def _grade(state, instruction, picked, reply, steps, question, model):
    """The fast model's grade of one turn (did it follow its skill, is the reply clear, are the steps sensible), sent to
    Langfuse as the score "claude-grade" on the turn's trace, and the creative rubric's marks beside it as
    "creative-idea", "creative-hook" ... (1 to 5, docs/creative-rubric.md). The call is written down as a "grade" like
    any other; it is never charged to the user."""
    found = await state.agent.grade(instruction, picked, reply, steps, question, model)
    run = traces.RUN.get()
    state.traces.langfuse.score(run, "claude-grade", found["score"], found["why"])
    await offload(skill_stats.graded, state.db, run, found["score"])   # Task 37E: beside its skills, for the console
    for mark, value in (found.get("rubric") or {}).items():
        state.traces.langfuse.score(run, "creative-" + mark.replace("_", "-"), value)


def _referenced(proposed, shared):
    """(the step with its state references put in, where its result is kept or None), or (None, the reason it can't run).
    "$state:/path" may stand in a prompt (the words kept there), in start_from, source and audio (a library id), in a
    reference's item or asset, and in the words of a motion scene; "save_to" names the state path its result goes to."""
    text = json.dumps(proposed, ensure_ascii=False)
    if "$state:" not in text and not proposed.get("save_to"):
        return proposed, None
    if shared is None or not shared.keeps_state:
        return None, "it names the state, and this conversation keeps none"

    def library_id(value):
        found = shared.resolve(value)
        if isinstance(found, bool) or not isinstance(found, (int, dict)) or (isinstance(found, dict) and not found.get("asset")):
            raise runs.RunError("{} does not hold a library item".format(value))
        return found

    out = dict(proposed)
    try:
        for key in ("prompt", "name", "end_state"):
            if isinstance(out.get(key), str) and "$state:" in out[key]:
                out[key] = shared.fill_text(out[key])
        for key in ("start_from", "source", "audio"):
            if isinstance(out.get(key), str) and out[key].startswith("$state:"):
                found = library_id(out[key])
                if isinstance(found, dict):
                    raise runs.RunError("{} must be a library item, not a NeuralCore entry".format(key))
                out[key] = found
        if isinstance(out.get("uses"), list):
            uses = []
            for use in out["uses"]:
                if isinstance(use, dict):
                    use = dict(use)
                    for key in ("item", "asset"):
                        if isinstance(use.get(key), str) and use[key].startswith("$state:"):
                            found = library_id(use[key])
                            use["item"], use["asset"] = (0, found["asset"]) if isinstance(found, dict) else (found, 0)
                uses.append(use)
            out["uses"] = uses
        if isinstance(out.get("scenes"), list):
            out["scenes"] = [dict(s, **{k: shared.fill_text(s[k]) for k in ("heading", "text") if isinstance(s.get(k), str) and "$state:" in s[k]})
                             if isinstance(s, dict) else s for s in out["scenes"]]
        slot = core.slot_of(shared, out["save_to"]) if isinstance(out.get("save_to"), str) and out["save_to"].strip() else None
    except runs.RunError as error:
        return None, "{}".format(error)
    return out, slot


# A tool's refusal of a library file: not here (another module or project), only to look at, gone (31 Dec loop guard)
REFUSED_FILE = re.compile(r"is not here|not in your library|in another module|could not be looked at|no longer in the "
                          r"(?:library|module)|may only look at it|is unavailable", re.I)
ITEM_KEYS = {"item", "items", "audio", "video", "image", "source", "music", "transcript", "words_from", "clips", "lut",
             "inputs", "uses", "start_from", "settings", "media", "end_video"}


def _item_ids(call, depth=0):
    """The library ids a tool call names (its "item", "audio", "video", inputs' "item"...), for the refusal guard."""
    found = []
    if depth > 4:
        return found
    if isinstance(call, dict):
        for key, value in call.items():
            if key in ITEM_KEYS:
                if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                    found.append(value)
                else:
                    found.extend(_item_ids(value, depth + 1))
    elif isinstance(call, list):
        for value in call:
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                found.append(value)
            else:
                found.extend(_item_ids(value, depth + 1))
    return list(dict.fromkeys(found))


def _made_lately(db, user_id, project):
    """(the newest whole films, the newest other results) made here: in a module, whoever made them (31 Dec, the
    user's rule: inside a module nothing is personal), when this person is let in; outside a project, their own."""
    finished = ", ".join("?" * len(placement.FINISHED))
    if project:
        if sharing.role_in(db, user_id, project)[0] is None:
            return [], []
        with as_everyone():
            return (db.all("SELECT id, kind, name FROM generations WHERE project_id = ? AND workflow IN (" + finished
                           + ") ORDER BY created DESC LIMIT 3", (project, *placement.FINISHED)),
                    db.all("SELECT id, kind, name FROM generations WHERE project_id = ? AND run = '' ORDER BY created DESC LIMIT 8",
                           (project,)))
    return (db.all("SELECT id, kind, name FROM generations WHERE user_id = ? AND project_id IS NULL AND workflow IN (" + finished
                   + ") ORDER BY created DESC LIMIT 3", (user_id, *placement.FINISHED)),
            db.all("SELECT id, kind, name FROM generations WHERE user_id = ? AND run = '' AND project_id IS NULL ORDER BY created DESC LIMIT 8",
                   (user_id,)))


def _run_items(db, user_id, project, run):
    """The items a long run may name by id: the module's, whoever made them, when this person is let into it (the run's
    own first); outside a project the person's own."""
    if project:
        if sharing.role_in(db, user_id, project)[0] is None:
            return []
        with as_everyone():
            return db.all("SELECT id, name, kind FROM generations WHERE project_id = ? ORDER BY run = ? DESC, id DESC LIMIT ?",
                          (project, run, RUN_ITEMS))
    return db.all("SELECT id, name, kind FROM generations WHERE user_id = ? AND project_id IS NULL ORDER BY run = ? DESC, id DESC LIMIT ?",
                  (user_id, run, RUN_ITEMS))


def _start_items(db, shared, project, schema, proposed, kinds):
    """The picture or video a step names to start on (its start_from, or a library item in its first-frame slot) that
    the step can't see yet, looked up among this module's items: {id: {"name", "kind"}}. Never another module's."""
    first = (schema.get("slots") or {}).get("first_frame")
    if not first or shared is None:
        return {}
    wanted = [proposed.get("start_from")] + [u.get("item") for u in proposed.get("uses") or [] if isinstance(u, dict)
                                              and str(u.get("slot") or "").split(":")[0] == first.split(":")[0]]
    found = {}
    for iid in wanted:
        if isinstance(iid, bool) or not isinstance(iid, int) or iid <= 0 or iid in kinds or iid in found:
            continue
        row = kit.item_in_module(db, shared.user_id, project or None, iid, ("image", "video"))
        if row:
            made = json.loads(row["context"] or "{}") if isinstance(row["context"], str) else (row["context"] or {})
            found[iid] = {"name": row["name"], "kind": row["kind"],
                          "shape": [made["width"], made["height"]] if made.get("width") and made.get("height") else None}
    return found


async def _cut_ending(state, user, project, proposed, steps, made_by):
    """Task 59: the video an assemble step ends on ("uses" slot "end"): (None, None) when it names none; ({"id", "name",
    "route"}, None) for a finished video of the library; ({"step", "route"}, None) for a page (or motion) step of this
    plan before it; (None, why) when it names one that can't be used."""
    end = agent.ending_use(proposed)
    if end is None:
        return None, None
    if end < 0:
        at = made_by.get(-end)
        made = steps[at] if at is not None and at < len(steps) else None
        if made and (made.get("page") or made.get("motion")):
            return {"step": at, "route": "HyperFrames project" if made.get("page") else "motion step"}, None
        return None, "its ending (\"uses\" slot \"end\", item {}) names no page or motion step before it in this plan".format(end)
    found = await _ending_video(state, user, project, end)
    return (found, None) if found else (None, "its ending (\"uses\" slot \"end\") names item {}, which is no video of this module".format(end))


async def _page_step(state, user, project, proposed, steps, made_by):
    """Task 59: a "page" step: the page project named in "prompt" (written with page_write), rendered as render_html renders
    a project once the steps it plays are made. "uses": [{"item": a library id, or minus the number of a step of this plan
    before it, "slot": the file name the page plays}]. Adds the step and returns None, or returns why it can't be made."""
    from .film import film_length   # film.py builds on this module
    try:
        name = pages.split(proposed.get("prompt"))[0]
    except pages.PageError:
        return "a page step names its page project in \"prompt\""
    folder = pages.root(state.assets_dir.parent, user["id"], project or 0) / name
    if not (folder / "index.html").is_file():
        return "there is no page project \"{}\" with an index.html in this module: write it with page_write first".format(name)
    media_list, after = [], []
    for use in proposed.get("uses") if isinstance(proposed.get("uses"), list) else []:
        item, slot = (use.get("item"), str(use.get("slot") or "").strip()) if isinstance(use, dict) else (None, "")
        if not isinstance(item, int) or isinstance(item, bool) or not item:
            continue
        if not motion.MEDIA_NAME.match(slot) or slot.lower().endswith(".glb"):
            return "each file a page plays is named like plate.mp4 in its \"slot\" (not \"{}\")".format(slot[:40])
        if item < 0:
            at = made_by.get(-item)
            if at is None or at >= len(steps) or steps[at]["kind"] not in ("image", "video") or not (steps[at].get("settings") or steps[at].get("motion")):
                return "its \"uses\" item {} names no picture or video step before it in this plan".format(item)
            media_list.append({"name": slot, "step": at})
            after.append(-item)
        else:   # a file of this module, the user's own: what the render's film queue takes (its module checked again then)
            row = await offload(kit.item_in_module, state.db, user["id"], project or None, item, edits.PROJECT_MEDIA)
            if row is None or row["user_id"] != user["id"]:
                return "its \"uses\" item {} is no file of yours in this module".format(item)
            media_list.append({"name": slot, "item": item})
    try:
        seconds = film_length(folder)
    except HTTPException as error:
        return str(error.detail)
    title = " ".join(str(proposed.get("name") or "").split())[:80] or "Ending · {}".format(name)
    facts = "page project {}{}".format(name, " · after step {}".format(", ".join(map(str, after))) if after else "")
    steps.append({"name": title, "workflow_title": "Motion page", "kind": "video", "prompt": "", "facts": facts, "why": agent.why(proposed),
                  "time": "a few minutes", "credits": await offload(state.credits.cost, credits.MOTION, seconds), "settings": None,
                  "start": None, "page": {"project": name, "media": media_list}})
    return None


async def _plan_step(state, proposed, instruction, steps, made_by, schemas, names, kinds, videos, pinned, project, shapes, assets=None, menu=None,
                     shared=None):
    """Check one step the model proposed and add what can be carried out to `steps`. A step that can't run adds nothing,
    and the reason is returned (None when the step was added, or when leaving it out is not worth saying).
    shared: the conversation's core.Core, for the state references in the step and its save_to."""
    if not isinstance(proposed, dict):
        return "it could not be read"
    if project and await offload(project_assets.is_assets, state.db, project):   # Assets makes assets only (server-side)
        refused = project_assets.tool_problem(proposed)
        if refused:
            return refused
    proposed, slot = await offload(_referenced, proposed, shared)
    if proposed is None:
        return slot
    said_as = []
    if proposed.get("tool", "generate") == "generate" and str(proposed.get("workflow") or "").startswith("video/") and proposed.get("prompt"):
        # Hindi or Hinglish words a video model says wrong are respelled in the spoken lines before the prompt goes
        respelled, said_as = phonetic.respell(proposed["prompt"], proposed.get("phonetic") or [])
        proposed = dict(proposed, prompt=respelled)
    if proposed.get("tool") in agent.MOTION_TOOLS:
        # Words and shapes drawn by HyperFrames: queued on Approve through the motion endpoint, which charges by the length.
        made = agent.motion_for(proposed, videos)
        if made:
            scenes = made["motion"].get("scenes")
            seconds = sum(s["seconds"] for s in scenes) if scenes else next(v["seconds"] for v in videos if v["id"] == made["motion"]["source"])
            steps.append({"name": made["name"], "workflow_title": "Motion graphics", "kind": "video", "prompt": made["words"],
                          "facts": made["facts"], "time": "under a minute", "why": agent.why(proposed),
                          "credits": await offload(state.credits.cost, MOTION_WORKFLOW if scenes else credits.OVERLAY, seconds),
                          "settings": None, "start": None, "motion": made["motion"]})
            return None
        return "it had no words to show, or no selected video to put them on"
    pieces = agent.parts_asked(instruction, proposed) if proposed.get("tool") == "trim" else 0
    if pieces:
        if any("edit" in step for step in steps):
            return   # the split is already planned; a second trim of the same video adds nothing
        proposed = dict(proposed, tool="split", parts=pieces)   # the user asked for pieces, not for one cut
    if proposed.get("tool") in agent.EDIT_TOOLS:
        # An edit of videos the user has: the browser runs it through the timeline export, which costs nothing.
        cuts = agent.edits_for(proposed, videos)
        for edit in cuts:
            steps.append({"name": edit["name"], "workflow_title": "Edit", "kind": "video", "prompt": "", "facts": edit["facts"],
                          "time": "a few seconds", "credits": 0, "settings": None, "start": None, "edit": {"clips": edit["clips"]}})
        return None if cuts else "select the video to cut on the canvas first"
    schema = schemas.get(proposed.get("workflow"))
    original = proposed   # kept on the step, so the shot can be made again as a still and then as a clip
    if schema and proposed.get("tool", "generate") == "generate":   # the camera the agent chose is said in the prompt
        proposed = dict(proposed, prompt=camera.apply(proposed.get("prompt"), camera.clean(proposed), schema["id"].split("/", 1)[0]))
    if not schema:
        return "there is no workflow “{}” it can use".format(proposed.get("workflow") or "")
    if not agent.offer(schema):
        return "{} needs reference files, and none were attached".format(schema["title"])
    # The picture a shot starts on may be any picture or video of this module, not only one attached to this message:
    # it was attached earlier in the chat, or made by an earlier turn ("Walk and talk" named item 983, attached two
    # messages before, and its start was dropped, its first-frame mode put back to reference mode).
    asked_start = agent.asks_to_start_on_picture(schema, proposed)
    found = await offload(_start_items, state.db, shared, project, schema, proposed, kinds)
    if found:
        kinds = {**kinds, **found}
        names = {**names, **{iid: item["name"] for iid, item in found.items()}}
    uses = agent.uses_for(schema, proposed, kinds, assets)
    left_out = [i for i in proposed.get("leave_out") or [] if isinstance(i, int)] if isinstance(proposed.get("leave_out"), list) else []
    # A model that takes no reference pictures keeps the always-on people and places the same from words: what they show.
    special = set((schema.get("slots") or {}).values())
    if pinned and proposed.get("prompt") and schema["id"].split("/", 1)[0] in ("image", "video") \
            and not any(r["kind"] in ("image", "video") for r in schema["refs"] if r["id"] not in special):
        words = kit.in_words(pinned, left_out)
        if words:
            proposed = dict(proposed, prompt=proposed["prompt"].rstrip() + "\n" + words)
    # A prompt longer than its model reads well, or than a job takes, goes back to the model to be shortened: never cut unseen.
    too_long = agent.too_long(schema, original.get("prompt"), proposed.get("prompt")) if proposed.get("tool", "generate") == "generate" else None
    if too_long:
        return too_long
    # A step can start on what an earlier step of this plan makes, if that is a picture or a video
    # and this workflow has a first frame to put it in.
    first_frame = (schema.get("slots") or {}).get("first_frame")
    place = _place(proposed)
    last = len(steps) - 1
    while last > 0 and (steps[last].get("variation") or {}).get("n", 1) > 1:
        last -= 1
    before = steps[last] if steps else None
    follows = last if place and before and before.get("settings") and before["kind"] == "video" and before.get("place") == place else None
    # The shot just before was in the same place: this one goes on from its last frame, unless it is told what to start on.
    if follows is not None and schema["id"].startswith("video/") and first_frame and not proposed.get("after") \
            and not proposed.get("start_from") and not any(use["slot"] == first_frame for use in uses):
        proposed = dict(proposed, after=next((n for n, at in made_by.items() if at == follows), 0))
    earlier = made_by.get(proposed.get("after"))
    chained = earlier is not None and earlier < len(steps) and bool(first_frame) and steps[earlier]["kind"] != "audio"
    # A song's length is not left to the model, which likes to ask for the longest one (and it is paid by the second):
    # the length the user named, or else the video shots planned before it, rounded up to a length the workflow offers.
    if (agent.length_control(schema) and not any(c["role"] == "duration" for c in schema["controls"])) \
            or schema.get("capability") == "music":
        wanted = agent.seconds_asked(instruction) or sum(
            (s["settings"] or {}).get("values", {}).get(next((c["id"] for c in schemas[s["settings"]["workflow"]]["controls"] if c["role"] == "duration"), ""), 0)
            * (s["settings"] or {}).get("clips", 1) for s in steps if s.get("settings") and s["kind"] == "video")
        proposed = dict(proposed, duration=math.ceil(wanted)) if wanted else proposed
    # A resolution asked for that an admin switched off is not offered: the step is made at the next one, and says so.
    asked_at, stepped_from = proposed.get("resolution"), ""
    if isinstance(asked_at, int) and not isinstance(asked_at, bool) and schema["resolutions"] and asked_at not in schema["resolutions"]:
        try:
            used_at, stepped_from = await offload(state.credits.fit_resolution, schema["id"], asked_at, sorted(set(schema["resolutions"]) | {asked_at}))
        except ValueError:
            used_at = None
        if stepped_from and used_at in schema["resolutions"]:
            proposed = dict(proposed, resolution=used_at)
    startable = set(names) | {iid for iid, item in kinds.items() if item.get("kind") in ("image", "video")}
    built = agent.settings_for(schema, proposed, startable, project or None,
                               {use["slot"] for use in uses}, {use["id"] for use in uses if use["id"]}, chained)
    if not built:
        return "it had no prompt, or {} needs files it was not given".format(schema["title"])
    settings, start = built
    mode_asked = any(isinstance(c, dict) and c.get("value") == "first_frame" for c in proposed.get("choices") or [])
    given_a_purpose = proposed.get("start_from") in {use["id"] for use in uses if use["id"]}   # a reference instead (settings_for)
    if asked_start and not (start or chained) and (mode_asked or not given_a_purpose):
        # Never made in another mode than the one planned: a first-frame shot without its picture is not a shot of it.
        wanted = proposed.get("start_from") or next((u.get("item") for u in proposed.get("uses") or [] if isinstance(u, dict)
                                                     and u.get("item")), None)
        return ("it was planned to start on a picture (first-frame mode), but {}: attach the picture it starts on and ask "
                "again".format("item {} is not a picture of this module it can use".format(wanted) if wanted
                               else "no picture was given"))
    keep = memory.clean_keep(proposed.get("keep"), schema["id"].split("/", 1)[0])
    if keep:   # kept in shared memory once it is made
        settings["keep"] = keep
    if slot:   # its result is kept at this path of the state once it is made (core.keep_take)
        settings["save_to_state"] = slot
    if isinstance(proposed.get("check"), str) and proposed["check"].strip():   # what its review checks closely
        settings["check"] = " ".join(proposed["check"].split())[:400]
    voice = (schema.get("slots") or {}).get("voice_track")
    if proposed.get("clean_voice") is True and voice and any(use["slot"] == voice for use in uses):
        settings["clean_voice"] = True   # its voice track has music or noise under it: the voice is taken out first (jobs.py)
    planned_fields(settings, proposed, uses)
    # A shot takes the shape of the picture it starts on: a portrait picture in a landscape video comes out squashed.
    agent.shape_like(schema, settings, steps[earlier].get("shape") if chained
                     else shapes.get(start) or (found.get(start) or {}).get("shape"))
    try:
        stepped = await offload(fit_resolution, state, schema, settings) or stepped_from   # a resolution switched off: the next one allowed
    except HTTPException as error:
        return str(error.detail)
    # The project's always-on entries go into every slot meant for them that the step left empty, but those it leaves out.
    uses = uses + [dict(fill, cast=True) for fill in kit.fills(
        schema, pinned, {use["slot"] for use in uses}, {use["asset"] for use in uses if use.get("asset")}, left_out,
        {use["id"] for use in uses if use["id"]} | ({start} if start else set()))]
    steps.append(await _shown_step(state, schema, settings, menu or [], uses,
                                   {"id": start, "name": names.get(start) or kinds[start]["name"], "slot": first_frame} if start else None,
                                   {"step": earlier, "slot": first_frame} if chained else None, agent.why(proposed),
                                   getattr(shared, "user_id", None)))
    steps[-1]["camera"] = camera.clean(proposed)
    steps[-1]["proposal"] = original
    steps[-1]["place"] = place
    if said_as:   # shown on the card: the words the video model is given to say, respelled
        steps[-1]["phonetic"] = said_as
    if stepped:
        steps[-1]["resolution_note"] = stepped
        steps[-1]["why"] = " ".join(filter(None, [steps[-1].get("why"), stepped]))
    for key in ("shot_number", "board"):
        if key in settings:
            steps[-1][key] = settings[key]
    if follows is not None and not chained:   # not started on it, but still checked against it
        steps[-1]["follows"] = follows
    # the card's model menu, those that can't make this step greyed with why (priced when opened): a help, never a reason to drop it
    try:
        await step_card.greyed_menu(state, project, pinned, steps[-1])
    except Exception as error:
        print("The models of a step's menu could not be priced: {}".format(error))
    return None


PLANNED_KEYS = ("shot_number", "shot_numbers", "board", "placement_group", "review_refs", "variation", "clean_voice")   # settings a card keeps when changed
PINNABLE = ("video", "image", "audio", "upscaler")   # the kinds of workflow a chat can be pinned to (body "workflows")


def one_pin_per_kind(pins):
    """Task 33: one model at a time in each kind a chat can be pinned to: of several pins of one kind (an older chat, or
    a page that sends more), the last one counts, whatever is sent. Kept in the order sent, each once."""
    kept, kinds = [], set()
    for pin in reversed(list(pins)):   # from the last one sent
        kind = pin.split("/", 1)[0]
        if pin in kept or (kind in PINNABLE and kind in kinds):
            continue
        kept.append(pin)
        kinds.add(kind)
    return kept[::-1]


def approval_asks(db, project, steps):
    """Task 57B: the planned steps that would make an approved shot again carry the card's question ("approved_shot":
    {"item", "ask"}): made only after a yes there (plans.create holds them otherwise). The cut says which of its shots
    are not approved yet when some are. Returns the questions."""
    from .. import approval
    asked = []
    facts = approval.plan_facts(db, project)   # read once for the whole plan; None: nothing is approved
    for step in steps:
        settings = step.get("settings")
        if facts is None or not isinstance(settings, dict) or any(step.get(k) for k in ("motion", "assemble", "sound", "edit")):
            continue
        hit = approval.remake_hit(db, project, settings, settings.get("workflow"), facts)
        if hit is not None:
            step["approved_shot"] = {"item": hit["id"], "ask": approval.ask_words(hit)}
            asked.append(step["approved_shot"]["ask"])
    for step in steps:
        cut = step.get("assemble") if isinstance(step.get("assemble"), dict) else None
        shots = [steps[j] for j in (cut or {}).get("steps") or [] if isinstance(j, int) and 0 <= j < len(steps)]
        if shots and any(s.get("approved_shot") for s in shots):
            waiting = [str(s.get("name") or "") for s in shots if not s.get("approved_shot")]
            said = approval.not_approved_words([w for w in waiting if w])
            step["facts"] = " · ".join(t for t in (step.get("facts"), "uses the approved takes", said) if t)
    return asked


def boards_text(state, user_id, project):
    """The canvas's boards as the agent is told them: one line each, its name and what is on it."""
    try:
        owner, where = placement.canvas_of(state.db, user_id, project)
        found = placement.boards(state.db, owner, where)
    except Exception as error:   # the boards are a help: the message goes without them
        print("The canvas boards could not be read: {}".format(error))
        return ""
    lines = []
    for board in found:
        shots = sorted({s["shot_number"] for s in board["stacks"] if s.get("shot_number")})
        lines.append("- {}: {} {}{}".format(board["name"], len(board["stacks"]), "card" if len(board["stacks"]) == 1 else "cards",
                                           " (shots {})".format(", ".join(map(str, shots))) if shots else ""))
    try:   # Task 57B: the states people set, briefly (only what is not Draft); nothing at all while everything is Draft
        from .. import approval
        states = approval.states_text(state.db, project)
    except Exception as error:
        print("The shot states could not be read: {}".format(error))
        states = ""
    return "\n".join(lines) + ("\n\n" + states if states else "")
SECOND_OPINION_FRAMES = 6   # frames of a result shown to the second opinion


def planned_fields(settings, proposed, uses):
    """The fields of a planned step that go with its job: its shot number in the story and the canvas board its result
    goes on (for the canvas: settings "shot_number", an int, and "board", a string), and the references its review
    compares it with ("review_refs", for the check made once it is done, aftercare.py)."""
    numbers = [n for n in (placement.clean_shot_number(v) for v in proposed.get("shot_numbers") or []) if n] \
        if isinstance(proposed.get("shot_numbers"), list) else []
    number = placement.clean_shot_number(proposed.get("shot_number")) or (numbers[0] if len(set(numbers)) == 1 else None)
    if number:
        settings["shot_number"] = number
    if numbers:   # a sound or music that belongs to these shots (8.2)
        settings["shot_numbers"] = sorted(set(numbers))[:50]
    board = placement.clean_board(proposed.get("board"))
    if board:
        settings["board"] = board
    refs = [{"asset": u["asset"]} if u.get("asset") else {"id": u["id"]} for u in uses if (u.get("asset") or u.get("id")) and u["kind"] in ("image", "video")]
    if refs:
        settings["review_refs"] = refs[:review.MAX_REFERENCES * 2]


def vary(steps, proposed):
    """A step asked for in several variations ("variations" 2 to agent.MAX_VARIATIONS): the step just added is made that
    many times, each a step of its own with a new seed (seed_mode random), the same shot number and board, each priced.
    Never past agent.MAX_STEPS steps in the plan."""
    wanted = proposed.get("variations") if isinstance(proposed.get("variations"), int) and not isinstance(proposed.get("variations"), bool) else 1
    wanted = max(1, min(agent.MAX_VARIATIONS, wanted, agent.MAX_STEPS - len(steps) + 1))
    if wanted < 2:
        return
    first = steps[-1]
    first["variation"] = first["settings"]["variation"] = {"n": 1, "of": wanted}
    for n in range(2, wanted + 1):
        twin = json.loads(json.dumps(first))
        twin["settings"].update(seed_mode="random", variation={"n": n, "of": wanted})
        twin["settings"].pop("keep", None)   # one take is kept for reuse, not every variation
        twin["keep"] = None
        twin.update(variation={"n": n, "of": wanted}, name="{} · v{}".format(first["name"], n)[:80])
        twin["settings"]["name"] = twin["name"]
        steps.append(twin)


def _named_here(state, user, project, reply, items):
    """The items the model may name, with those the reply names that it was not given but that are of this project (or,
    out of any project, the user's own): a film a long run made is shown when asked for, not taken out."""
    asked = [i for i in agent.named_ids(reply) if i not in items]
    if not asked:
        return items
    marks = ", ".join("?" * len(asked))
    if project:
        with as_everyone():   # a shared project: what its members made too
            rows = state.db.all("SELECT id, kind, name, user_id FROM generations WHERE project_id = ? AND id IN (" + marks + ")",
                                (project, *asked))
    else:
        rows = state.db.all("SELECT id, kind, name, user_id FROM generations WHERE user_id = ? AND project_id IS NULL AND id IN (" + marks + ")",
                            (user["id"], *asked))
    return {**items, **{r["id"]: {"name": r["name"], "kind": r["kind"], "mine": r["user_id"] == user["id"]} for r in rows}}


def _linked(state, chips):
    """Each item and entry of the reply with its studio link (/api/m/<public id>, library.media_link): one to copy."""
    for table, key in (("generations", "item"), ("assets", "asset")):
        ids = [int(k.split(":")[1]) for k in chips if k.startswith(key + ":")]
        for row_id, public in core.public_ids(state.db, table, ids).items():
            if public:
                chips["{}:{}".format(key, row_id)]["link"] = "/api/m/" + public


def _place(step):
    """Where a shot happens, as compared between shots: its "place" in lower case, spaces made single."""
    return " ".join(str(step.get("place") or "").lower().split())[:80]


def _orientation(schema, settings, ctx):
    """landscape, portrait or square: what a job's shape is called on its approval card, or None when it has none."""
    if schema.get("size"):
        return ctx["orientation"]
    shape = agent.shape_of(schema, settings, ctx)
    if not shape:
        return None
    ratio = shape[0] / shape[1]
    return "landscape" if ratio > 1.15 else "portrait" if ratio < 0.87 else "square"


async def _shown_step(state, schema, settings, menu, uses, start, after, why="", user_id=None):
    """One planned generation as the browser shows it: checked and priced, with what its approval card can change
    (step_card.py): the other models of its kind, its model's ratios, sound, resolutions (those an admin left on) and
    lengths, and the value of each now."""
    wf = await state.catalog.load(schema["id"])
    workflows.pin_options(schema, settings, fresh=True)   # a step proposed now: today's defaults, written in (Task 9)
    quote = await step_card.card_price(state, wf, schema, settings, start, after, uses, user_id)   # as approval charges it
    ctx = workflows.context(schema, settings)
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    kind = schema["id"].split("/", 1)[0]
    aspect = any(c["input"] == "aspect_ratio" and c.get("choices") for c in schema["controls"])         or any(o["id"] == "aspect_ratio" for o in schema["options"])   # a provider's model: its Shape option
    resolutions = await step_card.resolutions(state, schema)         if schema.get("size") or "resolution" in roles or schema.get("resolution_option") else []
    mode, option = step_card.sound_mode(wf, schema)
    sound = step_card.sound_now(mode, option, settings)
    prompt = settings["values"][roles["prompt"]["id"]] if "prompt" in roles else ""
    current = {"orientation": _orientation(schema, settings, ctx), "resolution": _resolution_of(ctx.get("resolution")) or None,
               "duration": int(ctx["duration"]) if ctx.get("duration") else None,
               "ratio": step_card.ratio_now(schema, settings, ctx), "sound": sound}
    fixed = (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("resolutions")
    if not resolutions and isinstance(fixed, list) and len(fixed) == 1:   # one size only (MiniMax H3 2K): said, not offered
        current["resolution_text"] = str(fixed[0])
    return {"name": settings["name"], "workflow_title": schema["title"], "model_name": workflows.schema_model_name(schema, ctx),
            "kind": kind,
            "prompt": prompt, "facts": workflows.summary(schema, ctx), "time": quote["text"],
            "credits": quote["credits"], "settings": settings, "start": start, "uses": uses, "after": after,
            "shape": agent.shape_of(schema, settings, ctx), "why": why, "keep": settings.get("keep"),
            # What the card offers: the other workflows of the same kind, and this one's shapes, sizes and lengths.
            "menu": {"workflows": [w for w in menu if w["kind"] == kind],
                     "shapes": bool(schema.get("size") or aspect or agent.orientation_option(schema)),
                     "ratios": step_card.ratios(schema), "resolutions": resolutions,
                     "durations": step_card.lengths(schema) if "duration" in roles else [],
                     "sound": step_card.sound_menu(mode, option, schema, uses)},
            "current": current,
            # words to be spoken in a shot that makes no sound: still in the prompt, never heard (said on the card)
            "silent_words": sound in ("off", "never") and agent.spoken_seconds(prompt) > 0}


def _resolution_of(value):
    """A resolution as a number (720), from 720, "720" or a provider's "720p"; 0 when it says none."""
    found = re.match(r"^\s*(\d{3,4})", str(value or ""))
    return int(found.group(1)) if found else 0


SAMPLE_WAIT = guardrails.TOOL_SECONDS_DEFAULT - 60   # seconds the samples are waited for, within motion_batch's own limit
MOTION_ONLY_TOOLS = ("brand", "motion_template", "motion_batch", "site_capture")   # offered in motion work only (_planning)
AD_MOTION_STAGE = 10   # Task 59: an Ad film or Reel run's stage ("10 Cut and sound") from which they are offered there too
# ...or when the message asks for what only they do: many versions of a film, a brand, a template, a web page
PART5_WORDS = re.compile(r"\b(sheet|csv|template|batch|versions|each row|per row|brand|fonts?|logo|website|web ?page|site)\b|"
                         r"https?://", re.IGNORECASE)
SHEET_TYPES = (".csv", ".tsv")


async def _bring_in_sheets(state, user, project, given, selection):
    """Bring every asset sheet among the attached items (given: their ids) into the module's NeuralCore (sheet.py), and
    say so on its line of `selection` (added there when the message's words did not point at it). Returns the lines
    shown to the user. A sheet already brought in adds nothing and fetches nothing again (its rows are there by name)."""
    from .. import sheet
    ids = [i for i in given if isinstance(i, int) and not isinstance(i, bool)][:MAX_SELECTION]
    rows = [r for r in [await offload(kit.item_in_module, state.db, user["id"], project, i, "text") for i in ids]
            if r and r["filename"].lower().endswith(SHEET_TYPES)]
    shown = []
    for row in rows:
        path = await offload(state.outputs.folder, row["user_id"]) / row["filename"]
        line = next((s for s in selection if s["id"] == row["id"]), None)
        if line is None:
            line = {"tag": "@{}".format(len(selection) + 1), "id": row["id"], "kind": "text", "name": row["name"]}
            selection.append(line)
        if not project:
            line["sheet"] = "an asset sheet, not brought in: NeuralCore belongs to a project and this message is in none. Say so."
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        # A sheet for one of the module's templates (most of its columns are a template's variables) is a batch's, not
        # NeuralCore's: it stays an attached text, said so, for motion_batch (Task 21 Part 5)
        keeper_now = await offload(kit.keeper_of, state.db, user["id"], project)
        specs = await offload(film_templates.listing, state.assets_dir.parent, keeper_now, project)
        try:
            header = batches.parse_table(text)[0]
        except batches.BatchError:
            header = []
        if specs and batches.looks_like_batch_sheet(header, specs):
            line["batch_sheet"] = True
            continue
        try:
            entries, left = sheet.parse(text)
        except sheet.SheetError:
            continue   # a table that is not an asset sheet (a shot list, say): an attached text like any other
        keeper = await offload(kit.keeper_of, state.db, user["id"], project)
        with core.as_everyone() if keeper != user["id"] else contextlib.nullcontext():
            done = await sheet.bring_in(state.db, state.assets_dir / str(keeper), keeper, project, entries)
        line["sheet"] = sheet.told(done, left, row["name"])
        line.pop("begins", None)   # what it is, said whole above
        new = sum(1 for a in done["added"] if a["new"])
        if new or done["failed"]:
            shown.append("Brought {} entr{} from {} into NeuralCore{}{}".format(
                new, "y" if new == 1 else "ies", row["name"], ", {} looks linked".format(len(done["looks"])) if done["looks"] else "",
                ", {} failed".format(len(done["failed"])) if done["failed"] else ""))
    return shown


def attachment_line(item):
    """One attached item as the check of a skill is told it: its tag, its name and what it is, by its content."""
    what = {"audio": "a sound", "video": "a video", "image": "a picture", "text": "a text",
            "model": "a 3D model (.glb), for the 3D motion items"}.get(item["kind"], item["kind"])
    if item.get("sheet"):
        return "{} {} (an asset sheet: its characters, locations and props are in NeuralCore now)".format(item["tag"], item["name"])
    if item.get("batch_sheet"):
        return "{} {} (a sheet for a template of this module: one video a row, with motion_batch)".format(item["tag"], item["name"])
    if item.get("seconds"):
        what += ", {:.1f} s long".format(item["seconds"])
    if item["kind"] == "text" and "characters" in item:
        what += " of {:,} characters, which begins: “{}”".format(item["characters"], item.get("begins", ""))
    return "{} {} ({})".format(item["tag"], item["name"], what)


# The kinds of file a missing thing may be, by its words: what the check of a skill calls missing is given when the user
# attached a file of that kind.
KIND_WORDS = {
    "audio": re.compile(r"\b(audio|sound|voice|mix|track|music|song|narration|recording|mp3|wav|stem)\b", re.I),
    "text": re.compile(r"\b(script|text|document|screenplay|story|transcript|srt|lyrics|article|words|doc|docx)\b", re.I),
    "image": re.compile(r"\b(image|images|picture|pictures|photo|photos|still|stills|sheet|sheets|character|characters|location|locations|prop|props)\b", re.I),
    "video": re.compile(r"\b(video|clip|clips|footage)\b", re.I),
}


def attached_kind(missing, selection):
    """The kind of attached file that answers a thing the check called missing, or None."""
    have = {s["kind"] for s in selection}
    return next((kind for kind, words in KIND_WORDS.items() if kind in have and words.search(str(missing))), None)
