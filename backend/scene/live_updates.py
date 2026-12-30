"""Task 47: small live updates. What a user's open pages are sent when something of theirs changes: only what changed.

`notify(user_id, library_changed=False, **why)` is told why (the smallest reason that is true):

- `progress=job_id`: a step, a percentage, a clip, a new status line of a running job. Read from memory: no database call.
- `job=job_id`: that one job was added, started, ended, cancelled, re-priced or renamed (JobManager.one, as the snapshot
  gives it); `now=True` for a result, a failure or a cancel, which go at once.
- `queue={job_id: place}`: the person's waiting jobs moved up (worked out once for everybody: JobManager.places).
- `org=org_id`: a charge, refund, grant or changed limit there: that organization alone, with the person's own standing
  (credits.standing_in: never another member's use).
- `items=[{"what": "made" | "changed" | "deleted" | "moved", "project", "ids", ...}]`: library items; the page fetches
  the made and changed ones (GET /api/library/items) and changes its lists. Sent at once.
- `plans=[...]`: the agent's plans that changed, with the whole list of jobs (as before). Sent at once.
- nothing (or `library_changed=True`, an access change): the whole message, as before ("jobs", "credits",
  "orgs_credits", "library_changed"). A caller that is not sure keeps it.

Changes of one person that come within LIVE_EVERY are joined into one message, the newest value of each; one message is
made and sent at a time per person, so they leave in order. Every message carries `seq`, a number that counts up per
person (Hub.send_live; with several processes, counted in Redis: shared.RedisShared.publish_numbered). A page that sees
a gap asks for the whole message. A page that does not say it knows small messages (an old tab, opened before this
update) is sent the whole message instead, as before (Hub: `on_old`).
"""

import asyncio
import json
import time


def _running_loop():
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


class Changes:
    """What waits to be told to one person, joined: the newest value of each."""

    def __init__(self):
        self.full = False        # the whole message
        self.library = False     # with "library_changed" (an access change: every library list is read again)
        self.progress = set()    # running jobs whose progress moved
        self.jobs = set()        # jobs read again
        self.queue = {}          # job id -> place
        self.orgs = set()        # organizations whose credits changed
        self.items = []          # library item events, in order
        self.plans = []          # the agent's plans that changed
        self.urgent = False      # sent at once, not after LIVE_EVERY

    def add(self, library_changed=False, progress=None, job=None, queue=None, org=None, items=None, plans=None, now=False):
        known = False
        if progress is not None:
            self.progress.add(progress)
            known = True
        if job is not None:
            self.jobs.add(job)
            known = True
        if queue is not None:
            self.queue.update(queue)
            known = True
        if org is not None:
            self.orgs.add(org)
            known = True
        if items is not None:
            self.items.extend(items)
            known = True
        if plans:
            self.plans.extend(plans)
            self.full = True   # a plan's message has always carried where every job stands
        if library_changed:
            self.library = self.full = True
        elif not known and not plans:
            self.full = True   # no reason given: the whole message, as before
        self.urgent = self.urgent or bool(now or library_changed or items or plans)

    def reads(self):
        """Whether making the message asks the database."""
        return self.full or bool(self.jobs or self.orgs)


