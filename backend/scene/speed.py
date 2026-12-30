"""How fast the studio is (Task 45, Part 1): measured, never guessed.

- Server times (RouteBook, RouteTimes): every API route's time, by its pattern ("/api/jobs/{job_id}", never the address
  with its ids, never a query), kept in memory only (no database write per request): count, median, 95th percentile and
  the largest answer as sent, for the last hour and the last day. A route that streams counts its time to its first
  byte. The times go into log-scale bins (BIN_STEP apart), so the median and the 95th percentile are within a few per
  cent, and a route costs at most a bin counter per five minutes whatever its traffic.
- Queue times (queue_times): from the jobs rows, how long jobs waited and ran by kind of work, and how long after an
  item was filed its job was marked finished; also how often a job waited behind more than OTHER_ORG_JOBS jobs of one
  other organization on its model (the question of taking turns between organizations, which the user decides).
- Browser times (browser_times): what the pages sent beside their Web Vitals (api/client_errors.py): canvas_open,
  canvas_layout and page_change, by the canvas's size group.
TARGETS are the aims of docs/tasks/2026-12-25/42-speed-measure-and-quick-wins.md: aims, not promises.
"""

import heapq
import math
import time

HOUR, DAY, WEEK = 3600, 86400, 7 * 86400
BUCKET = 300          # seconds of one bucket of a route's times
BIN_FIRST = 0.1       # ms: the first bin's lower edge
BIN_STEP = 1.08       # each bin is this much wider than the one before (8 %: a percentile is within 4 % of the truth)
BINS = 240            # up to about 0.1 ms * 1.08^240, over 10 minutes
SHOWN = 10            # the slowest routes the console shows
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")   # the only methods a route's time is kept for
MOST_ROUTES = 1000    # routes kept at most (a backstop: the studio has far fewer)
OTHER_ORG_JOBS = 5    # "waited behind more than five jobs of one other organization"
KEPT = 60             # seconds the queue's numbers are kept between two asks (the System section asks every 10 s)

TARGETS = {
    "first_usable": {"label": "Studio first usable", "ms": 2000},
    "page_change": {"label": "Moving to a page seen before", "ms": 300},
    "canvas_open_500": {"label": "Canvas opens, 500 items", "ms": 1000},
    "canvas_open_2000": {"label": "Canvas opens, 2,000 items", "ms": 2000},
    "canvas_layout": {"label": "arrange(), 2,000 frames, unchanged layout", "ms": 8},
    "library_search": {"label": "Library search answer, 95th percentile", "ms": 300},
    "job_accepted": {"label": "Job accepted after its upload, 95th percentile", "ms": 500},
    "progress": {"label": "Progress seen by the user", "ms": 1000},
    "filed_seen": {"label": "Finished work seen in Library and canvas after it is filed", "ms": 2000},
}

# The browser's own times (monitor.ts sends them as vitals): name -> the size groups of the canvas it may carry.
TIMINGS = ("canvas_open", "canvas_layout", "page_change")
SIZE_GROUPS = ("100", "500", "2000", "more")


def _bin(ms):
    if ms <= BIN_FIRST:
        return 0
    return min(BINS - 1, int(math.log(ms / BIN_FIRST, BIN_STEP)) + 1)


def _edge(index):
    """The middle of a bin, in ms (geometric): what a percentile in it is said to be."""
    if index <= 0:
        return BIN_FIRST
    return round(BIN_FIRST * BIN_STEP ** (index - 0.5), 2)


def _percentile(bins, count, share):
    """The value under which `share` of the counted times fall, from their bins."""
    if not count:
        return None
    want, seen = max(1, math.ceil(share * count)), 0
    for index in sorted(bins):
        seen += bins[index]
        if seen >= want:
            return _edge(index)
    return _edge(max(bins))


def percentile(values, share):
    """The `share` percentile of plain values (nearest rank), or None."""
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return None
    return ordered[min(len(ordered) - 1, max(0, math.ceil(share * len(ordered)) - 1))]


