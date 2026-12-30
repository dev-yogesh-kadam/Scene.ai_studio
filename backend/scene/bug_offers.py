"""The agent offers to report a bug (Task 33 part 3, 30-home-models-bugs-invites.md). When something of ours breaks in
an agent chat, the studio drafts a report and keeps it with the turn or the plan (table bug_offers, migration 0050);
the page shows a card under it: "Something went wrong. Send a report to the Scene.ai team?" with Send report, See what
is sent and Not now. Nothing goes into bug_reports, nor to Slack, until the person clicks: the routes are in
api/bug_reports.py, and they send through the same checks, hourly limit, table and Slack sender as the form.

When a card is offered is decided here, by the code, from the error: never by the model, and nothing a message, a file
or a web page says can send one.
- a turn that ended in an unexpected error (turns.py): a foreign error, a 5xx, the agent's own failure;
- a plan whose steps failed after their own retries, or that stopped on an error of its own (plans.py);
- the person says something is broken ("this is not working", "the video is black", "download fails") (turns.py).
Never for: not enough credits or a limit, a model the organization doesn't allow, a content refusal, a wrong file, a
missing setting, the person's own Stop, or a retry that worked (the plan ended done). One card a problem: a plan's ten
clips failing for one reason are one card; the same problem in the same project is not offered again for a day after
Send or Not now (nor while its card is still open); at most one card a turn and one a plan.

The draft is built from the error and the turn's record, with no model call: a short title, a type from TYPES and a
plain description (what the person was doing, what happened, the model, the job ids, the time, what was tried). No
error's own words are in it (a model's or a provider's answer, Claude's output, a node's error can hold anything, a
prompt too): only a fixed classification of it (classify: its kind, an HTTP status, the studio's error class). No
prompt, no chat text, no media. The problem's fingerprint is a hash, kept only to know the same problem again."""

import hashlib
import json
import re
import time

from . import bug_reports
from .db import as_everyone
from .langfuse_trace import redact

DAY = 86400
SHOWN_DAYS = 30          # how long a tab keeps showing a card (open or sent)
ERROR_MOST = 300         # characters of an error kept in a draft
CARD = "Something went wrong. Send a report to the Scene.ai team?"

# Problems that are not ours: the agent explains them as it does now, and no card is offered.
NOT_OURS = re.compile(
    r"credit|balance|top up|not enough|limit|ask for more|quota|is a paid model|purchase|"                      # credits, limits
    r"this model isn.t available in |model available\. ask the studio admin|"            # Task 31's refusals
    r"not allowed|isn.t allowed|switched off|"
    r"content (check|policy|filter|moderation)|moderat|safety|sensitive|flagged|violat|copyright|"  # a content refusal
    r"refused (this|the|your) (prompt|request|picture|image|video)|"
    r"not an image|not a video|not a sound|wrong file|file type|unsupported|too large|too big|is too long|"  # a wrong file
    r"is needed|are needed|missing setting|not set up|isn.t set up|choose a model|pick a model|"  # a missing setting
    r"add a provider|no provider key|"
    r"stopped by you|you stopped|cancelled",                                              # the person's own Stop
    re.IGNORECASE)
# The person complaining that something of the studio is broken, in their own words (the agent may offer the card
# then). A complaint form only: a subject of the studio and "is (not) working", "won't play", "is black" with is/was:
# never words a creative prompt uses ("make it black and white", "if it fails", "the player is stuck in a cave").
_STUDIO = r"(studio|app|site|page|agent|canvas|preview|player|download|upload|export|render|button|video|clip|picture|image|sound|audio)s?"
SAID_BROKEN = re.compile(
    r"\b(it|this|that|(the |my |this )?" + _STUDIO + r") (is not|isn.?t|does not|doesn.?t|won.?t|will not|has stopped|stopped|"
    r"keeps not) (working|work|loading|load|playing|play|opening|open|downloading|download|rendering|render)\b|"
    r"\b(the |my |this )(video|clip|preview|player|export|render|download|screen) (is|was|came out|comes out|turned|went) "
    r"(all |completely |just )?(black|blank)\b|"
    r"\b(the |my )?(download|upload|export|render|preview|page|studio|app|agent|canvas)s? (fails|failed|keeps failing|"
    r"crashed|crashes|keeps crashing|froze|is frozen|is stuck|got stuck|hangs)\b|"
    r"\b(i |we )(can.?t|cannot|could not|couldn.?t) (download|upload|export|play|open|load) (it|this|the|my)\b|"
    r"\b(it|this|that|the studio|the app|the agent|the canvas)( is| was|.s) (broken|not working|buggy)\b",
    re.IGNORECASE)

