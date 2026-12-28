"""The canvas and the agent: arranging finished work, queueing edits and motion graphics, and planning new work."""

import asyncio
import contextlib
import json
import math
import random
import re
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .. import payer as payer_lock
from .. import batch as batches, brand as brands, film_templates, layers, project_assets, retouch
from .. import aftercare, agent, camera, canvas_marks, claude, claude_accounts, claude_takeover, content_check, conversations, core, craft_library, credits, edits, guardrails, internals, kit, library, media, memory, motion, orgs, phonetic, preferences, presets, recall, review, \
    pages, runs, placement, sessions, sharing, sight, skills, sound, traces, turns, user_skills, web
from .. import steps as agent_steps   # the module: `steps` is a plan's steps in this file
from .. import units as credit_units   # Task 8: credits as people (and the model) read them
from ..db import as_everyone, offload
from ..comfy import workflows
from ..security import LIMITS
from .agent_threads import (  # noqa: F401 (the names are workspace's too: tests and plans.py use them here)
    MAX_MOVES, OVERLOADED_WAITS, THREAD_NOT_KEPT, AccountOut, _hosted_claude, _keep_thread, _keep_unanswered, _missed_text, _on_account,
    _said, _session_of, _skill_sending, _skill_sent, _take_over, _thread, _thread_run, _traced_takeover, chat_account, compact,
    forget_sessions, row_model)
from .film_ops import (  # noqa: F401 (the names are workspace's too: plans.py and the tests use them here)
    BUILD_BRIEF_CHARS, BUILD_FILES_CHARS, BUILD_GUIDE_CHARS, BUILD_GUIDES, BUILD_PICTURES, FFMPEG_FIELDS, FILM_WAIT, MAX_CLIPS, MOTION_WORKFLOW,
    RENDER_FIELDS, _builder_guides, _finished, _motion_review, _hyperframes_guide, _motion_price, _motion_seconds, _named_videos, add_sound,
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
STATE_PAGE = 25          # leaves of a run's state the agent is given at a time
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
    "brought into NeuralCore by itself. Not here: other programs or scripts than these, other models than the workflows listed.")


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
    if kind in CANVAS_KINDS and body.get("rev") is not None:
        # Two people on one canvas: written only when the copy it started from (`rev`) is still the kept one, in one
        # statement; a newer kept copy is answered 409 and nothing changes (the page merges and saves again).
        try:
            rev = int(body["rev"])
        except (TypeError, ValueError):
            raise HTTPException(400, "rev must be a number.")
        with as_everyone():
            saved = await db.aone(
                "INSERT INTO boards (user_id, project_id, kind, data, updated, rev) VALUES (?, NULLIF(?, 0), ?, ?, ?, 1) "
                "ON CONFLICT(user_id, project_id, kind) DO UPDATE SET data = excluded.data, updated = excluded.updated, "
                "rev = boards.rev + 1 WHERE boards.rev = ? RETURNING rev",
                (owner, project_id, kind, data, time.time(), rev))
            if saved is None:
                kept = await db.aone("SELECT rev FROM boards WHERE user_id = ? AND project_id IS NOT DISTINCT FROM NULLIF(?, 0) AND kind = ?",
                                     (owner, project_id, kind))
                return JSONResponse({"detail": "The canvas was changed by someone else. Load it again.", "rev": kept and kept["rev"]},
                                    status_code=409)
        if project_id:
            # the layout, or the frames moved freely: each its own message (a page from before free frames reads only
            # the first) and its own rev
            said = "canvas_changed" if kind == "canvas" else "canvas_marks_changed"
            for person in await offload(sharing.people_of, db, project_id):
                request.app.state.say(person, {said: project_id, "rev": saved["rev"]})
        return {"ok": True, "rev": saved["rev"]}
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
    shown = (await offload(_reader, state.db, user, owner)).conversation if owner else None
    try:
        data = await offload(conversations.copy, state.db, user["id"], project_id, source, target, owner, shown)
    except ValueError as error:
        raise HTTPException(409, str(error))
    if data is None:
        raise HTTPException(404, "That conversation has nothing to fork yet.")
    await offload(runs.copy, state.db, user["id"], source, target, owner)
    return {"ok": True, "turns": len(data.get("runs") or [])}


def _reader(db, reader, owner_id):
    """The filter of `reader` on the agent work of `owner_id` (internals.Reader): another person's private skills
    named "a private skill", and the rest as the reader's role may see it."""
    return internals.Reader(reader, owner_id, internals.private_names(db, owner_id) if owner_id != reader["id"] else ())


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
    """Who reads the emails of a project's people beside their names: in an organization's project its Owner and
    Admins, who manage those people (a Studio admin has no special rights inside an organization, 2.2); in an older
    project a Studio admin, as before."""
    top, _ = sharing.top_of(db, project_id)
    if top and top.get("org_id"):
        return orgs.role_of(db, top["org_id"], user["id"]) in ("owner", "admin")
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
    return {"data": (await offload(_reader, request.app.state.db, user, owner)).conversation(found)}


def _still_signed_in(db, token, user_id):
    """Whether the session of a page following a turn is still this user's: not signed out, expired or disabled."""
    with as_everyone():
        found = user_for_token(db, token)
    return found is not None and found["id"] == user_id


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
    view = (await offload(_reader, db, user, owner)).view

    token = request.cookies.get(COOKIE)

    async def allowed():   # every turns.ACCESS_CHECK seconds: still in the project, still signed in, not disabled
        try:
            await offload(sharing.require, db, user, project_id, "viewer")
        except HTTPException:
            return False
        return await offload(_still_signed_in, db, token, user["id"])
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
    """The account the person's new chats take (Settings): {"account": id | null}. Only one they may use."""
    state = request.app.state
    try:
        chosen = await offload(claude_accounts.set_default, state.db, state.settings, user, (body or {}).get("account"))
    except PermissionError as error:
        raise HTTPException(403, str(error))
    return {"default": chosen}


