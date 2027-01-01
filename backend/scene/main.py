"""Scene.ai: the web app. Builds the FastAPI application and wires its parts together."""

import asyncio
import json
import os
import posixpath
import re
import time
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx
import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware

from . import aftercare, backup, previews, live_updates, bug_reports, claude, claude_accounts, claude_connection, claude_takeover, endpoints, health, langfuse_trace, media, motion, roles, sharing, semantic, sequence, shared, skills, speed, staff, traces, trash, turns, vault
from .agent import Agent, AgentError
from .api import access as access_api, brief as brief_api, admin, auth, site_media as site_media_api, invites as invites_api, orgs as orgs_api, team as team_api, bug_reports as bug_reports_api, provider_links as provider_links_api, claude_accounts as claude_accounts_api, client_errors, director, speed as speed_api, console as console_api, exports as exports_api, project_assets as project_assets_api, film, film_ops, kit as kit_api, library, my_skills, org_skills as org_skills_api, plans as plans_api, providers as providers_api, runs, shares, studio, trash as trash_api, watch as watch_api, workspace, canvas_versions as canvas_versions_api
from .catalog import Catalog
from .providers import registry as provider_registry
from .providers.router import Router
from .providers.workflows import ProviderWorkflows
from .comfy import workflows
from .config import load_settings
from .credits import Credits, OverCap
from .db import as_everyone, offload, open_database
from .jobs import JobManager
from .outputs import Outputs
from . import storage as stores   # (`storage` is create_app's folder)
from . import payer as payer_lock   # the lock on paid APIs (Task 5)
from .plans import PlanRunner
from .security import LoginThrottle, RateLimit, is_https, same_origin


