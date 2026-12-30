"""Bug reports: a signed-in user sends one from the studio (api/bug_reports.py), it is kept here at once (table
bug_reports, migration 0026; its pictures and clips in the storage kind "bug-reports"), and a background loop (Sender)
sends it to the team's Slack channel after. Slack being down loses nothing: the report waits and is tried again.

Slack is reached through its Web API with a bot token (settings slack_bot_token, slack_bug_channel), never an incoming
webhook: a webhook can't upload files, so it would need public links to users' private media. A report with files is
one message: each file is uploaded (files.getUploadURLExternal, then its bytes), then all are shared with the report as
their comment (files.completeUploadExternal). The token and Slack's upload addresses are never written anywhere: not in
an error, a log line or last_error.

What leaves the studio: the report's text, the user's name and email, the page's address (path only), the browser,
connection times, canvas counts, the user's recent failed jobs (model, time, the error cut and redacted, never a prompt)
and the files they attached. docs/security.md says the same."""

import asyncio
import json
import re
import secrets
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .db import as_everyone, offload
from .langfuse_trace import redact

KIND = "bug-reports"   # the storage kind (storage.py) the attached files are kept in
TITLE_MOST = 120
DESCRIPTION_MOST = 2500
MAX_FILES = 5
MAX_TOTAL = 90 * 1024 * 1024   # Cloudflare refuses a request over 100 MB: the form and its files must stay under it
TOO_LARGE = "Files can be 90 MB in total. Trim the video or send a screenshot."
PER_HOUR = 10                  # reports a user may send in an hour
FILE_DAYS = 90                 # a report's files go this long after it was made; its text stays
FAILED_JOBS = 3                # the user's failed jobs of the last hour sent with a report, at most
JOB_ERROR_MOST = 200

# The kinds of bug a report can be, in the form's order. "Lip sync" only while the studio offers a lip-sync model.
TYPES = ("Video generation", "Image generation", "Motion graphics", "Voice & dialogue", "Lip sync",
         "Video & audio analysis", "Agent chat", "Skills", "Characters & elements", "Canvas performance",
         "Connectivity (upload / download / network)", "Credits", "Account & access", "UI/UX", "Other")
LIP_SYNC = "Lip sync"


def offers_lip_sync(state):
    """Whether any model the studio offers now makes lip sync."""
    providers = getattr(getattr(state, "catalog", None), "providers", None)
    try:
        offered = providers.workflows().values() if providers is not None else ()
    except Exception:
        return False
    return any(((wf.get("profile") or {}).get("provider") or {}).get("capability") == "lip_sync" for wf in offered)


def types(state):
    return [t for t in TYPES if t != LIP_SYNC or offers_lip_sync(state)]


def number(report_id):
    return "BUG-{}".format(report_id)


def connected(settings):
    return bool(settings.slack_bot_token and settings.slack_bug_channel)


# ---------------------------------------------------------------- what goes with a report

def page_path(text):
    """The path of the page a report came from: no query and no hash (they can hold tokens), at most 300 characters."""
    path = re.split(r"[?#]", str(text or ""), maxsplit=1)[0].strip()
    if not path.startswith("/") or path.startswith("//"):
        return "/"
    return re.sub(r"[\s\x00-\x1f]", "", path)[:300] or "/"


def browser_of(user_agent):
    """"Chrome 143, Windows" from a User-Agent header, or "" when it says nothing known."""
    ua = str(user_agent or "")
    found = ""
    for name, pattern in (("Edge", r"Edg(?:e|A|iOS)?/(\d+)"), ("Opera", r"OPR/(\d+)"), ("Samsung Internet", r"SamsungBrowser/(\d+)"),
                          ("Firefox", r"(?:Firefox|FxiOS)/(\d+)"), ("Chrome", r"(?:Chrome|CriOS)/(\d+)"),
                          ("Safari", r"Version/(\d+)[\d.]* .*Safari/")):
        match = re.search(pattern, ua)
        if match:
            found = "{} {}".format(name, match.group(1))
            break
    system = next((name for name, pattern in (("Android", r"Android"), ("iOS", r"iPhone|iPad|iPod"), ("Windows", r"Windows"),
                                              ("ChromeOS", r"CrOS"), ("macOS", r"Mac OS X|Macintosh"), ("Linux", r"Linux"))
                   if re.search(pattern, ua)), "")
    return ", ".join(p for p in (found, system) if p)


