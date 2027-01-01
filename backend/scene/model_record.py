"""The model record (Task 54): how each model has done, from the jobs table, for the console and, in one short line, for
the agent.

For a period of 7, 30 or 90 days (jobs created in it), per workflow:
- time: the middle value (median) and the 95th percentile of a finished job's run (started to finished), over all its
  jobs and by resolution and length group; the wait in the queue (created to started) apart.
- outcome: finished against failed (cancelled jobs are not counted). A failure that was the user's content or a wrong
  setting is not the model's fault: counted apart, and left out of the model's own rate.
- why it failed: a few groups in plain words (FAILURES), read from the error's words.
- made again: of the finished jobs that were a take of a shot, how many were followed by a later take of that shot
  (a retake, "Make again", a change: Task 52).
- clear problems: of its results that Task 50's check looked at, how many it called a clear problem.
Every number goes with how many jobs it stands on, and is None under ENOUGH ("Too few to say").

All of it is worked out in the database, one query per measure, and kept KEPT seconds. No table of its own: timed on
100,000 jobs (docs/tasks/2026-12-25/54-notes.md). Nobody's name, prompt or picture is read.

The agent's line (agent_lines): for a model with ENOUGH finished jobs in the last 30 days, "Here: usually 80 s, 96 %
finish, 1 in 8 made again." Worked out once a day, so the workflows part of the message stays the same through a day's
conversation; all the lines together stay under LINES_TOKENS."""

import threading
import time

from .db import as_everyone

ENOUGH = 20          # finished jobs a number needs before it is shown
KEPT = 300           # seconds the console's numbers are kept
RANGES = (7, 30, 90)
AGENT_DAYS = 30
LINES_TOKENS = 220   # the most the agent's lines may add, all models together (about 4 characters a token); with
                     # agent.HERE_NOTE (~70) the whole stays under 300
DAY = 86400

# Why a job failed, in plain words: (group, words, whose, the error's words that say it), the first that fits, in
# this order: the model's own trouble (memory, time, its server) before the user's settings, so a real timeout ("took
# too long") is never called a wrong setting. whose: "model" counts against the model's rate; "user" (the user's
# content or setting) and "busy" (every key of the studio busy or resting: the studio's capacity) are counted apart.
FAILURES = (
    ("content", "Content refused", "user",
     r"content.?filter|flagged|moderation|safety (system|filter|check)|violat|not allowed to (make|show)|nsfw|"
     r"refused this"),
    ("memory", "Out of memory", "model", r"out of memory|\moom\M|cuda"),
    ("slow", "Too slow", "model", r"time.?out|timed out|took too long|deadline|too slow|did not finish"),
    ("busy", "Studio busy (every key in use or resting)", "busy", r"busy or resting|every key .* is busy"),
    ("down", "Provider or server down", "model",
     r"connect|unreachable|not answering|network|\m5\d\d\M|bad gateway|unavailable|server error|overloaded|"
     r"no provider has a key|interrupted"),
    ("settings", "Wrong settings", "user",
     r"is not a choice for|unknown resolution|no voice is chosen|(prompt|text|script) is too long|is too long for"),
)
OTHER = ("other", "Other", "model")
FAILURE_WORDS = {g: w for g, w, _, _ in FAILURES} | {OTHER[0]: OTHER[1]}
USERS = tuple(g for g, _, whose, _ in FAILURES if whose == "user")
APART = tuple(g for g, _, whose, _ in FAILURES if whose != "model")   # not the model's fault: out of its rate

# The model that made a job: a stand-in's (settings "made_on", set only by the stand-in's click: jobs.add), else its own
MADE = "COALESCE(settings->>'made_on', workflow)"
RESOLUTION = ("CASE WHEN r IS NULL THEN '' WHEN r <= 540 THEN '480p' WHEN r <= 800 THEN '720p' ELSE '1080p or more' END")
LENGTH = ("CASE WHEN seconds_requested IS NULL OR seconds_requested <= 0 THEN '' WHEN seconds_requested <= 5 THEN 'up to 5 s' "
          "WHEN seconds_requested <= 10 THEN '6 to 10 s' ELSE 'over 10 s' END")
# The resolution a job was asked at: its "resolution" setting, or its Resolution option ("720p", "768p", 1080)
ASKED = ("substring(COALESCE(settings->>'resolution', settings->'options'->>'resolution', '') from '(\\d{3,4})')::int")


def failure_case():
    """The SQL of a failed job's group, from its error's words (FAILURES, in order)."""
    return "CASE " + " ".join("WHEN error ~* '{}' THEN '{}'".format(pattern.replace("'", "''"), group)
                             for group, _, _, pattern in FAILURES) + " ELSE '{}' END".format(OTHER[0])


def group_of(error):
    """A failed job's group, as failure_case() finds it, in Python (the tests and the job's own line use it)."""
    import re
    text = str(error or "")
    for group, _, _, pattern in FAILURES:
        if re.search(pattern.replace(r"\m", r"\b").replace(r"\M", r"\b"), text, re.IGNORECASE):
            return group
    return OTHER[0]