class Hub:
    """The open browser connections of each user, for live queue updates, and the page each one has open.

    Its connections live on the event loop. A call from one of the database's threads (a helper run with db.offload)
    is handed to the loop (`elsewhere`)."""

    def __init__(self):
        self.sockets = {}
        self.pages = {}   # connection -> {"page": "#/canvas", "since": when it connected}
        self.watchers = set()   # the admin console's open pages, told the number of people online as it changes
        self.jobs_told = False   # a "jobs changed" for the console is on its way
        self.queue = lambda: {}  # how many jobs run and wait now, sent with it (main.create_app sets it; it queries)
        self.offload = None      # runs a function that queries off the event loop (db.offload; main.create_app sets it)
        self.loop = None         # the app's event loop, once it runs
        self.shared = None       # several processes (shared.py, redis_url): what one sends, every one delivers to its own
        # Who has which project open now (Part 5, "who's here"): connection -> {"user", "project", "module"}, only after
        # sharing.require said the user is in it. Kept in memory, in this process: with several processes (redis_url)
        # each knows only its own connections.
        self.places = {}
        self.on_place = None     # called with a project id whose present people changed (main.create_app sets it)
        # Task 47: each user's live messages are numbered (`seq`, counting up per person) so a page sees a gap; with
        # several processes the count is Redis's (shared.publish_numbered). A tab that did not say it knows small
        # messages (opened before this update) is sent the whole message instead (`on_old(user_id, library_changed)`).
        self.counts = {}
        self.on_old = None

    def _everywhere(self, message):
        """With several processes, a message goes through Redis to the one that has the page open: True when it did."""
        if self.shared is None or not self.shared.enabled:
            return False
        asyncio.ensure_future(self.offload(self.shared.publish, message))   # a network call: off the loop
        return True

    def deliver(self, message):
        """A message from Redis (shared.listen): to this process's own open pages."""
        if "drop" in message:
            self._drop_here(message["drop"])
        elif message.get("live"):
            self._deliver_live(message["user"], message["text"], message.get("small", False), message.get("library", False))
        elif message.get("user") is None:
            self._tell_here(message["text"])
        else:
            self._send_here(message["user"], message["text"])

    def elsewhere(self, fn, *args):
        """True when called off the app's event loop (a database thread): `fn(*args)` is then run on the loop."""
        if self.loop is None or _running_loop() is self.loop:
            return False
        self.loop.call_soon_threadsafe(fn, *args)
        return True

    def add(self, user_id, ws, small=False):
        """`small`: the page knows small live messages (Task 47); one that does not is sent the whole message."""
        arrived = user_id not in self.sockets
        self.sockets.setdefault(user_id, set()).add(ws)
        self.pages[ws] = {"page": "", "since": time.time(), "small": small}
        if arrived:
            self.tell_watchers()

    def discard(self, user_id, ws):
        self.sockets.get(user_id, set()).discard(ws)
        self.pages.pop(ws, None)
        left = self.places.pop(ws, None)
        if left and self.on_place:
            self.on_place(left["project"])
        if user_id in self.sockets and not self.sockets[user_id]:
            self.sockets.pop(user_id, None)   # nobody with no connection left counts as online
            self.counts.pop(user_id, None)    # their next connection starts from its whole message (and its number)
            self.tell_watchers()

    def watch(self, ws):
        """A page of the admin console, told the number at once and again as it changes. It is not someone online."""
        self.watchers.add(ws)
        asyncio.ensure_future(self._send(None, ws, self.headcount()))

    def unwatch(self, ws):
        self.watchers.discard(ws)

    def headcount(self):
        return json.dumps({"online_users": self.online()})

    def tell_watchers(self):
        self.tell({"online_users": self.online()})

    def tell(self, message):
        """Send something to every open page of the admin console: {"online_users": n}, {"jobs": true}, {"alerts": n}."""
        if self.elsewhere(self.tell, message):
            return
        if not self._everywhere({"user": None, "text": json.dumps(message)}):
            self._tell_here(json.dumps(message))

    def _tell_here(self, text):
        for ws in list(self.watchers):
            asyncio.ensure_future(self._send(None, ws, text))

    def jobs_changed(self):
        """Tell the console's pages that a job changed, at most once a second: a busy queue changes many times a second."""
        if not self.watchers or self.jobs_told or self.elsewhere(self.jobs_changed):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:   # not from the app's own loop (a test calling straight in): nothing is listening
            return
        self.jobs_told = True

        async def tell():
            self.jobs_told = False
            counts = await self.offload(self.queue) if self.offload else self.queue()   # no offload: a Hub of a test's own
            self.tell({"jobs": counts or True})
        loop.call_later(1, lambda: asyncio.ensure_future(tell()))

    def set_page(self, ws, page):
        if ws in self.pages:
            self.pages[ws]["page"] = page

    def set_place(self, ws, user_id, place):
        """The project (and module) a connection shows now, or None. Tells who is there in each project it changes."""
        if ws not in self.pages:
            return
        old = self.places.pop(ws, None)
        if place:
            self.places[ws] = dict(place, user=user_id)
        if old == self.places.get(ws):
            return
        for project in {p["project"] for p in (old, place) if p}:
            if self.on_place:
                self.on_place(project)

    def present(self, project_id):
        """Who has this project open now: user id -> the module of their newest tab there. Three tabs are one person."""
        found = {}
        for ws, place in self.places.items():
            if place["project"] == project_id:
                found[place["user"]] = place["module"]
        return found

    def forget(self, user_id, project_id):
        """Someone taken out of a project: no longer counted there, nor told about it."""
        if self.elsewhere(self.forget, user_id, project_id):
            return
        gone = [ws for ws, place in self.places.items() if place["user"] == user_id and place["project"] == project_id]
        for ws in gone:
            self.places.pop(ws, None)
        if gone and self.on_place:
            self.on_place(project_id)

    def online(self):
        """How many users have the app open: someone with three tabs is one user."""
        return len(self.sockets)

    def people(self):
        """Who has the app open: user id -> the pages of their open tabs and when the first one opened."""
        found = {}
        for user_id, sockets in self.sockets.items():
            tabs = [self.pages[ws] for ws in sockets if ws in self.pages]
            found[user_id] = {"pages": sorted({t["page"] for t in tabs if t["page"]}),
                              "since": min((t["since"] for t in tabs), default=time.time()), "tabs": len(tabs)}
        return found

    def drop(self, user_id):
        """Close every open page of a user whose sessions were ended (disabled, signed out by an admin)."""
        if self.elsewhere(self.drop, user_id):
            return
        if not self._everywhere({"drop": user_id}):
            self._drop_here(user_id)

    def _drop_here(self, user_id):
        for ws in list(self.sockets.get(user_id, ())):
            asyncio.ensure_future(self._close(user_id, ws))

    async def _close(self, user_id, ws):
        try:
            await ws.close(code=4401)
        except Exception:
            pass
        self.discard(user_id, ws)

    def is_online(self, user_id):
        return bool(self.sockets.get(user_id))

    def send(self, user_id, message):
        if self.elsewhere(self.send, user_id, message):
            return
        if not self._everywhere({"user": user_id, "text": message}):
            self._send_here(user_id, message)

    def _send_here(self, user_id, message):
        for ws in list(self.sockets.get(user_id, ())):
            asyncio.ensure_future(self._send(user_id, ws, message))

    # ---------------------------------------------------------------- Task 47: numbered live messages

    @staticmethod
    def numbered(body, seq):
        return json.dumps({"seq": seq, **body})

    async def seq_now(self, user_id):
        """The number of the user's last live message (0 before any): a whole message carries it."""
        if self.shared is not None and self.shared.enabled:
            return await self.offload(self.shared.seq, user_id)
        return self.counts.get(user_id, 0)

    async def send_live(self, user_id, body):
        """A user's live message (a dict), numbered and sent to their open pages, wherever they are open. Awaited, so
        one person's messages leave in the order they were made."""
        small, library = "jobs" not in body, bool(body.get("items") or body.get("library_changed"))
        if self.shared is not None and self.shared.enabled:   # counted and published in one Redis transaction
            await self.offload(self.shared.publish_numbered, user_id, body, {"live": True, "small": small, "library": library})
            return
        self.send_live_now(user_id, body)

    def send_live_now(self, user_id, body):
        """send_live in this process (no Redis), from the loop or from a test with none."""
        seq = self.counts.get(user_id, 0) + 1
        self.counts[user_id] = seq
        self._deliver_live(user_id, self.numbered(body, seq), "jobs" not in body,
                           bool(body.get("items") or body.get("library_changed")))

    def _deliver_live(self, user_id, text, small, library):
        """To this process's open pages of the user: a small message only to the pages that know it; the others are
        sent the whole message (on_old)."""
        old, for_old = False, text
        if not small and library:   # a whole message with items: a tab that cannot read them is told the library changed
            body = json.loads(text)
            if not body.get("library_changed"):
                for_old = json.dumps(dict(body, library_changed=True))
        for ws in list(self.sockets.get(user_id, ())):
            if not (self.pages.get(ws) or {}).get("small"):
                if small:
                    old = True
                    continue
                asyncio.ensure_future(self._send(user_id, ws, for_old))
                continue
            asyncio.ensure_future(self._send(user_id, ws, text))
        if old and self.on_old is not None:
            self.on_old(user_id, library)

    def send_old(self, user_id, text):
        """The whole message, to the user's open pages here that do not know small messages."""
        for ws in list(self.sockets.get(user_id, ())):
            if not (self.pages.get(ws) or {}).get("small"):
                asyncio.ensure_future(self._send(user_id, ws, text))

    async def _send(self, user_id, ws, message):
        """Send to one connection: a user's (`user_id`), or a console page's (None). One that is gone is forgotten."""
        try:
            await ws.send_text(message)
        except Exception:
            if user_id is None:
                self.unwatch(ws)
            else:
                self.discard(user_id, ws)


