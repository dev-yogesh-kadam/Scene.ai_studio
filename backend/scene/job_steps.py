"""Task 56: where a generation's time went. Each job keeps the steps it went through (jobs.steps, JSON: a list), saved
as each step ends, so a failed, cancelled or interrupted job shows how far it got; the console's job panel reads them.

A step is {"step": its name, "start": seconds, "end": seconds or null} and, when there are several, "clip" (a chain's
clip) and "try" (a second try after the content filter, another key, a voice without style...), with "why" on the
first step of a try (the reason it was tried again), "outcome" ("failed", "cancelled", "interrupted") and its words
("said"). A provider step may carry "accepted" (when the provider took it), "queued" (the provider said it was waiting
in its own queue) and "made_from" (its first answer after that wait): the view then splits it in two. A step done in
the background after the job (the thumbnail) has "background": true and is not part of the job's own line of steps.

The steps of one job are written by one writer (Steps.save: a task of its own, the newest list each time), never by the
job's own work: a failing or slow save is logged and the job goes on as before (nothing waits for it, nothing is asked
of a provider for it). jobs.slowest_step is written with it: the recorded step that took longest, for the Jobs list's
filter.

timeline() turns the record into the rows the console shows: time nothing explains is a "Not recorded" row, never
hidden, and a clock that went backwards never gives a negative length."""

import asyncio
import json
import statistics
import time

from .db import as_everyone

WAIT = "Waiting in the queue"
PREPARING = "Preparing"
MAKING = "Making"                 # an edit or a motion graphic, made on this PC
PROVIDER = "Provider"
PROVIDER_QUEUE = "Provider queue"     # a provider step split: waiting in the provider's own queue
PROVIDER_MAKING = "Provider making"   # ...and making it
DOWNLOAD = "Download"
FINISHING = "Finishing"
THUMBNAIL = "Thumbnail"
NOT_RECORDED = "Not recorded"
# Every name a row of the view may have, in the order the CSV's columns are.
NAMES = (WAIT, PREPARING, MAKING, PROVIDER, PROVIDER_QUEUE, PROVIDER_MAKING, DOWNLOAD, FINISHING, NOT_RECORDED, THUMBNAIL)
SLOWEST = tuple(n for n in NAMES if n not in (NOT_RECORDED, THUMBNAIL))   # what the Jobs list's filter offers
GAP = 0.1          # seconds between two steps shown as "Not recorded" from this much
MOST_ROWS = 300    # steps kept for one job at most (a long chain's every clip and try fits many times over)
SAID = 200         # characters of a reason kept
USUAL_JOBS = 50    # finished jobs of the same model the usual length of a step is read from
USUAL_LEAST = 5    # ...and how many must have the step before it is shown
BACKGROUND_MOST = 600   # seconds a thumbnail not ended is shown as being made; after that, as cut short


QUEUE_ENDED = "queue_ended"   # on the step ended_waiting closed: the job ended in the queue, its record is final
# A recorder's write (Steps.save): never over a record ended_waiting closed. A job put back in the queue (not ready
# yet) may still have its old recorder's save on its way (the re-queue waits for it 5 s at most); landing after the
# cancel, it would open the wait again.
SAVE = ("UPDATE jobs SET steps = ?, slowest_step = ? WHERE id = ? "
        "AND (steps IS NULL OR NOT steps @> '[{\"queue_ended\": true}]'::jsonb)")
RECORD = ("steps", "slowest_step")   # the record's columns: the queue's and Studio's reads leave them out


def job_columns(db):
    """Every column of jobs but the record (RECORD), as a select list, so the queue and Studio's list of jobs never
    read the steps' JSON. The columns are those the database had when it was opened (db.shape); "*" when not known."""
    try:
        known = list(((getattr(db, "shape", None) and db.shape.columns) or {}).get("jobs") or ())
    except Exception:
        known = []
    if not known or not any(c in known for c in RECORD):
        return "*"
    return ", ".join("jobs." + c for c in known if c not in RECORD and c.isidentifier())