def _enough(n):
    return bool(n) and n >= ENOUGH


def _time_row(row):
    n = int(row["n"] or 0)
    return {"jobs": n, "usual": round(float(row["usual"]), 1) if _enough(n) else None,
            "slow": round(float(row["slow"]), 1) if _enough(n) else None,
            "wait": round(float(row["wait"]), 1) if _enough(n) and row["wait"] is not None else None}


def measure(db, days, now=None):
    """{workflow: {"times", "groups", "outcome", "failures", "again", "problems"}} of the jobs created in the last `days`
    days, everyone's (also when asked inside a person's request: the numbers are the studio's, kept for everyone).
    Each number with the jobs it stands on ("jobs"), and None under ENOUGH."""
    with as_everyone():
        return _measure(db, days, now)


def _measure(db, days, now=None):
    since = (now or time.time()) - days * DAY
    found = {}

    def of(workflow):
        return found.setdefault(workflow, {"times": {"jobs": 0, "usual": None, "slow": None, "wait": None}, "groups": [],
                                           "outcome": {"jobs": 0, "done": 0, "failed": 0, "users": 0, "busy": 0, "rate": None},
                                           "failures": {}, "again": {"jobs": 0, "again": 0, "rate": None},
                                           "problems": {"jobs": 0, "clear": 0, "rate": None}})

    # Times: the run and the wait of finished jobs, overall and by resolution and length (GROUPING SETS: one pass)
    for row in db.all(
            "SELECT workflow, res, len, GROUPING(res, len) AS overall, COUNT(*) AS n, "
            "percentile_cont(0.5) WITHIN GROUP (ORDER BY run) AS usual, percentile_cont(0.95) WITHIN GROUP (ORDER BY run) AS slow, "
            "percentile_cont(0.5) WITHIN GROUP (ORDER BY wait) AS wait FROM ("
            "SELECT workflow, " + RESOLUTION + " AS res, len, run, wait FROM ("
            "SELECT " + MADE + " AS workflow, " + ASKED + " AS r, " + LENGTH + " AS len, extract(epoch FROM finished - started) AS run, "
            "GREATEST(extract(epoch FROM started - created), 0) AS wait FROM jobs WHERE status = 'done' AND created > to_timestamp(?) "
            "AND started IS NOT NULL AND finished IS NOT NULL) a) b GROUP BY GROUPING SETS ((workflow), (workflow, res, len))",
            (since,)):
        item = of(row["workflow"])
        if row["overall"]:
            item["times"] = _time_row(row)
        else:
            item["groups"].append(dict(_time_row(row), resolution=row["res"], length=row["len"]))
    # Outcome and why: cancelled jobs are not counted
    for row in db.all(
            "SELECT " + MADE + " AS workflow, CASE WHEN status = 'failed' THEN " + failure_case() + " END AS why, COUNT(*) AS n "
            "FROM jobs WHERE status IN ('done', 'failed') AND created > to_timestamp(?) GROUP BY 1, 2", (since,)):
        item = of(row["workflow"])
        n = int(row["n"] or 0)
        if row["why"] is None:
            item["outcome"]["done"] += n
        else:
            item["outcome"]["failed"] += n
            item["failures"][row["why"]] = item["failures"].get(row["why"], 0) + n
            if row["why"] in USERS:
                item["outcome"]["users"] += n
            elif row["why"] in APART:   # the studio's keys all busy: not the model's fault either
                item["outcome"]["busy"] += n
    # Made again: a finished take of a shot that a later take of the same shot followed (in its module)
    for row in db.all(
            "SELECT workflow, COUNT(*) AS n, COUNT(*) FILTER (WHERE take < last) AS again FROM ("
            "SELECT workflow, status, take, MAX(take) OVER (PARTITION BY project_id, shot) AS last FROM ("
            "SELECT " + MADE + " AS workflow, status, project_id, settings->'shot'->>'id' AS shot, "
            "COALESCE(CASE WHEN settings->'shot'->>'take' ~ '^[0-9]+$' THEN (settings->'shot'->>'take')::int END, 1) AS take "
            "FROM jobs WHERE created > to_timestamp(?) AND status <> 'cancelled' AND project_id IS NOT NULL "
            "AND settings->'shot'->>'id' IS NOT NULL) a) b WHERE status = 'done' GROUP BY 1", (since,)):
        n, again = int(row["n"] or 0), int(row["again"] or 0)
        of(row["workflow"])["again"] = {"jobs": n, "again": again, "rate": round(again / n, 3) if _enough(n) else None}
    # Clear problems: Task 50's verdicts on what it made
    for row in db.all(
            "SELECT " + MADE + " AS workflow, COUNT(*) AS n, COUNT(*) FILTER (WHERE review->>'passed' = 'false') AS clear FROM generations "
            "WHERE created > to_timestamp(?) AND jsonb_typeof(review) = 'object' AND review->>'passed' IS NOT NULL GROUP BY 1", (since,)):
        n, clear = int(row["n"] or 0), int(row["clear"] or 0)
        of(row["workflow"])["problems"] = {"jobs": n, "clear": clear, "rate": round(clear / n, 3) if _enough(n) else None}
    for item in found.values():
        out = item["outcome"]
        out["jobs"] = out["done"] + out["failed"]
        own = out["done"] + out["failed"] - out["users"] - out["busy"]   # the user's content or settings, the studio's busy keys
        out["own_jobs"] = own
        out["rate"] = round(out["done"] / own, 3) if _enough(own) else None
        item["failures"] = [{"group": g, "words": FAILURE_WORDS[g], "jobs": item["failures"][g], "users": g in USERS, "apart": g in APART}
                            for g in [g for g, _, _, _ in FAILURES] + [OTHER[0]] if item["failures"].get(g)]
        item["groups"].sort(key=lambda g: (g["resolution"], g["length"]))
    return found