def _running_loop():
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def quiet_resets(loop):
    """Leave out of the console a browser closing a connection (Windows: "ConnectionResetError: [WinError 10054]" with a
    traceback from asyncio's proactor). A video player does it all the time, dropping a download it no longer needs; it
    is no error of the studio. Anything else is reported as before."""
    before = loop.get_exception_handler()

    def handle(loop, context):
        if isinstance(context.get("exception"), (ConnectionResetError, ConnectionAbortedError)):
            return
        if before:
            before(loop, context)
        else:
            loop.default_exception_handler(context)
    loop.set_exception_handler(handle)


def create_app(settings=None):
    settings = settings or load_settings()
    for warning in getattr(settings, "warnings", ()):
        print("WARNING: " + warning)
    storage = settings.path("storage_dir")
    vault.configure(settings.path("secret_key_file"))
    if getattr(settings, "skills_dir", ""):   # a folder of skills of its own (a test studio's copy)
        skills.FOLDER = settings.path("skills_dir").resolve()
    if hasattr(time, "tzset"):   # Linux, macOS: the app's local time is the studio's (time_zone), not the machine's
        os.environ["TZ"] = settings.time_zone
        time.tzset()
    db = open_database(settings, storage)
    with as_everyone():
        vault.seal_stored(db)   # secrets saved before they were encrypted
    endpoints.seed(db, settings)   # the servers and APIs of the console's Servers section
    provider_registry.seed(db, settings)   # the providers and keys (migrations 0015-0019): where every model comes from
    claude_accounts.seed(db)
    claude_accounts.make_private(claude_accounts.studio_folder(settings))
    staff.configure(db)   # the console's roles as an admin last saved them
    catalog = Catalog(ProviderWorkflows(db))   # the providers' models, offered as workflows
    router = Router(db, settings)   # which provider and key run each model
    credits = Credits(db, settings)
    # The agent tabs' Claude sessions run in a folder of the studio's storage that never changes (Claude Code finds a
    # session by its folder), with either connection (Claude on this PC, an API key).
    agent = Agent(settings.agent_model, services=list(filter(None, [
        claude.service(settings.claude_models, settings.claude_timeout, settings.claude_fast_model, storage / "claude-home",
                       settings.claude_context)])))
    from .chatgpt import Connection
    agent.chatgpt = Connection(storage / "studio-chatgpt")
    agent.hidden = {m.strip() for m in settings.hidden_models.split(",") if m.strip()}
    claude_accounts.make_private(agent.chatgpt.home)
    agent.motion_model = settings.claude_motion_model   # who writes the motion pages (agent.builder)
    claude_connection.apply(db, settings)   # how the studio reaches Claude Code, as an admin picked it in the console
    # Each account's usage as last reported (claude_accounts.py, migration 0028), for the console's list
    claude_connection.load_limits(db, claude_accounts.every(db, settings))
    claude.ON_LIMITS = claude_connection.keep_limits(db)

    async def pick_account():
        """Background work uses the same Studio account as chat."""
        return await offload(claude_accounts.for_work, db, settings, claude.CALLER.get())
    claude.PICK = pick_account
    claude.SPEND = claude_takeover.Spending(db)   # API keys' monthly budgets for the agent (migration 0030)
    hub = Hub()

    def queue_counts():
        with as_everyone():
            rows = db.all("SELECT status, COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'running') GROUP BY status")
        found = {r["status"]: r["n"] for r in rows}
        return {"running": found.get("running", 0), "waiting": found.get("queued", 0)}
    hub.queue = queue_counts
    hub.offload = db.offload

    # Task 47: what each user's open pages are sent, only what changed (live_updates.py); joined per second per person
    updates = live_updates.Updates(hub, lambda: app.state.jobs, credits, db.offload, LIVE_EVERY)

    def live_message(user_id, library_changed=False, seq=None):
        """The whole message a user's open pages are sent (on connecting, on asking, and to a tab opened before Task 47).
        "orgs_credits": the balance of each organization they are in, and what is left of their own limits there
        (credits.standings: never another member's use). "credits": their own old credits (closed at go-live).
        `seq`: the number of their last live message, so the page goes on from it."""
        return json.dumps(updates.full(user_id, library_changed, seq))

    def tell_plans(user_id, plans):
        """The agent's plans that changed, with where the user's jobs stand (plans.py): the live message's `plans`."""
        updates.notify(user_id, plans=plans)
    app_tell_plans = tell_plans

    def tell_skills(user_id):
        """A user's skills changed (an admin published, declined or turned one off): their open pages load them again."""
        if hub.elsewhere(tell_skills, user_id):
            return
        if hub.is_online(user_id):
            hub.send(user_id, json.dumps({"skills_changed": True}))

    def say(user_id, words):
        """A word for a user's open pages, as it is ({"access_requests": 12}): a project's requests changed, its canvas
        changed... Nothing is sent to someone with no page open. Safe to call from a database thread."""
        if hub.elsewhere(say, user_id, words):
            return
        if hub.is_online(user_id):
            hub.send(user_id, json.dumps(words))

    def presence_of(project_id):
        """Who is in a project's canvas now, for the people there: name, role, module. Runs on a database thread."""
        here = hub.present(project_id)
        if not here:
            return [], {}
        roles = {m["user_id"]: m for m in sharing.members(db, project_id)}
        from . import orgs as orgs_module
        top, _ = sharing.top_of(db, project_id)
        for user_id in here:   # someone the organization lets in without a place in the project (its Owner, members of an open one)
            if user_id in roles:
                continue
            if top and top.get("org_id") and orgs_module.role_of(db, top["org_id"], user_id) is None:
                continue   # a Studio admin not in the organization: not shown as someone here (Task 32)
            if sharing.role_in(db, user_id, project_id)[0]:
                with as_everyone():
                    found = db.one("SELECT name FROM users WHERE id = ?", (user_id,))
                roles[user_id] = {"user_id": user_id, "name": found["name"] if found else "", "role": sharing.role_in(db, user_id, project_id)[0]}
        with as_everyone():
            modules = {r["id"]: r for r in db.all("SELECT id, name, canvas_name, parent_id FROM projects WHERE id = ? OR parent_id = ?",
                                                  (project_id, project_id))}
        people = []
        for user_id, module in here.items():
            if user_id not in roles:   # taken out meanwhile
                continue
            row = modules.get(module) or modules.get(project_id) or {}
            name = row.get("name") if row.get("parent_id") else (row.get("canvas_name") or "Module 1")
            people.append({"user_id": user_id, "name": roles[user_id]["name"], "role": roles[user_id]["role"],
                           "module": module, "module_name": name})
        return people, roles

    async def tell_presence(project_id):
        people, roles = await db.offload(presence_of, project_id)
        words = {"presence": {"project": project_id, "people": people}}
        for user_id in {p["user_id"] for p in people}:
            say(user_id, words)

    def presence_changed(project_id):
        if hub.elsewhere(presence_changed, project_id):
            return
        if hub.loop is not None:
            asyncio.ensure_future(tell_presence(project_id))
    hub.on_place = presence_changed

    def notify(user_id, library_changed=False, **why):
        """Send a user's open pages what changed (live_updates.py: why it changed, in the smallest words that are true;
        nothing said: the whole message). A render's progress changes many times a second: a user is sent at most one
        message a second (a result, a failure, a cancel at once), and nothing is made for one with no page open. Safe to
        call from a database thread: it is handed to the event loop."""
        updates.notify(user_id, library_changed, **why)

    @asynccontextmanager
    async def lifespan(app):
        quiet_resets(asyncio.get_running_loop())
        hub.loop = asyncio.get_running_loop()
        app.state.jobs = JobManager(db, catalog, credits, app.state.outputs, notify, storage / "tmp", settings.node_path,
                                    storage / "assets")
        app.state.jobs.router = router   # which provider and key make each job
        app.state.jobs.storage = app.state.storage   # where the files jobs use are kept (references.keep_reference)
        app.state.jobs.public_url = settings.public_url   # where a provider fetches a job's file by link (provider_links.py)
        app.state.jobs.agent = agent   # writes the captions some image models need, just before they render
        app.state.jobs.langfuse = app.state.traces.langfuse   # each finished job, as a span of its turn in Langfuse
        app.state.jobs.say = say   # Task 33: the first result in an organization changes everyone's Home there
        app.state.jobs.previews = app.state.previews   # Task 48: a filed video's small preview, made in the background
        aftercare.install(app.state)   # a shot the agent planned is checked once it is made, with its panel open or not
        # The agent's approved plans run here, step by step (plans.py); the ones a restart interrupted go on.
        app.state.plans = PlanRunner(app.state)
        app.state.jobs.finished.append(app.state.plans.job_ended)
        app.state.jobs.ahead = app.state.plans.ahead   # a plan queueing its next shot keeps its place (jobs.QUEUE_ORDER)
        app.state.plans.start()
        try:   # Task 34: waiting jobs on models their organization may no longer use (after 0049): stopped, refunded once
            await app.state.jobs.stop_moved()
        except Exception as error:   # never stops the start: the queue refuses them at their send anyway
            print("Waiting jobs could not be checked against their organizations' models: {}".format(error))
        app.state.bug_sender = bug_reports.Sender(app.state)   # takes reports left waiting by the last run too
        await app.state.turns.start()   # agent turns a stopped process left running: interrupted, never run again
        await site_media_api.tidy(app.state)   # site media files no item names (a delete that failed, a stopped upload)
        workers = [asyncio.create_task(app.state.jobs.run_forever()), asyncio.create_task(app.state.jobs.run_forever(local=True)),
                   asyncio.create_task(health.Watcher(app.state).run_forever()),   # alerts, sent while nobody watches
                   asyncio.create_task(app.state.traces.langfuse.run_forever()),   # the agent's calls, to Langfuse when one is set
                   asyncio.create_task(director.supervise(app.state)),
                   asyncio.create_task(router.run_forever()),   # each provider key's whoami and models, every 10 minutes
                   asyncio.create_task(app.state.bug_sender.run_forever()),   # bug reports, to Slack when it is set up
                   asyncio.create_task(app.state.turns.run_forever()),   # the agent turns' beat, stops and cleanup
                   asyncio.create_task(trash.run_forever(app.state)),
                   app.state.previews.start()]   # Task 48: small preview videos, one at a time, never beside an edit   # Recently deleted: what is older than trash_days goes
        if settings.backup_keep > 0:   # Task 43: no copy before the first page; the schedule makes it about a minute later
            copies = (db, app.state.backup_dir, settings.config_file, settings.backup_keep)
            workers.append(asyncio.create_task(backup.run_forever(
                *copies, app.state.backup_files if settings.backup_files else None, database=settings.backup_database,
                restore_url=settings.restore_test_url, retention_days=settings.retention_days,
                first_wait=settings.backup_first_wait)))
        if app.state.embedder is not None:   # the vectors of new and changed items, in the background
            workers.append(asyncio.create_task(semantic.run_forever(app.state)))
        if app.state.shared.enabled:   # live messages from the other processes (and this one's own, through Redis)
            workers.append(asyncio.create_task(app.state.shared.listen(hub.deliver)))
        db.serving = True   # from here on, a database call that would block the loop is what db.loop_guard watches
        yield
        db.serving = False
        for worker in workers + list(app.state.plans.tasks.values()):   # a plan goes on after the next start
            worker.cancel()
        try:   # the agent turns still running: stopped and marked interrupted (a turn never goes on by itself)
            await agent.chatgpt.close()
            await asyncio.wait_for(app.state.turns.close(), timeout=10)
        except (asyncio.TimeoutError, Exception):
            pass
        try:   # the conversations' live Claude Code programs; one that does not answer never holds the stop
            await asyncio.wait_for(claude.close_all(), timeout=10)
        except (asyncio.TimeoutError, Exception):
            pass
        db.close()

    # No /docs, /redoc or /openapi.json: a map of every route is of no use to the studio's users, only to an attacker.
    app = FastAPI(title="Scene.ai", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.db = db
    app.state.turns = turns.Turns(db)   # the agent's messages, each run in a task of its own (turns.py)
    app.state.tell_plans = app_tell_plans
    app.state.tell_skills = tell_skills
    app.state.say = say
    app.state.presence_changed = presence_changed
    app.state.router = router
    app.state.catalog = catalog
    app.state.hub = hub
    app.state.credits = credits
    app.state.agent = agent
    app.state.notify = notify
    app.state.updates = updates   # Task 47: what waits to be told to each person (live_updates.py)
    app.state.live_message = live_message

    def balance_changed(org_id):
        """An organization's balance changed (a charge, a refund, a grant): the open pages of its people are told, each
        with their own standing there (live_message)."""
        from . import orgs as orgs_
        for person in orgs_.user_ids(db, org_id):
            notify(person, org=org_id)   # Task 47: that organization alone, with each person's own standing
    credits.on_change = balance_changed
    payer_lock.install(app.state)   # Claude on an API key: only for a saved payer (payer.py)
    app.state.assets_dir = storage / "assets"
    app.state.showcase_dir = storage / "showcase"   # the work an admin picked for the Home page (showcase.py)
    # the clips and pictures an admin uploaded for the landing page and Home (site_media.py), and where they are converted
    app.state.site_media_dir = storage / "site_media"
    app.state.site_media_work = storage / "tmp" / "site-media"
    # What several app processes share, when there are several (redis_url): otherwise in this process, as always.
    app.state.shared = hub.shared = db.shared = shared.open_shared(settings.redis_url)
    app.state.throttle = shared.SharedLoginThrottle(app.state.shared) if app.state.shared.enabled else LoginThrottle()
    app.state.limits = shared.SharedRateLimit(app.state.shared) if app.state.shared.enabled else RateLimit()
    # Search by meaning, when it is on and the database has its table (pgvector, migration 0011).
    app.state.embedder = None
    if settings.semantic_search:
        if semantic.available(db):
            app.state.embedder = semantic.Embedder(settings.embedding_provider, settings.embedding_api_key,
                                                   settings.embedding_endpoint, settings.embedding_model)
        else:
            print("semantic_search is on, but the database has no embeddings table (pgvector, migration 0011): it stays off.")
    # Settings an admin changes in another process: the console's roles, the agent's models and the Claude connection,
    # read again here.
    app.state.shared.on_changed("settings", lambda: (staff.configure(db), roles.apply(db, agent),
                                                     claude_connection.apply(db, settings)))
    app.state.view_codes = {}   # one-time codes to view the studio as a user (api/admin.start_view), by their hash
    app.state.started = time.time()
    app.state.storage_dir = storage
    app.state.output_dir = settings.path("output_dir") if settings.output_dir else storage / "outputs"
    app.state.outputs = Outputs(app.state.output_dir, db)
    app.state.previews = previews.Previews(app.state)   # started with the workers (lifespan); asks before that wait
    # Where the media are kept (storage.py): these folders, one per kind.
    app.state.storage = stores.open_storage(settings, {"outputs": app.state.output_dir, "posters": app.state.output_dir,
                                                         "kit": app.state.assets_dir, "showcase": app.state.showcase_dir,
                                                         "references": storage / "references",
                                                         "bug-reports": storage / "bug-reports"})
    agent.recorder = app.state.traces = traces.Recorder(db, storage / "agent_calls")   # every call to its models
    app.state.traces.langfuse = langfuse_trace.Sender(db, credits)
    roles.apply(db, agent)   # the models an admin chose in the console for the agent's roles, over config.json
    app.state.backup_dir = settings.path("backup_dir") if settings.backup_dir else storage / "backups"
    # The files a lost disk would take with it: the finished work, the kit's uploads, the Home page's showcase, the site
    # media, the motion projects and film pages (pages.root). Copied into files/ beside the backups.
    app.state.backup_files = {"outputs": app.state.output_dir, "assets": app.state.assets_dir, "showcase": app.state.showcase_dir,
                              "site_media": app.state.site_media_dir,
                              "motion": storage / "motion", "references": storage / "references",
                              "bin": storage / "bin"}   # Recently deleted (trash.py): it can still come back
    # Whether the agent's model, Claude, answered the last time anyone asked, and since when that has been so (health.py).
    app.state.model_seen = {"online": None, "since": time.time()}

    @app.middleware("http")
    async def no_console_here(request, call_next):
        """The studio does not serve the admin console's page or scripts; the console's own port does."""
        path = posixpath.normpath(request.url.path).lower()   # as the files are found: "//" and ".." resolved, any case
        if path == "/console.html" or CONSOLE_FILES.match(path):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return await call_next(request)

    @app.middleware("http")
    async def media_link_as_page(request, call_next):
        """An old link to a result (/api/m/<id>) opened as a page goes to the video's own page, /v/<id>, before any
        sign-in: someone signed out reaches it too, and is asked to sign in there. A video, a picture or a fetch keeps
        getting the file as before, and so does a download. Every id is sent on, made up or not: the answer says
        nothing about whether the item exists."""
        found = MEDIA_LINK.match(request.url.path)
        if (found and request.method in ("GET", "HEAD") and request.headers.get("sec-fetch-dest") == "document"
                and "download" not in request.query_params):
            target = "/v/" + quote(found.group(1).split(".", 1)[0].lower()[:64], safe="")
            return RedirectResponse(target, status_code=302,
                                    headers={"Cache-Control": "no-store", "Vary": "Sec-Fetch-Dest"})
        response = await call_next(request)
        if found:
            response.headers["Vary"] = ", ".join(v for v in (response.headers.get("Vary"), "Sec-Fetch-Dest") if v)
        return response

    @app.get("/healthz", include_in_schema=False)
    async def healthz():
        """Liveness: the process answers (a container's restart rule)."""
        return {"ok": True}

    @app.get("/readyz", include_in_schema=False)
    async def readyz():
        """Readiness: the database and the media storage answer (a load balancer sends requests only then)."""
        found = {}
        for name, check in (("database", lambda: db.one("SELECT 1 AS ok")["ok"] == 1),
                            ("storage", app.state.storage.ready)):
            try:
                found[name] = bool(await db.offload(check))
            except Exception as error:
                found[name] = False
                found[name + "_error"] = type(error).__name__
        return JSONResponse(found, status_code=200 if found["database"] and found["storage"] else 503)

    _answer_errors(app)
    _guard(app)   # after the one above, so its answers get the headers too
    # The admin routes are not here: they are the admin console's, a site of its own (create_console).
    for module in (auth, access_api, invites_api, orgs_api, studio, library, exports_api, workspace, canvas_versions_api, my_skills, org_skills_api, film_ops, film, runs, kit_api, project_assets_api, shares, watch_api, provider_links_api, plans_api, director, client_errors, bug_reports_api, site_media_api, trash_api, brief_api):
        app.include_router(module.router)
    app.include_router(providers_api.voices_router)   # the provider's voices, for any signed-in user (Create, the agent)

    built = settings.path("web_dist_dir").resolve()   # the web app's build (apps/web)

    seen_version = [0, 0.0]   # the version, and when the files were last looked at

    def page_version():
        """The time of the last build. A tab opened before it runs old code: /api/status says this, and the tab offers
        to reload. The build is looked at once every few seconds at most."""
        if time.time() - seen_version[1] > PAGE_LOOK:
            seen_version[:] = [_build_version(built / "studio", "studio.html"), time.time()]
        return seen_version[0]
    app.state.page_version = page_version

    # The studio's pages have addresses of their own (/library, /canvas), all answered by the one page, which routes them.
    # /admin, where the console used to be, sends an admin on to it.
    PAGE_PATHS = ("/", "/index.html", "/signin", "/signup", "/home", "/projects", "/library", "/skills", "/create", "/canvas",
                  "/settings", "/admin", "/project", "/analytics", "/guide",
                  "/settings/team", "/settings/organization", "/join",   # Manage team (Task 35), an organization's settings, an invite's link
                  "/settings/plan", "/settings/analytics",   # Plan and credits (Task 15), the organization's Analytics (Task 35)
                  # a project's pages by its id and its module's: /project/PRJ..., /canvas/PRJ.../module/MOD...
                  "/project/{place:path}", "/canvas/{place:path}", "/analytics/{place:path}")
    studio_page = _built_pages(app, built / "studio", "studio.html", PAGE_PATHS)

    @app.get("/v/{ref}", include_in_schema=False)
    async def video_page(ref: str):
        """One shared video's page (watch.py): /v/ and a public id only, 12 lowercase hex; anything else under /v/ is a
        plain 404, never the studio's page (an asset's path asked under it must not get HTML back)."""
        if not VIDEO_PAGE.fullmatch(ref):
            raise HTTPException(404, "Not Found")
        return await studio_page()
    _built_files(app, built / "studio")
    app.state.console = create_console(app) if settings.console_port else None
    return app


def _answer_errors(app):
    """The errors of the studio's parts, answered with what went wrong instead of as a crash."""
    @app.exception_handler(workflows.WorkflowError)
    @app.exception_handler(media.MediaError)
    @app.exception_handler(motion.MotionError)
    @app.exception_handler(sequence.SequenceError)
    @app.exception_handler(AgentError)
    async def known_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(OverCap)
    async def over_a_limit(request, exc):
        """A limit stopped it (429): its words, and which limit, so the page can offer "Ask for more" (Task 6)."""
        body = {"detail": exc.detail}
        if getattr(exc, "limit", None):
            body["limit"] = exc.limit
        return JSONResponse(body, status_code=429, headers=getattr(exc, "headers", None))

    from .api.studio import PriceChanged

    @app.exception_handler(PriceChanged)
    async def price_changed(request, exc):
        """The price is higher than the page showed (Task 41): its words and the price now, for the page's question."""
        return JSONResponse({"detail": exc.detail, "credits": exc.credits}, status_code=409, headers=exc.headers)

    @app.exception_handler(httpx.HTTPError)
    async def unreachable(request, exc):
        return JSONResponse({"detail": "A service the studio uses can't be reached right now."}, status_code=502)

    @app.exception_handler(RequestValidationError)
    async def wrong_fields(request, exc):
        """Fields missing or of the wrong kind: FastAPI's list of them, without the "input" it would echo back. That
        echo could not be made of a body that is not text (a file sent where JSON goes failed as a crash), and it sent
        back whatever was sent, however large."""
        return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg") if k in e} for e in exc.errors()]},
                            status_code=422)

    @app.exception_handler(psycopg.errors.DataError)
    async def wrong_kind_of_value(request, exc):
        """A value the database can't take for its column (a word where an id goes, a number too large): the request's
        fault, said as such, not a crash. What the database said is not repeated: it names tables and columns."""
        return JSONResponse({"detail": "A value in this request is not of the right kind (an id, a number or a text)."},
                            status_code=400)

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        """Anything else that went wrong, as JSON the pages can show, with no trace of the code: the server's log has
        that (the error is raised on after this answer, so it is still logged)."""
        return JSONResponse({"detail": "Something went wrong on the studio's side. Try again; if it keeps happening, "
                                       "tell an admin."}, status_code=500)