@router.get("/agent/status")
async def agent_status(request: Request, user: dict = Depends(current_user)):
    try:
        # "model" is the one used when the user has not picked another; "models" is what they can pick from.
        brain = request.app.state.agent
        models = await brain.models()
        credits = request.app.state.credits
        prices = await offload(credits.llm_prices)
        return {"online": True, "model": await brain.pick_model(), "models": models, "hosted": [{"id": s["id"], "name": s["name"]} for s in brain.services.values()],
                "prices": {m: prices[m] for m in models if m in prices},   # credits per message; a model not listed is free
                "by_tokens": [m for m in models if m not in prices and credits.token_prices(m)],   # charged by the tokens they use
                # the effort levels each Claude model takes, and the one it uses when none is picked
                "efforts": {m: dict(zip(("levels", "default"), claude.efforts(m))) for m in models if m.startswith("claude/")}}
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
    found["skills"] = [{"id": s["id"], "title": s["title"], "version": s["version"]} for s in skills.load()]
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
    return {"skills": [user_skills.shown(r, with_text=not user.get("viewing")) for r in own] + [
        dict({k: s[k] for k in STUDIO_FIELDS}, mine=False, aka=skills.aka(s["id"])) for s in skills.load()]}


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
NO_SKILL = "No skill used"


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
    return {"drafts": found if _is_admin(user) else [d for d in found if d["by"] == user["id"]], "can_publish": False}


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
    """Have the agent look at a picture or clip it made and check it against its prompt, its reference pictures and
    the shot before. Body: {"item", "prompt"?, "uses"?: [{"id"} or {"asset"}], "previous"?: item id, "retake"?: bool}.
    Returns {"verdict", "retake"}: a failed result comes with a retake, priced but not queued, unless "retake" is false.
    Nothing is charged: a retake is queued only when the user approves it."""
    state = request.app.state
    item = await offload(_made_here, state, user, body.get("item"))
    module = item["project_id"] or 0   # what it is checked against is of its own module, never another's
    await payer_lock.use(state, user, module)   # the review is a call to Claude: for the module's payer

    async def own(item_id):
        return await offload(kit.item_in_module, state.db, user["id"], module, item_id)
    references = []
    for use in (body.get("uses") or [])[:review.MAX_REFERENCES * 2] if isinstance(body.get("uses"), list) else []:
        if not isinstance(use, dict):
            continue
        if isinstance(use.get("asset"), int) and use["asset"]:
            row = await offload(kit.entry_in_module, state.db, user["id"], module, use["asset"])
            path = row and state.assets_dir / str(row["user_id"]) / row["filename"]
        else:
            row = await own(use.get("id"))
            path = row and await offload(state.outputs.folder, row["user_id"]) / row["filename"]
        if row and row["kind"] in ("image", "video"):
            references.append((row["name"], path))
    if not references and item["project_id"]:   # checked on its own: the project's always-on kit is what it should look like
        for e in await offload(kit.always, state.db, user["id"], item["project_id"]):
            path = state.assets_dir / str(user["id"]) / e["filename"]
            if e["kind"] in ("image", "video") and e["made_from"] != item["id"] and path.is_file():
                references.append((e["name"], path))
    before = await own(body.get("previous"))
    previous = (await offload(state.outputs.folder, before["user_id"]) / before["filename"], before["kind"]) if before and before["kind"] in ("image", "video") else None
    kept = review.load(item)
    if kept and kept.get("by") == "auto":   # checked in the background once it was made (aftercare.py): not again
        verdict = kept
    else:
        try:
            verdict = await aftercare.once(item["id"], review.review_item(state, user["id"], item, str(body.get("prompt") or "")[:4000],
                                                                          references, previous))
        except (review.ReviewError, agent.AgentError) as error:
            raise HTTPException(400, str(error))
    if verdict.get("retake_job"):   # the background made the retake already, as the user allows
        return {"verdict": verdict, "retake": None, "retaken": {"job": verdict["retake_job"], "credits": verdict.get("retake_credits") or 0}}
    retake = await _retake(state, user, item, verdict, before) if body.get("retake", True) and not verdict["passed"] else None
    return {"verdict": verdict, "retake": retake}


def _made_here(state, user, item_id):
    """A result of the user's that a review or a retake may work on: one they made, still theirs to open (in an
    organization's project, while they are let in), in a project where they may make things now (an older project
    starts nothing: sharing.OLDER). One in no project is reviewed as before."""
    db = state.db
    row = None
    if isinstance(item_id, int) and not isinstance(item_id, bool):
        with as_everyone():
            row = db.one("SELECT * FROM generations WHERE id = ? AND user_id = ?", (item_id, user["id"]))
    if row is None or sharing.item_role(db, user["id"], row) is None:
        raise HTTPException(404, "No such item.")
    if not row["project_id"]:   # an older item in no project: nothing is made for it there
        raise HTTPException(409, sharing.NO_PROJECT)
    sharing.require_making(db, user, row["project_id"])
    return row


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


