"""When a model cannot run now (Task 54, Part 3): the plan card and the job say so at once ("MiniMax H3 is not
answering."), with the two ways on: wait for it, or make it with the nearest usable model, its price and time. Never
another model without the user's click, also at the same price: the picture would look different.

A model cannot run now when (read FRESH seconds at a time, for every model at once):
- every key that reaches it is resting: a cooldown its provider asked for (rate limit, out of credit);
- every such key's latest news is a failed check: its provider (ComfyUI on the generation server too) did not answer
  the router's whoami, and nothing ran on it since;
- its last FAILING jobs, finished in the last RECENT seconds, all failed as "provider or server down"
  (model_record.FAILURES).
A model no key could ever make is already kept out of plans and menus (api/studio.unreachable): not this file's.

The nearest model (nearest()): of the step's card menu (the same kind, usable in the organization: a paid model locked
on "ComfyUI models only" is never one), one that takes what the step gives it (built again with the step's
references, first frame, length and shape: nothing dropped or changed), not down itself, free before paid. The
router's own moves to another key or provider of the same model are left as they are (providers/router.py)."""

import threading
import time

from . import model_record
from .db import as_everyone, offload
from .providers import workflows as provider_workflows

FRESH = 30          # seconds the answer is kept
RECENT = 20 * 60    # the jobs looked at for a model that keeps failing
FAILING = 3         # that many of its latest finished jobs all failed as "down"
CHECKED_WITHIN = 30 * 60   # a failed check older than this says nothing (the router checks every key every 10 minutes)

WORDS = {"not_answering": "{} is not answering.",
         "resting": "{} can't start now: its provider asked the studio to wait.",
         "failing": "{} is failing right now: its last jobs did not finish."}
FILM = "Shots made with two models may not match."

_kept = {"at": 0.0, "found": None}
_lock = threading.Lock()


def read(db, now=None):
    """{"models": {provider model id: reason}, "workflows": {workflow id: reason}} of what cannot run now."""
    now = now or time.time()
    keys = {}
    with as_everyone():
        rows = db.all(
            "SELECT m.model_id, k.id AS key_id, k.status, k.cooldown_until, k.last_error, k.last_checked, k.last_used "
            "FROM provider_models m JOIN provider_keys k ON k.id = m.key_id JOIN providers p ON p.id = m.provider_id "
            "WHERE p.active = 1 AND k.active = 1 AND k.status <> 'invalid'")
        finished = db.all(
            "SELECT " + model_record.MADE + " AS workflow, status, error FROM jobs WHERE status IN ('done', 'failed') AND created > to_timestamp(?) "
            "AND finished > to_timestamp(?) ORDER BY finished DESC", (now - 2 * 86400, now - RECENT))
    for r in rows:
        resting = bool(r["cooldown_until"] and float(r["cooldown_until"]) > now)
        silent = not_answering(r, now)
        keys.setdefault(str(r["model_id"]), []).append("resting" if resting else "not_answering" if silent else "")
    models = {}
    for model_id, states in keys.items():
        if all(states):   # no key of it can take a job now
            models[model_id] = "not_answering" if "not_answering" in states else "resting"
    latest = {}
    for r in finished:
        latest.setdefault(r["workflow"], []).append(r)
    workflows = {}
    for wid, jobs in latest.items():
        last = jobs[:FAILING]
        if len(last) == FAILING and all(j["status"] == "failed" and model_record.group_of(j["error"]) == "down" for j in last):
            workflows[wid] = "failing"
    return {"models": models, "workflows": workflows}