_kept = {}
_lock = threading.Lock()


def numbers(db, days, now=None):
    """measure() for 7, 30 or 90 days (else 30), kept KEPT seconds: {"days", "at", "models"}."""
    days = days if days in RANGES else 30
    now = now or time.time()
    with _lock:
        held = _kept.get(("console", days))
        if held and now - held["at"] < KEPT:
            return held
    found = {"days": days, "at": now, "enough": ENOUGH, "models": measure(db, days, now)}
    with _lock:
        _kept[("console", days)] = found
    return found


def recall(key, now=None):
    """What remember() kept under `key` less than KEPT seconds ago, or None."""
    with _lock:
        held = _kept.get(("kept", key))
    return held[1] if held and (now or time.time()) - held[0] < KEPT else None


def remember(key, value, now=None):
    with _lock:
        _kept[("kept", key)] = ((now or time.time()), value)
    return value


def forget():
    with _lock:
        _kept.clear()


def span(seconds):
    """A time as the agent reads it: "80 s", "4 min", "1 h 10 min"."""
    s = int(round(seconds))
    if s < 90:
        return "{} s".format(max(1, s))
    if s < 3600:
        return "{} min".format(int(round(s / 60)))
    return "{} h {} min".format(s // 3600, (s % 3600) // 60)


def one_in(rate):
    """A share as "1 in 8"; None for none at all."""
    if not rate:
        return None
    return "1 in {}".format(max(1, int(round(1 / rate))))


def line_of(item, again=True):
    """The agent's line for one model, or "" when no number stands on ENOUGH jobs."""
    parts = []
    if item["times"]["usual"] is not None:
        parts.append("usually " + span(item["times"]["usual"]))
    if item["outcome"]["rate"] is not None:
        parts.append("{} % finish".format(int(item["outcome"]["rate"] * 100)))
    if again and item["again"]["rate"] is not None:
        parts.append("{} made again".format(one_in(item["again"]["rate"])) if item["again"]["rate"] else "none made again")
    return "Here: " + ", ".join(parts) + "." if parts else ""


def tokens_of(text):
    return (len(text) + 3) // 4


def lines_for(found, offered=None):
    """{workflow: line} for the models offered (None: all), under LINES_TOKENS all together: without "made again"
    when too long, then the most used first."""
    items = {w: i for w, i in found.items() if offered is None or w in offered}
    for again in (True, False):
        lines = {w: line_of(i, again) for w, i in items.items()}
        lines = {w: text for w, text in lines.items() if text}
        if sum(tokens_of(t) + 4 for t in lines.values()) <= LINES_TOKENS:   # + the key's few tokens
            return lines
    used = sorted(lines, key=lambda w: -items[w]["outcome"]["jobs"])
    kept, total = {}, 0
    for w in used:
        cost = tokens_of(lines[w]) + 4
        if total + cost > LINES_TOKENS:
            break
        kept[w], total = lines[w], total + cost
    return kept


def agent_lines(db, now=None):
    """{workflow: "Here: usually 80 s, 96 % finish, 1 in 8 made again."} for the last AGENT_DAYS days, worked out once a
    day (the day of `now`, local time), so a conversation's workflows part stays the same through the day."""
    now = now or time.time()
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    with _lock:
        held = _kept.get(("agent", day))
        if held is not None:
            return held
        failed = _kept.get(("agent-failed",))
        if failed is not None and now - failed < KEPT:   # a read that failed: no lines, tried again after KEPT seconds
            return {}
    try:
        found = measure(db, AGENT_DAYS, now)
    except Exception as error:   # the record never stops a plan; an error is never kept for the day
        print("The model record could not be read for the agent: {}".format(error))
        with _lock:
            _kept[("agent-failed",)] = now
        return {}
    with _lock:
        for key in [k for k in _kept if k[0] in ("agent", "agent-failed")]:
            _kept.pop(key)
        _kept[("agent", day)] = found
    return found