def parse(value):
    """A job's steps as the database hands them back (JSON text, a list, or nothing): a list, or None for none kept."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return [r for r in value if isinstance(r, dict) and isinstance(r.get("step"), str)] if isinstance(value, list) else None


def _num(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class Steps:
    """The record of one job's steps while it is made (and its thumbnail after). Every method is safe to call at any
    moment and never raises: recording must never stop a job."""

    def __init__(self, db, job_id, earlier=None):
        self.db = db
        self.job_id = job_id
        self.rows = list(parse(earlier) or [])
        self.why = ""        # the reason the next try is made (said on its first step)
        self._dirty = False
        self._task = None

    # ------------------------------------------------------------ the record

    def _open(self):
        """The job's own step that has not ended (the last one), or None."""
        for row in reversed(self.rows):
            if not row.get("background"):
                return row if row.get("end") is None and not row.get("outcome") else None
        return None

    def _tries(self):
        return max([int(r.get("try") or 1) for r in self.rows if not r.get("background")] or [1])

    def begin(self, name, clip=None, at=None, why=None):
        """A new step starts (the one before it ends then). After a step that failed, it is the first of a new try.
        `why`: a wait's reason (queued again)."""
        try:
            at = time.time() if at is None else at
            self._close(at)
            if why and name == WAIT:
                self._add({"step": WAIT, "start": at, "end": None, "why": str(why)[:SAID]})
                self.save()
                return
            # the step before it (a wait in the queue between them is not one): one that failed or was cut short
            # makes this the first step of a new try
            last = next((r for r in reversed(self.rows) if not r.get("background") and r["step"] != WAIT), None)
            row = {"step": name, "start": at, "end": None}
            if clip:
                row["clip"] = int(clip)
            tries = self._tries()
            if name != WAIT and (self.why or (last is not None and last.get("outcome") in ("failed", "interrupted"))):
                tries += 1
                row["why"] = (self.why or "Tried again after: " + str(last.get("said") or "a failure"))[:SAID]
                self.why = ""
            if tries > 1:
                row["try"] = tries
            self._add(row)
            self.save()
        except Exception as problem:   # never the job's problem
            print("Job {}: a step could not be recorded: {}".format(self.job_id, problem))

    def ensure(self, name, clip=None, at=None):
        """The step `name` (of `clip`) is going on: begun unless it already is. A step begun before the clip was known
        (the first clip's preparing) is given its clip."""
        try:
            row = self._open()
            if row is not None and row["step"] == name and (row.get("clip") or None) in (None, clip):
                if clip and not row.get("clip"):
                    row["clip"] = int(clip)
                return
            self.begin(name, clip, at)
        except Exception as problem:
            print("Job {}: a step could not be recorded: {}".format(self.job_id, problem))

    def end(self, outcome=None, said="", at=None):
        """The step going on ends (`outcome`: failed, cancelled; None when it went well)."""
        try:
            if self._close(time.time() if at is None else at, outcome, said):
                self.save()
        except Exception as problem:
            print("Job {}: a step could not be recorded: {}".format(self.job_id, problem))

    def again(self, why):
        """The next step is the first of a new try, for this reason (the content filter's ladder says its own)."""
        self.why = str(why or "")[:SAID]

    def mark(self, **values):
        """Add what is known of the step going on (accepted, queued, made_from): kept with the next save."""
        try:
            row = self._open()
            if row is not None:
                for key, value in values.items():
                    if key not in row:
                        row[key] = value
        except Exception as problem:
            print("Job {}: a step could not be recorded: {}".format(self.job_id, problem))

    def answered(self, answer):
        """A provider's answer while the job is followed (already received: nothing more is asked). While it says the
        job waits in its own queue, the step is marked queued; its first answer after that splits the step."""
        try:
            row = self._open()
            if row is None or row["step"] != PROVIDER or not isinstance(answer, dict):
                return
            if answer.get("status") == "queued":
                row["queued"] = True
            elif row.get("queued") and "made_from" not in row:
                row["made_from"] = time.time()
                self.save()
        except Exception as problem:
            print("Job {}: a step could not be recorded: {}".format(self.job_id, problem))

    def background(self, name, clip=None):
        """A step done beside the job (its thumbnail): returns its row, ended with finished()."""
        try:
            row = {"step": name, "start": time.time(), "end": None, "background": True}
            if clip:
                row["clip"] = int(clip)
            self._add(row)
            self.save()
            return row
        except Exception as problem:
            print("Job {}: a step could not be recorded: {}".format(self.job_id, problem))
            return None

    def finished(self, row, outcome=None):
        try:
            if row is not None and row.get("end") is None:
                row["end"] = time.time()
                if outcome:
                    row["outcome"] = outcome
                self.save()
        except Exception as problem:
            print("Job {}: a step could not be recorded: {}".format(self.job_id, problem))

    def _close(self, at, outcome=None, said=""):
        row = self._open()
        if row is None:
            return False
        row["end"] = at
        if outcome:
            row["outcome"] = outcome
            if said:
                row["said"] = str(said)[:SAID]
        return True

    def _add(self, row):
        if len(self.rows) >= MOST_ROWS:
            self.rows[-1]["more"] = True   # past the most kept: the time after it shows as not recorded
            return
        self.rows.append(row)

    # ------------------------------------------------------------ saving

    def save(self):
        """Write the newest record, in the background: one writer per job, so an older list never overwrites a newer
        one. With no event loop here it is written at once. A failure is logged and forgotten."""
        self._dirty = True
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is None:
            self._dirty = False
            try:
                with as_everyone():
                    self.db.run(SAVE, self._values())
            except Exception as problem:
                print("Job {}: its steps could not be saved ({}); the job goes on.".format(self.job_id, problem))
            return
        if self._task is None or self._task.done():
            self._task = loop.create_task(self._writer())

    def _values(self):
        return json.dumps(self.rows), slowest(self.rows), self.job_id

    async def _writer(self):
        while self._dirty:
            self._dirty = False
            try:
                with as_everyone():
                    await self.db.arun(SAVE, self._values())
            except Exception as problem:
                print("Job {}: its steps could not be saved ({}); the job goes on.".format(self.job_id, problem))

    async def saved(self):
        """Wait until what was recorded so far is written (or its write failed). For a re-queue and the tests."""
        while self._task is not None and not self._task.done():
            try:
                await asyncio.shield(self._task)
            except Exception:
                return