SVG_PATHS = re.compile(r"^/(api/|s/[^/]+/file$)")   # where users' and models' files are served (the app's own icons are not)


def svg_download(path, headers):
    """Whether an answer is an SVG file served from a user's or a model's files (never the web app's own assets)."""
    kind = str(headers.get("Content-Type") or "").split(";")[0].strip().lower()
    return kind == "image/svg+xml" and bool(SVG_PATHS.match(str(path or "")))


def _guard(app):
    """What both sites do with every request: refuse a change from another site's page, and tell the browser what
    the page may do and to check for newer files."""
    # Scripts, styles and answers go compressed (a fifth of their size); pictures, videos, sounds, fonts and other files
    # already are, or would not shrink. A streamed answer (the agent at work) is sent piece by piece as before.
    app.add_middleware(GZipMiddleware, minimum_size=1024,
                       exclude_content_types=(*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/octet-stream"))

    @app.middleware("http")
    async def always_current_pages(request, call_next):
        """Make the browser check for a newer page file every time, so an update shows without clearing its cache.

        Unchanged files are still answered with "not modified", so this costs almost nothing.
        """
        response = await call_next(request)
        if request.url.path.startswith("/_app/") and response.status_code == 200:
            # The build's files (/_app/) have their content's hash in their names, so what one serves never changes:
            # kept a year.
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif not request.url.path.startswith(("/api/", "/p/", "/s/")):
            # a provider's link and a public link (api/shares.py) keep their own "no-store"
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.middleware("http")
    async def guarded(request, call_next):
        """Refuse a change sent from another site's page (cross-site request forgery), and send every answer with the
        headers that tell the browser what the page may do."""
        if (request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS")
                and not same_origin(request)):
            return JSONResponse({"detail": "This request came from another site and was refused."}, status_code=403)
        traces.new_run()   # the agent's calls made for this request are one run (traces.py)
        response = await call_next(request)
        host = re.sub(r"[^\w.:\[\]-]", "", request.headers.get("host", ""))[:255]   # nothing that could end the policy early
        headers = response.headers
        if svg_download(request.url.path, headers):
            # An SVG a user or a model made (a Recraft vector picture, filed beside its PNG) can carry scripts: from
            # the studio's address it is only ever a download, never shown, and sandboxed if a browser opens it anyway.
            named = re.search(r'filename\*?=[^;]+', headers.get("Content-Disposition", ""))
            headers["Content-Type"] = "application/octet-stream"
            headers["Content-Disposition"] = "attachment" + ("; " + named.group(0) if named else "")
            headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        # Scripts, styles, pictures, sounds and connections only from this site; nothing may frame the studio.
        # No inline style either: the pages set sizes and colours through the style object (CSSOM), which the policy
        # allows, never in a style attribute or a <style> element (X2). A route that sets a stricter one of its own
        # keeps it (a user's file served to the console: api/bug_reports.report_file).
        headers["Content-Security-Policy"] = headers.get("Content-Security-Policy") or (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
            "media-src 'self' blob:; font-src 'self'; connect-src 'self' ws://{0} wss://{0}; object-src 'none'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'".format(host))
        headers["X-Content-Type-Options"] = "nosniff"   # a file is only ever read as the type it is served as
        headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/s/"):
            # Every answer of a public link (its page, file, an error, a 429) is never kept, never indexed and sends
            # no address on, whether or not the route said so (api/shares.PUBLIC).
            headers.setdefault("Cache-Control", "private, no-store")
            headers.setdefault("Referrer-Policy", "no-referrer")
            headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        # A route that asks for less keeps it: a public link's page and file send no address on (no-referrer).
        headers["Referrer-Policy"] = headers.get("Referrer-Policy") or "same-origin"
        headers["Cross-Origin-Opener-Policy"] = "same-origin"
        headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        if is_https(request):
            headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    # Every API route's time and size as sent, by its pattern, in memory (speed.py, Task 45). Added last, so it is the
    # outermost: the time includes the other middlewares, the size is the compressed one. Both sites share one book.
    book = getattr(app.state, "route_times", None)
    if book is None:
        book = app.state.route_times = speed.RouteBook()
    app.add_middleware(speed.RouteTimes, book=book)


def _build_version(folder, html_file):
    """The build's version: when its page was last written (every build writes it anew)."""
    try:
        return int((folder / html_file).stat().st_mtime)
    except OSError:
        return 0


# What the page says while there is no build to serve.
NOT_BUILT = ("<!doctype html><meta name=viewport content='width=device-width'><body>"
             "This page isn't built yet. On the studio PC, run <code>npm run build -w apps/web</code> in the repository, "
             "then reload.</body>")


def _built_pages(app, folder, html_file, paths):
    """`paths` answered by the build's page `html_file` (apps/web, built into `folder`). Its scripts and styles
    are under /_app/ with their content's hash in their names, so the page itself names the current ones."""
    async def page():
        target = folder / html_file
        if not target.is_file():
            return HTMLResponse(NOT_BUILT, status_code=503)
        return HTMLResponse(target.read_text(encoding="utf-8"))

    for page_path in paths:
        app.get(page_path, include_in_schema=False)(page)
    return page


def _built_files(app, folder):
    """The build's files: its scripts and styles (/_app/), fonts, images and theme.js. Only these: the console's
    one-word section addresses (/users) are its pages, not files."""
    for name in BUILT_FOLDERS:
        app.mount("/" + name, StaticFiles(directory=folder / name, check_dir=False), name="web-" + name)

    @app.get("/theme.js", include_in_schema=False)
    async def theme():
        """Applies the saved theme before the page paints: a classic script, loaded before the styles."""
        target = folder / "theme.js"
        if not target.is_file():
            raise HTTPException(404, "No such file.")
        return FileResponse(target)


BUILT_FOLDERS = ("_app", "fonts", "img")   # the folders of the build (apps/web/public and Vite's output)
PAGE_LOOK = 10   # seconds between looks at the page files for a change (page_version)
LIVE_EVERY = 1.0   # seconds: the most often a user's open pages are sent where their jobs stand (notify)
# The admin console's scripts, should one ever be asked for on the studio's port (its build is in a folder of its own).
CONSOLE_FILES = re.compile(r"^/_app/console[-./]")
MEDIA_LINK = re.compile(r"^/api/m/([^/]+)$")
VIDEO_PAGE = re.compile(r"[0-9a-f]{12}")   # a shared video's page: /v/<public id> (watch.py)   # the studio's own link to a result (library.media_link)
SECTION = re.compile(r"^[a-z]{1,30}$")


def create_console(studio):
    """The admin console: a site of its own, on its own port and address (settings console_host and console_port),
    with its own sign-in. It shares the studio's state (the database, the queue, who is online), and the admin routes
    are only here: the studio's port, the one on the internet, has none of them."""
    settings = studio.state.settings
    if settings.console_port == settings.port:
        raise ValueError("The admin console needs a port of its own: console_port is {}, the same as port.".format(settings.port))
    console = FastAPI(title="Scene.ai admin console", docs_url=None, redoc_url=None, openapi_url=None)
    console.state = studio.state   # request.app.state is the studio's, whichever site the request came to
    _answer_errors(console)
    _guard(console)
    # team_api: Studio invite links, in the console's Users (Task 35 fix 17; the Studio accounts page is gone)
    for module in (console_api, admin, providers_api, claude_accounts_api, team_api):
        console.include_router(module.router)
    console.include_router(client_errors.admin_router)   # the console's read of what browsers reported
    console.include_router(speed_api.admin_router)   # the System section's Speed card (Task 45)
    console.include_router(bug_reports_api.admin_router)   # the bug reports users sent (System section)
    # Site media: the console's section, and the public read, so its page shows the posters from its own address
    console.include_router(site_media_api.admin_router)
    console.include_router(site_media_api.router)
    console.include_router(trash_api.admin_router)   # Recently deleted: a Studio admin restores anything (Task 55)
    built = settings.path("web_dist_dir").resolve() / "console"   # a build of its own (apps/web), never in the studio's folder
    page = _built_pages(console, built, "console.html", ("/", "/signin"))
    _built_files(console, built)

    @console.get("/{section}", include_in_schema=False)
    async def section_page(section: str):
        """Each section of the console has an address of its own (/users, /jobs), all answered by the one page."""
        if not SECTION.match(section):
            raise HTTPException(404, "No such page.")
        return await page()

    @console.get("/sessions/{ref}", include_in_schema=False)
    async def session_page(ref: str):
        """A Claude session of the Sessions section, by its id (/sessions/SES...): the same page, opened on it."""
        return await page()

    @console.get("/organizations/{ref}", include_in_schema=False)
    async def organization_page(ref: str):
        """One organization's own page (/organizations/ORG..., Task 31): the same page, opened on it. An id that isn't
        one says so on the page."""
        return await page()

    # Task 35A: the side panels that became pages, each at an address of its own (refresh, Back, a new tab), all answered
    # by the one page, which asks the server for what it shows (an id that isn't one says so there). The studio's port
    # serves none of them.
    @console.get("/users/{user_id}", include_in_schema=False)
    async def user_page(user_id: str):
        """One person's page (/users/12), and their use in one organization (/users/12?org=ORG...)."""
        return await page()

    @console.get("/workflows/{workflow:path}", include_in_schema=False)
    async def workflow_page(workflow: str):
        """One model's page (/workflows/video%2F%40seedance_2_5: its id, its "/" escaped in the address)."""
        return await page()

    @console.get("/endpoints/{provider}", include_in_schema=False)
    async def provider_page(provider: str):
        """One provider's page in APIs & servers (/endpoints/7, /endpoints/claude, /endpoints/langfuse...)."""
        return await page()
    return console


class Doors:
    """The studio and the admin console, served by one server on two ports: a request goes to the site of the port it
    came in on. Both share one process, so the console sees the live queue and who is online."""

    def __init__(self, studio):
        self.studio = studio
        self.console = studio.state.console
        self.console_port = studio.state.settings.console_port

    async def __call__(self, scope, receive, send):
        port = (scope.get("server") or (None, None))[1]
        if self.console is not None and scope["type"] != "lifespan" and port == self.console_port:
            return await self.console(scope, receive, send)
        return await self.studio(scope, receive, send)   # the start and stop of the app (lifespan) are the studio's