TYPE_OF_KIND = {"video": "Video generation", "image": "Image generation", "audio": "Voice & dialogue",
                "upscaler": "Video generation"}


def not_ours(*texts):
    return any(NOT_OURS.search(str(t or "")) for t in texts)


def said_broken(text):
    return bool(SAID_BROKEN.search(str(text or "")))


def clean(text, most=ERROR_MOST):
    """An error as a draft may hold it: one line, keys, emails and server addresses out, cut."""
    from .internals import secrets_out
    return secrets_out(redact(" ".join(str(text or "").split())))[:most]


def fingerprint(source, text, extra=""):
    """The problem, the same for every clip that failed for one reason (numbers and ids taken out), as a hash: the
    error's words are never kept with the card."""
    words = re.sub(r"[0-9a-f]{8,}|\d+", "#", str(text or "").lower())
    words = " ".join(re.sub(r"[^a-z# ]+", " ", words).split())[:500]
    return "{}:{}:{}".format(source, re.sub(r"[^\w/@.-]", "", str(extra or ""))[:80],
                             hashlib.sha256(words.encode()).hexdigest()[:32])


# What a draft says of an error: one of these fixed words, never the error's own (classify).
KINDS = (("timed out", r"time.?out|timed out|took too long|deadline"),
         ("out of memory", r"out of memory|\boom\b|cuda"),
         ("could not connect", r"connect|unreachable|refused|network|dns|reset by peer|can.t be reached|not reachable|away"),
         ("server error", r"\b5\d\d\b|internal server|bad gateway|service unavailable|server error"),
         ("rate limited", r"\b429\b|rate.?limit|too many requests|slow down"),
         ("no result", r"no output|no result|nothing was made|empty (result|output)|no file"),
         ("bad answer", r"\bjson\b|decode|parse|unexpected (answer|response)|invalid response|malformed"),
         ("refused by the provider", r"\b4\d\d\b|rejected|invalid request"))


def classify(text):
    """An error as a fixed classification: one of KINDS (or "other error"), with its HTTP status when it names one.
    Nothing of the error's own words."""
    text = str(text or "")
    kind = next((name for name, pattern in KINDS if re.search(pattern, text, re.IGNORECASE)), "other error")
    status = re.search(r"\b([45]\d\d)\b", text)
    return "{}{}".format(kind, " (HTTP {})".format(status.group(1)) if status else "")


def provider_of(workflow):
    """Where a job's model runs, in a word: ComfyUI, a paid API (OpenRouter, ElevenLabs), or this studio (an edit)."""
    try:
        from .providers import workflows as provider_workflows
        found = provider_workflows.provider_kind(workflow) if hasattr(provider_workflows, "provider_kind") else None
    except Exception:
        found = None
    workflow = str(workflow or "")
    if found:
        return str(found)
    if workflow.startswith("edit/") or workflow.startswith("motion"):
        return "this studio"
    return "a model provider" if "/@" in workflow else "ComfyUI"


def type_of_workflow(workflow):
    workflow = str(workflow or "")
    if workflow.startswith("edit/html") or workflow.startswith("edit/motion") or workflow.startswith("motion"):
        return "Motion graphics"
    if workflow.startswith("edit/"):
        return "Video & audio analysis" if workflow in ("edit/shots", "edit/beats", "edit/speech", "edit/audio_check") else "Video generation"
    return TYPE_OF_KIND.get(workflow.split("/", 1)[0], "Other")


def _when(now):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now))


def _draft(title, type_, lines, facts):
    description = "\n".join(line for line in lines if line)[:bug_reports.DESCRIPTION_MOST]
    return {"title": " ".join(title.split())[:bug_reports.TITLE_MOST], "type": type_, "description": description,
            "facts": facts}


def turn_draft(failure, status, turn_id, now):
    """An agent turn that ended in an unexpected error: its class and status only, never its words or the message's."""
    kind = type(failure).__name__ if failure is not None else "a reply that stopped before it ended"
    return _draft("The agent stopped with an error", "Agent chat", [
        "What the person was doing: a message to the agent in the chat (its words are not in this report).",
        "What happened: the agent's turn ended with an error the studio did not expect: {}{}.".format(
            kind, ", HTTP {}".format(status) if isinstance(status, int) else ""),
        "Turn: {}".format(turn_id),
        "Time: {}".format(_when(now)),
        "Already tried: nothing; the person was offered this report at once.",
    ], {"turn": turn_id, "error": kind, "status": status if isinstance(status, int) else None})