class _Nothing:
    """The record of a job no one records (a stand-in queue of the tests): every call does nothing."""

    def __getattr__(self, name):
        return lambda *args, **kwargs: None

    async def saved(self):
        return None


NOTHING = _Nothing()


def of(manager, job):
    """The record of a job the queue is making (JobManager.steps_of), or NOTHING."""
    try:
        return (getattr(manager, "steps_of", None) or {}).get(job["id"]) or NOTHING
    except Exception:
        return NOTHING


def restarted(db, job_id, requeued, at=None):
    """After a restart, a job that was running: its step going on was interrupted, and a job queued again (a paid one,
    followed again) starts a new wait. Never raises."""
    try:
        with as_everyone():
            row = db.one("SELECT steps FROM jobs WHERE id = ?", (job_id,))
        rec = Steps(db, job_id, row and row.get("steps"))
        if not rec.rows:
            return
        at = time.time() if at is None else at
        rec._close(None, "interrupted", "The studio was restarted.")
        rec.why = ""
        if requeued:
            rec._add({"step": WAIT, "start": at, "end": None, "why": "The studio was restarted: queued again to be followed."})
        with as_everyone():   # written now, before any worker reads the job (never in the background)
            db.run("UPDATE jobs SET steps = ?, slowest_step = ? WHERE id = ?", rec._values())
    except Exception as problem:
        print("Job {}: its steps could not be marked after the restart: {}".format(job_id, problem))


def ended_waiting(db, job_id, only=("cancelled",)):
    """A job that ended while it waited in the queue (no worker holds its record): cancelled there (JobManager.remove,
    through _refund) or stopped there as failed (stop_disallowed). A job put back in the queue with its wait still
    open: a free job after "not ready" (a paid job re-queued counts as sent, so remove lets it go instead of
    cancelling it: its wait closes when it ends, by its worker). It ends as the job did, at its `finished`, with its
    outcome (the status) and words (its error), and slowest_step is written with it, as for a job that ended while
    made; the step is marked QUEUE_ENDED so no late save of an older recorder writes over it. Only when the job's row
    already says it ended with a status in `only`: a running job's is closed by its worker (_finish, the not-ready
    wait's own cancel), a restart's by restarted(). Written at once, in the caller's transaction when there is one
    (a transaction inside another is part of it: db.transaction), behind a savepoint of its own: a statement of it that
    fails rolls back only its own work, and the caller's (the refund) goes on. Never raises."""
    try:
        if job_columns(db) == "*":   # a database that does not keep the record (a stand-in): nothing to close
            return False
    except Exception:
        return False
    with as_everyone(), db.transaction():   # one connection: the savepoint and its statements on it
        try:
            db.run("SAVEPOINT job_steps_close")
        except Exception as problem:
            print("Job {}: its steps could not be closed: {}".format(job_id, problem))
            return False
        try:
            closed = _close_waiting(db, job_id, only)
            db.run("RELEASE SAVEPOINT job_steps_close")
            return closed
        except Exception as problem:
            print("Job {}: its steps could not be closed: {}".format(job_id, problem))
            try:
                db.run("ROLLBACK TO SAVEPOINT job_steps_close")
                db.run("RELEASE SAVEPOINT job_steps_close")
            except Exception as again:
                print("Job {}: its steps' savepoint could not be rolled back: {}".format(job_id, again))
            return False


