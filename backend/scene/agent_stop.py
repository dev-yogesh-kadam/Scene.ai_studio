"""The agent's Stop, on the server (Task 42, docs/tasks/2026-12-25/39-agent-stop-summary.md): one request that stops a
person's plans and cancels their shots, and says what happened to every one of them.

In this order: every plan goes to "stopping" (PlanRunner.stop: no step is queued after this; JobManager.add asks
again with the plan's row locked, so a step being queued at this moment is either refused or in the table before the
next look); then every waiting or running job of those plans, and the jobs named (retakes), is cancelled through
JobManager.remove without `confirm`. A paid clip that was already sent is never let go here: it stays in the list
and on the canvas, is made and charged, and goes into the library. Only the person's own "Stop waiting" on that clip
(DELETE /api/jobs/{id}?confirm=true, after its question) takes it off.

What each shot came to is read back from its job's row and the refunds written for it, never guessed, so a second
Stop (or a Stop in another tab) gives the same answer and returns nothing twice; report() is the same answer later,
corrected once the last jobs have ended and the plan's unused reservation has been given back."""

import json
import time

from fastapi import HTTPException

from . import sharing
from .db import as_everyone
from .jobs import StillCharged, paid_sent

MAX_PLANS = 50
MAX_JOBS = 400
OPEN = ("queued", "running")

# What a shot came to (the page says it in words: apps/web/src/studio/features/agent/stop.ts)
NOT_STARTED, CANCELLED, STOPPING, SENT, READY, FAILED, NOT_STOPPED = (
    "not_started", "cancelled", "stopping", "sent", "ready", "failed", "not_stopped")


def _ids(plans, jobs):
    """The plan ids (numbers) and job ids (short strings) asked for, each once, in order; 400 for anything else."""
    if not isinstance(plans, list) or not isinstance(jobs, list):
        raise HTTPException(400, "Send the plans and jobs to stop as lists.")
    if len(plans) > MAX_PLANS or len(jobs) > MAX_JOBS:
        raise HTTPException(400, "Too many to stop at once.")
    if any(isinstance(p, bool) or not isinstance(p, int) for p in plans):
        raise HTTPException(400, "A plan is a number.")
    if any(not isinstance(j, str) or not 0 < len(j) <= 64 for j in jobs):
        raise HTTPException(400, "A job is a short id.")
    return list(dict.fromkeys(plans)), list(dict.fromkeys(jobs))


def _lost(db, user_id, project_id):
    """Whether the job's project is an organization's the person is no longer let into (as delete_job answers)."""
    return bool(project_id) and sharing.in_org_project(db, project_id) and sharing.role_in(db, user_id, project_id)[0] is None


def _owned(state, user, plans, jobs):
    """Each plan and job is the person's own, and one they may still follow: 404 for any other, before anything stops."""
    db = state.db
    for plan_id in plans:
        state.plans.get(user, plan_id)   # 404: not theirs, or in an organization's project they were removed from
    for job_id in jobs:
        row = db.one("SELECT project_id FROM jobs WHERE id = ? AND user_id = ?", (job_id, user["id"]))
        if row is None or _lost(db, user["id"], row["project_id"]):
            raise HTTPException(404, "No such job.")


def stop(state, user, plans, jobs, since=None):
    """Stop the plans and the jobs named (the user's own only) and answer what happened to each shot (report).
    `since`: the time of an earlier Stop of the same turn (the page's), so the credits returned are counted from that
    one and a refund between the two is not left out; never later than now."""
    plans, jobs = _ids(plans, jobs)
    _owned(state, user, plans, jobs)
    now = time.time()
    at = since if _time(since) and since <= now else now
    for plan_id in plans:   # first: no step of theirs is queued from now on
        state.plans.stop(user, plan_id)
    db = state.db
    targets = []
    for plan_id in plans:   # then what they queued that is still waiting or being made
        targets += [r["id"] for r in db.all("SELECT id FROM jobs WHERE plan_id = ? AND user_id = ? AND status IN ('queued', 'running') "
                                            "ORDER BY plan_step, created", (plan_id, user["id"]))]
    for job_id in jobs:   # and the jobs named that are still open: an ended one is never taken off the list here
        row = db.one("SELECT status FROM jobs WHERE id = ? AND user_id = ?", (job_id, user["id"]))
        if row and row["status"] in OPEN:
            targets.append(job_id)
    problems = {}
    for job_id in dict.fromkeys(targets):
        try:
            state.jobs.remove(user["id"], job_id)   # never `confirm`: a paid clip that was sent is not let go
        except StillCharged:
            pass   # already being made: it is charged and goes into the library (report says so)
        except HTTPException as refused:
            problems[job_id] = refused.detail if isinstance(refused.detail, str) else "It was refused."
        except Exception as problem:   # one shot that can't be stopped never stops the others
            problems[job_id] = str(problem) or type(problem).__name__
    return report(state, user, plans, jobs, at, problems)