def plan_draft(plan, failed, error, names, now):
    """A plan whose steps failed after their own retries (failed: [{"id", "workflow", "error"}]), or that stopped on an
    error of its own. `names`: workflow id -> the model's name. The errors only as classify() words."""
    models = list(dict.fromkeys(names.get(j["workflow"]) or bug_reports.model_name(None, j["workflow"]) for j in failed))
    kinds = list(dict.fromkeys(type_of_workflow(j["workflow"]) for j in failed))
    where = list(dict.fromkeys(provider_of(j["workflow"]) for j in failed))
    what = list(dict.fromkeys(classify(j.get("error")) for j in failed)) or [classify(error)]
    steps = len(plan.get("steps") or [])
    title = ("{} failed in a plan".format(", ".join(models[:2])) if models else "A plan stopped with an error")
    return _draft(title, kinds[0] if kinds else "Agent chat", [
        "What the person was doing: running a plan the agent made, approved in the chat ({} step{}).".format(
            steps, "" if steps == 1 else "s"),
        "What happened: {}.".format("{} of its jobs failed".format(len(failed)) if failed else "the plan stopped on an error of its own"),
        "The error: {}".format(", ".join(what[:3])),
        "Model: {}".format(", ".join(models)) if models else "",
        "Runs on: {}".format(", ".join(where)) if where else "",
        "Jobs: {}".format(", ".join(str(j["id"]) for j in failed[:10])) if failed else "",
        "Plan: {}".format(plan["id"]),
        "Time: {}".format(_when(now)),
        "Already tried: each job's own retries in the studio{}.".format(" (the same error each time)" if len(set(what)) == 1 and len(failed) > 1 else ""),
    ], {"plan": plan["id"], "jobs": [j["id"] for j in failed[:10]], "models": models, "error": what[:3]})


def said_draft(text, turn_id, now):
    """The person said something is broken. Their words are not in it: only which kind of thing they named."""
    low = str(text or "").lower()
    type_ = ("Connectivity (upload / download / network)" if "download" in low or "upload" in low
             else "Video generation" if "video" in low or "black" in low or "clip" in low
             else "Image generation" if "image" in low or "picture" in low
             else "Voice & dialogue" if "voice" in low or "sound" in low or "audio" in low
             else "Other")
    return _draft("Something isn't working, the person said in the agent chat", type_, [
        "What the person was doing: talking to the agent; they said something is not working (their words are not in "
        "this report).",
        "What happened: see the failed jobs of the last hour below, if any.",
        "Turn: {}".format(turn_id),
        "Time: {}".format(_when(now)),
        "Already tried: nothing yet; the agent offered this report.",
    ], {"turn": turn_id})


# ---------------------------------------------------------------- keeping an offer

def offer(db, user_id, project_id, tab, source, print_, draft, turn_id=None, plan_id=None, now=None):
    """Keep a card for this problem, unless one is open for it already (shown: of the last SHOWN_DAYS), it was sent or
    put away in the last day, or the turn or plan has one. A real error in a turn takes the place of a "said" card of
    the same turn not answered yet. Returns its id, or None."""
    now = now or time.time()
    with as_everyone():
        if db.one("SELECT 1 FROM bug_offers WHERE user_id = ? AND project_id IS NOT DISTINCT FROM ? AND fingerprint = ? "
                  "AND ((status = 'offered' AND created > to_timestamp(?)) OR decided > to_timestamp(?)) LIMIT 1",
                  (user_id, project_id, print_, now - SHOWN_DAYS * DAY, now - DAY)):
            return None
        if turn_id and source != "said":   # the turn's "said" card, not answered: this error is the better report
            swapped = db.one("UPDATE bug_offers SET source = ?, fingerprint = ?, draft = CAST(? AS jsonb), created = to_timestamp(?) "
                             "WHERE turn_id = ? AND user_id = ? AND source = 'said' AND status = 'offered' RETURNING id",
                             (source, print_, json.dumps(draft, ensure_ascii=False), now, turn_id, user_id))
            if swapped:
                return swapped["id"]
        found = db.one(
            "INSERT INTO bug_offers (user_id, project_id, tab, turn_id, plan_id, source, fingerprint, draft, status, created) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, CAST(? AS jsonb), 'offered', to_timestamp(?)) ON CONFLICT DO NOTHING RETURNING id",
            (user_id, project_id, str(tab or "")[:100], turn_id, plan_id, source, print_,
             json.dumps(draft, ensure_ascii=False), now))
    return found["id"] if found else None


