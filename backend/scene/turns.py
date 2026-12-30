"""The agent's turns (migration 0037). A message to the agent sent with a turn id (the Agent tab's) runs in a task of its
own, held here, not in the page's request: the request only watches it. A refresh, a closed page or a dropped
connection stops the watching and nothing else; only Stop (or deleting the tab) stops the turn.

- What the turn does is kept in memory while it runs, whole (only here, never sent so), so a page that comes back
  sees the work so far and then the rest. Each watcher is sent it through their own filter (internals.Reader): the
  owner as they may see it, and a colleague in a shared project (Task 7) as they may see it. What came of it is
  written to its row as its owner may see it: the plan, or the error, the same last line the page would have read.
- A turn that ends with steps still running (Stop, an error, a restart) ends them: each is sent once more, stopped.
- A colleague follows a turn (follow) read only: it never starts, stops, keeps or charges anything, does not count as
  watching it (the UNWATCHED_LIMIT stop), and is cut off within ACCESS_CHECK seconds once their access is gone.
- One running turn a tab. The same turn id sent twice is one turn: the second request watches the first.
- A turn nobody has watched for UNWATCHED_LIMIT seconds is stopped.
- Several processes (shared.py): each has a `holder` id, and says every BEAT_EVERY seconds that it still runs its
  turns (`beat`). A turn this process does not hold is answered from its row; a running one whose beat is older than
  BEAT_STALE was left by a process that stopped: interrupted. A turn is never run again by itself, as its tools may
  have done something already.
- When the studio stops, its running turns become interrupted. Rows kept by the page (after KEPT_FOR), or older than
  KEEP_DAYS, go. A running row of this process whose task is gone (its end could not be written) is interrupted.
- A page asking about a turn another process runs counts as watching it (`watched`), so its holder does not stop it.
- The holder looks at its running turns' rows every STOP_CHECK seconds: Stop from another process ends it within one.

The rows are the user's own (own_rows): the routes (api/workspace.py) run as the user, so another user's turn id is
not found. The sweep runs for everyone (as_everyone)."""

import asyncio
import collections
import contextlib
import json
import re
import time
import uuid

from . import bug_offers, conversations
from .db import as_everyone, offload

UNWATCHED_LIMIT = 30 * 60   # seconds a turn may run with no page watching it before it is stopped
KEEP_DAYS = 7               # a turn's row is deleted this many days after it started, if the page never kept it
BEAT_EVERY = 10             # seconds between this process's beats on its running turns (and the sweep)
STOP_CHECK = 1              # seconds between looks at the rows of its running turns: one stopped elsewhere stops here
BEAT_STALE = 90             # a running turn with no beat for this long was left by a process that stopped
ASK_AGAIN = 3               # seconds a page waits before it asks again about a turn another process runs
MAX_STATUS = 600            # status lines ("Working…", one a second while nothing else is said) a running turn keeps
ACCESS_CHECK = 5            # seconds between looks at whether a colleague following a turn may still see it
SESSION_CHECK = 30          # seconds between looks at whether the owner watching their turn is still signed in (Task 36)
KEPT_FOR = 10 * 60          # seconds a kept turn's row stays (the same id sent again soon after still joins it)
ORPHAN_AFTER = 60           # seconds after its start a running row of this process with no task here is interrupted
FINISH_TRIES = 2            # writes of a turn's end before it is left to the sweep
STOP_WAIT = 5               # seconds Stop waits for the turn's task to end, so the row says so when it answers
LEAVE_GRACE = 300   # seconds a turn of someone who left its organization may go on finishing its answer (end_after_answer)
TURN_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_PARTS = 20_000          # characters of a message's parts kept (what the page shows; the words are kept anyway)
MAX_SHOWN = 2000
COLUMNS = "id, project_id, tab, instruction, parts, auto, changes, state, answer, error, out, started, finished, kept"
WHERE_TAB = "user_id = ? AND project_id IS NOT DISTINCT FROM NULLIF(?, 0) AND tab = ?"