def _time(value):
    return value is not None and not isinstance(value, bool) and isinstance(value, (int, float))


def report(state, user, plans, jobs, at=None, problems=None):
    """What each shot of these plans, and each job named, came to now: one entry per step (name, job, outcome,
    credits), the plans' unused reservations given back since `at` (the Stop's time, as its answer gave it), and the
    totals. Read only."""
    plans, jobs = _ids(plans, jobs)
    if at is not None and (isinstance(at, bool) or not isinstance(at, (int, float))):
        raise HTTPException(400, "The Stop's time is a number.")
    _owned(state, user, plans, jobs)
    problems = problems or {}
    db = state.db
    entries, shown_plans, seen = [], [], set()
    for plan_id in plans:
        row = state.plans._row(plan_id, user["id"])
        steps, progress = json.loads(row["steps"]), json.loads(row["progress"])
        latest = {}
        for job in db.all("SELECT id, plan_step FROM jobs WHERE plan_id = ? AND user_id = ? ORDER BY created", (plan_id, user["id"])):
            latest[job["plan_step"]] = job["id"]
        for i, step in enumerate(steps):
            p = progress[i] if i < len(progress) else {}
            if p.get("skipped") or step.get("skipped"):
                continue
            job_id = p.get("job") or latest.get(i)
            entries.append({"plan": plan_id, "step": i, "name": str(step.get("name") or "Shot {}".format(i + 1))[:120],
                            "job": job_id, "made": p.get("made")})
            if job_id:
                seen.add(job_id)
        # what was left of its reservation, given back when it ended (plans._finish: "Plan N: not used"), since this Stop
        # (a plan resumed and stopped again gave back an earlier part before)
        with as_everyone():
            returned = db.one("SELECT COALESCE(SUM(amount), 0) AS n FROM credit_events WHERE plan_id = ? AND reason = 'refund' "
                              "AND job_id IS NULL AND created >= to_timestamp(?)", (plan_id, (at or 0) - 1))["n"]
        shown_plans.append({"id": plan_id, "state": row["state"], "returned": int(returned),
                            "pending": row["state"] in ("running", "stopping") and row["reserved_left"] > 0})
    for job_id in jobs:
        if job_id not in seen:
            found = db.one("SELECT name FROM jobs WHERE id = ?", (job_id,))
            entries.append({"plan": None, "step": None, "name": str((found or {}).get("name") or "Retake")[:120], "job": job_id, "made": None})
            seen.add(job_id)
    rows, refunds = {}, {}
    if seen:
        marks = ", ".join("?" * len(seen))
        for job in db.all("SELECT id, status, cost, credits_consumed, provider, error FROM jobs WHERE id IN ({}) AND user_id = ?".format(marks),
                          (*seen, user["id"])):
            rows[job["id"]] = job
        with as_everyone():   # the refunds written for them (an organization's events)
            for event in db.all("SELECT job_id, SUM(amount) AS n, SUM(CASE WHEN created >= to_timestamp(?) THEN amount ELSE 0 END) AS since "
                                "FROM credit_events WHERE reason = 'refund' AND job_id IN ({}) GROUP BY job_id".format(marks),
                                ((at or 0) - 1, *seen)):
                refunds[event["job_id"]] = (int(event["n"] or 0), int(event["since"] or 0))
    for entry in entries:
        refunded, since = refunds.get(entry["job"], (0, 0))
        entry.update(_outcome(rows.get(entry["job"]), entry.pop("made"), refunded, problems.get(entry["job"])))
        entry["returned"] = since   # what of its refund was written since this Stop: what this Stop returned
    returned = sum(e["returned"] for e in entries) + sum(p["returned"] for p in shown_plans)
    return {"at": at, "entries": entries, "plans": shown_plans, "returned": returned,
            "charged": sum(e["credits"] for e in entries if e["outcome"] == SENT),
            "open": any(e["outcome"] in (STOPPING, SENT, NOT_STOPPED) for e in entries) or any(p["pending"] for p in shown_plans)}


def _outcome(job, made, refunded, problem):
    """One shot's outcome and its credits: a refund that was written, or the job's own price; never a guess."""
    if job is None:
        return {"outcome": READY if made else NOT_STARTED, "credits": 0, "reason": ""}
    price = int(job["cost"] or 0)
    if job["status"] in OPEN:
        if problem:
            return {"outcome": NOT_STOPPED, "credits": price, "reason": problem}
        return {"outcome": SENT if paid_sent(job) else STOPPING, "credits": price, "reason": ""}
    if job["status"] == "done":
        return {"outcome": READY, "credits": int(job["credits_consumed"] or price), "reason": ""}
    return {"outcome": CANCELLED if job["status"] == "cancelled" else FAILED, "credits": refunded, "reason": ""}