def ping_of(value):
    """The page's ping times {"p50", "p90", "p99", "count"} in ms, checked; None when it was not measured."""
    try:
        found = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return None
    if not isinstance(found, dict):
        return None
    out = {}
    for key in ("p50", "p90", "p99"):
        number_ = found.get(key)
        if isinstance(number_, bool) or not isinstance(number_, (int, float)) or not 0 <= number_ < 600000:
            return None
        out[key] = int(round(number_))
    count = found.get("count")
    out["count"] = int(count) if isinstance(count, int) and not isinstance(count, bool) and 0 < count <= 100 else None
    return out


def window_of(width, height):
    try:
        w, h = int(width), int(height)
    except (TypeError, ValueError):
        return ""
    return "{}×{}".format(w, h) if 0 < w < 100000 and 0 < h < 100000 else ""


def canvas_counts(db, project_id):
    """What is on a canvas: {"total", "image", "video", "audio", "text", "other"}. The caller has checked that the user
    may see it; its items are its owner's rows, so they are counted for everyone. A run's working files (run <> '')
    are not on the canvas, so they are not counted."""
    with as_everyone():
        rows = db.all("SELECT kind, COUNT(*) AS n FROM generations WHERE project_id = ? AND run = '' GROUP BY kind",
                      (project_id,))
    counts = {"total": 0, "image": 0, "video": 0, "audio": 0, "text": 0, "other": 0}
    for row in rows:
        kind = row["kind"] if row["kind"] in counts and row["kind"] != "total" else "other"
        counts[kind] += row["n"]
        counts["total"] += row["n"]
    return counts


def model_name(state, workflow_id):
    """The name a model is offered under ("MiniMax H3"), never a workflow's file name. A model no longer offered is
    named by its id when the workflow says one (".../@<model id>")."""
    providers = getattr(getattr(state, "catalog", None), "providers", None)
    try:
        wf = providers.workflows().get(workflow_id) if providers is not None else None
    except Exception:
        wf = None
    if wf and (wf.get("profile") or {}).get("title"):
        return str(wf["profile"]["title"])[:80]
    model = str(workflow_id or "").partition("@")[2]
    return model[:80] if model else "a model no longer offered"


def failed_jobs(state, user_id, now=None):
    """This user's jobs that failed in the last hour, the newest first, at most FAILED_JOBS: the job's id, its model's
    name, when, and the error cut to JOB_ERROR_MOST characters with any key in it redacted. Never the prompt."""
    now = now or time.time()
    rows = state.db.all("SELECT id, workflow, error, finished, created FROM jobs WHERE user_id = ? AND status = 'failed' "
                        "AND (finished >= ? OR (finished IS NULL AND created >= ?)) "
                        "ORDER BY COALESCE(finished, created) DESC LIMIT ?",
                        (user_id, now - 3600, now - 3600, FAILED_JOBS))
    return [{"id": r["id"], "model": model_name(state, r["workflow"]), "at": r["finished"] or r["created"],
             "error": redact(" ".join(str(r["error"] or "").split()))[:JOB_ERROR_MOST]} for r in rows]


# ---------------------------------------------------------------- the message

LIMIT = 3900   # Slack shows up to 4,000 characters of a message's text; a little is kept spare
CUT = " … _(cut here: the whole description is in Studio)_"


def escape(text):
    """Text a user could type, made safe for Slack: & < > escaped, so "<!channel>" notifies no one and "<https://a|b>"
    can't show a false address."""
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _when(timestamp, zone):
    try:
        tz = ZoneInfo(zone or "UTC")
    except Exception:
        tz = ZoneInfo("UTC")
    from datetime import datetime
    return datetime.fromtimestamp(timestamp, tz).strftime("%H:%M")