def not_answering(key, now):
    """Whether a key's latest news is a check its provider did not answer: a recent check (CHECKED_WITHIN) whose error
    is the server's or the network's (model_record's "down" or "slow" words), on a key not resting for its provider's
    own reasons (rate limit, credit: router.cool), and nothing ran on it since. A key never used is judged by its check
    alone; a permission or credit error never makes a model "not answering"."""
    if not key["last_error"] or key["last_checked"] is None or key.get("status") not in ("ok", "unknown"):
        return False
    checked = float(key["last_checked"])
    if now - checked > CHECKED_WITHIN or checked <= float(key["last_used"] or 0):
        return False
    return model_record.group_of(key["last_error"]) in ("down", "slow")


def fresh(db, now=None):
    """read(), kept FRESH seconds."""
    now = now or time.time()
    with _lock:
        if _kept["found"] is not None and now - _kept["at"] < FRESH:
            return _kept["found"]
    found = read(db, now)
    with _lock:
        _kept.update(at=now, found=found)
    return found


def kept():
    """The last answer read, without reading (for a list built where no database call may be made): {} before any."""
    with _lock:
        return _kept["found"] or {"models": {}, "workflows": {}}


def forget():
    with _lock:
        _kept.update(at=0.0, found=None)


def reason_of(found, workflow_id):
    """Why this workflow's model cannot run now ("not_answering", "resting", "failing"), or None."""
    model_id = provider_workflows.model_id_of(workflow_id)
    by_key = (found.get("models") or {}).get(model_id) if model_id else None
    return by_key or (found.get("workflows") or {}).get(workflow_id)


def said(title, reason):
    return WORDS[reason].format(title or "This model")


async def _paid(state, workflow_id):
    try:
        wf = await state.catalog.load(workflow_id)
    except Exception:
        return True   # not loadable: last
    return bool((((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("paid"))


async def nearest(state, project, pinned, step, user_id, found):
    """The nearest usable model for this planned step (see the module's words): {"id", "title", "credits", "time",
    "paid"} priced as approving it would charge it, or None. Nothing is changed, queued or charged."""
    from .api import step_card
    current = (step.get("settings") or {}).get("workflow")
    entries = [w for w in (step.get("menu") or {}).get("workflows") or []
               if w.get("id") != current and not w.get("locked") and not w.get("why") and not reason_of(found, w.get("id"))]
    paid = [await _paid(state, w["id"]) for w in entries]
    for w, is_paid in sorted(zip(entries, paid), key=lambda pair: pair[1]):   # free first, else the menu's order
        try:
            wf, schema, settings, uses, start, after, adjusted = await step_card.rebuilt(state, project, pinned, step, {"workflow": w["id"]})
        except Exception:   # it can't make this step
            continue
        if {"duration", "ratio"} & set(adjusted or {}):   # it would change the length or the shape: not the same step
            continue
        try:
            quote = await step_card.card_price(state, wf, schema, settings, start, after, uses, user_id)
        except Exception:
            continue
        return {"id": w["id"], "title": w.get("title") or schema["title"], "credits": quote["credits"],
                "time": quote.get("text") or "", "paid": is_paid}
    return None


async def mark_step(state, project, pinned, step, user_id):
    """A planned step whose model cannot run now gets "down": {"said", "nearest"}; the card shows it with its two
    ways (wait, or make it with the nearest on a click). Nothing else changes."""
    current = (step.get("settings") or {}).get("workflow")
    if not current:
        return
    found = await offload(fresh, state.db)
    reason = reason_of(found, current)
    if not reason:
        step.pop("down", None)
        return
    step["down"] = {"said": said(step.get("workflow_title"), reason), "reason": reason,
                    "nearest": await nearest(state, project, pinned, step, user_id, found)}


def job_note(workflow_id, title=""):
    """What a waiting or running job of a model that cannot run now says, from the last answer read (no database
    call), or "": the job is never moved to another model by itself."""
    reason = reason_of(kept(), workflow_id)
    if not reason:
        return ""
    return said(title or workflow_id.split("/", 1)[-1].lstrip("@").replace("_", " "), reason) + (
        " This job may fail, and then its credits come back. To make it with another model, cancel it and pick one on "
        "its card.")