class Busy(Exception):
    """Another turn is running on this tab: its id."""

    def __init__(self, running):
        super().__init__("The agent is still answering the last message in this conversation.")
        self.running = running


class Taken(Exception):
    """The turn id is someone else's (never, with the ids the pages make): treated as not found."""


class Turn:
    """A turn this process runs: its events so far, who watches, and its task."""

    def __init__(self, turn_id, user_id, project_id, tab, own=None):
        self.id, self.user_id, self.project_id, self.tab = turn_id, user_id, project_id or 0, tab
        self.own = own or (lambda event: event)   # the owner's filter (internals.Reader.view): what its row keeps
        self.events = []         # every line, whole and in order (filtered per watcher); the last is the plan, the error or the stop
        self.wake = asyncio.Event()   # set (and replaced) whenever a line is added or the turn ends
        self.ended = False
        self.finishing = False   # its row is being written: Stop and the sweep leave it be
        self.state = "running"
        self.watchers = 0
        self.left = time.monotonic()   # when the last watcher went (or the turn started)
        self.task = None
        self.first = {}   # a step's id -> where its row first came in self.events
        self.last = {}    # a step's id -> where its latest line is at the end (sent to who had passed its first place)
        self.draft = None   # where the latest draft of the reply is: only that one is kept
        self.statuses = collections.deque()   # where the status lines are: only the last MAX_STATUS are kept

    def add(self, event):
        """A line of the turn. A step sent again replaces its earlier lines (each step is kept at most twice: at its
        first place, so a page that comes back draws it there, and at its latest), and only the last MAX_STATUS status
        lines are kept: a long turn's memory stays the size of its rows, not of its updates."""
        place = len(self.events)
        found = event.get("id") if isinstance(event, dict) and event.get("type") == "activity" else None
        if found:
            if found in self.first:
                self.events[self.first[found]] = None if event.get("gone") else event
                if found in self.last:
                    self.events[self.last[found]] = None
                self.last[found] = place
            else:
                self.first[found] = place
        elif isinstance(event, dict) and event.get("type") == "draft":
            if self.draft is not None:
                self.events[self.draft] = None
            self.draft = place
        elif isinstance(event, dict) and event.get("type") == "status":
            self.statuses.append(place)
            if len(self.statuses) > MAX_STATUS:
                self.events[self.statuses.popleft()] = None
        self.events.append(event)
        self._wake()

    def end(self):
        self.ended = True
        self._wake()

    def _wake(self):
        woken, self.wake = self.wake, asyncio.Event()
        woken.set()


def message_of(body, instruction):
    """What a turn's row keeps of the message: what the page shows of it, never the model's prompt."""
    parts = body.get("parts") if isinstance(body.get("parts"), list) else []
    parts = conversations.clean(parts)
    if len(json.dumps(parts, ensure_ascii=False)) > MAX_PARTS:
        parts = []
    changes = body.get("changes")
    return {"instruction": str(body.get("shown") or instruction)[:MAX_SHOWN], "parts": parts, "auto": bool(body.get("auto")),
            "changes": float(changes) if isinstance(changes, (int, float)) and not isinstance(changes, bool) else None}


def _json(value):
    if value in (None, ""):
        return None
    return json.loads(value) if isinstance(value, str) else value


def shown(row):
    """A turn's row as the page is given it."""
    found = {"id": row["id"], "tab": row["tab"], "state": row["state"], "instruction": row["instruction"],
             "parts": _json(row["parts"]) or [], "auto": bool(row["auto"]), "changes": row["changes"],
             "started": row["started"], "finished": row["finished"] or None, "kept": bool(row["kept"])}
    if row["state"] == "done":
        found["answer"] = _json(row["answer"])
    elif row["state"] == "error":
        found["error"] = row["error"] or "The agent stopped. Try again."
        found["out"] = _json(row["out"])
    return found


