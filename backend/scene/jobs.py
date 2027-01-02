"""The generation queue, shared by all users, with live progress. Each waiting job of a model goes to a key the
router picks (providers/router.py) as soon as one is free.
Edits and motion graphics, which are made on this machine, are jobs too and have a lane of their own (see edits.py).

A job is either one call to a provider, or a chain: several clips where each one starts on the last frame of the clip
before it, joined into one video at the end (_run_provider_chain).
"""

import asyncio
import inspect
import contextvars
import copy
import json
import mimetypes
import re
import secrets
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from fastapi import HTTPException

from . import claude, core, edits, errors, exports, guardrails, health, langfuse_trace, layers, media, memory, moderation, motion, orgs, placement, premiere, sequence, sharing, traces
from . import job_steps
from . import model_down   # Task 54: a model that cannot run now, said on its jobs
from .comfy import workflows
from .agent import AgentError
from .providers import base as provider_base, contract as provider_contract, elevenlabs, openrouter, openrouter_images, workflows as provider_workflows
from .providers import registry, router as provider_router
from .providers.router import NoProvider
from . import outputs as outputs_mod
from .db import as_everyone, offload
from . import payer as payer_lock
from .credits import Payer
from .references import REFERENCES, keep_reference, kept_reference
from . import provider_links
from . import render_machines

# A paid film made longer after it was queued (Jobs._still_as_paid): the seconds it may grow by (a template's measured
# film against its page's data-duration), and what is said.
PAID_LENGTH_SLACK = 0.5
LONGER_THAN_PAID = "The film became longer ({now:g} s) after it was queued ({paid:g} s), so it wasn't made. Make it again."

VIDEO_TYPES = {".mp4", ".webm", ".mov", ".mkv", ".gif"}
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_TYPES = {".mp3", ".flac", ".wav", ".opus", ".ogg", ".m4a"}
TEXT_TYPES = {".json", ".srt", ".txt"}   # a transcript, a list of times: filed as "text"
STYLED_ENGINE = "gemini"   # the speech model's only voices that take style_instructions
STYLE_REFUSED = "style_instructions_not_supported"   # the provider's code when a voice takes none
# A transcript asked with speaker labels on a ComfyUI that cannot label speakers (pyannote not installed on Zoro, or its
# gated model not downloaded): made again without them, every line SPEAKER_00, rather than failing.
NO_SPEAKERS = re.compile(r"No module named '?pyannote|pyannote\S* .*(gated|token|401|403|not found)", re.IGNORECASE)
SPEAKERS_OFF = ("Speaker labels were left out: ComfyUI on the generation server can't label speakers yet (pyannote is "
                "not installed there), so every line is SPEAKER_00.")


def diarizes(graph):
    """Whether a ComfyUI graph asks a node for speaker labels (SceneTranscribe's diarize)."""
    return isinstance(graph, dict) and any(isinstance(n, dict) and isinstance(n.get("inputs"), dict) and n["inputs"].get("diarize") is True
                                           for n in graph.values())


def without_speakers(graph):
    """The graph with every node's speaker labels off."""
    return {k: dict(n, inputs=dict(n["inputs"], diarize=False)) if isinstance(n, dict) and isinstance(n.get("inputs"), dict)
            and n["inputs"].get("diarize") is True else n for k, n in graph.items()}
NO_VOICE = ("No voice is chosen for this voiceover, and the provider has no voice to pick from. Pick one in its "
            "Voice id setting (the agent's voices tool lists them), or set a default voice on the generation server.")
# A clip the provider's content filter flags (often passing on another try: Seedance 2.5 with sound and spoken lines,
# 22 Nov 2026): the tries after the first, in order. "same" as it was, "no_sound" without its sound (its lines then go
# on as a voiceover), "stand_in" on another model (FILTER_STAND_IN). After the last the job fails and says why.
FILTER_LADDER = ("same", "same", "no_sound", "stand_in")
# Empty since 24 Dec 2026: every model it named (Seedance 2.5, 2.0 and their tiers, from an earlier provider) is now one
# of OpenRouter's paid models (migration 0032), and a job never moves to or from a paid model on its own (_stand_in).
FILTER_STAND_IN = {}
FLAGGED = ("flagged by the content filter", "content_filter", "content filter")
VOICES_LOOKED_AT = 20   # this module's latest voiceovers looked at for the voice they were made with
CLIP_BREAK = re.compile(r"^\s*-{3,}\s*$", re.M)  # a line of dashes separates per-clip prompts
JUST_FINISHED = 300  # seconds a finished job stays in its owner's list whatever came after it (the canvas waits for its result)
PROVIDER = "The provider"
# What the provider answers when it is only not ready yet for a job (the reference pictures just sent still being
# registered): the job is tried again a little later (_not_ready), not failed.
NOT_READY = ("references_registering",)
NOT_READY_WAIT = 20     # seconds before it is queued again
NOT_READY_TRIES = 3   # times a job the provider was not ready for is queued again before it fails
# A provider job cancelled once it was sent: the studio stops following it, the provider does not stop.
PROVIDER_CANCELLED = ("Cancelled. The provider has no cancel: if the clip had started there, it still finishes it and "
                      "charges for it. The credits came back to the organization that paid.")
LOOK_AHEAD = 200     # waiting jobs the queue reads at once: a page of one look (_look)
LOOK_MOST = 2000     # waiting jobs one look goes through at most, page by page (those past it wait for a later look)
EDIT_LOOK = 20       # waiting edits the edit lane looks at for one the second render machine can make
MACHINE_LOOK = 5     # seconds between two looks at the second render machine while a render waits for it
RENDER_MOST = 4 * 3600   # seconds one call to a provider may take, waiting in its own queue too: past it, it is given up
# A job of a workflow no provider offers as a model: one of ComfyUI's, which the studio no longer uses.
EXPORT_KEPT = 900   # seconds a Premiere export waits for its one download (premiere.py)
NOT_A_MODEL = ("{} was a ComfyUI workflow, which the studio no longer uses: make it again with one of the models "
               "(Create, or ask the agent).")
# A provider job cancelled before it reached the provider (the provider said it is not charged).
PROVIDER_CANCELLED_FREE = "Cancelled before the provider made it: nothing was charged there, and the credits came back to the organization that paid."
OUTPUT_KINDS = {"video": "video", "image": "image", "audio": "audio", "text": "text"}
# File endings of the outputs a provider may send with no name, by their mime (mimetypes knows no subtitles).
OUTPUT_SUFFIXES = {"application/json": ".json", "application/x-subrip": ".srt", "text/srt": ".srt", "text/plain": ".txt",
                   "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav", "video/mp4": ".mp4"}
CLEAN_VOICE = "separate_voice"   # the model that takes a voice out of music and effects (any provider's)
NO_CLEAN_VOICE = ("The voice can't be taken out of the music: no provider offers voice separation. Make it without "
                  "that.")
# A paid model's job (OpenRouter's) once it was sent: it is made and charged whatever the studio does, so a cancel asks
# first and then only stops waiting (remove), and a restart follows it again (JobManager.__init__, _resume).
STILL_CHARGED = "This clip is already being made and will still be charged. Stop waiting for it?"
LET_GO = "Stopped waiting for it: the clip is still made and charged, and goes into the library when it is done."
PAID_KEY_GONE = ("The key this job was sent with is gone or switched off, so it can't be followed. The provider may "
                 "still make and charge it: its job id is in the console's Jobs.")


def note_of(job):
    """A job's provider note (the jobs.provider column) as a dict, whatever the database handed back."""
    note = (job or {}).get("provider")
    if isinstance(note, str):
        try:
            note = json.loads(note)
        except ValueError:
            note = None
    return note if isinstance(note, dict) else {}


def once_sent(job):
    """Whether a job of a model made in one call (ElevenLabs': no idempotency key) was sent: its note's "once" mark.
    After a restart it is never sent again: it may have been made and counted (providers/elevenlabs.MAY_HAVE_MADE)."""
    note = note_of(job)
    return bool(note.get("once") and note.get("sent"))


def paid_sent(job):
    """Whether a paid model's job was sent to its provider (or may have been): its note's "sent" mark."""
    note = note_of(job)
    return bool(note.get("paid") and note.get("sent"))


class StillCharged(Exception):
    """A cancel of a paid job that was sent: it is made and charged anyway (STILL_CHARGED), so it is asked first."""


class _Stopping(Exception):
    """A plan's step is not queued: its plan is no longer running (stopped while the step waited, or while it was
    being queued: JobManager.add asks with the plan's row locked, Task 42). The plan runner stops there (plans.py)."""


# The plan and step being queued now (plans.py): JobManager.add writes them into the job's own row.
TAKES_MOST = 9   # takes of one shot at most (memory.clean_shot keeps 1 to 9)
TAKES_FULL = ("This shot has 9 takes already, the most it can have: pick one of them, or make it as a new shot.")


class TakesFull(HTTPException):
    """Task 52A: a take past the ninth of one shot (jobs._number_take): a plan's step is left out, said, and the plan
    goes on (plans.py)."""

QUEUEING = contextvars.ContextVar("queueing", default=None)

# Where a job stands in the queue: a plan's jobs where the plan was approved, in the order of its steps, so a plan whose
# later shots are queued only once the shot they start on is made keeps its place ahead of what was asked for after it
# (another module's video ran between them). Every other job where it was asked for. Ahead of both: what was put first.
QUEUE_AT = "COALESCE((SELECT approved FROM agent_plans p WHERE p.id = jobs.plan_id), jobs.created)"
QUEUE_ORDER = "priority DESC, {}, plan_step, created".format(QUEUE_AT)


def _suffix_of_output(out):
    """An output's file ending: its name's, else its mime's (without its parameters: "application/json; charset=utf-8")."""
    suffix = Path(str(out.get("name") or "")).suffix
    if suffix:
        return suffix.lower()
    mime = str(out.get("mime") or "").split(";")[0].strip().lower()
    return OUTPUT_SUFFIXES.get(mime) or mimetypes.guess_extension(mime) or ""


def _label_of_output(out, suffix):
    """What one of a job's several files is, for its name in the library: its name's stem (voice, music_fx), except
    subtitles, which share the transcript's stem (transcript.json, transcript.srt) and are called "subtitles"."""
    if suffix == ".srt":
        return "subtitles"
    return Path(str(out.get("name") or "")).stem[:40] or str(out.get("type") or "")[:40]


def _kind_of_output(out, suffix):
    """What a provider's output is: by its "type" when it says, else by its file's ending."""
    kind = OUTPUT_KINDS.get(str(out.get("type") or ""), "")
    if kind:
        return kind
    return "video" if suffix in VIDEO_TYPES else "image" if suffix in IMAGE_TYPES else "audio" if suffix in AUDIO_TYPES else "text"

def flagged(error):
    """Whether a provider's refusal is its content filter's (a flag on what was made, not on the request)."""
    said = "{} {}".format(getattr(error, "code", "") or "", error).lower()
    return any(words in said for words in FLAGGED)


def made_how(sound_off, model, own=""):
    """What a clip made past the content filter gave up, in words kept with it ("" for nothing). model: the stand-in's
    name; own: the job's own model's name. Task 54: the result says "Made with X, because Y refused it" (the item's
    details show it, and the agent reads it with the item)."""
    parts = []
    if model:
        parts.append("Made with {}, because {} refused it (its content filter flagged the clip)".format(model, own or "its own model"))
    if sound_off:
        parts.append("made without its sound after the content filter flagged it: lay its lines on as a voiceover "
                     "(and lip sync them if a face speaks)")
    text = "; ".join(parts)
    return text[:1].upper() + text[1:]


def stand_in_price(credits, wf, settings, other, seconds):
    """What a job made on a stand-in model (`other`, its loaded workflow) costs: its own price for the same length and
    the choices it will really get (as _inputs_for gives them: a choice it offers, else its own default). A stand-in is
    never a paid model (_stand_in)."""
    try:
        asked = workflows.context(workflows.describe(wf), settings)
    except Exception:
        asked = {}
    chosen = {}
    for option in workflows.describe(other)["options"]:
        ids = {c["id"] for c in option["choices"]}
        chosen[option["id"]] = asked[option["id"]] if asked.get(option["id"]) in ids else option.get("default")
    return credits.cost(other["id"], seconds, chosen or None)


async def model_title(catalog, capability, model_id):
    """A provider model's name as Studio shows it (its workflow's title), else its id."""
    try:
        return workflows.describe(await catalog.load(provider_workflows.workflow_id(capability, model_id)))["title"] or model_id
    except Exception:
        return model_id


def filter_gave_up(name, rung, sound_off, model):
    """Why a clip the content filter kept flagging failed, for the user: what was tried, and what to change."""
    tried = ["{} tries as it was".format(1 + sum(1 for r in FILTER_LADDER[:rung] if r == "same"))]
    if sound_off:
        tried.append("one without sound")
    if model:
        tried.append("one on {}".format(model))
    return ("The provider's content filter flagged “{}” on every try ({}). Change what happens in it (an animal in "
            "distress, a hit, a fall, a real person's or a brand's name), then make it again.").format(
        name or "this clip", ", ".join(tried))


class Cancelled(Exception):
    pass


class Repeated(Exception):
    """Task 41: a job of this person's already has this submission (one press of Generate sent twice, at the same
    moment): the unique index stopped this one inside add's transaction, so nothing of it was kept, its charge
    neither. `job_id`: the first one's."""

    def __init__(self, job_id):
        super().__init__(job_id)
        self.job_id = job_id


def submission_job(db, user_id, submission):
    """The job this person's submission made, or None ({"id", "workflow", "project_id", "cost", "submission_hash"})."""
    if not submission:
        return None
    return db.one("SELECT id, workflow, project_id, cost, submission_hash FROM jobs WHERE user_id = ? AND submission = ?",
                  (user_id, submission))


class JobError(Exception):
    """A job that can't be made, in words for its owner."""


class Closed(HTTPException):
    """A new job refused while the studio is under maintenance (health.maintenance). It is an HTTP answer (503), so a
    route that adds a job says it as it says any refusal, and so does the agent, which reads its steps' refusals."""

    def __init__(self, text):
        super().__init__(503, text)


async def paid_lock(manager, job, adapter):
    """The lock on paid APIs (payer.py), asked before each send to one: the job's saved organization switched on, its
    person still in it, a price above 0. Refused: nothing is sent, and the job fails with its credits given back."""
    if getattr(adapter, "paid_api", False) or getattr(adapter, "paid", False):
        problem = await offload(payer_lock.job_problem, manager.db, job)
        if problem:
            raise JobError(problem)


async def model_lock(manager, job, provider):
    """The last check, just before each send to a model provider, ComfyUI and paid alike (Task 31, model_rules.py):
    the job's organization may use the provider actually chosen, so a failover to another provider of the same model
    never crosses to a type it doesn't allow. The organization's choice is read at the job's first send and kept for the
    rest of it (its next clips, retries, failovers): a job already sent finishes. Refused: nothing is sent, and the job
    fails with its credits given back (_finish)."""
    from . import model_rules
    if paid_sent(job):   # sent before (its row says so, after a restart or a re-queue too): it finishes
        return
    find = getattr(manager, "model_org", None)
    if find is None:   # a stand-in queue (tests' helpers): no organizations
        return
    if "_model_org" not in job:
        job["_model_org"] = await offload(find, job.get("project_id"), job.get("org_id"))
    problem = model_rules.send_problem(job["_model_org"], ((provider or {}) if isinstance(provider, dict) else {}).get("kind"))
    if problem:
        raise JobError(problem)