class Updates:
    """Each user's changes, joined and sent (main.create_app makes one). `jobs()`: the JobManager (made at start)."""

    def __init__(self, hub, jobs, credits, offload, every=1.0):
        self.hub = hub
        self.jobs = jobs
        self.credits = credits
        self.offload = offload
        self.every = every
        self.pending = {}    # user id -> Changes
        self.told = {}       # user id -> when their last message was made
        self.waiting = set()   # a send is booked for later
        self.sending = set()   # a message is being made or sent now (one at a time per person: in order)
        self.old_told, self.old_waiting, self.old_library = {}, set(), {}
        hub.on_old = self.old_tabs

    # ---------------------------------------------------------------- what to send

    def full(self, user_id, library_changed=False, seq=None):
        """The whole message, as it always was: all their latest jobs, their old balance, each organization's credits."""
        body = {} if seq is None else {"seq": seq}
        body.update({"jobs": self.jobs().snapshot(user_id), "credits": self.credits.balance(user_id),
                     "orgs_credits": self.credits.standings(user_id), "library_changed": library_changed})
        return body

    def _read(self, user_id, changes):
        """The parts that ask the database (on one of its threads)."""
        if changes.full:
            return self.full(user_id, changes.library)
        body = {}
        if changes.jobs:
            body["job"] = [self.jobs().one(user_id, job_id) for job_id in sorted(changes.jobs)]
        standings = {}
        for org_id in sorted(changes.orgs):
            standings.update(self.credits.standing_in(user_id, org_id))
        if standings:
            body["orgs_credits"] = standings
        return body

    def _memory(self, changes, body):
        """The parts read from memory: progress, places, items, plans."""
        if not changes.full:
            progress = [found for found in (self.jobs().progress_of(job_id) for job_id in sorted(changes.progress - changes.jobs))
                        if found is not None]
            if progress:
                body["job_progress"] = progress
            places = {job_id: place for job_id, place in changes.queue.items() if job_id not in changes.jobs}
            if places:
                body["queue"] = places
        if changes.items:
            body["items"] = changes.items
        if changes.plans:
            body["plans"] = changes.plans
        return body

    def make_now(self, user_id, changes):
        """The message, made here (a database thread, or a test with no loop)."""
        return self._memory(changes, self._read(user_id, changes) if changes.reads() else {})

    async def make(self, user_id, changes):
        body = await self.offload(self._read, user_id, changes) if changes.reads() else {}
        return self._memory(changes, body)

    # ---------------------------------------------------------------- when to send

    def notify(self, user_id, library_changed=False, **why):
        """Safe to call from a database thread: it is handed to the event loop."""
        if self.hub.elsewhere(self._notify, user_id, library_changed, why):
            return
        self._notify(user_id, library_changed, why)

    def _notify(self, user_id, library_changed, why):
        self.hub.jobs_changed()   # the console's Jobs and Overview follow every job (unchanged)
        if not self.hub.is_online(user_id):
            return   # nothing is made for someone with no page open
        self.pending.setdefault(user_id, Changes()).add(library_changed, **why)
        self._due(user_id)

    def _due(self, user_id):
        changes = self.pending.get(user_id)
        if changes is None or user_id in self.sending:
            return
        loop = _running_loop()
        if loop is None:   # a test calling straight in, with no loop: made and sent here
            self.pending.pop(user_id, None)
            self.told[user_id] = time.monotonic()
            body = self.make_now(user_id, changes)
            if body:
                self.hub.send_live_now(user_id, body)
            return
        since = time.monotonic() - self.told.get(user_id, 0)
        if changes.urgent or since >= self.every:
            self.sending.add(user_id)
            asyncio.ensure_future(self._send(user_id))
        elif user_id not in self.waiting:
            self.waiting.add(user_id)
            loop.call_later(self.every - since, self._later, user_id)

    def _later(self, user_id):
        self.waiting.discard(user_id)
        self._due(user_id)

    async def _send(self, user_id):
        try:
            changes = self.pending.pop(user_id, None)
            self.told[user_id] = time.monotonic()
            if changes is not None:
                body = await self.make(user_id, changes)
                if body:
                    await self.hub.send_live(user_id, body)
        except Exception as problem:   # a message that could not be made never stops the next one
            print("A live message for user {} could not be sent: {}; the whole message follows.".format(user_id, problem))
            # what it held is not lost: the whole message is sent instead, a LIVE_EVERY later (not urgent: no tight loop)
            again = self.pending.setdefault(user_id, Changes())
            again.full = True
            again.library = again.library or bool(changes is not None and (changes.library or changes.items))
            again.plans.extend(changes.plans if changes is not None else [])
            again.urgent = False
        finally:
            self.sending.discard(user_id)
            self._due(user_id)   # what came meanwhile: at once when urgent, else a second after this one

    # ---------------------------------------------------------------- tabs opened before this update

    def old_tabs(self, user_id, library):
        """A small message reached a user who also has a tab that does not know small messages: that tab is sent the
        whole message (at most once a LIVE_EVERY, "library_changed" kept until sent), as before."""
        self.old_library[user_id] = self.old_library.get(user_id, False) or library
        loop = _running_loop()
        if user_id in self.old_waiting or loop is None:
            return
        self.old_waiting.add(user_id)
        delay = max(0.0, self.every - (time.monotonic() - self.old_told.get(user_id, 0)))
        loop.call_later(delay, lambda: asyncio.ensure_future(self._old(user_id)))

    async def _old(self, user_id):
        self.old_waiting.discard(user_id)
        library = self.old_library.pop(user_id, False)
        self.old_told[user_id] = time.monotonic()
        try:
            body = await self.offload(self.full, user_id, library)
            self.hub.send_old(user_id, json.dumps(body))
        except Exception as problem:
            print("A live message for user {}'s older tab could not be sent: {}".format(user_id, problem))