def _close_waiting(db, job_id, only):
    """ended_waiting's work, inside its savepoint (may raise)."""
    row = db.one("SELECT status, finished, error, steps FROM jobs WHERE id = ?", (job_id,))
    if row is None or row["status"] not in only:
        return False
    rec = Steps(db, job_id, row["steps"])
    at = _num(row["finished"])
    if not rec._close(time.time() if at is None else at, row["status"], row["error"] or ""):
        return False   # no record (never taken: the view shows its whole time as the wait), or nothing open
    own = [r for r in rec.rows if not r.get("background")]
    own[-1][QUEUE_ENDED] = True   # the step just closed: no late save of an older recorder writes over it (SAVE)
    db.run("UPDATE jobs SET steps = ?, slowest_step = ? WHERE id = ?", rec._values())
    return True


# ---------------------------------------------------------------- what the console shows

def _split(row):
    """A provider step as it is shown: in two (its queue, its making) when the provider said it waited."""
    made_from = _num(row.get("made_from"))
    if row["step"] == PROVIDER and row.get("queued") and made_from is not None:
        first = dict(row, step=PROVIDER_QUEUE, end=made_from)
        first.pop("outcome", None)
        first.pop("said", None)
        second = dict(row, step=PROVIDER_MAKING, start=made_from)
        second.pop("why", None)
        return [first, second]
    return [row]


def _shown(row, now, running, last):
    """One row of the view: its length (never below 0), or None for a step that never ended (interrupted)."""
    start, end = _num(row.get("start")), _num(row.get("end"))
    out = {k: row[k] for k in ("step", "clip", "try", "why", "outcome", "said") if row.get(k) not in (None, "")}
    out["start"] = start
    out["end"] = end
    if end is None and running and last and not row.get("outcome"):
        out["open"] = True
        out["seconds"] = max(0.0, now - start) if start is not None else None
    elif end is None:
        out["seconds"] = None
        if not row.get("outcome"):
            out["outcome"] = "interrupted"
    else:
        out["seconds"] = max(0.0, end - start) if start is not None else None
    return out


def timeline(job, now=None, since=None):
    """The rows the console's "Where the time went" shows for a job ({created, started, finished, status, steps}), or
    None when it has no record (made before steps were recorded: `since`, recorded_from). {"rows", "background",
    "total", "running", "recorded" (the seconds the rows account for)}: rows in order from the moment it was added to
    the moment it ended (now, while it runs), with "Not recorded" rows for the time between that nothing explains; the
    longest is marked. A job added since recording began that has no record was never taken from the queue: its whole
    time was the wait (a cancel or a stop while it waited)."""
    rows = parse(job.get("steps"))
    now = time.time() if now is None else now
    running = job.get("status") in ("queued", "running")
    created = _num(job.get("created"))
    if rows is None:
        if since is None or created is None or created < since or job.get("started") is not None:
            return None
        rows = [{"step": WAIT, "start": created, "end": None if running else _num(job.get("finished"))}]
        if not running and job.get("status") != "done":
            rows[0]["outcome"] = job.get("status")
    ended = _num(job.get("finished")) if not running else now
    main = [r for r in rows if not r.get("background")]
    shown, cursor, tiny = [], created, 0.0   # tiny: the gaps under GAP, added up (shown once they come to GAP)
    for n, raw in enumerate(main):
        for part in _split(raw):
            row = _shown(part, now, running, n == len(main) - 1)
            start = row["start"]
            if cursor is not None and start is not None and start - cursor >= GAP:
                shown.append({"step": NOT_RECORDED, "start": cursor, "end": start, "seconds": start - cursor, "gap": True})
            elif cursor is not None and start is not None and start > cursor:
                tiny += start - cursor
            end = row["end"] if row["end"] is not None else (now if row.get("open") else None)
            if end is not None:
                cursor = end if cursor is None else max(cursor, end)
            elif start is not None and cursor is not None:
                cursor = max(cursor, start)
            shown.append(row)
    if ended is not None and cursor is not None and not (shown and shown[-1].get("open")):
        if ended - cursor >= GAP:
            shown.append({"step": NOT_RECORDED, "start": cursor, "end": ended, "seconds": ended - cursor, "gap": True})
        elif ended > cursor:
            tiny += ended - cursor
    if tiny >= GAP:   # many short moments between steps: shown together, never hidden
        shown.append({"step": NOT_RECORDED, "start": None, "end": None, "seconds": tiny, "gap": True, "small": True,
                      "why": "Short moments between steps, added up"})
    timed = [r for r in shown if r.get("seconds") is not None]
    if timed:
        max(timed, key=lambda r: r["seconds"])["longest"] = True
    total = max(0.0, ended - created) if ended is not None and created is not None else None
    background = []
    for raw in rows:
        if raw.get("background"):
            start = _num(raw.get("start"))
            # not ended: being made now (counting), unless it began so long ago that the studio stopped meanwhile
            fresh = raw.get("end") is None and start is not None and now - start < BACKGROUND_MOST
            background.append(_shown(raw, now, fresh, fresh))
    return {"rows": shown, "background": background, "total": total, "running": running,
            "recorded": sum(r["seconds"] for r in timed if not r.get("gap"))}