async def _blocked(manager, job, model_id):
    """JobManager.blocked_providers, or nothing blocked for a stand-in queue (tests' helpers) that has none."""
    find = getattr(manager, "blocked_providers", None)
    return await find(job, model_id) if find is not None else (set(), "")


class Look:
    """What one look at the queue already knows (Task 45): jobs of the same model and organization not sent before
    share the answer of blocked_providers, and jobs of a model whose keys (less the blocked ones) have no room now are
    not asked about again. Both are for this look only: the next look asks afresh, and once a job of a model is started
    (or fails at once) that model's answers are asked again. model_lock and paid_lock before each send are unchanged."""

    def __init__(self):
        self.blocked = {}   # (model, project id, organization id) -> (blocked provider ids, words when every one is)
        self.full = set()   # (model, blocked provider ids) whose keys had no room now

    def started(self, model):
        self.blocked = {k: v for k, v in self.blocked.items() if k[0] != model}
        self.full = {k for k in self.full if k[0] != model}


class JobManager:
    def __init__(self, db, catalog, credits, outputs, notify, tmp_dir, node_path="", assets_dir=None):
        self.db = db
        self.assets_dir = Path(assets_dir) if assets_dir else None   # where a result kept for reuse is copied as an asset
        self.node_path = node_path      # the Node.js program that renders motion graphics
        self.storage = None       # where the input files are kept (references.keep_reference; main.py sets it)
        self.public_url = ""      # the studio's public address, for the providers' links (provider_links.py; main.py sets it)
        self.working = set()      # the jobs of models running now
        self.catalog = catalog
        self.credits = credits
        self.outputs = outputs          # where each user's finished work goes
        self.tmp_dir = Path(tmp_dir)    # working files of chained videos and clean voices
        self.notify = notify      # notify(user_id, library_changed=False)
        self.live = {}            # job id -> progress of the running job (not stored)
        self.premiere = {}        # one-time download token -> (owner, folder, file name, item ids, size) (edit/premiere)
        self.premiere_done = {}   # job id -> what its export holds and where it is downloaded (until it is downloaded)
        self.agent = None         # the agent's model, which writes the captions some image models need (main.py sets it)
        self.langfuse = None      # each finished job, as a span of its turn's trace (langfuse_trace.Sender; main.py sets it)
        self.finished = []        # functions(job, status) told when a job ends (aftercare.install: the agent checks its shots)
        self.say = None           # say(user_id, words) to a person's open pages (main.py sets it; Task 33's Home)
        self.previews = None      # previews.Previews: a filed video's small preview (main.py sets it; Task 48)
        self.ahead = None         # () -> the queue place of a plan's next step being queued now, or None (plans.py)
        self.edit_slots = {"here": None, "machine": None}   # the edit lane's jobs now: on this machine, on the second one
        self.editing = set()      # their tasks (ended with the lane's worker)
        self.wake = asyncio.Event()
        self.woken = 0   # wakes counted: a worker that read the count before it looked misses none (_idle)
        self.edits_woken = 0   # of them, the edit lane's (an edit ended): a look at the models' jobs goes on (_look)
        try:   # the loop the workers wait on: add() and pause() may be called from a database thread (db.offload)
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            self.loop = None
        # Which provider and key make each job (providers/router.py; main.py sets it).
        self.router = None
        # A job that was running when the app stopped can't be picked up again. Waiting jobs stay queued. A paid
        # model's job that was sent (or may have been) carries on at its provider and is charged there: it is queued
        # again, its credits still held, and followed by the id it was saved with, or sent again with the same
        # idempotency key and body to get that id back (_resume). ComfyUI's jobs fail as before.
        # A paid model made in one call (OpenRouter's pictures: paid and "once") is never sent again: it fails, refunded.
        for job in db.all("SELECT id, user_id, cost, provider FROM jobs WHERE status = 'running'"):
            if paid_sent(job) and not once_sent(job):
                db.run("UPDATE jobs SET status = 'queued', started = NULL, priority = CASE WHEN priority < 50 THEN 50 "
                       "ELSE priority END WHERE id = ?", (job["id"],))
                print("Job {}: was sent to a paid provider before the restart; it is followed again.".format(job["id"]))
                job_steps.restarted(db, job["id"], True)   # its step going on cut short, and a new wait (never raises)
                continue
            db.run("UPDATE jobs SET status = 'failed', error = ?, finished = ? WHERE id = ?",
                   ((openrouter_images.MAY_HAVE_MADE if paid_sent(job) else elevenlabs.MAY_HAVE_MADE) if once_sent(job)
                    else "The app was restarted before this job finished.",
                    time.time(), job["id"]))
            self._refund(job)
            job_steps.restarted(db, job["id"], False)
        self.steps_of = {}   # job id -> its steps' record while it is made (job_steps.Steps)

    # ------------------------------------------------------------ public

    def _queue(self):
        """Everyone's waiting and running jobs in queue order, read once: (the waiting ids of each lane in order, the
        running count of each lane, the rows). A job waits only behind the jobs of its own lane: renders behind renders,
        edits behind edits."""
        waiting, busy = {True: [], False: []}, {True: 0, False: 0}
        with as_everyone():   # where the user's jobs stand in the queue depends on everyone's
            queue = self.db.all("SELECT id, user_id, workflow, status FROM jobs WHERE status IN ('queued', 'running') ORDER BY " + QUEUE_ORDER)
        for r in queue:
            if r["status"] == "running":
                busy[edits.is_edit(r["workflow"])] += 1
            else:
                waiting[edits.is_edit(r["workflow"])].append(r["id"])
        return waiting, busy, queue

    @staticmethod
    def _place_of(job_id, workflow, waiting, busy):
        """A waiting job's place in its lane's queue (1 = next), or None when it is not waiting. A place counts the jobs
        ahead, whatever runs them."""
        servers = 1
        lane = edits.is_edit(workflow)
        if job_id not in waiting[lane]:
            return None
        return (waiting[lane].index(job_id) + busy[lane]) // (1 if lane else servers) + 1

    def places(self):
        """Task 47: the place of every waiting job, worked out once for everybody: {user id: {job id: place}}."""
        waiting, busy, queue = self._queue()
        found = {}
        for lane in (True, False):
            for at, job_id in enumerate(waiting[lane]):
                found[job_id] = (at + busy[lane]) // 1 + 1   # as _place_of: one server, edits one at a time
        by_user = {}
        for r in queue:
            if r["id"] in found:
                by_user.setdefault(r["user_id"], {})[r["id"]] = found[r["id"]]
        return by_user

    def _shown(self, row, user_id, now, waiting, busy, shut):
        """One job of the user's as the snapshot gives it, or None when it is no longer theirs to follow."""
        if row["project_id"] and self._shut_out(user_id, row["project_id"], shut):
            return None   # made in an organization they left: it finishes into the project, and is no longer theirs to follow
        live = self.live.get(row["id"], {})
        row["settings"] = json.loads(row["settings"])
        row.update(step=live.get("step", 0), steps=live.get("steps", 0), node=live.get("node", ""),
                   clip=live.get("clip", 0), clips=live.get("clips", 0), eta_seconds=self._eta(row, live, now),
                   position=self._place_of(row["id"], row["workflow"], waiting, busy))
        if row["status"] == "failed":   # why, in words its owner reads (the canvas shows a failed job)
            row["reason"] = errors.for_user(row["error"])
        elif row["status"] in ("queued", "running") and model_down.reason_of(model_down.kept(), row["workflow"]):
            row["down"] = model_down.job_note(row["workflow"], self._model_title(row["workflow"]))   # Task 54: said at once
        if row.get("provider") is not None:   # what the provider charged in dollars is for admins only
            row["provider"] = {k: v for k, v in note_of(row).items() if k not in ("cost_usd", "idempotency")}
        del row["hidden"], row["user_id"]
        row.pop("slowest_step", None)   # where the time went is the console's alone (Task 56; never read here)
        return row

    def snapshot(self, user_id):
        now = time.time()
        try:
            model_down.fresh(self.db, now)   # Task 54: which models cannot run now (kept 30 s), for _shown
        except Exception as error:
            print("Which models are down could not be read: {}".format(error))
        waiting, busy, _ = self._queue()
        jobs, shut = [], {}
        # The latest 40, and however many more are waiting, running or just finished: the canvas holds each one's place
        # until what it made comes in, so a job left off this list would see its result land at the bottom instead.
        # (Three lookups joined, each on an index of its own: one OR over them read every job of the user.)
        for row in self.db.all(
                "SELECT " + job_steps.job_columns(self.db) + " FROM jobs WHERE id IN ("   # never the steps' record (Task 56)
                "SELECT id FROM jobs WHERE user_id = ? AND hidden = 0 AND status IN ('queued', 'running') "
                "UNION SELECT id FROM jobs WHERE user_id = ? AND hidden = 0 AND finished > ? "
                "UNION (SELECT id FROM jobs WHERE user_id = ? AND hidden = 0 ORDER BY created DESC LIMIT 40)) "
                "ORDER BY created DESC", (user_id, user_id, now - JUST_FINISHED, user_id)):
            shown = self._shown(row, user_id, now, waiting, busy, shut)
            if shown is not None:
                jobs.append(shown)
        return jobs

    def _model_title(self, workflow):
        """A model's name for a job's words: the provider's name of it, else its id in words."""
        model_id = provider_workflows.model_id_of(workflow)
        router = getattr(self, "router", None)
        try:
            return router.name_of(model_id) if router is not None and model_id else ""
        except Exception:
            return ""

    def one(self, user_id, job_id):
        """Task 47: one job of the user's as the snapshot gives it (the live message's `job`), or {"id", "gone": True}
        when it is not on their list any more (taken off, or no longer theirs to follow)."""
        row = self.db.one("SELECT " + job_steps.job_columns(self.db) + " FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id))
        if row is None or row["hidden"]:
            return {"id": job_id, "gone": True}
        waiting, busy = ({True: [], False: []}, {True: 0, False: 0})
        if row["status"] == "queued":   # only a waiting job has a place: the queue is read for it alone
            waiting, busy, _ = self._queue()
        return self._shown(row, user_id, time.time(), waiting, busy, {}) or {"id": job_id, "gone": True}

    def progress_of(self, job_id):
        """Task 47: a running job's progress, from memory only (no database call): {"id", "step", "steps", "node", "clip",
        "clips", "eta_seconds"}, or None when it is not running here."""
        live = self.live.get(job_id)
        if live is None:
            return None
        now = time.time()
        facts = {"status": "running", "est_seconds": live.get("est_seconds"), "started": live.get("started") or now}
        return {"id": job_id, "step": live.get("step", 0), "steps": live.get("steps", 0), "node": live.get("node", ""),
                "clip": live.get("clip", 0), "clips": live.get("clips", 0), "eta_seconds": self._eta(facts, live, now)}

    def _org_gone(self, project_id):
        """Whether the project (or module) is in an organization that is deleted. Run inside the job's own transaction:
        the organization's row is share-locked until the job is in, so a delete (orgs.delete, FOR UPDATE) either comes
        first and is seen here, or waits and then finds the job running (and refuses)."""
        with as_everyone():
            row = self.db.one("SELECT o.deleted FROM projects q JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) "
                              "JOIN organizations o ON o.id = t.org_id WHERE q.id = ? FOR SHARE OF o", (project_id,))
        return bool(row and row["deleted"])

    def _shut_out(self, user_id, project_id, seen):
        """Whether the user is no longer let into this organization's project, or it is in Recently deleted (asked once
        per project and snapshot)."""
        if project_id not in seen:
            from . import sharing
            seen[project_id] = sharing.deleted(self.db, project_id) or (   # in Recently deleted (Task 55): closed to everyone
                sharing.in_org_project(self.db, project_id) and sharing.role_in(self.db, user_id, project_id)[0] is None)
        return seen[project_id]

    def add(self, user_id, name, workflow_id, settings, summary, est_seconds, cost=0, project_id=None, seconds=None,
            during_maintenance=False, payer=None, note="", cap=True, priority=0, submission="", submission_hash="",
            made_on=None):
        """Queue a job and, when it costs something, charge it in the same transaction (Credits.charge, the one path):
        the job and its charge are written together or not at all. `payer` (credits.Payer): who pays, decided by the
        project; a job with a price and no payer is refused (nothing is charged to a person). `cap`: the person's limits
        hold (False only for a Studio admin's run again). The credits are held for the job until it finishes or is
        refunded (to the same payer). `seconds` is the length of the result asked for, which the price is based on.
        Under maintenance it is refused, unless it is `during_maintenance` (an admin's test run, which is what
        maintenance is for). priority: below 0 for background work (a batch's rows,
        batch.ROW_PRIORITY), which every other waiting job goes ahead of. `submission` (Task 41): the page's id of one
        press of Generate; a second job of this person's with it is never written (the unique index jobs_submission_once,
        inside this transaction, so its charge goes with it): Repeated, with the first one's id. `submission_hash`: a hash
        of what that press sent (studio.promise_digest), kept with it."""
        from .credits import _payer_needed
        # Task 54: a stand-in is never taken from settings that came from outside (a page, a plan, a retry, a retake):
        # only POST /api/jobs/{id}/stand-in sets it, through `made_on` {"model", "workflow"}, after its own checks
        if isinstance(settings, dict):
            settings.pop("stand_in", None)
            settings.pop("made_on", None)
            if made_on:
                settings["stand_in"], settings["made_on"] = made_on["model"], made_on["workflow"]
        if cost and cost > 0:
            _payer_needed(payer)   # before anything: no organization, no paid work (sharing.OLDER)
        closed = health.maintenance(self.db)
        if closed and not during_maintenance:
            raise Closed(closed["text"])
        stop = guardrails.stop_problem(self.db)   # the studio's stop (guardrails.py): no new work
        if stop:
            raise HTTPException(503, stop)
        from . import project_assets
        refused = project_assets.job_problem(self.db, project_id, workflow_id, settings)   # a project's Assets makes assets only, no video
        if refused:
            raise HTTPException(409, refused)
        refused = self.model_problem(workflow_id, project_id, payer)   # the organization's models (Task 31)
        if not refused and made_on:   # and the stand-in's (Task 54)
            refused = self.model_problem(made_on["workflow"], project_id, payer)
        if refused:
            raise HTTPException(409, refused)
        if moderation.refusal(self.db, user_id, settings):   # a prompt with words the studio does not make
            raise HTTPException(400, "This prompt can't be made here. Change its words and try again.")
        # The turn it belongs to, for Langfuse: the one the agent planned it in (a plan's step carries it to its
        # approval), else the one queueing it now.
        settings["turn"] = langfuse_trace.job_turn(settings) or traces.mark()
        shot = settings.get("shot") if isinstance(settings.get("shot"), dict) else {}
        if self.langfuse is not None and isinstance(settings.get("parent"), int) and int(shot.get("take") or 1) >= 2:
            # Langfuse: a shot made again (a retake after a failed review, or another take the user asked for)
            self.langfuse.item_score(settings["parent"], "retaken", 1, "retaken-{}".format(settings["parent"]))
        job_id = uuid.uuid4().hex[:12]
        plan, step = QUEUEING.get() or (None, None)   # a plan's step: recorded in the same write that queues it
        submission = str(submission or "")[:64]
        submission_hash = str(submission_hash or "")[:64] if submission else ""
        try:
            with self.db.transaction():
                if cost and cost > 0:   # the payer's rows first (credits._lock), before anything here names them
                    self.credits.hold(payer)
                # its organization deleted meanwhile: nothing more is made there (checked and filed in one transaction)
                if project_id and self._org_gone(project_id):
                    raise HTTPException(409, "This project's organization was deleted.")
                if plan is not None:
                    self._plan_running(plan)
                self._number_take(project_id, settings)   # Task 52A: a take's number, given here once, under a lock
                self.db.run(
                    "INSERT INTO jobs (id, user_id, name, workflow, kind, settings, summary, status, est_seconds, cost, "
                    "credits_required, credits_reserved, seconds_requested, project_id, run, created, plan_id, plan_step, org_id, priority, "
                    "submission, submission_hash) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (job_id, user_id, name, workflow_id, workflow_id.split("/", 1)[0], json.dumps(settings), summary,
                     est_seconds, cost, cost, cost, seconds, project_id, str(settings.get("run_of") or settings.get("run") or "")[:32], time.time(),
                     plan, step, payer.org_id if payer is not None else None, int(priority), submission, submission_hash))
                if cost and cost > 0:   # the charge: limits, balance and event, with the job, in this one transaction
                    self.credits.charge(payer, cost, "generation", job_id=job_id, note=note, cap=cap)
        except self.db.psycopg.errors.UniqueViolation as clash:
            # the same press of Generate, sent twice at the same moment: the first one's job stands, this one is undone
            if not submission or getattr(clash.diag, "constraint_name", None) != "jobs_submission_once":
                raise
            first = submission_job(self.db, user_id, submission)
            if first is None:
                raise
            raise Repeated(first["id"])
        if cost and cost > 0:
            self.credits._changed(payer.org_id)   # once it is kept: its people's pages read the committed balance
        self._wake()
        self.notify(user_id)
        return job_id

    def _number_take(self, project_id, settings):
        """Inside add's transaction: a take 2 or later of a shot (a retake, a change: settings "shot" with take >= 2 or
        "change_of") gets the number above the shot's highest take in the module, made or queued, under a lock on the
        shot, so two takes queued at once never share a number. Past memory.clean_shot's 9 it is refused, said."""
        changed = settings.get("change_of")
        if isinstance(changed, int) and not isinstance(changed, bool):   # a change: a take of the shot it changes
            with as_everyone():   # a teammate's take of this module too (the module match keeps it in the module)
                old = self.db.one("SELECT id, settings FROM generations WHERE id = ? AND project_id = ?", (changed, project_id))                     if project_id else None
            if old is None:
                settings.pop("change_of", None)   # only a result of this module
            else:
                made = old["settings"] if isinstance(old["settings"], dict) else json.loads(old["settings"] or "{}")
                kept = memory.clean_shot(made.get("shot"))
                settings["shot"] = {"id": kept["id"] if kept else "c{}".format(old["id"]), "take": 2}
                settings["placement_group"] = placement.group_of(made, old["id"])   # stacked with the old take
        shot = settings.get("shot") if isinstance(settings.get("shot"), dict) else {}
        if not project_id or not shot.get("id") or not (int(shot.get("take") or 1) >= 2 or isinstance(settings.get("change_of"), int)):
            return
        self.db.one("SELECT pg_advisory_xact_lock(hashtext(?))", ("take:{}:{}".format(project_id, shot["id"]),))
        high = 1
        with as_everyone():   # every member's takes of the shot in this module, made or queued, not only the caller's
            rows = self.db.all(
                "SELECT settings->'shot'->>'take' AS take FROM generations WHERE project_id = ? AND settings->'shot'->>'id' = ? "
                "UNION ALL SELECT settings->'shot'->>'take' FROM jobs WHERE project_id = ? AND settings->'shot'->>'id' = ? "
                "AND status NOT IN ('failed', 'cancelled')", (project_id, shot["id"], project_id, shot["id"]))
        for row in rows:
            if str(row["take"] or "").isdigit():
                high = max(high, int(row["take"]))
        if high >= TAKES_MOST:
            raise TakesFull(409, TAKES_FULL)
        settings["shot"] = dict(shot, take=high + 1)

    def _plan_running(self, plan_id):
        """Inside add's transaction, for a plan's step (Task 42): the plan must still be running, else _Stopping and
        nothing is queued or charged. Its row stays locked until the job is in, so a Stop (agent_stop.stop: the plan to
        "stopping", then its waiting and running jobs cancelled) either comes first and is seen here, or waits for this
        job and then finds it to cancel. Locked FOR UPDATE, not FOR SHARE: a paid step locks the same row FOR UPDATE in
        this transaction (credits._charge_plan), and taking the strong lock at once means it is never upgraded while a
        Stop's update waits on it. Order: the payer's rows (credits.hold, before this), then the plan, as in
        plans._reserve and plans._finish."""
        with as_everyone():
            row = self.db.one("SELECT state FROM agent_plans WHERE id = ? FOR UPDATE", (plan_id,))
        if row is None or row["state"] != "running":
            raise _Stopping()

    def model_org(self, project_id, org_id=None):
        """The organization whose model choice a job follows (model_rules.py): its project's, else its payer's. None
        for work in no organization (the console's own test run of a workflow)."""
        from . import model_rules
        return model_rules.org_of_project(self.db, project_id) if project_id else model_rules.org_by_id(self.db, org_id)

    def model_problem(self, workflow_id, project_id, payer=None):
        """Why this job's model may not be used in its organization (Task 31), or None. Edits never have one."""
        from . import model_rules
        if not model_rules.is_model(workflow_id):
            return None
        org = self.model_org(project_id, payer.org_id if payer is not None else None)
        if not org or (org.get("model_source") or "both") == "both":
            return None
        providers = getattr(self.catalog, "providers", None)
        wf = providers.get(workflow_id) if providers is not None else None
        return model_rules.problem(org, workflow_id, wf)

    async def blocked_providers(self, job, model_id):
        """(provider ids of a kind the job's organization may not use, words when that is every provider of the model):
        the router never picks those, not even on a failover (Task 31). Read fresh, not kept: the last check before
        each send is model_lock."""
        from . import model_rules
        if self.router is None or paid_sent(job):
            return set(), ""
        org = await offload(self.model_org, job.get("project_id"), job.get("org_id"))
        choice = (org or {}).get("model_source") or "both"
        if choice == "both":
            return set(), ""
        every = await offload(self.router.candidates, model_id)
        blocked = {c["provider"]["id"] for c in every
                   if not model_rules.allows(choice, model_rules.kind_source(c["provider"]["kind"]))}
        if every and all(c["provider"]["id"] in blocked for c in every):
            return blocked, model_rules.not_here(org.get("name"))
        return blocked, ""

    def stop_disallowed(self, org_id, known_only=False):
        """After an organization's model choice changed (the console): each of its jobs still waiting (not sent) whose
        model it may no longer use stops, with the reason, and its credits come back once (_refund's guarded update).
        A job already sent finishes. Returns the jobs stopped (the caller tells their followers: tell_ended).
        `known_only`: only jobs whose model is offered now (the start's sweep: a model the list could not read is left
        to the queue, never stopped for that)."""
        from . import model_rules
        stopped = []
        for job in self.waiting_disallowed(org_id, known_only=known_only):
            words = model_rules.not_here(job["org_name"])
            with self.db.transaction(), as_everyone():   # its people's jobs; stopped and refunded together
                stopped_now = self.db.change("UPDATE jobs SET status = 'failed', error = ?, finished = ? WHERE id = ? "
                                             "AND status = 'queued'", (words, time.time(), job["id"]))
                if stopped_now:
                    job_steps.ended_waiting(self.db, job["id"], ("failed",))   # a re-queued one's open wait (Task 56)
                    self._refund(job)
            if stopped_now:
                self.notify(job["user_id"], job=job["id"], now=True)   # Task 47: that one job, ended
                stopped.append(dict(job, status="failed", error=words))
        return stopped

    async def stop_moved(self):
        """Once at the start (Task 34): every organization not on Both (0049 moved them all to ComfyUI models only)
        has its waiting jobs on models it may not use stopped, with their credits back once, as a change on the
        console does. Asked again, it finds nothing more. Returns how many it stopped."""
        providers = getattr(self.catalog, "providers", None)
        if providers is not None:
            await providers.refresh(force=True)   # the models' list, so each job's model is known
        def moved():
            with as_everyone():
                return self.db.all("SELECT id FROM organizations WHERE model_source <> 'both' AND deleted IS NULL")
        rows = await offload(moved)
        stopped = 0
        for row in rows:
            for job in await offload(self.stop_disallowed, row["id"], True):
                stopped += 1
                await self.tell_ended(job, "failed")   # a plan's step it was is "not made", with the reason
        if stopped:
            print("Stopped {} waiting job{} on models their organization may not use, with the credits back.".format(
                stopped, "" if stopped == 1 else "s"))
        return stopped

    def waiting_disallowed(self, org_id, choice=None, known_only=False):
        """The jobs of an organization's projects still waiting whose model `choice` (else its saved one) does not
        allow."""
        from . import model_rules
        with as_everyone():
            org = self.db.one("SELECT id, name, model_source FROM organizations WHERE id = ?", (org_id,))
            if org is None:
                return []
            choice = choice or org["model_source"]
            if choice == "both":
                return []
            rows = self.db.all(
                "SELECT j.* FROM jobs j JOIN projects q ON q.id = j.project_id "
                "JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) WHERE t.org_id = ? AND j.status = 'queued' "
                "UNION SELECT j.* FROM jobs j WHERE j.project_id IS NULL AND j.org_id = ? AND j.status = 'queued'",
                (org_id, org_id))
        providers = getattr(self.catalog, "providers", None)
        found = []
        for job in rows:
            if not model_rules.is_model(job["workflow"]) or paid_sent(job):
                continue
            wf = providers.get(job["workflow"]) if providers is not None else None
            if wf is None and known_only:
                continue
            if not model_rules.allows(choice, model_rules.source_of(wf)):
                found.append(dict(job, org_name=org["name"]))
        return found

    def remove(self, user_id, job_id, confirm=False):
        """Cancel a waiting or running job, or take a finished one off the list. A paid model's job that was sent is
        made and charged anyway: without `confirm` it raises StillCharged (STILL_CHARGED, for the person to answer);
        with it, it stops waiting: the job leaves the list, is still followed, and its clip is filed in the library
        when done. Its credits are not given back (it is charged), and the key's daily cap counts it.
        Returns what it did (Task 42), always truthy, False when there is no such job of the person's: "cancelled" (it was
        waiting: cancelled and refunded now, or by whoever cancelled it at the same moment), "stopping" (running: its
        worker stops it and gives its credits back then), "let_go" (a paid clip no longer waited for), "hidden" (an
        ended job taken off the list), "ended" (it ended while this looked)."""
        job = self.db.one("SELECT id, user_id, status, cost, provider FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id))
        if job is None:
            return False
        if job["status"] in ("queued", "running") and paid_sent(job):
            if not confirm:
                raise StillCharged(STILL_CHARGED)
            note = dict(note_of(job), let_go=True)
            self.live.setdefault(job_id, {})["let_go"] = True
            self.db.run("UPDATE jobs SET hidden = 1, provider = ? WHERE id = ?", (json.dumps(note), job_id))
            self.notify(user_id)
            return "let_go"
        did = "hidden"
        if job["status"] == "queued":
            # only while it is still waiting: a worker that took it meanwhile runs it (and settles it) instead. Cancelled
            # and refunded in one transaction: a second cancel at the same moment waits for it, then finds it settled.
            with self.db.transaction():
                cancelled = self.db.change("UPDATE jobs SET status = 'cancelled', finished = ? WHERE id = ? AND status = 'queued'",
                                           (time.time(), job_id))
                if cancelled:
                    self._refund(job)
            if cancelled:
                did = "cancelled"
            else:
                now = self.db.one("SELECT status FROM jobs WHERE id = ?", (job_id,))
                now = now["status"] if now else ""
                did = {"cancelled": "cancelled", "running": "stopping"}.get(now, "ended")
                if did != "cancelled":
                    self.live.setdefault(job_id, {})["cancel"] = True
        elif job["status"] == "running":
            self.live.setdefault(job_id, {})["cancel"] = True  # the worker stops following it on its next look
            did = "stopping"
        else:
            self.db.run("UPDATE jobs SET hidden = 1 WHERE id = ?", (job_id,))
        self.notify(user_id)
        return did

    async def run_forever(self, local=False):
        """Take the waiting jobs of one lane. There are two lanes, each with its own worker: the models' jobs, each given
        a provider key as soon as one is free (_place_renders), and edits (`local`), one at a time on this machine,
        oldest first, which never wait behind a model's job. While this machine's edit is running, an ordinary render
        waiting behind it (a project film, a scene of one again, an export) may start with the second render machine
        when it is switched on and free (render_machines.py: LUFI first, Zoro only when it answers and ComfyUI is idle
        there); its render is made there, everything else of it here, and it falls back to this machine."""
        if not local:
            return await self._place_renders()
        self._sweep_exports()
        try:
            await self._edit_lane()
        finally:   # the worker stopped (the studio stops): so do the edits it started, as when it ran them itself
            for task in list(self.editing):
                task.cancel()

    async def _edit_lane(self):
        while True:
            seen = self.woken   # before the look below: a wake after it is never lost
            taken = [j for j in self.edit_slots.values() if j is not None]
            waiting = await self.db.aall("SELECT {} FROM jobs WHERE status = 'queued' AND workflow LIKE 'edit/%' {}ORDER BY {} LIMIT {}".format(
                job_steps.job_columns(self.db), "AND id NOT IN ({}) ".format(", ".join("?" * len(taken))) if taken else "", QUEUE_ORDER, EDIT_LOOK), tuple(taken))
            if not waiting:
                await self._idle(seen)
                continue
            if self.edit_slots["here"] is None:
                self._edit_on(waiting[0], "here", None)
                continue
            if self.edit_slots["machine"] is None and await offload(render_machines.switched_on, self.db):
                job = next((j for j in waiting if self._machine_may_make(j)), None)
                if job is not None:
                    machine = await render_machines.usable(self.db, self.router, lambda: self.edit_slots["here"] is not None)
                    if machine is not None:
                        self._edit_on(job, "machine", machine)
                        continue
                    await self._idle(seen, MACHINE_LOOK)   # it may be free in a moment (ComfyUI's queue, its health)
                    continue
            await self._idle(seen)

    def _edit_on(self, job, slot, machine):
        """Start an edit in one of the lane's slots, in a task of its own: on the second render machine (`machine`,
        render_machines.MACHINE in that task alone) or on this one. The slot is free again, and the lane woken, when
        it ends however it ends."""
        self.edit_slots[slot] = job["id"]

        async def run():
            if machine is not None:
                render_machines.MACHINE.set(machine)
            try:
                await self._start(job, None, local=True)
            finally:
                self.edit_slots[slot] = None
                self._woke(edit=True)
        task = asyncio.ensure_future(run())
        self.editing.add(task)
        task.add_done_callback(self.editing.discard)

    @staticmethod
    def _machine_may_make(job):
        """Whether an edit is an ordinary render the second machine can make: a project film (or a scene of one again)
        as MP4, WebM or GIF, or an export that isn't PNG frames. (A WebGPU item is found later and renders here.)"""
        try:
            settings = json.loads(job["settings"]) if isinstance(job["settings"], str) else job["settings"]
        except ValueError:
            return False
        if job["workflow"] == "edit/html":
            return bool(settings.get("project_dir")) and not settings.get("frames") and settings.get("format") in ("mp4", "webm", "gif")
        return job["workflow"] == exports.WORKFLOW and settings.get("format", "mp4") in render_machines.render_wire.FORMATS

    async def _place_renders(self):
        """The models' worker. Each look goes through the waiting jobs in queue order and starts every one that a key
        which can make it has room for (the router's pick: the least busy). A job that has to wait (every key that
        could is busy, resting or over its cap) does not hold up the ones behind it that other keys can make; when its
        keys free up it is first again, as it is ahead of them. A job no key could ever make fails at once, saying why.
        A look reads the waiting jobs LOOK_AHEAD at a time, up to LOOK_MOST, and goes on down the list after a start; it
        begins again from the top only when a slot was freed or a job was added meanwhile (self.woken)."""
        while True:
            seen = self.woken   # before the looks below: a wake after them is never lost
            # An admin can pause the models' jobs (while a provider is being changed, say). Edits keep running.
            if await offload(self.paused):
                await self._idle(seen, 5)
                continue
            started, soon, capped = await self._look(seen)
            if started and capped:   # jobs past the last one looked at: look again (from the top) for them
                continue
            await self._idle(seen, soon)   # at once when anything woke the queue during the look

    async def _look(self, seen):
        """One look at the waiting models' jobs, in queue order (QUEUE_ORDER), page by page: (jobs started, seconds to
        look again for a held plan's shot or None, whether the look stopped at LOOK_MOST). It stops early, to begin
        again from the top, when a wake came after it began (a render slot freed, a job added, a cancel met); an edit
        that ended meanwhile (the edit lane's wake) does not make it begin again. (`seen`: the worker's count before
        the look; a wake after it, whatever it was, makes the worker look again once this look ends: _idle.)"""
        look, looked, started, soon, held = Look(), [], 0, None, None
        # what makes the look begin again: a wake that isn't the edit lane's (a render slot freed, a job added, a cancel)
        # after the look began (one before it is seen by the look itself, and by _idle after it)
        others = self.woken - self.edits_woken
        while len(looked) < LOOK_MOST:
            waiting = await self._waiting_page(looked)
            if not waiting:
                break
            if not looked:
                # A plan ahead of them is queueing its next shot (the one before it was just made): that shot goes
                # first, so what was asked for after the plan waits the moment it takes. What was put first (priority)
                # does not.
                held = self.ahead() if self.ahead else None
            for job in waiting:
                looked.append(job["id"])
                if held is not None and held < job.pop("queue_at") and not job["priority"]:
                    soon = 1
                    continue
                job.pop("queue_at", None)
                server, problem = await self._place(job, look)
                if problem or server is not None:
                    # nothing could ever make it (problem): it fails now, its credits given back; else it starts
                    await self._start(job, server if not problem else None, problem=problem)
                    started += 1
                    look.started(provider_workflows.model_id_of(job["workflow"]))
                if self.woken - self.edits_woken != others:   # a render slot freed, a job added or cancelled: from the top
                    return started, soon, False
            if len(waiting) < LOOK_AHEAD:
                break
        return started, soon, len(looked) >= LOOK_MOST

    async def _waiting_page(self, looked):
        """The next LOOK_AHEAD waiting models' jobs in queue order, past those this look went through (`looked`, by id:
        a job started or cancelled meanwhile shifts nothing)."""
        skip = "AND id NOT IN ({}) ".format(", ".join("?" * len(looked))) if looked else ""
        return await self.db.aall(
            "SELECT {}, {} AS queue_at FROM jobs WHERE status = 'queued' AND workflow NOT LIKE 'edit/%' {}ORDER BY {} LIMIT {}".format(
                job_steps.job_columns(self.db), QUEUE_AT, skip, QUEUE_ORDER, LOOK_AHEAD), tuple(looked))

    async def _not_ready(self, job, error):
        """The provider refused to start a job only because it was not ready yet (the reference pictures just sent were
        still being registered): nothing was made or charged. The job is queued again NOT_READY_WAIT seconds later, its
        credits still held, at most NOT_READY_TRIES times, instead of failing (a plan's next shot waits on it). Returns
        whether it was."""
        said = str(error or "").lower()
        if not any(word in said for word in NOT_READY):
            return False
        settings = job["settings"] if isinstance(job["settings"], dict) else {}
        tries = int(settings.get("not_ready_tries") or 0)
        if tries >= NOT_READY_TRIES:
            return False
        settings = dict(settings, not_ready_tries=tries + 1)
        dropped = await self._drop_frames(job, settings) if tries >= 1 else ""
        print("Job {}: the provider was not ready ({}); queued again in {} s ({} of {}){}.".format(
            job["id"], error, NOT_READY_WAIT, tries + 1, NOT_READY_TRIES, " " + dropped if dropped else ""))
        rec = job_steps.of(self, job)   # a new wait from now: the time until it is queued again, and in the queue
        rec.begin(job_steps.WAIT, why="The provider was not ready yet: queued again {} s later.".format(NOT_READY_WAIT))

        async def later():
            await asyncio.sleep(NOT_READY_WAIT)
            try:   # written before the queue reads the job again (a save that hangs is not waited for long)
                await asyncio.wait_for(rec.saved(), 5)
            except asyncio.TimeoutError:
                pass
            if (self.live.get(job["id"]) or {}).get("cancel"):   # cancelled meanwhile (remove): not queued again
                self.live.pop(job["id"], None)
                ended = time.time()
                rec.end("cancelled", at=ended)   # the wait it was cancelled in (Task 56)
                await offload(self._refund, job)   # settled before it is seen ended, as in _finish
                if await self.db.achange("UPDATE jobs SET status = 'cancelled', error = ?, finished = ? WHERE id = ? "
                                         "AND status = 'running'", (PROVIDER_CANCELLED_FREE, ended, job["id"])):
                    self.notify(job["user_id"], job=job["id"], now=True)
                    await self.tell_ended(job, "cancelled")
                return
            await self.db.arun("UPDATE jobs SET status = 'queued', started = NULL, error = '', settings = ?, "
                               "priority = CASE WHEN priority < 50 THEN 50 ELSE priority END WHERE id = ? AND status = 'running'",
                               (json.dumps(settings), job["id"]))
            self.notify(job["user_id"], job=job["id"])   # waiting again, with its place
            self._wake()
        task = asyncio.ensure_future(later())   # its slot is free meanwhile; the job shows as still being made
        self.waiting_again = getattr(self, "waiting_again", set())
        self.waiting_again.add(task)   # held until done: a task nobody holds may be collected half-way
        task.add_done_callback(self.waiting_again.discard)
        return True

    async def _drop_frames(self, job, settings):
        """A clip given a first or last frame and reference pictures that the provider will not start ("references
        registering", again and again: Seedance with a frame and references) is sent with its references only, the way
        such shots are made (its prompt cites them). Changes `settings`; returns what was done, in words, or ""."""
        try:
            schema = workflows.describe(await self.catalog.load(job["workflow"]))
        except workflows.WorkflowError:
            return ""
        refs = {slot: given for slot, given in (settings.get("refs") or {}).items() if given}
        slots = schema.get("slots") or {}
        frames = {slots.get("first_frame"), slots.get("last_frame")} & set(refs)
        pictures = {r["id"] for r in schema["refs"] if r["kind"] == "image"} - frames
        if not frames or not set(refs) & pictures:
            return ""
        for slot in frames:
            refs.pop(slot)
        settings["refs"] = refs
        settings["frames_dropped"] = sorted(frames)
        return "without its first or last frame, from its references only"

    async def _place(self, job, look=None):
        """Where one waiting job goes now: (the key the router took for it, or None while it waits; why nothing could
        ever make it, or ""). `look`: what this look at the queue already knows (Look)."""
        if self.router is None or not provider_workflows.is_provider_id(job["workflow"]):
            return None, NOT_A_MODEL.format(job["workflow"])
        return await self._place_provider(job, look)

    async def _place_provider(self, job, look=None):
        """A provider's model: the key the router picks (providers/router.py), taken for this job at once. It waits
        while every key that could is busy, resting or over its cap; it fails now when none ever could. A paid job that
        was sent before a restart goes back to the very key it was sent with (its idempotency key is that key's).
        Within one `look`, jobs of the same model and organization share the blocked providers' answer, and once a
        model's keys had no room the jobs after it wait without asking the router again (Look)."""
        model = provider_workflows.model_id_of(job["workflow"])
        if paid_sent(job):
            return await self._place_resumed(job, model)
        same = (model, job.get("project_id"), job.get("org_id"))
        if look is not None and same in look.blocked:
            blocked, refused = look.blocked[same]
        else:
            blocked, refused = await _blocked(self, job, model)
            if look is not None:
                look.blocked[same] = (blocked, refused)
        if refused:
            return None, refused
        room = (model, frozenset(blocked))
        if look is not None and room in look.full:
            return None, ""
        choice, problem = await offload(self.router.pick, model, (), blocked)
        if problem:
            return None, problem
        if choice is None:
            if look is not None:
                look.full.add(room)
            return None, ""
        self.router.take(choice, job["id"])
        return {"name": choice["provider"]["name"], "choice": choice}, ""

    async def _place_resumed(self, job, model):
        """The key a paid job was sent with, taken again when it has room; PAID_KEY_GONE when it can't be used."""
        key_id = note_of(job).get("key_id")
        every = await offload(self.router.candidates, model)
        choice = next((c for c in every if c["key"]["id"] == key_id), None)
        if choice is None:
            return None, PAID_KEY_GONE
        if self.router.busy(key_id) >= self.router.allowed(choice["key"]):
            return None, ""
        self.router.take(choice, job["id"])
        return {"name": choice["provider"]["name"], "choice": choice}, ""

    async def _start(self, job, server, local=False, problem=""):
        """Start one job taken from the queue: an edit here (`local`, waited for), a model's job on the key the router
        took (`server`, on its own while the worker places the next), or one nothing can make (`problem`), which fails
        at once."""
        job["settings"] = json.loads(job["settings"])
        job["started"] = time.time()
        # its progress (not stored); when it started and its estimate too, so its progress is told from memory (progress_of)
        self.live[job["id"]] = {"step": 0, "steps": 0, "titles": {}, "started": job["started"], "est_seconds": job.get("est_seconds")}
        if problem:
            job["unplaced"], name = problem, ""
        elif server is not None:
            name = server["name"]   # the provider, as Servers & APIs → Providers names it
            job["choice"] = server["choice"]   # the key the router took for it
        else:   # an edit: the machine it runs on, as the Pricing section names it (what it draws is costed by that name)
            found = await self.db.aone("SELECT name FROM servers WHERE renders = 0 AND active = 1 ORDER BY id LIMIT 1")
            name = found["name"] if found else ""
        # taken only while it still waits: one cancelled (and refunded) meanwhile is dropped, never run
        if not await self.db.achange("UPDATE jobs SET status = 'running', started = ?, server = ? WHERE id = ? AND status = 'queued'",
                                     (job["started"], name, job["id"])):
            self.live.pop(job["id"], None)
            if job.get("choice") is not None and self.router is not None:
                self.router.release(job["choice"], job["id"])
            self._woke(edit=local)
            return
        job["server"] = name
        if "steps" not in job:   # the queue's read leaves the record out: a job put back in the queue continues its own
            try:
                found = await self.db.aone("SELECT steps FROM jobs WHERE id = ?", (job["id"],))
                job["steps"] = found["steps"] if found else None
            except Exception as problem:   # recording never stops a job
                print("Job {}: its earlier steps could not be read: {}".format(job["id"], problem))
        self._taken(job, local)
        await offload(self._notify_all_waiting, job["user_id"], job["id"])
        if local:
            await self._work(job, local)
            return
        task = asyncio.ensure_future(self._work(job, local))
        self.working.add(task)
        task.add_done_callback(self.working.discard)

    def _taken(self, job, local):
        """Task 56: the job's record of steps, as it is taken: its wait in the queue ends (the one it was put back for,
        or the first, from when it was added), and its preparing (an edit's making) begins. Never raises."""
        try:
            rec = job_steps.Steps(self.db, job["id"], job.get("steps"))
            self.steps_of[job["id"]] = rec
            at = job["started"]
            waiting = rec._open()
            if waiting is None or waiting["step"] != job_steps.WAIT:
                ends = [r["end"] for r in rec.rows if isinstance(r.get("end"), (int, float))]
                since = max(ends) if ends else job.get("created")
                rec._add({"step": job_steps.WAIT, "start": since if isinstance(since, (int, float)) else at, "end": None})
            rec.begin(job_steps.MAKING if local else job_steps.PREPARING, at=at)
        except Exception as problem:
            print("Job {}: its steps could not be started: {}".format(job.get("id"), problem))

    async def _work(self, job, local):
        """Run one job that was taken from the queue, and record how it ended."""
        try:
            await self._finish(job, local)
        finally:
            if job.get("choice") is not None and self.router is not None:   # the provider key it held
                self.router.release(job["choice"], job["id"])
            self._woke(edit=local)   # its slot is free again

    async def _finish(self, job, local):
        status, error = "done", None
        try:
            if job.get("unplaced"):
                raise JobError(job["unplaced"])
            if not local and isinstance(job["settings"].get("caption"), dict):
                await self._captions(job)
            await self._run(job)
        except Cancelled:
            status = "cancelled"
            live = self.live.get(job["id"]) or {}
            if live.get("provider"):
                error = PROVIDER_CANCELLED_FREE if live.get("charged") is False else PROVIDER_CANCELLED
        except (JobError, workflows.WorkflowError, media.MediaError, motion.MotionError, sequence.SequenceError) as e:
            status, error = "failed", str(e)
        except NoProvider as e:   # no key could ever make it: said as the router says it
            status, error = "failed", str(e)
        except provider_base.ProviderError as e:   # the provider's own words (a test key: "Test mode: would cost …")
            status, error = "failed", "{}: {}".format(PROVIDER, str(e).rstrip(".") + ".")
        except Exception as e:  # keep the queue alive whatever one job does
            status, error = "failed", "{}: {}".format(type(e).__name__, e)
        self.live.pop(job["id"], None)
        ended = time.time()
        rec = job_steps.of(self, job)
        rec.end(None if status == "done" else status, error or "", at=ended)   # the step it ended in
        requeued = status == "failed" and await self._not_ready(job, error)
        self.steps_of.pop(job["id"], None)   # its thumbnails still add to the record they were given
        if requeued:
            return   # the provider was not ready yet (its references still registering): queued again in a moment
        # Its credits are settled before anyone can see that it ended (the list of jobs, a plan that waits on it): a
        # job shown done, failed or cancelled has nothing still held for it.
        if status == "done":
            await self.db.arun("UPDATE jobs SET status = ?, error = ?, finished = ?, credits_reserved = 0, credits_consumed = cost, "
                        "output_size = (SELECT SUM(size) FROM generations WHERE job_id = jobs.id) WHERE id = ?",
                        (status, error, ended, job["id"]))
        else:
            await offload(self._refund, job)
            await self.db.arun("UPDATE jobs SET status = ?, error = ?, finished = ? WHERE id = ?",
                        (status, error, ended, job["id"]))
        await offload(self._traced, job, status, error)
        made = await offload(self._made_event, job) if status == "done" else []
        # Task 47: that one job, and what it made (the pages fetch those items alone), told at once. In a project, what
        # it made is told to the people it lets in now (its maker too, unless they left it); in none, to its maker.
        told = await offload(self._made_told, job, made)   # person -> the events of the projects they are in
        self.notify(job["user_id"], job=job["id"], items=told.pop(job["user_id"], None), now=True)
        for person, events in told.items():   # the others in a shared project see it on their canvas too
            self.notify(person, items=events, now=True)
        await offload(self._notify_all_waiting, None)
        await self.tell_ended(job, status)

    async def tell_ended(self, job, status):
        """Tell whoever follows jobs (self.finished: plans, aftercare) that this one ended."""
        for told in self.finished:   # what is done once a job ends must never stop the queue
            try:
                if inspect.iscoroutinefunction(told):
                    await told(job, status)
                else:
                    told(job, status)
            except Exception as problem:
                print("A finished job's follow-up failed: {}".format(problem))

    def _wake(self):
        """Wake the workers: on their loop, wherever this is called from."""
        try:
            here = asyncio.get_running_loop()
        except RuntimeError:
            here = None
        if self.loop is not None and here is not self.loop:
            self.loop.call_soon_threadsafe(self._woke)
        else:
            self._woke()

    def _woke(self, edit=False):
        """`edit`: an edit lane's slot was freed (nothing a models' job waits for)."""
        self.woken += 1
        if edit:
            self.edits_woken += 1
        self.wake.set()

    async def _idle(self, seen, seconds=None):
        """Wait until a wake after the count `seen` (self.woken, read before the worker looked at the queue), or
        `seconds`. The event is cleared only while nothing was woken since then: a job added between the worker's look
        and this wait, or the other lane's clear, can no longer be lost. (It was: with no job found the worker waited
        with no time limit, and a job added in that gap stayed queued until another one came.)"""
        loop = asyncio.get_running_loop()
        until = None if seconds is None else loop.time() + seconds
        while self.woken == seen:
            self.wake.clear()
            left = None if until is None else until - loop.time()
            if left is not None and left <= 0:
                return
            try:
                await asyncio.wait_for(self.wake.wait(), left)
            except asyncio.TimeoutError:
                return

    def paused(self):
        return self.db.setting("queue_paused", "0") == "1" or guardrails.stopped(self.db) is not None

    def pause(self, paused):
        self.db.set_setting("queue_paused", "1" if paused else "0")
        self._wake()
        self._notify_all_waiting(None)

    def to_front(self, job_id):
        """Put a waiting job ahead of every other waiting job."""
        with as_everyone():
            top = self.db.one("SELECT MAX(priority) n FROM jobs WHERE status = 'queued'")["n"] or 0
            self.db.run("UPDATE jobs SET priority = ? WHERE id = ? AND status = 'queued'", (top + 1, job_id))
        self._notify_all_waiting(None)

    def _traced(self, job, status, error):
        """The job, finished, as a span of its turn's trace in Langfuse: how long it waited and ran, where, and its price.
        Nothing here may stop the queue."""
        if self.langfuse is None:
            return
        try:
            turn = langfuse_trace.job_turn(job["settings"]) or {"run": "", "name": "Render"}
            options = job["settings"].get("options") if isinstance(job["settings"].get("options"), dict) else {}
            ended = time.time()
            # Task 63: the words the person typed and the final prompt the job sent, when the words may go to Langfuse
            kept = job["settings"]
            said = {"user_prompt": kept.get("user_prompt"), "final_prompt": kept.get("final_prompt") or kept.get("prompt")}
            said = said if self.langfuse.words() else {}
            self.langfuse.span(
                "{} {}".format("edit" if edits.is_edit(job["workflow"]) else "render", job["workflow"]), job["started"], ended,
                turn["run"], {"name": turn["name"], "tags": [job["kind"]],
                              "metadata": {"project": job.get("project_id"), "quality": options.get("quality"), **said}},
                {"workflow": job["workflow"], "kind": job["kind"], "status": status, "server": job.get("server") or "",
                 "server_url": job.get("server_url") or "", "queue_seconds": round(job["started"] - job["created"], 1),
                 "render_seconds": round(ended - job["started"], 1), "credits": job["cost"] if status == "done" else 0,
                 "job": job["id"],
                 # a provider's model: its provider, model, key label and the provider's request id (never the key)
                 **({"provider": {k: v for k, v in job["provider_note"].items() if k != "key_id"}} if job.get("provider_note") else {})},
                user=job["user_id"], error=error if status == "failed" else None, fallback=turn["name"])
        except Exception as problem:   # Langfuse is a help: the job is done all the same
            print("The job could not be readied for Langfuse: {}".format(problem))

    def _refund(self, job):
        """Give back what was held for a job that did not finish, once (whoever asks twice, the second finds it settled):
        to the payer of its charge (its organization, even if the person left or the module was deleted since), on the
        day and month of that charge (credits.refund). One transaction with the job's row.
        A job already cancelled here was cancelled while it waited (remove): its record of steps, if it has one (it was
        put back in the queue), is closed in the same transaction (Task 56). A running job's is closed by its worker."""
        with self.db.transaction(), as_everyone():
            job_steps.ended_waiting(self.db, job["id"])   # never raises; free jobs too (before the cost check below)
            row = self.db.one("UPDATE jobs SET credits_reserved = 0, credits_refunded = cost WHERE id = ? AND credits_refunded = 0 "
                              "AND credits_consumed = 0 AND cost > 0 RETURNING cost, user_id, org_id, project_id, plan_id, created",
                              (job["id"],))
            if row is None:
                return 0
            charged = self.credits.original(job["id"], row["plan_id"])
            top_id = None
            if charged is not None:   # the module and project of the charge, even if the item moved or the module was deleted
                org_id, project_id, at, top_id = charged["org_id"], charged["project_id"], charged["at"], charged["top_id"]
            elif row["plan_id"]:   # a plan approved before this change: whoever its reservation was taken from
                plan = self.db.one("SELECT org_id, approved, created FROM agent_plans WHERE id = ?", (row["plan_id"],))
                org_id = plan["org_id"] if plan else None   # NULL: the person's own credits (closed again if closed)
                project_id, at = row["project_id"], (plan and (plan["approved"] or plan["created"])) or row["created"]
            else:   # queued before charges named their job: its own row says who paid, and when
                org_id, project_id, at = row["org_id"], row["project_id"], row["created"]
            given = self.credits.refund(org_id, row["user_id"], row["cost"], at, job_id=job["id"], project_id=project_id,
                                        plan_id=row["plan_id"], top_id=top_id)
        if org_id:
            self.credits._changed(org_id)   # once it is kept
        return given

    # ------------------------------------------------------------ one job

    async def _run_edit(self, job):
        """An edit or a motion graphic, made on this machine. A long one reports its progress (edits.run's progress); a
        cancel stops it within a second."""
        if job["workflow"] in (premiere.WORKFLOW, exports.FRAMES):   # a ZIP for one download (PNG frames: exports.py)
            return await self._run_premiere(job)
        live = self.live[job["id"]]
        await offload(self._still_as_paid, job)
        # A motion project's film keeps the version of the project that made it (for its Premiere layers): its text
        # files are copied as the render starts, and kept beside the film once it is filed
        taken = None
        if job["workflow"] == "edit/html" and job["settings"].get("project_dir") and not job["settings"].get("frames"):
            try:
                taken = await offload(layers.snapshot, job["settings"]["project_dir"], self.tmp_dir / "rendered-at-start" / job["id"])
                if taken is not None:
                    await offload(self._as_rendered, job, taken)
            except (OSError, ValueError):
                taken = None
        try:
            await self._edit_and_file(job, live, taken)
        finally:
            if taken:
                shutil.rmtree(taken, ignore_errors=True)

    @staticmethod
    def _still_as_paid(job):
        """A paid project film (charged by its length when it was queued: api/film.queue, batch.queue) is made only as
        long as it was paid for: a project made longer while it waited (page_write, page_change) fails here, before
        anything is drawn, and its credits are given back. MediaError with the words to say."""
        settings = job["settings"]
        if job["workflow"] != "edit/html" or not settings.get("project_dir") or settings.get("frames"):
            return
        if not (job.get("cost") or 0) > 0 or not job.get("seconds_requested"):
            return
        try:
            seconds = motion.root_size(settings["project_dir"])[2]
        except (OSError, ValueError):
            return   # the render refuses a project with no readable length itself
        if seconds > float(job["seconds_requested"]) + PAID_LENGTH_SLACK:
            raise media.MediaError(LONGER_THAN_PAID.format(now=seconds, paid=float(job["seconds_requested"])))

    def _as_rendered(self, job, taken):
        """The copy kept beside a project film made the way it rendered: a batch row's values written in for good
        (film_templates.bake) and the module's brand put in (brand.stage), so its Premiere layers carry them."""
        from . import brand as brands, film_templates
        if job["settings"].get("variables") is not None:
            spec = film_templates.read_folder(job["settings"]["project_dir"])
            film_templates.bake(taken, spec, job["settings"]["variables"])
        if self.assets_dir is not None and job.get("project_id"):
            found = brands.of_module(self.db, job["user_id"], job["project_id"], self.assets_dir)
            if found:
                brands.stage(taken, found)

    async def _edit_and_file(self, job, live, taken):
        def progress(step, steps, words):   # a long op's progress (the cutout's frames), shown with the job
            live.update(step=step, steps=steps, node=words)
            self.notify(job["user_id"], progress=job["id"])

        work = asyncio.ensure_future(edits.run(job, await offload(self.outputs.folder, job["user_id"]), self.db, self.node_path, self.tmp_dir,
                                               progress, assets_dir=self.assets_dir, outputs=self.outputs))
        while not work.done():
            await asyncio.wait([work], timeout=1)
            if live.get("cancel") and not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
                raise Cancelled()
        made = work.result()
        job_steps.of(self, job).begin(job_steps.FINISHING)   # probing and filing in the Library
        if made[0][2]["duration"]:
            job["summary"] = "{} · {:.0f} s".format(job["summary"], made[0][2]["duration"])
            await self.db.arun("UPDATE jobs SET summary = ? WHERE id = ?", (job["summary"], job["id"]))
        for target, kind, ctx in made:
            # An op that makes several files names each (a keyframe's time) and may keep each in the run (save_to).
            name, keep_path, keep = ctx.pop("_name", None), ctx.pop("_keep_at", None), ctx.pop("_keep", None)
            # whether it has a sound track (the canvas's sound button): the edit's own probe says it; an edit that made
            # its file without one (a motion page drawn to video) is probed here, once
            if kind == "video" and not isinstance(ctx.get("audio"), bool):
                ctx["audio"] = bool((await media.probe(target)).get("audio"))
            item_id = await offload(self._record, job, kind, target, ctx, name)
            if item_id and kind == "video" and taken:
                try:
                    await offload(layers.keep_snapshot, await offload(self.outputs.folder, job["user_id"]), item_id, taken)
                except OSError:   # the film is filed either way; its layers then use today's project
                    pass
            if keep_path and item_id:
                await offload(edits.keep_at, self.db, job, item_id, keep_path, keep)

    async def _run_premiere(self, job):
        """An export for Premiere (premiere.py), made here in the background with its steps shown: a ZIP kept for one
        download, for its owner only, until it is downloaded, the next export or EXPORT_KEPT seconds. Costs nothing."""
        live = self.live[job["id"]]
        owner, settings = job["user_id"], job["settings"]
        folder = (await offload(self.outputs.folder, owner)).resolve()
        cache = {}

        async def lookup(key):
            if key not in cache:
                # theirs, or any of its module's by their project role (31 Dec: inside a module nothing is personal)
                row = await offload(sharing.module_item, self.db, owner, int(key))
                if not row:
                    raise premiere.ExportError(f"Item {key} is unavailable here.")
                place = (await offload(self.outputs.folder, row["user_id"])).resolve()   # in its maker's folder
                path = (place / row["filename"]).resolve()
                if not path.is_relative_to(place) or not path.is_file():
                    raise premiere.ExportError(f"The source file for {row['name']} is missing.")
                if row["kind"] not in ("video", "audio", "image") or not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", path.suffix):
                    raise premiere.ExportError("A source is not a supported media file.")
                cache[key] = dict(row, settings=json.loads(row["settings"]), context=json.loads(row["context"]), path=path)
            return cache[key]

        def progress(step, steps, words):
            live.update(step=step, steps=steps, node=words)
            self.notify(owner, progress=job["id"])

        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="scene-premiere-", dir=self.tmp_dir))
        kept = self.tmp_dir / "premiere-layers" / str(owner)
        kept.mkdir(parents=True, exist_ok=True)
        frames = job["workflow"] == exports.FRAMES
        if frames:   # PNG frames of a page film: made again from its page, packed in one ZIP (exports.py)
            async def brand_of(row):
                from . import brand as brands
                if self.assets_dir is None or not row.get("project_id"):
                    return None
                return await offload(brands.of_module, self.db, owner, row["project_id"], self.assets_dir)
            task = asyncio.ensure_future(exports.frames_job(work, int(settings["item"]), lookup, settings, progress, folder,
                                                            self.node_path, brand_of))
        else:
            task = asyncio.ensure_future(premiere.build(work, int(settings["item"]), lookup, settings.get("mode", "layers"), progress,
                                                        owner_folder=folder, node=self.node_path, cache=kept))
        try:
            while not task.done():
                await asyncio.wait([task], timeout=1)
                if live.get("cancel") and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    raise Cancelled()
            result = task.result()
            job_steps.of(self, job).begin(job_steps.FINISHING)   # kept for its one download
        except premiere.ExportError as problem:
            shutil.rmtree(work, ignore_errors=True)
            raise JobError(str(problem))
        except (KeyError, TypeError, ValueError, OverflowError, IndexError):
            shutil.rmtree(work, ignore_errors=True)
            raise JobError("The saved edit has incomplete timing information.")
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        target = cache[int(settings["item"])]
        size = (work / (exports.ZIP if frames else "Premiere.zip")).stat().st_size
        kind = "-frames.zip" if frames else "-Premiere.zip"   # each kind its own slot: frames never drop a Premiere ZIP
        for token, entry in list(self.premiere.items()):   # the newest export of a person is kept, not older ones
            if entry[0] == owner and str(entry[2]).endswith(kind):
                self._forget_premiere(token)
        token = secrets.token_urlsafe(24)
        self.premiere[token] = (owner, work, re.sub(r"[^\w.-]+", "_", target["name"])[:80] + ("-frames.zip" if frames else "-Premiere.zip"),
                                tuple(cache), size, job["id"])
        self.premiere_done[job["id"]] = dict(result, size=size, url="/api/premiere/" + token, item=target["id"])
        try:
            asyncio.get_running_loop().call_later(EXPORT_KEPT, self._forget_premiere, token)
        except RuntimeError:
            pass
        job["summary"] = "{} · ready, {:.1f} MB".format(job["summary"], size / 1024 ** 2)
        await self.db.arun("UPDATE jobs SET summary = ? WHERE id = ?", (job["summary"], job["id"]))

    def _sweep_exports(self):
        """Export folders and render-start copies left by a studio that stopped: nothing refers to them now."""
        for pattern in ("scene-premiere-*", "rendered-at-start"):
            for left in self.tmp_dir.glob(pattern) if self.tmp_dir.is_dir() else []:
                shutil.rmtree(left, ignore_errors=True)

    def _forget_premiere(self, token):
        entry = self.premiere.pop(token, None)
        if entry:
            self.premiere_done.pop(entry[5], None)
            shutil.rmtree(entry[1], ignore_errors=True)

    async def _captions(self, job):
        """Write the structured caption this job needs (an image model such as Ideogram is trained on them), and those of
        every render waiting with one, in one go: the agent's model is loaded once for them all, and the renders after
        it run one after another with the image model loaded. A caption that cannot be written fails its own job only."""
        live = self.live[job["id"]]
        with as_everyone():
            rows = await self.db.aall("SELECT id, user_id, org_id, project_id, settings FROM jobs WHERE status = 'queued' AND settings::text LIKE ?", ('%"caption": {%',))
            roles = {r["id"]: r["role"] for r in await self.db.aall(
                "SELECT id, role FROM users WHERE id = ANY(?)", ([job["user_id"], *{r["user_id"] for r in rows}],))}
        todo = [(job["id"], job["settings"], job["user_id"], job.get("org_id"), job.get("project_id"))] + [
            (r["id"], json.loads(r["settings"]), r["user_id"], r["org_id"], r["project_id"]) for r in rows if r["id"] != job["id"]]
        live["node"] = "Writing the caption…"
        self.notify(job["user_id"], progress=job["id"])
        if self.agent is None:
            raise JobError("This model needs a structured caption, which the agent writes, and there is no agent here.")
        payer_before = claude.PAYER.get()
        try:
            await self._caption_each(todo, roles, job)
        finally:
            claude.PAYER.set(payer_before)   # the worker's next job starts with no payer of this one's
        live["node"] = ""

    async def _caption_each(self, todo, roles, job):
        for job_id, settings, owner, org_id, project_id in todo:
            rule = settings.get("caption")
            if not isinstance(rule, dict):
                continue
            # written for the job's own user: a Claude subscription only serves its owner (claude_accounts.for_work)
            claude.CALLER.set({"id": owner, "role": roles.get(owner) or ""})
            # ...and paid for by the job's saved payer, whose job was charged already (payer.py: no balance asked again)
            claude.PAYER.set(Payer(org_id, owner, project_id, prepaid=True) if org_id else None)
            try:
                caption = await self.agent.caption(rule["template"], str(settings.get("prompt") or ""), str(rule.get("ratio") or "auto"))
            except AgentError as error:
                if job_id == job["id"]:
                    raise JobError("This model needs a structured caption, which the agent writes from your prompt. {}".format(error))
                continue   # that job tries again when its turn comes
            settings.setdefault("values", {})[rule["prompt"]] = caption
            settings.pop("caption", None)
            with as_everyone():
                await self.db.arun("UPDATE jobs SET settings = ? WHERE id = ?", (json.dumps(settings), job_id))

    async def _run(self, job):
        if edits.is_edit(job["workflow"]):
            return await self._run_edit(job)
        if job.get("choice") is None:
            raise JobError(NOT_A_MODEL.format(job["workflow"]))
        return await self._run_provider(job, self.live[job["id"]])

    async def _run_provider(self, job, live):
        """A provider's model (providers/workflows.py), made by its provider (its adapter answers as contract.py
        reads): the graph is built as any workflow's and its provider node is the job's `input`; its files are
        uploaded, the job started with an idempotency key of this job (a retry never pays
        twice), followed until it ends, and its outputs fetched and filed. The router fails over to another key or
        provider only before the job has started there: once it started, a problem ends this job (and its credits come
        back). A long video of several clips is a chain (_run_provider_chain)."""
        wf = await self.catalog.load(job["workflow"])
        settings = await self._clean_voice_here(job, live, wf)
        # a job queued before a default changed is made as it was priced (Task 9: MiniMax H3's quality)
        workflows.pin_options(workflows.describe(wf), settings)
        clips = workflows.clip_count(workflows.describe(wf), settings)
        live["provider"] = True
        if clips > 1:
            await self._run_provider_chain(job, live, wf, settings, clips)
            return
        (adapter, choice, started, answer), ctx = await self._provider_clip(job, live, wf, settings)
        outputs = [o for o in answer.get("outputs") or [] if isinstance(o, dict)]
        live["node"] = "Fetching the result"
        self.notify(job["user_id"], progress=job["id"])
        rec = job_steps.of(self, job)
        rec.begin(job_steps.DOWNLOAD)
        folder, stem = await offload(self._target, job)
        saved = 0
        for n, out in enumerate(outputs):
            suffix = _suffix_of_output(out)
            kind = _kind_of_output(out, suffix)
            target = folder / "{}{}{}".format(stem, "_{}".format(saved + 1) if saved else "", suffix)
            rec.ensure(job_steps.DOWNLOAD)
            await adapter.fetch_output(choice["secret"], started["id"], n, target, outputs)
            rec.begin(job_steps.FINISHING)   # probing it and filing it in the Library
            found = await media.probe(target) if kind != "text" else {}
            made = dict(ctx)
            if kind == "audio":
                made["duration"] = round(found.get("seconds") or 0, 1)
            elif kind in ("image", "video") and found.get("width"):
                made.update(width=found["width"], height=found["height"])
            if kind == "video":
                made["fps"] = await media.frame_rate(target)
                made["audio"] = bool(found.get("audio"))   # whether it has a sound track: the canvas's sound button
            # Several files of one job (a voice and the music, a transcript and its subtitles): each named by what it is
            label = _label_of_output(out, suffix) if len(outputs) > 1 else ""
            await offload(self._record, job, kind, target, dict(made, output=label) if label else made,
                          name="{} · {}".format(job["name"], label)[:120] if label else None)
            saved += 1
        if not saved:
            raise provider_base.ProviderProblem("The provider finished but sent no file.")

    async def _provider_clip(self, job, live, wf, settings, clip=None):
        """One call to the provider for this job (one clip of a chain when `clip` is its number): started on the key the
        router picks (the job's own while it holds one), followed until it ended well. Returns ((adapter, Choice,
        started, last answer), context). The job's provider note says what ran it; a chain's lists every clip.
        Only Gemini voices take style instructions: a voice the provider refuses them for is asked once more without
        them (the [bracketed] cues in the text still direct the delivery).
        A clip the provider's content filter flags goes up the ladder (FILTER_LADDER): the same twice more (it often
        passes), then without its sound, then on a stand-in model (FILTER_STAND_IN); after that it fails and says so."""
        plain, rung, sound_off, model, speakers_off = False, 0, False, None, False
        # Task 54: a job the user asked to make on the content filter's stand-in (its failed job's card) is made on it
        # from the first try; a stand-in is never taken without that click
        asked_on = (settings or {}).get("stand_in") if isinstance(settings, dict) else None
        if asked_on:
            await self._check_stand_in(job, wf, asked_on)   # checked again now: still offered, free, allowed here
            model = asked_on
        while True:
            try:
                found = await self._provider_clip_once(job, live, wf, settings, clip, plain=plain, rung=rung,
                                                       sound_off=sound_off, model=model, speakers_off=speakers_off)
            except (provider_base.ProviderError, provider_base.RequestProblem) as error:
                rec = job_steps.of(self, job)
                rec.end("failed", str(error))   # the step it failed in; a try after it is a row of its own
                if not plain and (STYLE_REFUSED in str(error) or getattr(error, "code", "") == STYLE_REFUSED):
                    print("Job {}: the voice takes no style instructions; asked again without them.".format(job["id"]))
                    rec.again("The voice takes no style instructions: asked again without them.")
                    plain = True
                    continue
                if not speakers_off and provider_workflows.is_comfy(wf) and NO_SPEAKERS.search(str(error)):
                    print("Job {}: ComfyUI can't label speakers ({}); asked again without them.".format(job["id"], str(error)[:200]))
                    live["node"] = "Speaker labels aren't available on the server: transcribing without them"
                    self.notify(job["user_id"], progress=job["id"])
                    rec.again("Speaker labels aren't available on the server: asked again without them.")
                    speakers_off = True
                    continue
                if not flagged(error):
                    raise
                if live.get("cancel"):
                    raise Cancelled()
                if (wf["profile"].get("provider") or {}).get("limits", {}).get("once"):
                    raise   # made in one call (ElevenLabs): no second try, no other model
                if (wf["profile"].get("provider") or {}).get("limits", {}).get("paid"):
                    # every try of a paid model costs money: a blocked prompt or video fails once, in plain words
                    raise provider_base.RequestProblem(openrouter.BLOCKED, code="content_filter") from error
                step = await self._next_rung(job, wf, rung, sound_off, model, settings)
                if step is None:
                    raise provider_base.RequestProblem(filter_gave_up(job.get("name"), rung, sound_off, model)) from error
                rung, sound_off, model_next, said = step
                if said is None:   # Task 54: a stand-in is only offered (the job stops; the user may click it)
                    offer = await self._offer_stand_in(job, wf, settings, model_next)
                    raise provider_base.RequestProblem(filter_gave_up(job.get("name"), rung, sound_off, model) + (
                        " Or make it with {} instead: it is offered under this job, nothing is made until you click "
                        "it.".format(offer["title"]) if offer else "")) from error
                model = model_next
                print("Job {}{}: flagged by the content filter; {}.".format(job["id"], " clip {}".format(clip) if clip else "", said))
                live["node"] = "Flagged by the content filter: {}".format(said)
                self.notify(job["user_id"], progress=job["id"])
                rec.again("Flagged by the content filter: {}.".format(said))
                continue
            if sound_off or model:   # what was given up to get it made, kept with it for the agent and the user
                provider = wf["profile"]["provider"]
                found[1]["content_filter"] = made_how(
                    sound_off, model and await model_title(self.catalog, provider.get("capability"), model),
                    model and await model_title(self.catalog, provider.get("capability"), provider["model"]))
            if speakers_off:
                found[1]["speakers_off"] = SPEAKERS_OFF
            return found

    async def _next_rung(self, job, wf, rung, sound_off, model, settings):
        """The next try after a content filter's flag: (rung, sound_off, model, what it does in words), or None when
        the ladder is done. A rung that changes nothing (no sound to turn off, no stand-in offered) is passed over."""
        provider = wf["profile"]["provider"]
        while True:
            rung += 1
            if rung > len(FILTER_LADDER):
                return None
            what = FILTER_LADDER[rung - 1]
            if what == "same":
                return rung, sound_off, model, "trying again as it was ({} of {})".format(rung, len(FILTER_LADDER))
            if what == "no_sound":
                graph, _ = workflows.build_prompt(wf, dict(settings, clips=1))
                if provider_workflows.provider_input(wf, graph).get("sound") is True:
                    return rung, True, model, "trying again without sound (the lines can be laid on as a voiceover)"
                continue
            if what == "stand_in":
                if model:   # already made on a stand-in the user chose: no other is offered
                    continue
                stand_in = await self._stand_in(provider["model"], provider.get("capability"))
                if stand_in:   # Task 54 (the user's answer: ask first): offered, never switched to here
                    return rung, sound_off, stand_in, None
                continue

    async def _inputs_for(self, model_id, capability, inputs):
        """The job's inputs as a stand-in model takes them: only the settings it has, a choice only when it offers it
        (else its default), and no more reference files than it takes."""
        other = await self.catalog.load(provider_workflows.workflow_id(capability, model_id))
        node = other["nodes"][provider_workflows.PROVIDER_NODE]["inputs"]
        names = {name.partition("#")[0] for name in node}
        refs = (other["profile"].get("refs") or {})
        if refs.get("target_input"):
            names.add(refs["target_input"].partition("#")[0])
        offered = {o["id"]: {c["id"] for c in o["choices"]} for o in other["profile"].get("options") or []}
        names |= set(offered)   # a choice (sound, shape, resolution) is written into the node by a rule, not linked
        most = refs.get("max")
        kept = {}
        for name, value in inputs.items():
            if name not in names:
                continue
            if name in offered and provider_workflows._choice_id(value) not in offered[name]:
                continue
            if isinstance(value, list) and isinstance(most, int) and refs.get("target_input", "").startswith(name + "#"):
                value = value[:most]
            kept[name] = value
        return kept

    async def _check_stand_in(self, job, wf, model_id):
        """A job made on a stand-in (the user's click) runs on it only while it is still this model's stand-in
        (FILTER_STAND_IN), a free model, offered now and allowed in the job's organization; else it fails cleanly
        (its credits come back), never on a model no check let through."""
        provider = wf["profile"]["provider"]
        other = provider_workflows.workflow_id(provider.get("capability"), model_id) if isinstance(model_id, str) else None
        found = None
        if other and model_id in FILTER_STAND_IN.get(provider["model"], ()) and model_id not in openrouter.MODELS:
            try:
                found = await self.catalog.load(other)
            except Exception:
                found = None
        paid = bool(((((found or {}).get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid")) if found else True
        refused = await offload(self.model_problem, other, job.get("project_id")) if found and not paid else "refused"
        if not found or paid or refused:
            raise provider_base.RequestProblem("{} can no longer be made in this model's place, so nothing was made. Make it "
                                               "again on its own model, or change what happens in it.".format(
                                                   model_id if isinstance(model_id, str) else "That model"))

    async def _offer_stand_in(self, job, wf, settings, model_id):
        """Keep the stand-in offer with the failed job (its provider note's "stand_in"): {"model", "workflow", "title",
        "refused", "credits"} priced at the stand-in's own price (stand_in_price). Nothing runs or is charged here."""
        provider = wf["profile"]["provider"]
        wid = provider_workflows.workflow_id(provider.get("capability"), model_id)
        offer = {"model": model_id, "workflow": wid,
                 "title": await model_title(self.catalog, provider.get("capability"), model_id),
                 "refused": await model_title(self.catalog, provider.get("capability"), provider["model"]),
                 "credits": await offload(stand_in_price, self.credits, wf, settings, await self.catalog.load(wid),
                                          job.get("seconds_requested"))}
        try:
            await self.db.arun("UPDATE jobs SET provider = COALESCE(provider, '{}'::jsonb) || ?::jsonb WHERE id = ?",
                               (json.dumps({"stand_in": offer}), job["id"]))
        except Exception as problem:   # a stand-in queue of the tests has no jobs table: the offer is only said
            print("Job {}: the stand-in offer could not be kept ({}).".format(job["id"], problem))
        return offer

    async def _stand_in(self, model_id, capability):
        """The first of FILTER_STAND_IN's models for this one that a key offers now, or None."""
        for other in FILTER_STAND_IN.get(model_id, ()):
            if other in openrouter.MODELS:   # a paid model is never a stand-in: every clip on it costs real money
                continue
            wid = provider_workflows.workflow_id(capability, other)
            try:
                found = await self.catalog.load(wid) if wid else None
            except Exception:   # not offered now: the next one
                continue
            if found and not (((found.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid"):
                return other
        return None

    def _voice_before(self, job, wf):
        """The voice the latest voiceover of this job's module (its user's, on the same model) was made with, or "".
        Each earlier job's settings are built again as they were sent, so it is the voice the provider was given."""
        if not job.get("project_id"):
            return ""
        with as_everyone():
            rows = self.db.all("SELECT settings FROM jobs WHERE user_id = ? AND project_id = ? AND workflow = ? AND id <> ? "
                               "AND status = 'done' ORDER BY created DESC LIMIT ?",
                               (job["user_id"], job["project_id"], job["workflow"], job["id"], VOICES_LOOKED_AT))
        for row in rows:
            try:
                earlier = json.loads(row["settings"]) if isinstance(row["settings"], str) else row["settings"]
                graph, _ = workflows.build_prompt(wf, dict(earlier or {}, clips=1))
                voice = str(provider_workflows.provider_input(wf, graph).get("voice_id") or "").strip()
            except Exception:   # a job of an older shape of this model: looked past
                continue
            if voice:
                return voice
        return ""

    async def _provider_clip_once(self, job, live, wf, settings, clip=None, plain=False, rung=0, sound_off=False, model=None,
                                  speakers_off=False):
        """One try (see _provider_clip): rung, the try of the content filter's ladder (each a request of its own);
        sound_off, the clip asked without its sound; model, a stand-in model asked instead of the job's own;
        speakers_off, a ComfyUI transcript asked without speaker labels."""
        provider = wf["profile"]["provider"]
        rec = job_steps.of(self, job)
        rec.ensure(job_steps.PREPARING, clip)   # the graph built, its files read and uploaded
        graph, ctx = workflows.build_prompt(wf, dict(settings, clips=1))
        comfy = provider_workflows.is_comfy(wf)
        if comfy and speakers_off:
            graph = without_speakers(graph)
        # A ComfyUI workflow's job is the graph itself (providers/comfyui.py); a model's is its ProviderJob node's inputs.
        inputs = {"graph": graph} if comfy else provider_workflows.provider_input(wf, graph)
        if "language_code" in inputs:   # "English", "en" -> en-IN: the provider takes a language and region
            inputs["language_code"] = provider_router.language_tag(inputs["language_code"])
            if not inputs["language_code"]:
                inputs.pop("language_code")
        if "voice_id" in inputs and not str(inputs.get("voice_id") or "").strip():
            # A voiceover with no voice chosen (the provider may have no default of its own): the voice this module's
            # last voiceover was made with, so a retake sounds the same, else the provider's first in its language.
            picked = await offload(self._voice_before, job, wf) or await self.router.default_voice(inputs.get("language_code"))
            if not picked:
                raise provider_base.RequestProblem(NO_VOICE)
            inputs["voice_id"] = picked
        if str(inputs.get("style_instructions") or "").strip() and (plain or inputs.get("voice_id")):
            engine = "" if plain else await self.router.voice_engine(inputs["voice_id"])
            if plain or (engine and engine != STYLED_ENGINE):
                inputs.pop("style_instructions")
        metadata = await offload(self._who, job)   # {"scene": {"user", "project", "module", "job"}}
        live["node"] = "Sending it to the provider"
        self.notify(job["user_id"], progress=job["id"])

        tries = int((job.get("settings") or {}).get("not_ready_tries") or 0) if isinstance(job.get("settings"), dict) else 0
        key = provider_contract.idempotency_key(job["id"], clip, tries + (1000 if plain else 0) + (2000 if speakers_off else 0) + 100 * rung)   # a re-try is a new request
        if sound_off and "sound" in inputs:
            inputs["sound"] = False
        model_id = provider["model"]
        if model:   # the stand-in takes what it has a setting for, with values it offers; the rest is its own default
            inputs = await self._inputs_for(model, provider.get("capability"), inputs)
            model_id = model

        paid = bool((provider.get("limits") or {}).get("paid"))
        # "once": made in one call with no idempotency key (ElevenLabs; OpenRouter's pictures, which are paid as well)
        once = bool((provider.get("limits") or {}).get("once"))
        saved = note_of(job) if paid else {}
        resuming = bool(saved.get("sent")) and saved.get("idempotency") == key
        # When the job was first sent: its links (provider_links) are made from it, so after a restart they are the same
        # links and the job is sent again with the identical body.
        links_at = saved.get("links_at") if resuming and isinstance(saved.get("links_at"), (int, float)) else int(time.time())
        linked = []

        async def attempt(choice):
            # Task 56: each try on a key is recorded (one after a failure on another key is a try of its own)
            rec.ensure(job_steps.PREPARING, clip)
            try:
                return await attempt_steps(choice)
            except Cancelled:
                rec.end("cancelled")
                raise
            except Exception as problem:
                rec.end("failed", str(problem))
                raise

        async def send(adapter, *args):
            """The provider's start: its step begins as it is sent, and says when the provider accepted it."""
            rec.begin(job_steps.PROVIDER, clip)
            answer = await adapter.start(*args)
            rec.mark(accepted=time.time())
            if isinstance(answer, dict) and answer.get("status") == "queued":
                rec.mark(queued=True)
            return answer

        async def attempt_steps(choice):
            adapter = await offload(self.router.adapter, choice["provider"])
            if not resuming:   # a new send to a paid API: only for the job's saved payer (sent again to get its id: not new)
                await paid_lock(self, job, adapter)
                await model_lock(self, job, choice["provider"])
            if comfy:
                sent = {"graph": await self._comfy_files(adapter, choice["secret"], inputs["graph"], settings)}
            else:
                sent = await self._provider_files(adapter, choice["secret"], inputs, model_id, job, links_at, linked)
            if paid:
                if live.get("cancel"):   # cancelled before it was sent: nothing is charged anywhere
                    live["charged"] = False
                    raise Cancelled()
                # The "sent" mark, saved before the call: after a restart the job is followed again, not failed
                mark = dict(choice.described(), paid=True, sent=True, idempotency=key, sent_at=time.time(), links_at=links_at,
                            **({"links": list(linked)} if linked else {}))
                if once:   # a picture: never sent again, and a restart fails it with a refund (__init__)
                    mark["once"] = True
                job["provider"] = mark
                await self.db.arun("UPDATE jobs SET provider_key = ?, provider = ? WHERE id = ?",
                                   (choice["key"]["id"] if choice["key"]["id"] > 0 else None, json.dumps(mark), job["id"]))
                try:
                    started = await send(adapter, choice["secret"], model_id, sent, metadata, key)
                except (provider_base.KeyProblem, provider_base.ProviderProblem) as problem:
                    if resuming:   # sent before: never to another key or provider (that could charge twice)
                        raise provider_base.RequestProblem(openrouter.MAY_HAVE_STARTED, code="may_have_started") from problem
                    raise
                return adapter, started
            if once:
                # Made in one call with no idempotency key: marked sent before it, so a restart fails it, never sends it
                mark = dict(choice.described(), once=True, sent=True, sent_at=time.time())
                job["provider"] = mark
                await self.db.arun("UPDATE jobs SET provider_key = ?, provider = ? WHERE id = ?",
                                   (choice["key"]["id"] if choice["key"]["id"] > 0 else None, json.dumps(mark), job["id"]))
            started = await send(adapter, choice["secret"], model_id, sent, metadata, key)
            return adapter, started

        if resuming and saved.get("job") and job.get("choice") is not None:
            # sent before the restart and its id saved: followed by that id on the same key, never sent again
            choice = await offload(self.router.with_secret, job["choice"])
            adapter = await offload(self.router.adapter, choice["provider"])
            started = {"id": saved["job"], "request_id": saved.get("request_id") or "", "quote": saved.get("quote")}
            print("Job {}: following the provider's job {} again after a restart.".format(job["id"], saved["job"]))
            rec.begin(job_steps.PROVIDER, clip)   # followed again: from now (its time before the restart is not known)
            rec.mark(accepted=time.time())
        else:
            blocked, refused = await _blocked(self, job, model_id)
            if refused:
                raise JobError(refused)
            (adapter, started), choice = await self.router.run(model_id, attempt, job_id=job["id"],
                                                               first=None if model else job.get("choice"),
                                                               **({"skip_providers": blocked} if blocked else {}))
        job["choice"] = choice
        note = dict(choice.described(), job=started["id"], request_id=started.get("request_id") or "",
                    quote=started.get("quote"), test=bool(started.get("test")))
        if linked or saved.get("links"):   # the files a provider fetched by link (provider_links), for admins
            note.update(links=linked or saved.get("links"), links_at=links_at)
        if paid:   # the id saved at once: a restart from here follows it
            note.update(paid=True, sent=True, idempotency=key, sent_at=saved.get("sent_at") or time.time(), links_at=links_at,
                        let_go=bool(saved.get("let_go") or live.get("let_go")))
            live["paid_sent"] = True
        if once:
            note.update(once=True, sent=True)
        if clip:
            earlier = job.get("provider_note") or {}
            note["clips"] = list(earlier.get("clips") or []) + [{"clip": clip, "job": started["id"]}]
        job["provider_note"] = note
        await self.db.arun("UPDATE jobs SET provider_key = ?, provider = ?, server = ? WHERE id = ?",
                           (choice["key"]["id"] if choice["key"]["id"] > 0 else None, json.dumps(note), choice["provider"]["name"], job["id"]))
        print("Job {}{}: {} on {} (key {}), the provider's job {}, request {}.".format(
            job["id"], " clip {}".format(clip) if clip else "", model_id, choice["provider"]["name"], choice["key"]["label"],
            started["id"], note["request_id"] or "-"))
        live["node"] = "Waiting for the provider"
        self.notify(job["user_id"], job=job["id"])   # its provider and server were just written: that one job, read again

        def progress(answer):
            rec.answered(answer)   # its own queue, then its making, when the provider says so (no call more)
            done = answer.get("progress")
            if isinstance(done, (int, float)) and not isinstance(done, bool):
                now, step = time.time(), int(max(0.0, min(1.0, done)) * 100)
                if "first_step" not in live:
                    live["first_step"] = (now, step)
                live.update(step=step, steps=100, step_time=now)
            if answer.get("message"):
                live["node"] = str(answer["message"])[:120]
            self.notify(job["user_id"], progress=job["id"])   # from memory: no database call (Task 47)

        # A paid job is followed to its end whatever happens here: a cancel after it was sent only stops waiting (remove)
        answer = await adapter.follow(choice["secret"], started["id"], progress,
                                      None if paid else (lambda: bool(live.get("cancel"))), RENDER_MOST)
        if isinstance(answer.get("cost_usd"), (int, float)):   # what the provider charged, in US dollars (admins only)
            note["cost_usd"] = answer["cost_usd"]
        if isinstance(answer.get("character_cost"), (int, float)):   # ElevenLabs credits it counted (admins only)
            note["character_cost"] = answer["character_cost"]
            await offload(registry.spent_eleven, self.db, choice["key"]["id"], answer["character_cost"])
        if paid and live.get("let_go"):   # the person stopped waiting while it was made (remove)
            note["let_go"] = True
        cost = answer.get("cost") if not answer.get("studio_cancelled") else None   # cost_of'd by status()
        if clip:
            note["clips"][-1]["cost"] = cost
            costs = [c.get("cost") for c in note["clips"]]
            cost = sum(costs) if all(isinstance(c, (int, float)) for c in costs) else None   # the whole chain's, once known
        note.update(status=answer.get("status"), cost=cost, quote=answer.get("quote") or note["quote"],
                    request_id=answer.get("request_id") or note["request_id"])
        await self.db.arun("UPDATE jobs SET provider = ? WHERE id = ?", (json.dumps(note), job["id"]))
        if answer.get("studio_cancelled"):
            live["charged"] = bool(answer.get("charged", True))
            raise Cancelled()
        if answer.get("status") == "failed":
            raise provider_contract.job_problem(answer)
        if answer.get("status") != "succeeded":
            raise provider_base.RequestProblem("The provider cancelled the job.")
        return (adapter, choice, started, answer), ctx

    async def _run_provider_chain(self, job, live, wf, settings, clips):
        """A long video made of several clips by a provider's model, each starting on the last frame of the one before
        it, then joined into one video. The prompt may give each clip its own part, separated
        by a line of dashes (CLIP_BREAK); the job's last frame is the end of the final clip only. Each clip is its own
        call with its own Idempotency-Key (the job's and the clip's number), on the job's key."""
        schema = workflows.describe(wf)
        slots, roles = schema["slots"], {c["role"]: c for c in schema["controls"] if c["role"]}
        full_ctx = workflows.context(schema, settings)
        prompt = str((settings.get("values") or {}).get(roles["prompt"]["id"], roles["prompt"]["default"]) or "")
        prompts = [part.strip() for part in CLIP_BREAK.split(prompt) if part.strip()] or [prompt]
        refs = dict(settings.get("refs") or {})
        rec = job_steps.of(self, job)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.tmp_dir) as tmp:
            tmp = Path(tmp)
            parts, previous = [], None
            for i in range(clips):
                live.update(clip=i + 1, clips=clips, step=0, steps=0, node="")
                live.pop("first_step", None)
                self.notify(job["user_id"], progress=job["id"])
                clip_settings = copy.deepcopy(settings)
                clip_settings["values"] = dict(settings.get("values") or {})
                clip_settings["values"][roles["prompt"]["id"]] = prompts[min(i, len(prompts) - 1)]
                clip_refs = dict(refs)
                if previous:
                    clip_refs[slots["first_frame"]] = {"comfy_name": previous, "name": "end of clip {}".format(i)}
                if i < clips - 1:
                    clip_refs.pop(slots.get("last_frame"), None)   # only the final clip ends on the last-frame image
                clip_settings["refs"] = clip_refs
                (adapter, choice, started, answer), _ = await self._provider_clip(job, live, wf, clip_settings, clip=i + 1)
                outputs = [o for o in answer.get("outputs") or [] if isinstance(o, dict)]
                n = next((n for n, o in enumerate(outputs)
                          if _kind_of_output(o, Path(str(o.get("name") or "")).suffix or ".mp4") == "video"), None)
                if n is None:
                    raise provider_base.ProviderProblem("The provider finished clip {} but sent no video.".format(i + 1))
                part = tmp / "clip_{}.mp4".format(i)
                live["node"] = "Fetching clip {}".format(i + 1)
                self.notify(job["user_id"], progress=job["id"])
                rec.begin(job_steps.DOWNLOAD, i + 1)
                await adapter.fetch_output(choice["secret"], started["id"], n, part, outputs)
                parts.append(part)
                if i < clips - 1:
                    rec.begin(job_steps.PREPARING, i + 2)   # the next clip's first frame, cut from this one and kept
                    frame = await media.last_frame(part, tmp / "frame_{}.png".format(i))
                    previous = await keep_reference(self.storage, "chain_{}_{}.png".format(job["id"], i + 1), frame.read_bytes())
            live.update(node="Joining the clips", step=0, steps=0)
            rec.begin(job_steps.FINISHING)
            self.notify(job["user_id"], progress=job["id"])
            folder, stem = await offload(self._target, job)
            target = folder / (stem + ".mp4")
            await media.join(parts, target)
        found = await media.probe(target)
        made = dict(full_ctx, fps=await media.frame_rate(target), audio=bool(found.get("audio")))
        if found.get("width"):
            made.update(width=found["width"], height=found["height"])
        await offload(self._record, job, "video", target, made)

    async def _clean_voice_here(self, job, live, wf):
        """A provider's job (a lip sync) whose voice track has music, effects or other people under the voice, and asks
        for it to be taken out ("clean_voice"): the voice is separated first by whichever provider offers separate_voice
        through the router, and its voice track becomes
        the voice alone, kept as a reference file of its own. The job keeps its own settings, so making it again cleans
        the original track again. None offers it: the job fails with NO_CLEAN_VOICE."""
        settings = job["settings"]
        slot = (workflows.describe(wf).get("slots") or {}).get("voice_track")
        given = (settings.get("refs") or {}).get(slot) if slot and settings.get("clean_voice") is True else None
        if not given or not given.get("comfy_name"):
            return settings
        name = given["comfy_name"]
        if not await offload(kept_reference, self.storage, name):
            raise provider_base.RequestProblem("The voice track {} is missing: add it to the job again.".format(name))
        voice = await self._separate_voice(job, live, name)
        live["node"] = ""
        return dict(settings, refs=dict(settings["refs"], **{slot: {"comfy_name": voice, "name": "the voice of {}".format(given.get("name") or "the track")}}))

    async def _separate_voice(self, job, live, name):
        """The voice of the reference file `name`, separated by the provider the router picks for CLEAN_VOICE (its key
        held for this step alone, then let go), and kept as a reference file of its own: its name. While every key
        that offers it is busy it waits, as a queued job would."""
        if self.router is None:
            raise provider_base.RequestProblem(NO_CLEAN_VOICE)
        holder = "{}-clean-voice".format(job["id"])   # what holds the key in the router's count: not the job's own key
        own = (job.get("choice") or {}).get("key") or {}
        first = None
        blocked, refused = await _blocked(self, job, CLEAN_VOICE)
        if refused:
            raise JobError(refused)
        while True:
            choice, problem = await offload(self.router.pick, CLEAN_VOICE, (), blocked)
            if problem:
                raise provider_base.RequestProblem(NO_CLEAN_VOICE)
            if choice is not None:
                break
            # Busy because this very job holds the key (one key for the lip sync and the separation,
            # one job at a time): the separation runs on it, before the lip sync, without counting it twice.
            first = next((c for c in await offload(self.router.candidates, CLEAN_VOICE) if own.get("id") is not None
                          and c["key"]["id"] == own["id"] and c["provider"]["id"] not in blocked
                          and self.router.why_not(c) == "full"), None)
            if first is not None:
                holder = None
                break
            if live.get("cancel"):
                raise Cancelled()
            live["node"] = "Waiting for voice separation"
            self.notify(job["user_id"], progress=job["id"])
            await asyncio.sleep(2)
        data = await offload(self.storage.read_bytes, REFERENCES, name)
        metadata = await offload(self._who, job)
        tries = int((job.get("settings") or {}).get("not_ready_tries") or 0) if isinstance(job.get("settings"), dict) else 0
        key = provider_contract.idempotency_key(job["id"], None, tries) + "-clean-voice"

        async def attempt(armed):
            adapter = await offload(self.router.adapter, armed["provider"])
            await paid_lock(self, job, adapter)
            await model_lock(self, job, armed["provider"])
            sent = await adapter.upload(armed["secret"], name=name, data=data)
            return adapter, await adapter.start(armed["secret"], CLEAN_VOICE, {"audio": sent}, metadata, key)

        try:
            (adapter, started), choice = await self.router.run(CLEAN_VOICE, attempt, job_id=holder, first=first,
                                                               **({"skip_providers": blocked} if blocked else {}))
        except provider_router.NoProvider:
            raise provider_base.RequestProblem(NO_CLEAN_VOICE)
        try:
            live["node"] = "Taking the voice out of the music ({})".format(choice["provider"]["name"])
            self.notify(job["user_id"], progress=job["id"])
            print("Job {}: the voice taken out on {} (key {}), the provider's job {}.".format(
                job["id"], choice["provider"]["name"], choice["key"]["label"], started["id"]))
            answer = await adapter.follow(choice["secret"], started["id"], None, lambda: bool(live.get("cancel")), RENDER_MOST)
            if answer.get("studio_cancelled"):
                live["charged"] = bool(answer.get("charged", True))
                raise Cancelled()
            if answer.get("status") == "failed":
                raise provider_contract.job_problem(answer)
            if answer.get("status") != "succeeded":
                raise provider_base.RequestProblem("The provider cancelled the voice separation.")
            outputs = [o for o in answer.get("outputs") or [] if isinstance(o, dict)]
            n = next((n for n, o in enumerate(outputs) if Path(str(o.get("name") or "")).stem == "voice"), None)
            if n is None:   # no output named voice: the first sound (the contract's order is voice, then music_fx)
                n = next((n for n, o in enumerate(outputs) if _kind_of_output(o, _suffix_of_output(o)) == "audio"), None)
            if n is None:
                raise provider_base.ProviderProblem("The voice separation finished but sent no voice.")
            self.tmp_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.tmp_dir) as tmp:
                target = Path(tmp) / ("voice" + (_suffix_of_output(outputs[n]) or ".wav"))
                await adapter.fetch_output(choice["secret"], started["id"], n, target, outputs)
                return await keep_reference(self.storage, "voice_" + Path(name).stem + target.suffix, target.read_bytes())
        finally:
            if holder is not None:
                self.router.release(choice, holder)

    async def _provider_files(self, adapter, secret, inputs, model_id=None, job=None, links_at=None, linked=None):
        """The job's `input` with each file ({"file": the studio's name}) uploaded to the provider and given as its
        file id. The files are the studio's own copies (references.keep_reference). A file the provider fetches only from
        a public address (the adapter's link_mode "must": OpenRouter's videos and most voice tracks) is given as a
        short-lived link to it instead (provider_links), its name added to `linked`; so is one the provider would rather
        fetch ("prefer": the reference pictures and frames of OpenRouter's video models, which would make the request too
        large) when the studio has a public https address."""
        async def one(value):
            if isinstance(value, list):
                return [await one(v) for v in value]
            if not (isinstance(value, dict) and "file" in value):
                return value
            name = value["file"]
            if not await offload(kept_reference, self.storage, name):
                raise provider_base.RequestProblem("The file {} is missing: add it to the job again.".format(name))
            mode = adapter.link_mode(model_id, value.get("kind")) if job is not None else None
            if mode == "prefer" and not provider_links.public_base(self.public_url):
                mode = None   # no public address: the file goes inside the request, as before
            if mode:
                if value.get("kind") == "image":   # a very large picture is linked as a smaller copy (the same every time)
                    smaller = adapter.linked_copy(name, await offload(self.storage.read_bytes, REFERENCES, name))
                    if smaller:
                        name = await keep_reference(self.storage, re.sub(r"^scene_[0-9a-f]{10}_", "", name).rsplit(".", 1)[0] + ".jpg", smaller)
                url = provider_links.link(self.public_url, job["id"], name, links_at, adapter.model_name(model_id))
                if linked is not None and name not in linked:
                    linked.append(name)
                print("Job {}: a link to its file {} made for the provider, open while the job runs (at most {} h).".format(
                    job["id"], name, provider_links.LIFE // 3600))
                return url
            data = await offload(self.storage.read_bytes, REFERENCES, name)
            return await adapter.upload(secret, name=name, data=data)
        return {name: await one(value) for name, value in inputs.items()}

    async def _comfy_files(self, adapter, secret, graph, settings):
        """A ComfyUI graph with each of the job's reference files (the studio's names, in its loader nodes) uploaded to
        the server and named as the server stored it."""
        names = {str(ref["comfy_name"]) for ref in (settings.get("refs") or {}).values()
                 if isinstance(ref, dict) and ref.get("comfy_name")}
        sent, graph = {}, copy.deepcopy(graph)
        for node in graph.values():
            for key, value in (node.get("inputs") or {}).items():
                if not isinstance(value, str) or value not in names:
                    continue
                if value not in sent:
                    if not await offload(kept_reference, self.storage, value):
                        raise provider_base.RequestProblem("The file {} is missing: add it to the job again.".format(value))
                    data = await offload(self.storage.read_bytes, REFERENCES, value)
                    sent[value] = await adapter.upload(secret, name=value, data=data)
                node["inputs"][key] = sent[value]
        return graph

    def _who(self, job):
        """The metadata sent with each call to a provider: who the job is for and where it was made, {"scene":
        {"user", "project", "module", "job"}} (what it lacks left out). A provider may log, limit and sort its
        jobs by it. A module is a project with a parent (its canvas); a job on a project's own canvas is in the
        project's main canvas, named as the canvas is."""
        scene = {"job": {"id": job["id"], "name": job.get("name") or ""}}
        with as_everyone():
            user = self.db.one("SELECT id, name, email FROM users WHERE id = ?", (job["user_id"],))
            place = self.db.one("SELECT id, ref, name, canvas_name, parent_id FROM projects WHERE id = ?",
                                (job["project_id"],)) if job.get("project_id") else None
            top = self.db.one("SELECT id, ref, name, canvas_name FROM projects WHERE id = ?",
                              (place["parent_id"],)) if place and place["parent_id"] else place
        if user:
            scene["user"] = {"id": user["id"], "name": user["name"], "email": user["email"]}
        if top:
            scene["project"] = {"id": top["id"], "ref": top["ref"], "name": top["name"]}
            module = place if place["parent_id"] else None
            scene["module"] = ({"id": module["id"], "ref": module["ref"], "name": module["name"]} if module
                               else {"id": top["id"], "ref": top["ref"], "name": top["canvas_name"] or outputs_mod.MAIN_CANVAS})
        return {"scene": scene}

    def _target(self, job):
        folder = self.outputs.folder(job["user_id"]) / self.outputs.relative(job.get("project_id"))   # its project's folder
        folder.mkdir(parents=True, exist_ok=True)
        stem = "{}_{}".format(re.sub(r"[^\w.-]+", "_", job["name"]).strip("._") or "scene",
                              time.strftime("%Y%m%d_%H%M%S"))
        return folder, stem

    def _record(self, job, kind, target, ctx, name=None):
        if job.get("project_id") and not self.db.one(
                "SELECT 1 FROM projects q LEFT JOIN projects t ON t.id = q.parent_id WHERE q.id = ? AND q.deleted IS NULL "
                "AND t.deleted IS NULL", (job["project_id"],)):
            media.remove_result(target)   # its project was deleted (or is in Recently deleted) while it ran: nothing is filed
            return
        # Its path inside the user's folder, in its project's folder (an edit writes at the top: it is moved there).
        filename = self.outputs.settle(job["user_id"], job.get("project_id"), target)
        target = self.outputs.folder(job["user_id"]) / filename
        item_id = self.db.run(
            "INSERT INTO generations (user_id, job_id, project_id, workflow, kind, name, filename, summary, settings, "
            "context, seconds, size, run, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (job["user_id"], job["id"], job.get("project_id"), job["workflow"], kind, name or job["name"], filename,
             job["summary"], json.dumps({k: v for k, v in job["settings"].items() if k != "turn"}), json.dumps(ctx), round(time.time() - job["started"], 1),
             target.stat().st_size, placement.run_of(job), time.time()))
        if kind != "text":   # a transcript or a list of times is no result to show on Home
            self._started(job)
        if kind in ("image", "video"):   # its thumbnail, made now rather than when the canvas first asks for it
            rec = job_steps.of(self, job)   # and timed, in the background, as the job's Thumbnail step (Task 56)
            try:
                asyncio.get_running_loop().create_task(self._poster(rec, target))
            except RuntimeError:   # on one of the database's threads (db.offload): the workers' loop makes it
                if self.loop is not None:
                    self.loop.call_soon_threadsafe(lambda: self.loop.create_task(self._poster(rec, target)))
        if kind == "video" and item_id and self.previews is not None:
            self.previews.ask(item_id)   # Task 48: its small preview for the canvas, made in the background (not a job)
        # A step the agent told where to keep its result ("save_to": /videos/3) puts it there; earlier tries become takes.
        slot = (job.get("settings") or {}).get("save_to_state")
        if slot and item_id:
            core.keep_take(self.db, job["user_id"], slot, item_id)
        # A job that names a board of the canvas ("board": Characters, Outputs) puts its result there (placement.py).
        if item_id:
            placement.place(self.db, job, item_id)
        # A step the agent planned as something to reuse ("keep": a character called Maya) goes into shared memory.
        keep = (job.get("settings") or {}).get("keep")
        if item_id and self.assets_dir and job.get("project_id"):
            from . import project_assets   # made in a project's Assets: every result is an asset there, in its group
            try:
                if project_assets.is_assets(self.db, job["project_id"]):
                    project_assets.keep_result(self.db, self.assets_dir, job, item_id, target, kind)
                    keep = None
            except OSError:
                keep = None   # the result is in the library either way
        if keep and item_id and self.assets_dir:
            try:
                memory.keep_made(self.db, self.assets_dir / str(job["user_id"]), job["user_id"], item_id, target, kind, keep)
            except OSError:
                pass   # the result is in the library either way; only its copy for reuse is missing
        return item_id

    @staticmethod
    async def _poster(rec, target):
        """A result's thumbnail (media.make_poster_soon, best effort as before), its time kept as a background step."""
        row = rec.background(job_steps.THUMBNAIL)
        try:
            await media.make_poster_soon(target)
        finally:
            rec.finished(row)

    def _started(self, job):
        """Task 33: the first result in an organization turns its Home from the first steps to the Screening Room, for
        everyone in it, in their open pages too ("org_changed"). Never stops the result from being kept."""
        try:
            first = orgs.mark_started(self.db, job.get("project_id"))
            if first and self.say:
                for person in orgs.user_ids(self.db, first[0]):
                    self.say(person, {"org_changed": first[1]})
        except Exception as e:  # Home's choice must never cost a result
            print("Marking an organization started failed: {}: {}".format(type(e).__name__, e))

    # ------------------------------------------------------------ helpers

    def history(self):
        """Earlier runs, for time estimates."""
        with as_everyone():   # every user's runs: how long a workflow takes does not depend on who ran it
            rows = self.db.all("SELECT workflow, context, seconds FROM generations ORDER BY created DESC LIMIT 500")
        return [dict(r, context=json.loads(r["context"])) for r in rows]

    def _notify_all_waiting(self, also, job_id=None):
        """A job started or ended: everyone with a waiting job is told their jobs' new places, worked out once for all
        (Task 47: `queue`, not a whole list each). `also`: the person whose job `job_id` started, told that one job
        (without `job_id`, their whole list, as before)."""
        for user_id, places in self.places().items():
            self.notify(user_id, queue=places)
        if also:
            if job_id:
                self.notify(also, job=job_id)
            else:
                self.notify(also)

    def _made_told(self, job, made):
        """Who is told what a finished job made: each event (one per project its items are in) to the people that
        project lets in now (sharing.people_of; its maker too, unless they left it), never one in Recently deleted; an
        item in no project to its maker. {user id: [events]}."""
        told = {}
        for event in made:
            project = event["project"]
            if project and sharing.deleted(self.db, project):
                continue
            for person in (sharing.people_of(self.db, project) if project else [job["user_id"]]):
                told.setdefault(person, []).append(event)
        return told

    def _made_event(self, job):
        """Task 47: what a finished job made, for the live message's `items`: [{"what": "made", "project", "ids",
        "placed"}], one per project (`placed`: put on a named board, so the canvas's placement is read again)."""
        with as_everyone():
            rows = self.db.all("SELECT id, project_id, kind FROM generations WHERE job_id = ? ORDER BY id", (job["id"],))
        settings = job.get("settings") if isinstance(job.get("settings"), dict) else {}
        board = bool(placement.clean_board(settings.get("board")))
        found = {}
        for row in rows:
            event = found.setdefault(row["project_id"], {"what": "made", "project": row["project_id"], "ids": [], "placed": board})
            event["ids"].append(row["id"])
            event["placed"] = event["placed"] or placement.is_final(job, row["kind"])
        return list(found.values())

    @staticmethod
    def _eta(job, live, now):
        if job["status"] != "running":
            return None
        clips, clip = live.get("clips") or 1, live.get("clip") or 1
        per_clip = (job.get("est_seconds") or 0) / clips
        first = live.get("first_step")
        if first and live.get("steps") and live["step"] > first[1]:
            per_step = (live["step_time"] - first[0]) / (live["step"] - first[1])
            current = max(0, per_step * (live["steps"] - live["step"]) - (now - live["step_time"]))
            return current + per_clip * (clips - clip)
        if job.get("est_seconds"):
            return max(0, job["est_seconds"] - (now - job["started"]))
        return None
