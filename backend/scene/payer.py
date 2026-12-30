"""The lock on paid APIs (8-organization-credits-only.md, section 2): hiding a button is not enough.

Every call that costs the studio money at a provider passes one check close to where it is sent:

- a model provider's send (OpenRouter, ElevenLabs, any adapter flagged `paid`): jobs.py asks `job_problem` inside the
  router's `attempt`, before every adapter.start, so a failover, a filter ladder's rung, a chained clip and a clean
  voice are each checked, and an organization switched off stops its waiting work before its next paid call;
- a Claude call on an API key (billed per token to the key's owner): claude.guarded() asks `claude_check` with the
  payer of the work it runs in (claude.PAYER, set where a person's work starts: an agent turn, the Director, a job's
  captions and review, a describe, a check). A Claude subscription is a flat plan, not a paid API per token: it is not
  locked here, but a person's message on it is still charged to their organization (the agent's route asks for a
  payer before anything is sent).

The call needs a saved payer: an organization that exists, is not deleted and is switched on, and a member of it who
started the work (a guest or someone who left has none). Its credits are taken or checked before the call: a job was
charged when it was queued (a price of 0, or none, is refused here: never free); a Claude call needs a balance above 0,
except inside work already charged (Payer.prepaid). Work paid from a person's old credits before this change (a job
with no organization, charged then) finishes.

Studio admins' console tools stay open (STUDIO): the test run of a workflow and the replay of a call. Calls with no
person behind them are closed: refused unless a payer exists (semantic.py's background fill, the Langfuse grader
outside a turn)."""

from .db import as_everyone, offload

NO_PAYER = "Paid work needs an organization: open a project in one to keep creating."
OFF = "{} is switched off for now. Ask the Studio admin."
GONE = "This project's organization was deleted."
LEFT = "You're no longer in this project's organization."
EMPTY = "{} has no credits left. Ask its owner."
NO_PRICE = "This model has no price yet, so it can't be used. An admin sets one in the console's Pricing."
STUDIO = "studio"   # a Studio admin's own console tool (test run, replay): open, and listed in docs/security.md


class Refused(Exception):
    """A paid call refused before anything was sent: its words say why."""


def problem(db, org_id, user_id, need_balance=True, making=True):
    """Why a paid call for this organization and person may not be sent, or None. A Studio admin needn't be in it
    (orgs.studio_admin); a Viewer starts nothing (`making`: new work; a job already charged, job_problem, finishes)."""
    if not org_id:
        return NO_PAYER
    with as_everyone():
        row = db.one("SELECT o.name, o.deleted, o.switched_off, o.credits, "
                     "(SELECT m.role FROM organization_members m WHERE m.org_id = o.id AND m.user_id = ?) AS role "
                     "FROM organizations o WHERE o.id = ?", (user_id, org_id))
    if row is None or row["deleted"]:
        return GONE
    if row["switched_off"]:
        return OFF.format(row["name"])
    from . import orgs
    if row["role"] is None and not orgs.studio_admin(db, user_id):
        return LEFT
    if making and row["role"] is not None and not orgs.may_make(row["role"]) and not orgs.studio_admin(db, user_id):
        return orgs.VIEW_ONLY.format(row["name"])
    if need_balance and int(row["credits"]) <= 0:
        return EMPTY.format(row["name"])
    return None


def limit_problem(credits, org_id, user_id, prepaid=False):
    """Why a Claude call for this person may not run now by their own limits in the organization, or None: at 0 left of
    today's or this month's limit (inside work already charged, a job's captions or review: only when over it). These
    side calls are not charged (yet: the user decides); they only respect the limits. A Studio admin has none (Task 32)."""
    from . import orgs
    if orgs.studio_admin(credits.db, user_id):
        return None
    found = credits.standing(org_id, user_id)
    if found is None:
        return GONE
    for left, limit, used, words in ((found["left_today"], found["day_limit"], found["used_today"], DAY_SPENT),
                                     (found["left_month"], found["month_limit"], found["used_month"], MONTH_SPENT)):
        if limit is not None and ((used > limit) if prepaid else (left <= 0)):
            return words
    return None


DAY_SPENT = "You've used your daily limit in this organization. It starts again at midnight."
MONTH_SPENT = "You've used your monthly limit in this organization. It starts again on the 1st."


def job_problem(db, job):
    """Why a paid provider may not be sent this job now, or None. Asked before each send (jobs.py, `attempt`)."""
    with as_everyone():
        row = db.one("SELECT j.cost, j.org_id, j.user_id, j.credits_reserved, j.credits_refunded, j.settings, u.role "
                     "FROM jobs j JOIN users u ON u.id = j.user_id WHERE j.id = ?", (job["id"],))
    if row is None:
        return NO_PAYER
    settings = row["settings"] if isinstance(row["settings"], dict) else _json(row["settings"])
    if settings.get("test") is True and row["role"] == "admin" and not row["org_id"]:
        return None   # a Studio admin's test run of a workflow, from the console (STUDIO)
    if not row["cost"] or row["cost"] <= 0:
        return NO_PRICE
    if row["credits_refunded"]:
        return "This job's credits were given back: it is not sent."
    if not row["org_id"]:
        # paid from the person's old credits before this change: that work finishes (file 8); nothing new is charged so
        return None if row["credits_reserved"] and row["credits_reserved"] > 0 else NO_PAYER
    # charged at its queueing; someone made a Viewer since: their job already charged finishes (Task 32)
    return problem(db, row["org_id"], row["user_id"], need_balance=False, making=False)


def _json(text):
    import json
    try:
        found = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def install(state):
    """Set claude.PAYER_CHECK: the lock on Claude calls on an API key, for this studio's database."""
    from . import claude

    async def check(payer):
        if payer == STUDIO:
            return
        if payer is None or not getattr(payer, "org_id", None):
            raise claude.Failed(NO_PAYER)
        found = await offload(problem, state.db, payer.org_id, payer.user_id, not payer.prepaid, not payer.prepaid)
        if not found:
            found = await offload(limit_problem, state.credits, payer.org_id, payer.user_id, payer.prepaid)
        if found:
            raise claude.Failed(found)

    claude.PAYER_CHECK = check


def find(state, user, project_id):
    """The payer of a person's work in this project (credits.payer_for), or None where nothing may be paid."""
    from fastapi import HTTPException
    if not project_id:
        return None
    try:
        return state.credits.payer_for(user, project_id)
    except HTTPException:
        return None


async def use(state, user, project_id):
    """Set claude.PAYER for the rest of this request or task: the person's payer in this project, or None (a paid API
    key then refuses its Claude calls). Returns it."""
    from . import claude
    found = await offload(find, state, user, project_id)
    claude.PAYER.set(found)
    return found