def lengths(job, now=None, since=None):
    """Seconds per step name for one job (the same name added up over clips and tries), from its timeline: {} when it
    has no record."""
    found = timeline(job, now, since)
    if found is None:
        return {}
    out = {}
    for row in found["rows"] + found["background"]:
        if row.get("seconds") is not None:
            out[row["step"]] = out.get(row["step"], 0.0) + row["seconds"]
    return out


def slowest(rows):
    """The recorded step (of the job's own, its gaps not counted) that took longest, by name, or None."""
    sums = {}
    for raw in rows or ():
        if raw.get("background"):
            continue
        for part in _split(raw):
            start, end = _num(part.get("start")), _num(part.get("end"))
            if start is not None and end is not None:
                sums[part["step"]] = sums.get(part["step"], 0.0) + max(0.0, end - start)
    return max(sums, key=sums.get) if sums else None


def usual(db, workflow, but=None):
    """The usual length of each step for a model: the median of its last USUAL_JOBS finished jobs that recorded steps,
    for each step at least USUAL_LEAST of them had. {name: seconds}."""
    with as_everyone():
        rows = db.all("SELECT id, created, started, finished, status, steps FROM jobs WHERE workflow = ? AND status = 'done' "
                      "AND steps IS NOT NULL AND id <> ? ORDER BY finished DESC LIMIT ?", (workflow, but or "", USUAL_JOBS))
    seen = {}
    for row in rows:
        for name, seconds in lengths(row).items():
            if name != NOT_RECORDED:
                seen.setdefault(name, []).append(seconds)
    return {name: statistics.median(values) for name, values in seen.items() if len(values) >= USUAL_LEAST}


_usual_kept = {}   # (workflow, job id) -> (monotonic time, usual lengths): the drawer reads again every 5 s
USUAL_KEPT = 60     # seconds a model's usual lengths are kept


def usual_kept(db, workflow, but=None):
    """usual(), kept USUAL_KEPT seconds per model and job: the console's drawer reads a running job every 5 s."""
    key, now = (workflow, but or ""), time.monotonic()
    found = _usual_kept.get(key)
    if found is None or now - found[0] > USUAL_KEPT:
        if len(_usual_kept) > 500:
            _usual_kept.clear()
        found = _usual_kept[key] = (now, usual(db, workflow, but))
    return found[1]


def csv_columns(job, since=None):
    """One column per step for the Jobs export: "<step> (s)" -> seconds rounded to 0.1, empty for a job with none."""
    found = lengths(job, since=since)
    return {"{} (s)".format(name): (round(found[name], 1) if name in found else "") for name in NAMES}


def recorded_from(db):
    """When steps began to be recorded (the migration's moment), as seconds; with no such setting, the first job that
    recorded any (else None)."""
    try:
        value = db.setting("steps_recorded_from", "")
        if value:
            return float(value)
        with as_everyone():
            row = db.one("SELECT MIN(created) AS at FROM jobs WHERE steps IS NOT NULL")
        return row["at"] if row and row["at"] else None
    except (TypeError, ValueError):
        return None