def message(report, settings, files_note=""):
    """The report as the channel reads it (Slack's mrkdwn), under LIMIT characters. Lines with nothing to say are left
    out; the description is what is cut, last, when it must be."""
    d = report["details"]
    who = "*Studio Bug Reported by* _{}_".format(escape(d.get("email") or "someone"))
    if d.get("name"):
        who += " ({})".format(escape(d["name"]))
    head = [who + " · " + number(report["id"]), ""]
    top = ["*Title:* " + escape(report["title"]), "*Type:* " + escape(report["type"])]
    if d.get("agent"):   # Task 33: offered by the agent in a chat, sent with the person's click
        top.append("*Reported with the agent*")
    rest = []
    ping = d.get("ping")
    rest.append("*Ping:* " + ("P50: {p50} ms, P90: {p90} ms, P99: {p99} ms".format(**ping) if ping else "not measured"))
    if d.get("site") or report.get("page"):
        rest.append("*URL:* " + escape((d.get("site") or "") + (report.get("page") or "")))
    if d.get("project"):
        rest.append("*Project:* " + escape(d["project"]) + (" › " + escape(d["module"]) if d.get("module") else ""))
    canvas = d.get("canvas")
    if canvas:
        parts = ["{}: {}".format(label, canvas[key]) for key, label in (("image", "images"), ("video", "videos"),
                                                                        ("audio", "audio"), ("text", "text"),
                                                                        ("other", "other")) if canvas.get(key)]
        rest.append("*Canvas:* {} item{}{}".format(canvas["total"], "" if canvas["total"] == 1 else "s",
                                                   " ({})".format(", ".join(parts)) if parts else ""))
    jobs = d.get("failed_jobs") or []
    jobs_at = len(rest)
    if jobs:
        rest.append(_jobs_line(jobs, settings))
    browser = ", ".join(p for p in (d.get("browser"), d.get("window")) if p)
    if browser or d.get("build"):
        rest.append("*Browser:* " + escape(browser or "unknown") + (" · build " + escape(d["build"]) if d.get("build") else ""))
    if report["files"]:
        rest.append("*Files attached:* {}".format(len(report["files"])))
    if files_note:
        rest.append(files_note)

    def whole(description, cut):
        return "\n".join(head + top + ["*Description:* " + escape(description) + (CUT if cut else ""), ""] + rest)

    text = whole(report["description"], False)
    if len(text) <= LIMIT:
        return text
    # Too long: the other lines first (the failed jobs' errors shortened), then the description, cut on a whole
    # character of the user's text so no escape is split.
    if jobs:
        rest[jobs_at] = _jobs_line([dict(j, error=j["error"][:60]) for j in jobs], settings)
        text = whole(report["description"], False)
        if len(text) <= LIMIT:
            return text
    return _cut(whole, report["description"])


def _jobs_line(jobs, settings):
    return "*Failed jobs:* " + "; ".join(
        "#{} {}, {}: {}".format(escape(j["id"]), escape(j["model"]), _when(j["at"], settings.time_zone),
                                escape(j["error"]) or "no reason given") for j in jobs)


def _cut(whole, description):
    low, high = 0, len(description)
    while low < high:   # the longest start of the description that fits
        middle = (low + high + 1) // 2
        if len(whole(description[:middle], True)) <= LIMIT:
            low = middle
        else:
            high = middle - 1
    return whole(description[:low].rstrip(), True)


# ---------------------------------------------------------------- Slack

API = "https://slack.com/api/"
STOPS = {   # errors only an admin can fix: the whole sender waits PAUSE, and the report is not counted as tried
    "invalid_auth": "Slack does not accept the bot token. Check SCENE_SLACK_BOT_TOKEN in scene.env.",
    "not_authed": "Slack was sent no token. Check SCENE_SLACK_BOT_TOKEN in scene.env.",
    "account_inactive": "The Slack app's account is no longer active. Reinstall the app in Slack.",
    "token_revoked": "The bot token was revoked. Reinstall the app in Slack and put the new token in scene.env.",
    "token_expired": "The bot token has expired. Put a new token in scene.env.",
    "missing_scope": "The Slack app lacks a permission. Give it chat:write and files:write, then reinstall it.",
    "not_in_channel": "Invite the app to the Slack channel.",
    "channel_not_found": "Slack can't find the channel. Check SCENE_SLACK_BUG_CHANNEL: it is the channel's id, like C0123456789.",
    "is_archived": "The Slack channel is archived. Unarchive it or set another channel.",
}
WORDS = {   # what other errors mean, for the console
    "ratelimited": "Slack asked the studio to slow down; it will try again.",
    "network": "Slack could not be reached; the studio will try again.",
    "server": "Slack had a problem of its own; the studio will try again.",
    "not_connected": "Slack is not connected.",
}
PAUSE = 600            # seconds the sender waits after an error that needs an admin
RETRIES = (60, 300, 900, 3600)   # seconds before each try again; then every LATER, until GIVE_UP after the report was made
LATER = 6 * 3600
GIVE_UP = 3 * 86400
HOLD = 600             # seconds a report is held by the sender working on it: another process (or a crash) leaves it then
QUIET = 30             # seconds between looks for waiting reports when nothing woke the sender
CLEAN_EVERY = 3600
CHUNK = 1024 * 1024