async def _still_workflow(state, user):
    """The workflow that draws a storyboard still: a cheap picture workflow that is switched on. None when there is none."""
    every = await state.catalog.listing()
    on = await offload(state.credits.enabled_of, [w["id"] for w in every], user)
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
    still = await _still_workflow(state, user)
    if not still:
        raise HTTPException(400, "No picture model is switched on to draw the stills with.")
    schemas = {still: workflows.describe(await state.catalog.load(still))}
    pinned, menu = await offload(kit.always, state.db, user["id"], project or None), await _menu(state, user)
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
    pinned, menu = await offload(kit.always, state.db, user["id"], project or None), await _menu(state, user)
    for shot_id, proposal, item in wanted:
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
        raise HTTPException(400, "This one cannot be made again.")
    await offload(state.traces.langfuse.item_score, item["id"], "approved", 0, "approved-{}".format(item["id"]))   # Langfuse: asked to redo it
    return {"retake": retake}


async def _menu(state, user):
    """The workflows an approval card can switch a step to: every readable one that is switched on, and that some key
    could make now (a provider model no key reaches is not offered, as for planning)."""
    every = await state.catalog.listing()
    on = await offload(state.credits.enabled_of, [w["id"] for w in every], user)
    on -= set(await unreachable(state, every))
    return [{"id": w["id"], "title": w["title"], "kind": w["kind"]} for w in every
            if w["kind"] in ("video", "image", "audio") and not w.get("error") and w["id"] in on]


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
    try:
        shown = await _shown_step(state, schema, settings, await _menu(state, user), uses, start, after, step.get("why") or "",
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
    shown = dict(step, menu={"workflows": [w for w in await _menu(state, user) if w["kind"] == kind]})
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
    return None if found is None else _ndjson(request.app.state.turns.watch(turn_id, KEEP_ALIVE))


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
    return _ndjson(state.turns.watch(turn_id, KEEP_ALIVE))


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
    return _ndjson(request.app.state.turns.watch(turn_id, KEEP_ALIVE))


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
    """The work behind a plan, as events: what the agent does, as it does it, and at the end the plan. `payer`: who pays
    for it (credits.Payer, fixed when the message was sent)."""
    state = request.app.state
    claude.PAYER.set(payer)   # every Claude call of this message, its small jobs too, for this payer (payer.py)
    started = time.monotonic()
    log = []   # what the user sees of the work afterwards: {"type": "activity" | "thought", ...}
    # How hard Claude thinks over this message, as the user picked it for the model (claude.EFFORT); the model's own
    # default when it was not picked or the model does not take it.
    # The effort is read for the model the message runs on: a model that is not offered (a Fable id from an old chat)
    # gives way to the studio's default (pick_model), and the effort is that one's.
    try:
        effort_model = await state.agent.pick_model(body.get("model"))
    except agent.AgentError:
        effort_model = body.get("model") or state.agent.model or ""
    claude.EFFORT.set(claude.chosen_effort(effort_model, body.get("effort")))
    # The Claude account this chat runs on (claude_accounts.py): its own, the one the person picked for it now, or their
    # default. Every call of this message, its small jobs too, runs on it (claude.ACCOUNT).
    try:
        account, account_changed, account_before = await offload(chat_account, state, user, project, body)
    except PermissionError as error:
        raise HTTPException(403, str(error))
    # An account that ran out rests until it resets (claude_takeover.py): this message does not try it first, it goes
    # on an API key at once, or stops and says when it is back.
    moved_from = []   # (the account this message moved from, why), once it moved to an API key
    if account_changed == "took_over":   # the key a stopped message offered, chosen: it took over, its account kept to return to
        moved_from.append((account_before, "resting" if claude_takeover.resting(account_before) else "out"))
    if account_changed != "picked" and account.get("id") is not None and not account.get("refused") and claude_takeover.resting(account):
        key = await _take_over(state, account, "resting", None, body.get("model") or state.agent.model or "", rest=False)
        moved_from.append((account, "resting"))
        account = key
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
    scope, args = ("project_id = ?", (project,)) if project else ("project_id IS NULL", ())
    films = await state.db.aall("SELECT id, kind, name FROM generations WHERE user_id = ? AND " + scope + " AND workflow IN ("
                         + ", ".join("?" * len(placement.FINISHED)) + ") ORDER BY created DESC LIMIT 3", (user["id"], *args, *placement.FINISHED))
    lately = await state.db.aall("SELECT id, kind, name FROM generations WHERE user_id = ? AND run = '' AND " + scope
                          + " ORDER BY created DESC LIMIT 8", (user["id"], *args))
    recent = [{"id": r["id"], "kind": r["kind"], "name": r["name"]}
              for r in films + [r for r in lately if r["id"] not in {f["id"] for f in films}]]
    # "mine": the page offers what only the maker may do (Export for Premiere) on their own items alone
    known = {s["id"]: {"name": s["name"], "kind": s["kind"], "mine": s["id"] not in others_made} for s in selection}
    known.update({r["id"]: {"name": r["name"], "kind": r["kind"]} for r in recent if r["id"] not in known})

    # Every skill this message may use, built once (user_skills.lookup): the studio's and this user's own active ones.
    # Every skill looked up below goes through it, so another user's skill is found no more than one that doesn't exist.
    lookup = await offload(user_skills.lookup, state.db, user["id"])
    conversation = user_skills.run_of(run_id, "", project)   # the conversation its marks are kept under (NO_RUN without an id)
    had = await offload(user_skills.used, state.db, user["id"], conversation, project)   # the uploaded skills it has had
    # The user can name a skill with /<id> anywhere in the message (at its start, after the files they attached, at its
    # end), or the panel can pass skill ids; those are always used. The rest are picked by what the message says.
    forced = list(body.get("skills") or [])
    # Why each skill of this message is used, for its one step in the chat (Task 29 Fix 14): the skill's name first.
    why = {f: PICKED for f in forced}
    instruction = re.sub(r"(@\d+)(?=/)", lambda m: m.group(1) + " ", instruction)   # a command typed straight after an attached file (@1/skill)
    for match in reversed(list(SLASH.finditer(instruction))):
        if lookup.find(match.group(1)):
            forced.insert(0, lookup.find(match.group(1))["id"])   # /director (an old name) is shot-planner here
            why[forced[0]] = PICKED
            # the /command is an instruction to the agent, not shot text
            instruction = (instruction[:match.start()] + " " + instruction[match.end():]).strip()
    instruction = re.sub(r"[ \t]{2,}", " ", instruction)
    # A long run follows the skill its first message named until another is named: "go" and every message after it
    # carry on with that skill, rather than skills picked afresh from their words.
    carried = await offload(runs.kept_skill, state.db, user["id"], run_id, project) if run_id else None   # the skill this run follows already
    if run_id and not any(lookup.find(f) for f in forced):
        kept = carried
        if kept and lookup.find(kept):
            forced.append(kept)
            why[kept] = CARRIED
    # No skill is picked by a message's words: only the user picks one. A message asking for a video with none picked
    # gets the default skill, as if the user had named it (it hands on to the craft skills it needs).
    if not any(lookup.find(f) for f in forced) and lookup.find(skills.DEFAULT) and skills.wants_video(
            instruction, body.get("history"), [s["kind"] for s in selection]):
        forced.append(skills.DEFAULT)
        why[skills.DEFAULT] = DEFAULT_VIDEO
    elif not any(lookup.find(f) for f in forced) and lookup.find(skills.MOTION_DEFAULT) and skills.wants_motion(instruction, body.get("history")):
        forced.append(skills.MOTION_DEFAULT)
        why[skills.MOTION_DEFAULT] = DEFAULT_MOTION
    why = {(lookup.find(f) or {}).get("id", f): said for f, said in why.items()}
    forced = [(lookup.find(f) or {}).get("id", f) for f in forced]   # an old skill name (kept by a run) as it is now
    picked = lookup.pick(instruction, body.get("history"), force=forced)
    # A long skill the user named is the whole procedure: no other skill picked by the message's words goes beside it.
    if any(s["id"] in forced and len(s["text"]) > CHECKED_SKILL for s in picked):
        picked = [s for s in picked if s["id"] in forced]
    # A skill the user uploaded (user_skills.py) is instructions no admin has read: it goes in the message, framed, never
    # in the system prompt, and while one has been in this conversation the limits are on (no plan starts by itself,
    # web_fetch and import_url reach only links the user typed). One deleted or turned off is stopped: the model is told
    # once, and so is the user.
    stopped = user_skills.gone_from(had, lookup.find, await offload(user_skills.mine, state.db, user["id"])) if had else []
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
    following = next((s["id"] for s in picked if len(s["text"]) > CHECKED_SKILL and not s.get("auto")), None)
    if run_id and following:
        await offload(runs.keep_skill, state.db, user["id"], run_id, project, following)
        await offload(runs.keep_attached, state.db, user["id"], run_id, project, [s["id"] for s in selection])
    for skill in picked:
        yield activity_ok("skill", skill_step(skill, why.get(skill["id"]) or (AUTO if skill.get("auto") else CHOSEN)))
    if not picked:
        yield activity_ok("skill", NO_SKILL)
    # A long skill asks the user which models to use, so it is shown every one; and a model named anywhere in the
    # conversation (the message, its notes, the turns before) stays offered for the rest of it.
    long_skill = any(len(s["text"]) > CHECKED_SKILL and not s.get("auto") for s in picked)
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

    schemas = {}
    default = state.catalog.current(state.settings.default_workflow)
    menu = await _menu(state, user)
    # The models the user pinned for this chat (the panel's choice, kept with the tab): of a kind they pinned (video,
    # image, audio, upscale), only those are offered, unless the message names another. (A pin of the generation
    # server's time, "<workflow id>#<model>", names no model now: it is left out.)
    every_workflow = await state.catalog.listing()
    usable_ids = await offload(state.credits.enabled_of, [w["id"] for w in every_workflow], user)   # one query, not one a workflow
    usable_ids -= set(await unreachable(state, every_workflow))   # a model no key in use could ever make now
    usable_ids -= {w["id"] for w in every_workflow if w.get("error")}
    pin_values = [w for w in body.get("workflows") or [] if isinstance(w, str)][:40] if isinstance(body.get("workflows"), list) else []
    # A pin to a model no longer offered (a retired ComfyUI workflow, a model switched off) is left out, so its kind is
    # not narrowed to nothing: the agent selects that kind again. Likewise a default video model that is not offered.
    chat_pins = list(dict.fromkeys(w for w in pin_values if "#" not in w and w in usable_ids))
    pinned_kinds = {w.split("/", 1)[0] for w in chat_pins if w.split("/", 1)[0] in PINNABLE}
    if default not in usable_ids:
        default = ""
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
                and listed["id"] not in chat_pins and listed["id"] not in paid_named:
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
    if chat_pins:
        yield activity_ok("plan", "Uses the models chosen for this chat: {}".format(
            ", ".join(schemas[w]["title"] for w in chat_pins if w in schemas)
            or "none of them is switched on now"))
    # The pictures the user names in the message ("Maya - @3", "location - Bonfire Clearing - @10") are kept in the
    # project's kit under those names: every agent tab knows them from then on, by name and by id.
    folder, outputs = state.assets_dir / str(user["id"]), await offload(state.outputs.folder, user["id"])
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
    except agent.AgentError:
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
    guides = skills.guide([s for s in picked if not s.get("private")], limit)
    added_agreed = ""   # what the skill check agreed for an uploaded skill: in its own framed part, never the system prompt
    # A skill the user named, or a long one (they are written by people, and say what they need first), is checked before
    # anything is planned: what it requires that is not here, and what it names that this studio cannot do, is said at once.
    adaptation = ""
    for skill in picked:
        if not (skill["id"] in forced or len(skill["text"]) > CHECKED_SKILL) or skill.get("auto"):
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
    if run:   # a long run names its references by library id from its state: any of the project's items, or the run's own
        kinds = {**{r["id"]: {"name": r["name"], "kind": r["kind"]} for r in await state.db.aall(
            "SELECT id, name, kind FROM generations WHERE user_id = ? AND " + ("project_id = ?" if project else "project_id IS NULL")
            + " ORDER BY run = ? DESC, id DESC LIMIT ?", (user["id"], *([project] if project else []), run, RUN_ITEMS))}, **kinds}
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
                else:
                    found = await sight.of_video(path, label, times, count=min(sight.VIDEO_FRAMES, left))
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
        pictures, said = await pictures_of(entries, call.get("times"))
        if said:
            words.append(said)
        noted_ok("look", "Saw {} picture{} of {}".format(len(pictures), "" if len(pictures) == 1 else "s",
                                                       ", ".join("“{}”".format(e["name"]) for e in entries)))
        head = "You see {} picture{}.".format(len(pictures), "" if len(pictures) == 1 else "s") if pictures else "No pictures."
        text = " ".join([head, *words])
        return sight.Seen(text + ("\n" + sight.framed_notes(pictures, agent.external) if pictures else ""), pictures)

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
        row = await offload(kit.item_in_module, state.db, user["id"], project, call.get("item"))
        if row is None:
            return no(await offload(kit.refusal, state.db, user["id"], call.get("item"), "No such item."))
        try:
            verdict = await review.review_item(state, user["id"], row, memory._prompt(json.loads(row["settings"] or "{}")), [], None,
                                              model=_looks(state, body)["review"])
        except (review.ReviewError, agent.AgentError) as error:
            return no("It could not be reviewed: {}".format(error))
        noted_ok("look", "Checked “{}”".format(row["name"]))
        return review.summary(verdict)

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
            asset = await offload(kit.add_item, state.db, folder, state.outputs.folder(user["id"]), user["id"], project or None, call["item"],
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
    stalled = []    # the model was told once that it announced work it did not do
    since = time.time()   # what the run saved during this message is newer than this

    async def finishing(answer):
        """A hint when the steps it finishes with cannot all run, so the model puts them right; nothing when they can.
        A long skill's run that would finish with nothing saved is reminded once: the next message only knows what
        the run state holds."""
        built, left = await build(answer.get("steps"))
        if not left and run and long_skill and not reminded and not await offload(shared.saved_any):
            reminded.append(True)
            noted_ok("retry", "Nothing of the run was saved yet, so the model was asked to save its work first")
            return agent.SAVE_FIRST
        reply = str(answer.get("reply") or "")
        if not left and run and long_skill and not stalled and not answer.get("steps") and not agent.clean_question(answer.get("question")) \
                and agent.ABOUT_TO.search(reply) and not await offload(shared.saved_since, since):
            # A long run's turn that only says what it will do (no steps, no question, nothing saved) does nothing.
            stalled.append(True)
            noted_ok("retry", "The model said what it would do but did not do it, so it was asked to")
            return agent.SAID_NOT_DONE.format(" ".join(reply.split())[:300])
        if not left:
            return await creative(answer, built)
        noted("retry", "A step could not run, so the model was asked to fix it: {}".format("; ".join(r for _, r in left)[:160]),
              "A step could not run, so the model was asked to fix it", kind="retry")
        return "These steps cannot run: {}. Fix them or leave them out, and finish again.".format(
            "; ".join("“{}”: {}".format(name, reason) for name, reason in left))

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
                noted_ok("question", "A big job ({} shots, {}) with no brief yet, so the model was asked to ask for one first".format(shots, credit_units.credits_text(total)))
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
        noted_ok("retry", "The studio gave the model its notes on the plan, once: {}".format(
            ", ".join(n.split(":")[0].split(".")[0][:40] for n in notes)))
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
        if not briefed and setup:
            missing = agent.brief_missing(asked)
            if len(missing) <= 1:
                await mark_run("brief_asked")
            elif not await run_marked("brief_folded"):
                await mark_run("brief_folded")
                noted_ok("question", "The run has no brief yet, so the model was asked to fold its fields into the setup card")
                return agent.BRIEF_IN_SETUP.format(missing=", ".join(missing), most=agent.MAX_QUESTIONS)
            else:
                await mark_run("brief_asked")   # it kept its card as it was: the user answers what it asks
        elif not briefed and await run_marked("brief_asked") and not await run_marked("brief_saved"):
            await mark_run("brief_saved")
            noted_ok("book", "The setup card was answered and /brief is empty, so the model was asked to save the brief")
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
        noted_ok("retry", "The studio gave the model its notes on the run's plan, once: {}".format(
            ", ".join(n.split(":")[0].split(".")[0][:40] for n in notes)))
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
            noted_ok("skip", "The automatic review is switched off (Guardrails)")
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
        if not shared.keeps_state and not str(call.get("path") or "").startswith(core.CATALOGUE):
            return no(no_run())
        try:
            found = await offload(shared.read, call.get("path"), call.get("offset") or 0, STATE_PAGE)
        except runs.RunError as error:
            return no(str(error))
        noted_ok("book", "Read {} of the {}".format(found["path"], found.get("scope") or "run"))
        if found.get("folder"):
            shown = found["offset"] + len(found["leaves"])
            more = "" if shown >= found["total"] else "\n({} of {} shown: call again with offset {}.)".format(shown, found["total"], shown)
            return guardrails.framed_state(found, agent.external, more)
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
                noted_ok("retry", "The shot plan came before the concept, so the model was asked to write /concept first")
                return no(agent.CONCEPT_FIRST.format(path=plan_path))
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
            under_way = find(carried) if carried else next((s for s in picked if s["id"] in forced and len(s["text"]) > CHECKED_SKILL), None)
            handed = bool(under_way) and skill["id"] in under_way["next"]
            # Only the user picks a skill. Another is loaded when the user names it, or a skill in use hands on to it or
            # calls for it (a craft skill).
            called = any(skill["id"] in s["next"] for s in picked) or (skill["craft"] and bool(picked) and skill.get("only") != "user")
            if not picked and not asked_for(skill):
                noted_ok("skip", "Did not load “{}”: the user picked no skill".format(skill["title"]))
                return no("The user has not picked a skill, and a skill is used only when the user picks it. Do the work without "
                          "one, or ask the user whether to use “{}”.".format(skill["title"]))
            if not handed and not called and not asked_for(skill):
                in_use = under_way or picked[0]
                noted_ok("skip", "Did not load “{}”: “{}” is under way".format(skill["title"], in_use["title"]))
                return no("“{}” is in use. Do not load another skill in the middle of it unless the user asks for it or it calls "
                          "for it: finish its steps first, or ask the user whether to switch to “{}”.".format(in_use["title"], skill["title"]))
            # the run carries on with the skill it was handed to; a craft skill is a part of the one in use, which stays the run's
            if handed and run and len(skill["text"]) > CHECKED_SKILL and not skill["craft"]:
                await offload(runs.keep_skill, state.db, user["id"], run, project, skill["id"])
                noted_ok("skill", "Handed on from “{}” to “{}”".format(under_way["title"], skill["title"]))
            picked.append(skill)
            turn["tags"].append(skill["id"])   # Langfuse's trace says it too, from the next call on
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
        message that only fits a skill has not picked it."""
        said = " ".join(instruction.lower().replace("-", " ").split())
        short = skill["title"].split(" — ")[0].lower()   # "Brand motion — logo reveals, ..." is asked for as "brand motion"
        return skill["id"].replace("-", " ") in said or short in said or skill["title"].lower() in said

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
        shape = str(call.get("shape") or "").strip().lower()
        there = await offload(library.health)
        if not there["ready"]:
            noted_ok("skip", "The library of ready-made items isn't installed here")
            return "{} Build it yourself (page_build).".format(there["detail"])
        found = await offload(library.find, words, kind, shape if shape in ("landscape", "portrait", "square") else "", user_words())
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
            noted_ok("skip", "The automatic review is switched off (Guardrails)")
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

    async def web_fetch(call):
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
        try:
            draft = skills.save_draft({"title": call.get("text"), "desc": call.get("query"), "text": call.get("value"), "id": call.get("op")},
                                      {"id": user["id"], "name": user.get("name")})
        except ValueError as error:
            return no("Not drafted: {}".format(error))
        drafted.append(draft["id"])
        noted_ok("skill", "Drafted the skill “{}” for an admin to publish".format(draft["title"]))
        return json.dumps({"draft": draft["id"], "title": draft["title"], "waits_for": "an admin to publish it in the console"}, ensure_ascii=False)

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
        found = agent.workflow_info(offers, call.get("op"))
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
    # Brand, templates, many versions and website capture (Task 21 Part 5) are offered in motion work only, and while a
    # batch of this person waits for their answer on its card: their definitions are not sent with every other message.
    if not motion_work and not PART5_WORDS.search(instruction) and not any(s.get("batch_sheet") for s in selection) and \
            not (project and await offload(batches.waiting_for_answer, state.assets_dir.parent, user["id"], project)):
        for name in MOTION_ONLY_TOOLS:
            tools.pop(name, None)
    if not motion_work and not await offload(pages.projects, pages_here()):   # small changes: a module with a motion project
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
    tools = tracker.wrap(tools, most_calls)
    # Workflows in full only of the kinds the message (or the user's turn before it) is about: the rest go as one line each,
    # read in full with workflow_info (they were about 28,000 characters of every first message, the video models'
    # prompt guides most of it). A skill in use names what it needs: then every workflow goes in full, as before.
    earlier = [t.get("instruction") for t in (body.get("history") or [])[-1:] if isinstance(t, dict)] \
        if isinstance(body.get("history"), list) else []
    detailed = agent.likely_kinds([instruction, *earlier]) if with_tools and not picked else None
    drafted = []   # the skills drafted in this message (skill_draft)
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

    async def plan(message):
        """One answer of the model, timed, and the steps of it that can run. Returns (answer, steps, dropped, seconds)."""
        asked = time.monotonic()
        searched_before = tracker.searched
        system = agent.system() + ("\n\n" + "\n\n".join([recall.RULES, presets.RULES, craft_library.RULES, agent.RESEARCH_RULES, agent.SKILL_RULES, phonetic.RULES])
                                   if with_tools else "")
        # A long skill goes first, in the system prompt: every call of a run then opens the same way, and a hosted
        # service can read that opening from its cache instead of anew (the rest of the message changes as the run goes).
        first = long_skill and with_tools
        if first:
            system += "\n\n" + agent.skills_part(guides)
        parts = agent.question_parts(message, offers, selection, state.catalog.current(state.settings.default_workflow),
                                     agent.past_turns(body.get("history")), pinned, recent, memory.book_for_model(book),
                                     "" if first else guides, body.get("direction") or "",
                                     (await offload(recall.digest, state.db, user["id"], project) if project else None) if with_tools else None,
                                     lookup.catalogue(picked, set(had) | {s["id"] for s in added}) if with_tools and not long_skill else "",
                                     explain if with_tools else None, canvas_boards if with_tools and project else None, detailed, craft_given,
                                     user_skills.framed(added, replaced, [(t, w) for _, t, w in stopped], added_agreed),
                                     paid=agent.paid_part(held_paid), place=assets_said, project_assets=asset_names)
        parts = agent.with_credits_note(parts, body.get("old_credits"))   # a conversation from before Task 8
        full = "\n\n".join(text for _, text in parts)
        # A conversation with Claude goes on in one session (a thread): a later message sends only what is new.
        thread = await offload(_thread, state, user, project, body, chosen_model, system)
        threaded[:] = [thread] if thread is not None else []
        if moved_from and thread is not None:   # it went on an API key before asking (its account rests)
            thread.setdefault("home", moved_from[0][0]["id"])
        if account_changed == "returned":   # back on its own account, which is there again (claude_takeover.RETURN)
            noted("book", "{} is back, so this chat runs on it again{}.".format(
                account["label"], ", in a new Claude session carrying the whole conversation" if thread is not None and thread.get("new_folder") else ""),
                safe=agent_steps.SWITCHED, kind="account")
        elif account_changed and account_changed != "took_over" and account.get("id") is not None:   # picked, or its own can't be used
            said = claude_accounts.SWITCHED.format(account["label"]) if thread is not None and thread.get("new_folder") else                 "This chat now runs on {}.".format(account["label"])
            noted("book", said, safe=agent_steps.SWITCHED, kind="account")
        for gone, why in moved_from:
            noted("switch", claude_takeover.line(gone, why, account), safe=agent_steps.SWITCHED, kind="account")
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
            """asked_with(asking), carried on when the account can't answer (claude_takeover.py). Anthropic overloaded: the
            same account again after a short wait (OVERLOADED_WAITS). The account out (its limit, billing, signed out, a
            key's budget spent): it rests, and the message goes on on the next API key by priority, at once ("auto"), or
            stops and offers it ("ask"); with none, it stops and says which account is out and when it resets
            (AccountOut). Work the cut-off turn had done is never done again: the next account is told what was done
            and asked to go on, not sent the message as if nothing happened."""
            nonlocal account
            waits, moves, text = list(OVERLOADED_WAITS), 0, asking
            while True:
                said_before = len(tools_said)
                try:
                    got = await asked_with(text)
                    if claude_takeover.resting(account):   # picked by hand while it rested, and it answered: it is back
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
                        noted_ok("retry", "Anthropic was overloaded, so I waited a moment and went on", kind="retry")
                        if done:
                            text = claude_takeover.continuing(done, text, overloaded=True)
                        continue
                    if reason not in claude_takeover.OUT or moves >= MAX_MOVES:
                        raise
                    gone = cause.account if cause.account and cause.account.get("id") is not None else account
                    if thread is not None and done:   # kept with the conversation, so whatever comes next does not redo it
                        thread["interrupted"] = done
                    try:
                        key = await _take_over(state, gone, reason, cause.resets_at, chosen_model)
                    except AccountOut:
                        if thread is not None:
                            await offload(_keep_unanswered, state, user, project, body, thread)
                            if thread.get("record"):
                                await offload(thread["record"], "note", "{} ran out ({}); nothing took over".format(gone.get("label"), reason))
                        raise
                    moves += 1
                    account = key
                    claude.ACCOUNT.set(key)   # the rest of this message, its small jobs too, runs on the key
                    if thread is not None:
                        thread.setdefault("home", gone["id"])
                        _on_account(thread, key)
                        thread.pop("interrupted", None)
                        if thread.get("record"):
                            await offload(thread["record"], "note", "Takeover: {} → API key {} ({}{}){}".format(
                                gone.get("label"), key["label"], reason,
                                ", resets {}".format(time.strftime("%H:%M", time.localtime(cause.resets_at))) if cause.resets_at else "",
                                ", a new session carrying the whole conversation" if not thread.get("id") else ", the same session"))
                        if thread.get("row"):
                            await offload(claude_accounts.note_session, state.db, thread["row"], key["id"])
                    noted("switch", claude_takeover.line(gone, reason, key), safe=agent_steps.SWITCHED, kind="account")
                    _traced_takeover(state, gone, key, reason)
                    whole = thread is None or not thread.get("id")   # a new session: it is given the whole conversation
                    text = claude_takeover.continuing(done, full if whole else text)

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
                    {"picked": " by the person", "took_over": " (the person continued on the API key offered)",
                     "returned": " (back on its own account)"}.get(account_changed, " (the earlier one can't be used now)"),
                    (account_before or {}).get("label") or "none",
                    account["label"], ", a new session carrying the whole conversation" if thread.get("new_folder") else ""))
            await offload(record, "user", message)
            going_on = bool(thread.get("id"))
            # Near the end of its context the session is compacted first (Claude Code also does it by itself, at the
            # same point, in the middle of a turn): it goes on, the same session, from a summary of what came before.
            if going_on and sessions.fullness(thread.get("size") or 0, window) >= sessions.COMPACT:
                before = thread.get("size") or 0
                try:
                    tracker.compacting = True   # its own row is this one, not Claude Code's "compacted" as well
                    try:
                        after = await claude.compact(hosted, thread)
                    finally:
                        tracker.compacting = False
                    noted("book", "Compacted this conversation's context: it was {}% full{}".format(
                        round(100 * before / window), ", now {}%".format(round(100 * after / window)) if after else ""),
                        safe=agent_steps.TIDIED, kind="session")
                except (claude.Failed, claude.Busy) as error:
                    record("error", "Could not compact: {}".format(error))
                except claude.Lost:
                    thread["id"], going_on = None, False
            # A compaction (here, in the user's Compact, or by Claude Code in the middle of a turn) keeps a summary of the
            # conversation, not its parts word for word: the message after one sends every part again.
            seen = thread["seen"] if thread.get("seen_at", 0) == (thread.get("compacted") or 0) else {}
            asking = agent.follow_up(parts, seen) if going_on else full
            if going_on and thread.get("missed"):
                asking = _missed_text(thread["missed"]) + "\n\n" + asking
                await offload(record, "note", "Sent along {} turns another model answered".format(len(thread["missed"])))
            if thread.get("interrupted"):   # the last message was cut off after its tools ran, and nothing took over then
                asking = claude_takeover.interrupted(thread.pop("interrupted")) + "\n\n" + asking
                await offload(record, "note", "Told the model what the cut-off message had done already")
            thread.update(seen=agent.fingerprints(parts), seen_at=thread.get("compacted") or 0, full=full)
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
                noted("book", "Went on with this conversation's Claude session: sent only what is new", safe=agent_steps.PICKED_UP, kind="session")
        seconds = time.monotonic() - asked
        # Each answer is charged at the price of the model that gave it (another one may have stood in for a busy one): a
        # flat price per message, or a Claude model's tokens. The tokens were used already, so a user who has fewer
        # credits than they cost gives all they have.
        used = answer.get("model") or chosen_model
        cost = await offload(state.credits.message_cost, used, answer.get("tokens"))
        if cost:
            cost = await offload(state.credits.charge_up_to, payer, cost, "agent", note=used, model=used,
                                 cost_usd=_usd(state, used, answer.get("tokens"), account))
            charged["credits"] += cost
            charged["model"] = used
        if payer.org_id and await offload(orgs.role_of, state.db, payer.org_id, user["id"]) is None:
            raise HTTPException(403, orgs.LEFT)   # they left while it answered: charged to the saved payer, and ended here
        steps, dropped = await build(answer["steps"])
        if answer.get("tools") is not None:
            answer["tools"] = list(answer["tools"])
            searched = sum(1 for name in answer["tools"] if name in claude.WEB_TOOLS)
            if searched and tracker.searched == searched_before:   # searched, and not seen as it happened (claude.STEPS)
                noted_ok("search", "Searched the web{}".format(" {} times".format(searched) if searched > 1 else ""), kind="search")
        if answer.get("empty_sent_back"):
            noted_ok("retry", "The model stopped with nothing to show, so it was asked to carry on", kind="retry")
        agent.add_tokens(tokens, answer.get("tokens"))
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
                # the shots in order; of a shot made in several variations, the first stands in the cut
                planned = [n for n, s in enumerate(steps) if s["kind"] == "video" and s.get("settings") and (s.get("variation") or {}).get("n", 1) == 1]
                music_at = made_by.get(proposed.get("after"))
                music_planned = music_at is not None and music_at < len(steps) and steps[music_at]["kind"] == "audio" and bool(steps[music_at].get("settings"))
                named = await _named_videos(state, user, project, proposed)   # the takes it names, else the selected videos
                made = agent.assemble_for(proposed, planned, named or videos, known, music_planned,
                                          ((steps[planned[0]].get("current") or {}).get("orientation") if planned else None))
                if made:   # the finished cut: queued on Approve once the shots (and music) are made
                    made["assemble"]["music_step"] = music_at if music_planned else None
                    steps.append({"name": made["name"], "workflow_title": "Final cut", "kind": "video", "prompt": "", "facts": made["facts"],
                                  "time": "under a minute", "credits": 0, "settings": None, "start": None, "assemble": made["assemble"]})
                reason = None if made else "there were no shots or selected videos to put together"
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
    if not steps and not made_now and not refused_video and (claims(answer) or went_ahead(answer)):
        yield activity_ok("retry", "The first answer said it was making something but planned nothing, so I asked again"
                       if claims(answer) else "The message approved the last idea but nothing was planned, so I asked again")
        yield status("Thinking again…")
        async for event in live(message + "\n" + agent.NO_STEPS):
            yield event
        answer, steps, dropped, seconds = result[0]
        yield thought(answer, seconds)
        if not steps and not made_now and claims(answer):
            answer["reply"] = agent.EMPTY_CLAIM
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
        yield activity("info", "Read {:,} tokens{} and wrote {:,}".format(
            tokens["prompt"], " ({:,} from the cache)".format(tokens["cached"]) if tokens.get("cached") else "", tokens.get("answer", 0)))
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
           "continues": bool(run and not batch_card and not answer.get("question") and not answer.get("questions") and (
               (long_skill and (steps or await offload(shared.saved_since, since)))
               or (steps and answer.get("more_to_make") is True))),
           "tokens": tokens, "drafts": drafted, "explain": explain,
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
    return "\n".join(lines)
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