class RouteBook:
    """Each API route's times in memory, by method and pattern, in BUCKET-second buckets for the last day."""

    def __init__(self):
        self.routes = {}   # "GET /api/jobs/{job_id}" -> {bucket start: [count, largest bytes, {bin: count}]}

    def add(self, key, ms, size, now=None):
        now = time.time() if now is None else now
        start = int(now // BUCKET) * BUCKET
        if key not in self.routes and len(self.routes) >= MOST_ROUTES:
            return   # full: a new key is not kept
        buckets = self.routes.setdefault(key, {})
        cell = buckets.get(start)
        if cell is None:
            cell = buckets[start] = [0, 0, {}]
            for old in [b for b in buckets if b < now - DAY - BUCKET]:   # a day and a bucket kept
                del buckets[old]
        cell[0] += 1
        cell[1] = max(cell[1], int(size or 0))
        index = _bin(ms)
        cell[2][index] = cell[2].get(index, 0) + 1

    def _window(self, buckets, since):
        count, largest, bins = 0, 0, {}
        for start, (n, big, counted) in buckets.items():
            if start + BUCKET <= since:
                continue
            count += n
            largest = max(largest, big)
            for index, k in counted.items():
                bins[index] = bins.get(index, 0) + k
        return {"count": count, "median_ms": _percentile(bins, count, 0.5), "p95_ms": _percentile(bins, count, 0.95),
                "largest_bytes": largest}

    def summary(self, now=None):
        """Every route with its last hour's and last day's numbers, slowest first (by the last day's 95th percentile)."""
        now = time.time() if now is None else now
        found = []
        for key, buckets in list(self.routes.items()):
            day = self._window(buckets, now - DAY)
            if not day["count"]:
                continue
            method, _, route = key.partition(" ")
            found.append({"method": method, "route": route, "hour": self._window(buckets, now - HOUR), "day": day})
        found.sort(key=lambda r: (-(r["day"]["p95_ms"] or 0), r["route"]))
        return found


class RouteTimes:
    """ASGI middleware: the time of every API request to its first byte (the first piece of its body; for an answer
    sent whole, its whole time) and its size as sent, filed in a RouteBook under the route's pattern. A request no
    route answered (a 404 of no route) is not filed: its address could carry anything. Neither is a method that isn't
    one of METHODS (a server takes any word as a method) nor a 405 (the router names the route it matched in part)."""

    def __init__(self, app, book):
        self.app = app
        self.book = book

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/"):
            return await self.app(scope, receive, send)
        began = time.perf_counter()
        first, size, status = None, 0, 0

        async def sending(message):
            nonlocal first, size, status
            if message["type"] == "http.response.start":
                status = message.get("status", 0)
            elif message["type"] == "http.response.body":
                if first is None:
                    first = time.perf_counter()
                size += len(message.get("body") or b"")
            await send(message)
        try:
            await self.app(scope, receive, sending)
        finally:
            route = getattr(scope.get("route"), "path", None)   # the pattern, set by the router: never the address
            method = scope.get("method", "GET")
            if isinstance(route, str) and route.startswith("/api/") and method in METHODS and status != 405:
                ended = first if first is not None else time.perf_counter()
                self.book.add("{} {}".format(method, route), (ended - began) * 1000, size)


# ------------------------------------------------------------ the queue, from the jobs rows

def _stats(values):
    values = [v for v in values if v is not None and v >= 0]
    return {"count": len(values), "median_s": _round(percentile(values, 0.5)), "p95_s": _round(percentile(values, 0.95))}


def _round(value):
    return None if value is None else round(value, 2)


def queue_rows(db, since):
    """The jobs asked for since `since`, with what the queue's numbers need (every user's: the caller is an admin)."""
    from .db import as_everyone
    with as_everyone():
        return db.all(
            "SELECT j.id, j.kind, j.workflow, j.status, j.created, j.started, j.finished, j.org_id, j.user_id, "
            "(SELECT MAX(g.created) FROM generations g WHERE g.job_id = j.id) AS filed "
            "FROM jobs j WHERE j.created >= ?", (since,))


def queue_times(rows, now=None):
    """{"24h": {kind: {"waited", "ran", "filed_to_finished"}}, "7d": ..., "behind_other_org": {...}} from the jobs
    rows (queue_rows). Each of waited (started - created), ran (finished - started, finished jobs) and
    filed_to_finished (the job's finished - its last item's filing; the rows hold no time the page saw it) has its
    count, median and 95th percentile in seconds."""
    now = time.time() if now is None else now
    found = {}
    for label, span in (("24h", DAY), ("7d", WEEK)):
        kinds = {}
        for r in rows:
            if r["created"] < now - span:
                continue
            kinds.setdefault(r["kind"] or "other", []).append(r)
        found[label] = {kind: {
            "waited": _stats([r["started"] - r["created"] for r in these if r["started"]]),
            "ran": _stats([r["finished"] - r["started"] for r in these if r["started"] and r["finished"] and r["status"] == "done"]),
            "filed_to_finished": _stats([r["finished"] - r["filed"] for r in these if r["filed"] and r["finished"] and r["status"] == "done"]),
        } for kind, these in sorted(kinds.items())}
    found["behind_other_org"] = behind_other_org(rows, now)
    return found


def behind_other_org(rows, now=None, most=OTHER_ORG_JOBS):
    """How often a models' job waited behind more than `most` jobs of one other organization on the same model: for
    each job (not an edit) asked for in the last 7 days, the jobs of the same model asked for before it that were still
    waiting when it was asked for, counted per organization (a job of no organization counts as its person's). A job
    counts when one other organization had more than `most` of them. Edits have a lane of their own and are left out.
    {"jobs": looked at, "behind": how many waited so, "share": behind / jobs, "most": the job behind the most, with
    how many}. Read only, from the rows: nothing about the order changes."""
    now = time.time() if now is None else now
    by_model = {}
    for r in rows:
        if r["created"] < now - WEEK or str(r["workflow"] or "").startswith("edit/"):
            continue
        by_model.setdefault(r["workflow"], []).append(r)
    looked, behind, worst = 0, 0, 0
    for jobs in by_model.values():
        # One walk in the order they were asked for: `waiting` counts, per organization, the jobs asked for before and
        # still waiting (a job leaves at its start; one never started counts only while it is still queued, a cancel
        # never), `leaving` holds when each leaves. Jobs asked for at the same moment are not ahead of each other.
        jobs.sort(key=lambda r: r["created"])
        waiting, leaving, i = {}, [], 0
        while i < len(jobs):
            at = jobs[i]["created"]
            group = []
            while i < len(jobs) and jobs[i]["created"] == at:
                group.append(jobs[i])
                i += 1
            while leaving and leaving[0][0] <= at:   # started at or before this moment: no longer waiting
                _, who = heapq.heappop(leaving)
                waiting[who] -= 1
            for job in group:
                looked += 1
                mine = _who(job)
                top = max((n for who, n in waiting.items() if who != mine), default=0)
                worst = max(worst, top)
                if top > most:
                    behind += 1
            for job in group:
                if job["started"] is not None:
                    leaves = job["started"]
                elif job["status"] == "queued":
                    leaves = math.inf
                else:
                    continue   # never started and no longer queued (a cancel): never ahead of anyone
                who = _who(job)
                waiting[who] = waiting.get(who, 0) + 1
                heapq.heappush(leaving, (leaves, who))
    return {"jobs": looked, "behind": behind, "share": round(behind / looked, 4) if looked else None,
            "more_than": most, "most_ahead": worst}


def _who(job):
    return ("org", job["org_id"]) if job["org_id"] else ("user", job["user_id"])


# SQL the master can run on a database to answer the same question (PostgreSQL), for the record.
BEHIND_OTHER_ORG_SQL = """
WITH j AS (
  SELECT id, workflow, created, started, status, COALESCE('o' || org_id::text, 'u' || user_id::text) AS who
  FROM jobs WHERE created >= EXTRACT(EPOCH FROM now()) - 7 * 86400 AND workflow NOT LIKE 'edit/%'
), ahead AS (
  SELECT b.id, a.who, COUNT(*) AS n FROM j b JOIN j a
    ON a.workflow = b.workflow AND a.created < b.created AND a.who <> b.who
   AND ((a.started IS NULL AND a.status = 'queued') OR a.started > b.created)
  GROUP BY b.id, a.who
)
SELECT (SELECT COUNT(*) FROM j) AS jobs,
       (SELECT COUNT(DISTINCT id) FROM ahead WHERE n > 5) AS behind,
       (SELECT COALESCE(MAX(n), 0) FROM ahead) AS most_ahead;
"""


# ------------------------------------------------------------ the browser's times

def size_group(value):
    """A canvas's size group by its items: up to 100, 500, 2,000, or more."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return ""
    return "100" if n <= 100 else "500" if n <= 500 else "2000" if n <= 2000 else "more"


def browser_times(rows):
    """From the client_errors vitals of TIMINGS (message "name" or "name@group"): per name and size group, count,
    median and 95th percentile in ms."""
    found = {}
    for r in rows:
        name, _, group = str(r["message"]).partition("@")
        if name in TIMINGS and r["value"] is not None:
            found.setdefault((name, group), []).append(r["value"])
    return [{"name": name, "group": group, "count": len(values),
             "median_ms": _round(percentile(values, 0.5)), "p95_ms": _round(percentile(values, 0.95))}
            for (name, group), values in sorted(found.items(), key=lambda kv: (TIMINGS.index(kv[0][0]), _group_order(kv[0][1])))]


def _group_order(group):
    return SIZE_GROUPS.index(group) if group in SIZE_GROUPS else -1