def last_line(row):
    """The line a watcher ends on, from a turn's row (one this process does not run): the plan, the error, the stop,
    or "held_elsewhere" for one still running in another process (the page asks again in ASK_AGAIN seconds)."""
    if row["state"] == "running":
        return {"type": "held_elsewhere", "state": "running", "again": ASK_AGAIN}
    if row["state"] == "done":
        return _json(row["answer"]) or {"type": "error", "message": "The agent stopped before it finished. Try again."}
    if row["state"] == "error":
        out = _json(row["out"])
        return {"type": "error", "message": row["error"] or "The agent stopped. Try again.", **({"out": out} if out else {})}
    return {"type": row["state"]}


def unfinished(events):
    """The steps still running at the end of these lines (steps.py rows: by id, their last line), each as it is sent
    once more: stopped."""
    latest = {}
    for event in events:
        if isinstance(event, dict) and event.get("type") == "activity" and event.get("id"):
            if event.get("gone"):
                latest.pop(event["id"], None)
            else:
                latest[event["id"]] = event
    # a short Thinking spell is taken away, as it would have been; any other step stays, stopped
    return [{"type": "activity", "id": e["id"], "gone": True} if e.get("tool") == "thinking" else dict(e, state="stopped")
            for e in latest.values() if e.get("state") == "running"]


STOPPED_WORDS = "The agent stopped. Try again."   # what a user reads of a failure the studio did not word itself


def error_line(error):
    """The last line of a turn that failed: its message, and for an account that ran out with nothing to take over
    (AccountOut) which one, and the key offered. Words the studio wrote for people pass, cleaned of keys, emails,
    server addresses and paths as a safety net: an HTTPException's detail, an AccountOut's, an AgentError's (the
    agent's own errors, "Claude can't be reached."). A foreign error (OSError, KeyError, the database's) is
    STOPPED_WORDS, with its own text in "raw" (server memory only: an admin is shown it, internals.Reader drops it for
    everyone else) and in the server's log."""
    from . import agent, internals
    event = getattr(error, "event", None) or {}
    detail = getattr(error, "detail", None)
    raw = str(detail or error) or type(error).__name__
    if detail is not None or event or isinstance(error, agent.AgentError):
        said = internals.secrets_out(raw)
        limit = getattr(error, "limit", None)   # credits.OverCap: which limit stopped it, for "Ask for more" (Task 6)
        return {"type": "error", "message": said, **event, **({"raw": raw} if said != raw else {}), **({"limit": limit} if limit else {})}
    print("An agent turn failed: {}".format(raw))
    return {"type": "error", "message": STOPPED_WORDS, "raw": raw}