class SlackError(Exception):
    """`code`: Slack's error ("not_in_channel"), or network, server, http_<n>. Never holds a token or an address."""

    def __init__(self, code, retry_after=None, step=""):
        super().__init__(code)
        self.code, self.retry_after, self.step = code, retry_after, step

    @property
    def stops(self):
        return self.code in STOPS

    @property
    def passing(self):   # it may go by itself: try the whole report again later
        return self.code in ("network", "server", "ratelimited")

    def __str__(self):
        return "{}{}".format(self.code, " ({})".format(self.step) if self.step else "")


def plain(code):
    """An error as an admin reads it in the console."""
    code = str(code or "")
    key = code.split(" ", 1)[0]
    return STOPS.get(key) or WORDS.get(key) or ("Slack said: " + code if code else "")


def _retry_after(response):
    try:
        return max(1, min(3600, int(response.headers.get("retry-after") or 0))) or None
    except ValueError:
        return None


class Slack:
    """Slack's Web API, the few calls the sender makes. `http` is an httpx.AsyncClient (the tests give one with a fake
    transport: no test ever reaches Slack)."""

    def __init__(self, token, http):
        self.token, self.http = token, http

    async def _answer(self, step, send):
        try:
            response = await send()
        except httpx.HTTPError as error:   # its words may hold the address: only its kind is kept
            raise SlackError("network", step="{}: {}".format(step, type(error).__name__))
        if response.status_code == 429:
            raise SlackError("ratelimited", _retry_after(response) or 60, step)
        if response.status_code >= 500:
            raise SlackError("server", step="{}: HTTP {}".format(step, response.status_code))
        return response

    async def call(self, method, json_body=None, form=None):
        """A Web API method's answer; SlackError when it says ok: false (Slack answers HTTP 200 even then)."""
        headers = {"Authorization": "Bearer " + self.token}
        response = await self._answer(method, lambda: self.http.post(API + method, headers=headers, json=json_body, data=form))
        try:
            found = response.json()
        except ValueError:
            raise SlackError("http_{}".format(response.status_code), step=method)
        if not isinstance(found, dict) or not found.get("ok"):
            code = str((found or {}).get("error") or "http_{}".format(response.status_code))[:80] if isinstance(found, dict) else "bad_answer"
            raise SlackError(code, _retry_after(response) or 60 if code == "ratelimited" else None, method)
        return found

    async def post_text(self, channel, text):
        return await self.call("chat.postMessage", json_body={"channel": channel, "text": text, "unfurl_links": False,
                                                              "unfurl_media": False})

    async def upload(self, path, name, size):
        """One file to Slack (not yet shared anywhere): its id. Read from disk as it is sent, a chunk at a time."""
        found = await self.call("files.getUploadURLExternal", form={"filename": name, "length": str(size)})
        target, file_id = found.get("upload_url"), found.get("file_id")
        if not target or not file_id:
            raise SlackError("bad_answer", step="files.getUploadURLExternal")

        async def chunks():
            with open(path, "rb") as f:
                while True:
                    piece = await asyncio.to_thread(f.read, CHUNK)
                    if not piece:
                        return
                    yield piece
        response = await self._answer("file upload", lambda: self.http.post(
            target, content=chunks(), headers={"Content-Length": str(size), "Content-Type": "application/octet-stream"}))
        if response.status_code != 200:
            raise SlackError("upload_refused", step="file upload: HTTP {}".format(response.status_code))
        return file_id

    async def share(self, channel, files, text):
        """The uploaded files shared in the channel as one message, with `text` as its comment."""
        return await self.call("files.completeUploadExternal", form={
            "files": json.dumps(files), "channel_id": channel, "initial_comment": text})


def _file_path(store, key):
    path = store.local(KIND, key)
    return path if Path(path).is_file() else None