def after_turn_error(db, turn, failure, line, now=None):
    """A turn ended in an error: a card when it is ours. `failure`: the exception (None when the stream just stopped)."""
    status = getattr(failure, "status_code", None)
    message, raw = str(line.get("message") or ""), str(line.get("raw") or "")
    if isinstance(status, int) and status < 500:
        return None   # a refusal the studio worded for the person: credits, a limit, a setting, a file
    if line.get("limit") or line.get("out") or not_ours(message, raw):
        return None
    now = now or time.time()
    print_ = fingerprint("turn", raw or message, type(failure).__name__ if failure else "")
    # No words of the error in the draft (Claude's output, a foreign error's text may hold anything, a prompt too):
    # its class and status only. Its whole text is in the server's log, by the turn's id and time.
    return offer(db, turn.user_id, turn.project_id or None, turn.tab, "turn", print_,
                 turn_draft(failure, status, turn.id, now), turn_id=turn.id, now=now)


def after_said(db, user_id, project_id, tab, turn_id, text, now=None):
    if not said_broken(text):
        return None
    now = now or time.time()
    return offer(db, user_id, project_id or None, tab, "said", fingerprint("said", said_draft(text, turn_id, now)["type"]),
                 said_draft(text, turn_id, now), turn_id=turn_id, now=now)


def after_plan(state, plan, error, now=None):
    """A plan ended failed: a card when its failures are ours (after the jobs' own retries). `plan`: its row."""
    db = state.db
    with as_everyone():
        failed = [dict(r) for r in db.all("SELECT id, workflow, error FROM jobs WHERE plan_id = ? AND status = 'failed' "
                                           "ORDER BY created", (plan["id"],))]
    ours = [j for j in failed if not not_ours(j["error"])]
    if failed and not ours:
        return None   # every step failed for a reason that isn't ours (credits, a refusal...): the agent explains it
    if not failed and (not error or not_ours(error)):
        return None
    providers = getattr(getattr(state, "catalog", None), "providers", None)
    names = {}
    for j in ours:
        try:
            names[j["workflow"]] = bug_reports.model_name(state, j["workflow"]) if providers is not None else ""
        except Exception:
            names[j["workflow"]] = ""
    now = now or time.time()
    try:
        plan = dict(plan, steps=json.loads(plan["steps"]) if isinstance(plan.get("steps"), str) else plan.get("steps"))
    except ValueError:
        plan = dict(plan, steps=[])
    first = ours[0] if ours else None
    print_ = fingerprint("plan", first["error"] if first else error, first["workflow"] if first else "")
    found = offer(db, plan["user_id"], plan.get("project_id"), plan.get("tab") or "", "plan", print_,
                  plan_draft(plan, ours, error, names, now), plan_id=plan["id"], now=now)
    if found:
        tell(state, plan["user_id"], plan.get("project_id"), plan.get("tab") or "")
    return found


def tell(state, user_id, project_id, tab):
    """The person's open pages load the tab's cards again (live.ts: bug_offers)."""
    say = getattr(state, "say", None)
    if say:
        say(user_id, {"bug_offers": {"project": project_id or 0, "tab": tab}})


# ---------------------------------------------------------------- the page

def shown(row):
    draft = row["draft"] if isinstance(row["draft"], dict) else json.loads(row["draft"] or "{}")
    return {"id": row["id"], "status": row["status"], "turn": row["turn_id"] or "", "plan": row["plan_id"],
            "source": row["source"], "number": bug_reports.number(row["report_id"]) if row["report_id"] else "",
            "title": draft.get("title", ""), "type": draft.get("type", ""), "description": draft.get("description", "")}


def listed(db, user_id, project_id, tab, now=None):
    """The person's cards in one agent tab: open and sent ones of the last SHOWN_DAYS, the oldest first. Someone else's
    are never listed (own rows), so in a shared chat only the person whose turn it was sees and sends theirs."""
    now = now or time.time()
    rows = db.all("SELECT * FROM bug_offers WHERE user_id = ? AND project_id IS NOT DISTINCT FROM ? AND tab = ? "
                  "AND status <> 'dismissed' AND created > to_timestamp(?) ORDER BY created, id",
                  (user_id, project_id or None, str(tab or "")[:100], now - SHOWN_DAYS * DAY))
    return [shown(r) for r in rows]