class Turns:
    """The turns this process runs (app.state.turns)."""

    def __init__(self, db):
        self.db = db
        self.following = {}      # user id -> the Events that end the turns they follow (close_followers)
        self.holder = uuid.uuid4().hex   # this process, in the rows of the turns it runs
        self.live = {}                   # turn id -> Turn, while it runs
        self.closing = False

    # ---------------------------------------------------------------- rows

    async def row(self, turn_id):
        """The user's turn (the caller acts for them), or None."""
        if not isinstance(turn_id, str) or not TURN_ID.match(turn_id):
            return None
        return await self.db.aone("SELECT " + COLUMNS + " FROM agent_turns WHERE id = ?", (turn_id,))

    async def open_of(self, user_id, project_id, tab):
        """The newest turn of a tab the page has not kept yet, or None."""
        return await self.db.aone("SELECT " + COLUMNS + " FROM agent_turns WHERE " + WHERE_TAB + " AND kept IS NULL "
                                  "ORDER BY started DESC LIMIT 1", (user_id, project_id or 0, tab))

    async def running_on(self, user_id, project_id, tab):
        return await self.db.aone("SELECT id FROM agent_turns WHERE " + WHERE_TAB + " AND state = 'running'",
                                  (user_id, project_id or 0, tab))

    async def existing(self, user_id, project_id, tab, turn_id):
        """Before a new turn is started (and counted against the rate limit): the turn when this id is one already
        (to watch), Busy when another runs on the tab, None when it may start."""
        row = await self.row(turn_id)
        if row is not None:
            return row
        running = await self.running_on(user_id, project_id, tab)
        if running is not None:
            raise Busy(running["id"])
        return None

    # ---------------------------------------------------------------- running

    async def begin(self, user_id, project_id, tab, turn_id, message, work, own=None, org_id=None):
        """Start a turn: its row first, then its task, which runs `work()` (the turn's events, whole). own(event): the
        owner's filter, for what the row keeps. Returns the row of the turn this id already is when it is one (nothing
        is started then). Raises Busy when another turn runs on the tab, Taken when the id is someone else's."""
        made = await self.db.aone(
            "INSERT INTO agent_turns (id, user_id, project_id, tab, instruction, parts, auto, changes, state, holder, beat, started, org_id) "
            "VALUES (?, ?, NULLIF(?, 0), ?, ?, CAST(? AS jsonb), ?, ?, 'running', ?, now(), now(), ?) ON CONFLICT DO NOTHING RETURNING id",
            (turn_id, user_id, project_id or 0, tab, message["instruction"], json.dumps(message["parts"], ensure_ascii=False),
             message["auto"], message["changes"], self.holder, org_id))
        if made is None:
            found = await self.existing(user_id, project_id, tab, turn_id)
            if found is None:
                raise Taken()
            return found
        turn = Turn(turn_id, user_id, project_id, tab, own)
        self.live[turn_id] = turn
        turn.task = asyncio.create_task(self._run(turn, work()))
        if not message["auto"]:   # Task 33: the person says something is broken: a report card under this turn
            await self._offer(bug_offers.after_said, self.db, user_id, project_id, tab, turn_id, message["instruction"])
        return None

    async def _offer(self, how, *args):
        """Task 33: draft a bug report card (bug_offers.py). Never stops or slows the turn when it can't."""
        try:
            await offload(how, *args)
        except Exception as e:
            print("A bug report card was not kept: {}: {}".format(type(e).__name__, e))

    async def _run(self, turn, events):
        answer, error, failure = None, None, None
        try:
            async for event in events:
                if event.get("type") == "plan":
                    answer = event   # the last line: sent once its row says so, so a page that keeps it finds it done
                else:
                    turn.add(event)
            if answer is None:
                error = {"type": "error", "message": "The agent stopped before it finished. Try again."}
        except asyncio.CancelledError:
            error = {"type": "interrupted" if self.closing else "stopped"}
        except Exception as failed:   # the turn's own failure: its last line, as the stream always sent it
            error, failure = error_line(failed), failed
        turn.finishing = True
        line = answer or error
        state = "done" if answer else line["type"]
        for stopped in unfinished(turn.events):   # no row may spin for ever
            turn.add(stopped)
        for attempt in range(FINISH_TRIES):
            try:
                await asyncio.shield(self._finish(turn, state, line))
                break
            except asyncio.CancelledError:
                break
            except Exception as failed:   # the database away for a moment: once more; then the sweep interrupts the row
                if attempt + 1 == FINISH_TRIES:
                    print("An agent turn's end could not be kept: {}".format(failed))
                else:
                    with contextlib.suppress(asyncio.CancelledError):
                        await asyncio.sleep(1)
        if state == "error":   # Task 33: something of ours broke: a report card under it (never sent without a click)
            await self._offer(bug_offers.after_turn_error, self.db, turn, failure, line)
        turn.state = state
        turn.add(line)
        turn.end()
        self.live.pop(turn.id, None)

    async def _finish(self, turn, state, line):
        line = turn.own(line) or line   # the row keeps what its owner may see
        error = conversations.clean(str(line.get("message") or "")) if state == "error" else None
        out = conversations.clean(line.get("out")) if state == "error" else None
        await self.db.arun(
            "UPDATE agent_turns SET state = ?, answer = CAST(? AS jsonb), error = ?, out = CAST(? AS jsonb), finished = now() WHERE id = ? AND state = 'running'",
            (state, json.dumps(conversations.clean(line), ensure_ascii=False) if state == "done" else None, error,
             json.dumps(out, ensure_ascii=False) if out else None, turn.id))

    async def watch(self, turn_id, keep_alive, view=None, signed_in=None):
        """Every line of a turn so far, then the live ones, with {"type": "ping"} after keep_alive quiet seconds; the
        last line is the plan, the error, or the stop. A turn this process does not run: one line from its row. The
        caller has checked the turn is the user's. view(event): the owner's filter (internals.Reader.view; the turn's
        own when not given). signed_in(): whether the watcher's session still holds, asked every SESSION_CHECK
        seconds; once not (signed out, idle, ended), the watch ends on {"type": "closed"} and the turn runs on."""
        turn = self.live.get(turn_id)
        if turn is None:
            row = await self.row(turn_id)
            if row is not None:
                if row["state"] == "running":   # run by another process: this page counts as watching it there
                    await self.db.arun("UPDATE agent_turns SET watched = now() WHERE id = ?", (turn_id,))
                yield last_line(row)
            return
        turn.watchers += 1
        try:
            async for line in self._lines(turn, keep_alive, view or turn.own, signed_in, every=SESSION_CHECK):
                yield line
        finally:
            turn.watchers -= 1
            turn.left = time.monotonic()

    async def _lines(self, turn, keep_alive, view, allowed=None, cut=None, every=ACCESS_CHECK):
        """The turn's lines through `view`. Someone following it (allowed given) is asked again at every pass, at most
        ACCESS_CHECK seconds apart, and `cut` (set by close_followers) ends it at once: {"type": "closed"}."""
        seen, checked, quiet = 0, time.monotonic(), time.monotonic()
        wait = min(keep_alive, every) if allowed is not None else keep_alive
        while True:
            wake = turn.wake
            while seen < len(turn.events):
                seen += 1
                found = view(turn.events[seen - 1])
                if found is not None:
                    quiet = time.monotonic()
                    yield found
            if turn.ended:
                return
            if cut is not None and cut.is_set():
                yield {"type": "closed"}
                return
            waits = [asyncio.ensure_future(wake.wait())] + ([asyncio.ensure_future(cut.wait())] if cut is not None else [])
            try:
                await asyncio.wait(waits, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for waiting in waits:
                    waiting.cancel()
            if time.monotonic() - quiet >= keep_alive:
                quiet = time.monotonic()
                yield {"type": "ping"}
            if cut is not None and cut.is_set():
                yield {"type": "closed"}
                return
            if allowed is not None and time.monotonic() - checked >= min(every, wait):
                checked = time.monotonic()
                if not await allowed():   # their access was taken away while they followed it
                    yield {"type": "closed"}
                    return

    def close_followers(self, user_id):
        """Someone's access was taken away (left or removed from an organization, taken out of a project, the
        organization deleted): every turn they follow in this process ends at once. (Another process's followers end
        at their next ACCESS_CHECK.)"""
        for cut in list(self.following.get(user_id, ())):
            cut.set()

    async def running_of(self, owner_id, project_id, tab):
        """Someone's running turn on a tab of a shared project, for a colleague (read across users; the caller has
        checked the colleague is in the project), or None."""
        with as_everyone():
            return await self.db.aone("SELECT " + COLUMNS + " FROM agent_turns WHERE " + WHERE_TAB + " AND state = 'running' "
                                      "ORDER BY started DESC LIMIT 1", (owner_id, project_id or 0, tab))

    async def follow(self, row, keep_alive, view, allowed, follower=None):
        """A colleague following someone's running turn (`row`, from running_of), read only: {"type": "turn", the
        message as its owner's page shows it, "started"}, then its lines through `view` (the colleague's filter), with
        the same pings and last line as watch(); a turn another process runs: {"type": "held_elsewhere"}. It does not
        count as watching it. allowed(): whether they may still see it, asked every ACCESS_CHECK seconds; once not, it
        ends on {"type": "closed"}."""
        yield view({"type": "turn", "id": row["id"], "instruction": row["instruction"], "parts": _json(row["parts"]) or [],
                    "auto": bool(row["auto"]), "started": row["started"]})
        turn = self.live.get(row["id"])
        if turn is None:
            yield {"type": "held_elsewhere", "state": "running", "again": ASK_AGAIN}
            return
        cut = asyncio.Event()
        self.following.setdefault(follower, set()).add(cut)
        try:
            async for line in self._lines(turn, keep_alive, view, allowed, cut):
                yield line
        finally:
            self.following.get(follower, set()).discard(cut)

    async def stop(self, turn_id):
        """Stop a turn of the user's (the caller has found its row). Returns its state after: "stopped", or what it
        had come to already (done, error ...), whose answer the page then shows."""
        turn = self.live.get(turn_id)
        if turn is not None:
            if not turn.finishing:
                turn.task.cancel()
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(turn.task), STOP_WAIT)
            return turn.state
        # Run by another process (or by none): its row says stopped, and its holder stops it at its next beat.
        stopped = await self.db.achange("UPDATE agent_turns SET state = 'stopped', finished = now() WHERE id = ? AND state = 'running'",
                                        (turn_id,))
        if stopped:
            return "stopped"
        row = await self.row(turn_id)
        return row["state"] if row else "stopped"

    async def end_after_answer(self, turn_id, grace=None):
        """Someone left the turn's organization (orgs._forget): its model's answer under way is let finish and is
        charged to the payer saved when the turn started (Task 5: a turn may be charged after the person left); the
        turn then ends (the agent's route sees they are gone, and a paid call for them is refused: payer.py). One
        still running after `grace` seconds (LEAVE_GRACE) is stopped. A turn of another process: stopped by its row."""
        turn = self.live.get(turn_id)
        if turn is None:
            return await self.stop(turn_id)

        async def later():
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(turn.task), LEAVE_GRACE if grace is None else grace)
            if not turn.task.done():
                await self.stop(turn_id)
        task = asyncio.ensure_future(later())
        self.leaving = getattr(self, "leaving", set())
        self.leaving.add(task)   # held until done: a task nobody holds may be collected half-way
        task.add_done_callback(self.leaving.discard)
        return "running"

    async def keep(self, turn_id):
        """The page has kept the turn in its conversation: True only the first time (one statement, so of two windows
        only one is first). None when it is still running."""
        first = await self.db.achange("UPDATE agent_turns SET kept = now() WHERE id = ? AND kept IS NULL AND state <> 'running'",
                                      (turn_id,))
        if first:
            return True
        row = await self.row(turn_id)
        return None if row is not None and row["state"] == "running" else False

    async def forget_tab(self, user_id, project_id, tab):
        """A tab deleted: its turn stopped, its rows gone (the caller acts for the user)."""
        ending = [t for t in self.live.values() if (t.user_id, t.project_id, t.tab) == (user_id, project_id or 0, tab)]
        for turn in ending:
            if not turn.finishing:
                turn.task.cancel()
        if ending:
            await asyncio.wait([t.task for t in ending], timeout=STOP_WAIT)
        await self.db.arun("DELETE FROM agent_turns WHERE " + WHERE_TAB, (user_id, project_id or 0, tab))

    # ---------------------------------------------------------------- the sweep

    async def sweep(self):
        """Every BEAT_EVERY seconds: this process's beat on its running turns (one stopped or deleted by another
        process is stopped here too), turns nobody watched for UNWATCHED_LIMIT stopped (a page asking another process
        about it counts), running turns left by a process that stopped marked interrupted, and so are this process's
        own running rows whose task is gone; old rows, and kept ones after KEPT_FOR, deleted."""
        now = time.monotonic()
        quiet = [t for t in self.live.values() if not t.finishing and t.watchers == 0 and now - t.left > UNWATCHED_LIMIT]
        if quiet:
            with as_everyone():
                seen = {r["id"] for r in await self.db.aall(
                    "SELECT id FROM agent_turns WHERE id = ANY(?) AND watched > now() - make_interval(secs => ?)",
                    ([t.id for t in quiet], UNWATCHED_LIMIT))}
            for turn in quiet:
                if turn.id not in seen:
                    turn.task.cancel()
        held = [t.id for t in self.live.values() if not t.finishing]
        with as_everyone():
            if held:
                beating = await self.db.aall(
                    "UPDATE agent_turns SET beat = now() WHERE id = ANY(?) AND holder = ? AND state = 'running' RETURNING id",
                    (held, self.holder))
                self._cancel_gone(held, {r["id"] for r in beating})
            await self.db.arun(
                "UPDATE agent_turns SET state = 'interrupted', finished = now() WHERE state = 'running' AND holder = ? "
                "AND NOT (id = ANY(CAST(? AS text[]))) AND started < now() - make_interval(secs => ?)",
                (self.holder, list(self.live), ORPHAN_AFTER))
            await self.interrupt_stale()
            await self.db.arun("DELETE FROM agent_turns WHERE (kept < now() - make_interval(secs => ?) AND state <> 'running') "
                               "OR started < now() - make_interval(days => ?)", (KEPT_FOR, KEEP_DAYS))

    async def check_held(self):
        """Every STOP_CHECK seconds while this process runs turns: one whose row is no longer running here (Stop from
        another process, its tab deleted) is stopped. One query for all of them."""
        held = [t.id for t in self.live.values() if not t.finishing]
        if not held:
            return
        with as_everyone():
            running = await self.db.aall("SELECT id FROM agent_turns WHERE id = ANY(?) AND holder = ? AND state = 'running'",
                                         (held, self.holder))
        self._cancel_gone(held, {r["id"] for r in running})

    def _cancel_gone(self, held, still):
        for turn_id in set(held) - still:   # stopped from another process, or its tab deleted
            turn = self.live.get(turn_id)
            if turn is not None and not turn.finishing:
                turn.task.cancel()

    async def interrupt_stale(self):
        """Running turns no process has beaten on for BEAT_STALE seconds: interrupted (never run again)."""
        with as_everyone():
            return await self.db.achange(
                "UPDATE agent_turns SET state = 'interrupted', finished = now() WHERE state = 'running' AND holder <> ? "
                "AND (beat IS NULL OR beat < now() - make_interval(secs => ?))", (self.holder, BEAT_STALE))

    async def run_forever(self):
        last = time.monotonic()
        while True:
            await asyncio.sleep(STOP_CHECK)
            try:
                if time.monotonic() - last >= BEAT_EVERY:
                    last = time.monotonic()
                    await self.sweep()
                else:
                    await self.check_held()
            except asyncio.CancelledError:
                raise
            except Exception as error:   # the database away for a moment: the next look tries again
                print("The agent turns' sweep failed: {}".format(error))

    async def start(self):
        """At startup: the turns a stopped process left running, interrupted."""
        await self.interrupt_stale()

    async def close(self):
        """When the studio stops: its running turns stopped and marked interrupted (never run again by themselves)."""
        self.closing = True
        tasks = [t.task for t in self.live.values() if t.task is not None and not t.task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=STOP_WAIT)
        with as_everyone():
            await self.db.arun("UPDATE agent_turns SET state = 'interrupted', finished = now() WHERE holder = ? AND state = 'running'",
                               (self.holder,))