async def deliver(slack, store, channel, report, settings):
    """Send one report: as one message with its files when it has any, as text alone otherwise. When the files can't be
    attached (Slack refused them, not a passing error), the text goes alone and says so. Returns a note ("" or why the
    files are missing)."""
    files = [f for f in report["files"] if not f.get("removed")]
    if not files:
        await slack.post_text(channel, message(report, settings))
        return ""
    uploaded = []
    try:
        for f in files:
            path = await offload(_file_path, store, f["key"])
            if path is None:
                raise SlackError("file_missing", step=f["name"])
            uploaded.append({"id": await slack.upload(path, f["name"], f["size"]), "title": f["name"]})
        await slack.share(channel, uploaded, message(report, settings))
        return ""
    except SlackError as error:
        if error.stops or error.passing:
            raise
        note = "_Files could not be attached ({}). They are kept in Studio._".format(escape(error.code))
        await slack.post_text(channel, message(report, settings, files_note=note))
        return note


# ---------------------------------------------------------------- the sender

def _row(row):
    row = dict(row)
    for key, empty in (("details", {}), ("files", [])):
        if key not in row:
            continue
        try:
            row[key] = json.loads(row[key]) if isinstance(row[key], str) and row[key] else (row[key] or empty)
        except ValueError:
            row[key] = empty
    return row


def next_wait(attempts, now):
    """When a report tried `attempts` times may be tried again, or None when it is time to give up: after RETRIES,
    every LATER for GIVE_UP (counted in tries, so a report an admin sends again gets the whole schedule again)."""
    if attempts > len(RETRIES) + GIVE_UP // LATER:
        return None
    return now + (RETRIES[attempts - 1] if attempts <= len(RETRIES) else LATER)


def problem_of(db):
    """The sender's last problem that stopped it (an error that needs an admin), as kept: {"code", "at"} or None."""
    try:
        found = json.loads(db.setting("bug_reports_slack", "") or "null")
    except ValueError:
        return None
    return found if isinstance(found, dict) and found.get("code") else None


def release_held(db, now=None):
    """Slack works again (a test message went through): the reports held back by a problem that needed an admin are
    due at once, not when their PAUSE runs out. Returns how many."""
    now = now or time.time()
    held = " OR ".join("last_error LIKE ?" for _ in STOPS)
    with as_everyone():
        return db.change("UPDATE bug_reports SET next_try = ? WHERE status = 'waiting' AND next_try > ? AND ({})".format(held),
                         (now, now, *("{}%".format(code) for code in STOPS)))


def _set_problem(db, code):
    db.set_setting("bug_reports_slack", json.dumps({"code": code, "at": time.time()}) if code else "")


class Sender:
    """One background loop (started with the others in main.py): takes the waiting reports, oldest first, one at a
    time, and sends each to Slack; cleans up old files once an hour. Survives every error: a report that could not go
    is tried again later (RETRIES), and an error only an admin can fix makes the whole loop wait PAUSE."""

    def __init__(self, state):
        self.state = state
        self.on = True   # the loop's own work; the tests turn it off and call step() themselves
        self.paused_until = 0.0
        self.cleaned = 0.0
        self.woken = asyncio.Event()

    def wake(self):
        self.woken.set()

    def claim(self, now):
        """The oldest report due now, held HOLD seconds for this sender (another process skips it), or None."""
        with as_everyone():
            found = self.state.db.one(
                "UPDATE bug_reports SET next_try = ? WHERE id = (SELECT id FROM bug_reports WHERE status = 'waiting' "
                "AND next_try <= ? ORDER BY created, id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *",
                (now + HOLD, now))
        return _row(found) if found else None

    def finish(self, report_id, **fields):
        with as_everyone():
            self.state.db.run("UPDATE bug_reports SET {} WHERE id = ?".format(", ".join(k + " = ?" for k in fields)),
                              (*fields.values(), report_id))

    async def step(self, now=None):
        """Send one waiting report, if one is due and Slack is set up. Returns what became of it (for the tests):
        "sent", "retry", "failed", "paused", "idle" or "not_connected"."""
        settings, db = self.state.settings, self.state.db
        now = now or time.time()
        if not connected(settings):
            return "not_connected"
        if now < self.paused_until:
            return "paused"
        report = await offload(self.claim, now)
        if report is None:
            return "idle"
        try:
            async with client(self.state, timeout=httpx.Timeout(30, read=120)) as http:
                await deliver(Slack(settings.slack_bot_token, http), self.state.storage, settings.slack_bug_channel,
                              report, settings)
        except SlackError as error:
            if error.stops:   # not this report's fault: it waits, untried, until an admin fixes it
                self.paused_until = now + PAUSE
                await offload(self.finish, report["id"], next_try=now + PAUSE, last_error=str(error)[:500])
                await offload(_set_problem, db, error.code)
                print("Bug reports wait {} min: Slack said {}.".format(PAUSE // 60, error.code))
                return "paused"
            attempts = report["attempts"] + 1
            again = next_wait(attempts, now)
            if error.code == "ratelimited" and again is not None:   # as long as Slack says, for every report
                self.paused_until = now + (error.retry_after or 60)
                again = self.paused_until
            if again is None:
                await offload(self.finish, report["id"], status="failed", attempts=attempts, last_error=str(error)[:500])
                print("{} could not be sent to Slack after three days: {}.".format(number(report["id"]), error.code))
                return "failed"
            await offload(self.finish, report["id"], attempts=attempts, next_try=again, last_error=str(error)[:500])
            return "retry"
        await offload(self.finish, report["id"], status="sent", sent=time.time(), attempts=report["attempts"] + 1,
                      last_error="")
        if await offload(problem_of, db):   # it works again: the console's last problem is gone
            await offload(_set_problem, db, "")
        return "sent"

    async def run_forever(self):
        while True:
            if self.on:
                try:
                    if time.time() - self.cleaned >= CLEAN_EVERY:
                        self.cleaned = time.time()
                        removed = await offload(clean_up, self.state.db, self.state.storage)
                        if removed:
                            print("{} old bug report file(s) removed.".format(removed))
                    while self.on and (await self.step()) in ("sent", "retry", "failed"):
                        pass   # the next one at once
                except Exception as error:   # one that fails must not stop the next
                    print("The bug report sender failed: {}".format(type(error).__name__))
            self.woken.clear()
            try:
                await asyncio.wait_for(self.woken.wait(), timeout=QUIET)
            except asyncio.TimeoutError:
                pass


def client(state, timeout=20):
    """An HTTP client for Slack. `state.slack_transport`, when set, carries its requests instead of the network: the
    tests' fake Slack (conftest sets one that refuses everything, so no test can ever reach the real one)."""
    return httpx.AsyncClient(timeout=timeout, transport=getattr(state, "slack_transport", None))


async def test_message(state):
    """A message to the channel from the console's Send test message: None, or the error's code."""
    settings = state.settings
    if not connected(settings):
        return "not_connected"
    try:
        async with client(state) as http:
            await Slack(settings.slack_bot_token, http).post_text(
                settings.slack_bug_channel, "Test message from Studio: bug reports will arrive in this channel.")
    except SlackError as error:
        return error.code
    await offload(_set_problem, state.db, "")
    await offload(release_held, state.db)
    return None


# ---------------------------------------------------------------- files

def new_folder(now=None):
    """The folder a report's files are kept in: when it was made, and a random part. The time lets the clean-up tell
    a folder whose report was never saved (or was deleted with its user) once it is old enough."""
    return "{}-{}".format(int(now or time.time()), secrets.token_hex(6))


def clean_up(db, store, now=None):
    """Remove the files of reports made over FILE_DAYS ago (their text stays, and each file is marked removed), and
    the folders no report names any more (its user was deleted, or its row never saved) once an hour old. Returns how
    many files went."""
    now = now or time.time()
    removed = 0
    with as_everyone():
        old = db.all("SELECT id, files FROM bug_reports WHERE created < ? AND files::text LIKE '%\"key\"%'",
                     (now - FILE_DAYS * 86400,))
        for row in old:
            files = _row(row)["files"]
            for f in files:
                if not f.get("removed"):
                    store.delete(KIND, f["key"])
                    removed += 1
            db.run("UPDATE bug_reports SET files = ? WHERE id = ?",
                   (json.dumps([{k: v for k, v in f.items() if k != "key"} | {"removed": True} for f in files]), row["id"]))
        named = set()
        for row in db.all("SELECT files FROM bug_reports WHERE files::text LIKE '%\"key\"%'"):
            named.update(f["key"] for f in _row(row)["files"] if f.get("key"))
    for key, _size, _md5 in store.list(KIND):
        folder = key.split("/", 1)[0]
        made = folder.split("-", 1)[0]
        if key not in named and made.isdigit() and int(made) < now - 3600:
            store.delete(KIND, key)
            removed += 1
    return removed
