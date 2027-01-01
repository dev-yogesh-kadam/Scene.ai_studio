"""The admin console: overview, users, every user's jobs and library, credits, workflows, system, audit log, settings."""

import asyncio
import csv
import io
import json
import os
import platform
import re
import shutil
import time
from datetime import date, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response

from .. import __version__, approval, audit, backup, people, claude, claude_connection, edits, endpoints, errors, guardrails, health, kit, langfuse_trace, layers, media, moderation, phone, previews, repricing, roles, sessions, showcase, skill_stats, skills, staff, trash, user_skills, vault, versions
from .. import agent   # Task 59: cut_routes
from ..agent import AgentError
from ..catalog import KINDS
from ..comfy import connection, workflows
from ..comfy.workflows import WorkflowError
from .. import credit_plans, credits as credits_module, org_plan, render_machines
from .. import units
from .. import turn_targets   # Task 58B
from .. import job_steps
from ..credits import CAPTURE, MOTION, OVERLAY, PER_JOB, RATES
from .auth import new_hash, password_problem, signup_chosen, signup_open
from ..security import new_token, token_hash
from .deps import CONSOLE_COOKIE, admin_user
from .library import poster_response
from .studio import current_announcement, needs_caption
from ..db import offload
from ..providers import registry as provider_registry, workflows as provider_workflows

router = APIRouter(prefix="/api/admin", tags=["admin"])
DAY = 86400
RANGES = (7, 30, 90)
# Credits belong to organizations (Task 5): a person is never given credits or a daily limit of their own.
PERSON_CREDITS = ("Credits belong to organizations now: add them to an organization in Organizations. People have "
                  "limits inside an organization, set by its Owner or Admins.")
SPEND = "reason IN ('generation', 'refund', 'agent')"   # a charge and its refund cancel out; messages to the agent are spending too
COUNT_IF = "SUM(CASE WHEN {} THEN 1 ELSE 0 END)"   # how many rows meet a condition, in SQL both databases speak
DONE_FAILED = COUNT_IF.format("status = 'done'") + " AS done, " + COUNT_IF.format("status = 'failed'") + " AS failed"


def _settings(state):
    return {"allow_signup": signup_chosen(state),
            "admin_mfa": state.db.setting("admin_mfa", "0") == "1",
            # Langfuse (docs/langfuse.md): whether the words are sent with the numbers, and the share of the agent's turns
            # (in percent) the fast model grades
            "langfuse_words": state.db.setting("langfuse_words", "1") != "0",
            # whether a call's words are kept in Langfuse alone once it has them (docs/observability.md)
            "langfuse_owns_words": state.db.setting("langfuse_owns_words", "0") == "1",
            "langfuse_grade_share": _share(state.db.setting("langfuse_grade_share", "0"))}


def _share(value):
    try:
        return min(100.0, max(0.0, float(value or 0)))
    except ValueError:
        return 0.0


def _number(body, key, maximum):
    label = key.replace("_", " ").capitalize()
    try:
        value = float(body[key])
    except (TypeError, ValueError):
        raise HTTPException(400, "{} must be a number.".format(label))
    if not 0 <= value <= maximum:
        raise HTTPException(400, "{} must be between 0 and {}.".format(label, maximum))
    return value


def _like(text):
    return "%{}%".format(text.strip().replace("%", r"\%").replace("_", r"\_"))


# ---------------------------------------------------------------- overview

def _period(db, start, end):
    """The headline numbers for one stretch of time."""
    def value(sql):
        return db.one(sql, (start, end))["n"] or 0

    done = value("SELECT COUNT(*) n FROM jobs WHERE status = 'done' AND created > ? AND created <= ?")
    failed = value("SELECT COUNT(*) n FROM jobs WHERE status = 'failed' AND created > ? AND created <= ?")
    return {
        "active_users": value("SELECT COUNT(DISTINCT user_id) n FROM jobs WHERE created > ? AND created <= ?"),
        "signups": value("SELECT COUNT(*) n FROM users WHERE created > ? AND created <= ?"),
        "items": value("SELECT COUNT(*) n FROM generations WHERE created > ? AND created <= ?"),
        "jobs": value("SELECT COUNT(*) n FROM jobs WHERE created > ? AND created <= ?"),
        "done": done,
        "failed": failed,
        "success_rate": round(100 * done / (done + failed), 1) if done + failed else None,
        "gpu_seconds": value("SELECT SUM(extract(epoch FROM finished - started)) n FROM jobs WHERE status = 'done' AND created > ? AND created <= ?"),
        "credits": -value("SELECT SUM(amount) n FROM credit_events WHERE {} AND created > ? AND created <= ?".format(SPEND)),
        "avg_wait": value("SELECT AVG(extract(epoch FROM started - created)) n FROM jobs WHERE started IS NOT NULL AND created > ? AND created <= ?"),
        "avg_run": value("SELECT AVG(extract(epoch FROM finished - started)) n FROM jobs WHERE status = 'done' AND created > ? AND created <= ?"),
    }


def _online(state):
    """Who has the studio open now, with the pages of their open tabs and their job, if one is waiting or running."""
    people = state.hub.people()
    if not people:
        return []
    marks = ", ".join("?" * len(people))
    users = {u["id"]: u for u in state.db.all("SELECT id, name, email, role FROM users WHERE id IN ({})".format(marks), list(people))}
    jobs = {}
    for job in state.db.all("SELECT user_id, name, status FROM jobs WHERE status IN ('queued', 'running') AND user_id IN ({}) "
                            "ORDER BY created".format(marks), list(people)):
        if job["user_id"] not in jobs or job["status"] == "running":
            jobs[job["user_id"]] = {"name": job["name"], "status": job["status"]}
    return sorted([dict(users[user_id], **found, job=jobs.get(user_id)) for user_id, found in people.items() if user_id in users],
                  key=lambda p: p["since"])


def _signups(state, now):
    """New accounts lately, and the addresses that made more than one of them in the last day."""
    db = state.db
    made = db.all("SELECT target, ip, created FROM audit_log WHERE action = 'Created account' AND created > ?", (now - DAY,))
    by_address = {}
    for row in made:
        by_address.setdefault(row["ip"], []).append(row["target"])
    recent = db.all("SELECT u.id, u.name, u.email, u.created, u.disabled, u.credits, "
                    "(SELECT COUNT(*) FROM jobs j WHERE j.user_id = u.id) AS jobs FROM users u ORDER BY u.created DESC LIMIT 8")
    address = {row["target"]: row["ip"] for row in db.all(
        "SELECT target, ip FROM audit_log WHERE action = 'Created account' ORDER BY id DESC LIMIT 200")}
    for user in recent:
        user["ip"] = address.get(user["email"], "")
    return {"open": signup_open(state), "today": len(made), "per_day": state.settings.signups_per_day, "recent": recent,
            "crowded": [{"ip": ip, "accounts": len(emails), "emails": emails} for ip, emails in by_address.items() if len(emails) > 1 and ip]}


def _daily(db, days, sql, since):
    """One number per local day, with zeros for days that have no rows. `sql` selects (day, n)."""
    found = {row["day"]: row["n"] or 0 for row in db.all(sql, (since,))}
    return [found.get(day, 0) for day in days]


@router.get("/overview")
async def overview(request: Request, days: int = 30, user: dict = Depends(admin_user)):
    state, db, now = request.app.state, request.app.state.db, time.time()
    days = days if days in RANGES else 30
    since = now - days * DAY
    current, previous = await offload(_period, db, since, now), await offload(_period, db, since - days * DAY, since)
    calendar = [(date.today() - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]

    def series(table, extra="", value="COUNT(*)", column="created"):
        return _daily(db, calendar, "SELECT {} AS day, {} AS n FROM {} WHERE {} > ? {} GROUP BY day".format(
            db.local_day(column), value, table, column, extra), since)

    model = await health.model_server(state)
    running = await db.aone("SELECT j.id, j.name, j.workflow, j.started, j.est_seconds, u.name AS user_name "
                     "FROM jobs j JOIN users u ON u.id = j.user_id WHERE j.status = 'running'")
    if running:
        live = state.jobs.live.get(running["id"], {})
        running.update(step=live.get("step", 0), steps=live.get("steps", 0), clip=live.get("clip", 0),
                       clips=live.get("clips", 0), node=live.get("node", ""))
    waiting = await db.aall("SELECT j.id, j.name, j.workflow, j.created, j.est_seconds, j.priority, u.name AS user_name FROM jobs j "
                     "JOIN users u ON u.id = j.user_id WHERE j.status = 'queued' ORDER BY j.priority DESC, j.created LIMIT 8")

    # Things an admin should act on: what the watcher checks for (health.py), then what only matters here.
    attention = [{k: p[k] for k in ("level", "text", "tab")} for p in await health.problems(state, model)]
    closed = await offload(health.maintenance, db)
    if closed:
        left = (await db.aone("SELECT COUNT(*) n FROM jobs WHERE status IN ('queued', 'running')"))["n"]
        attention.append({"level": "warning", "text": "Maintenance has been on since {}: new jobs are refused. {}".format(
            health.clock(closed["since"]), "{} job{} left to finish.".format(left, "" if left == 1 else "s") if left else "The queue is empty."),
            "tab": "system"})
    if await offload(state.jobs.paused):
        attention.append({"level": "warning", "text": "Renders are paused. Jobs wait until you resume them.", "tab": "overview"})
    signups = await offload(_signups, state, now)
    for crowd in signups["crowded"]:
        attention.append({"level": "warning", "text": "{} accounts were made from one address ({}) in the last 24 hours.".format(
            crowd["accounts"], crowd["ip"]), "tab": "users"})
    money = await offload(_economics, state, days, titles={w["id"]: w for w in await state.catalog.listing()})
    for row in money["workflows"]:
        if row["margin_inr"] is not None and row["margin_inr"] < 0 and row["done"]:
            attention.append({"level": "warning", "text": "{} earned ₹{:,.0f} in {} days but its electricity cost ₹{:,.0f}. Its price no longer covers its cost.".format(
                row["title"], row["revenue_inr"], days, row["electricity_inr"]), "tab": "pricing"})
    failed_day = (await db.aone("SELECT COUNT(*) n FROM jobs WHERE status = 'failed' AND created > ?", (now - DAY,)))["n"]
    if failed_day:
        attention.append({"level": "serious", "text": "{} job{} failed in the last 24 hours.".format(failed_day, "" if failed_day == 1 else "s"), "tab": "jobs"})
    broke = (await db.aone("SELECT COUNT(*) n FROM users WHERE credits <= 0 AND disabled = 0"))["n"]
    if broke:
        attention.append({"level": "warning", "text": "{} user{} out of credits.".format(broke, " is" if broke == 1 else "s are"), "tab": "users"})
    if not await state.catalog.listing():
        attention.append({"level": "serious", "text": "No models are offered: add a provider key in APIs & servers.", "tab": "servers"})

    activity = [
        {"time": a["created"], "who": a["actor_name"] or a["target"], "text": a["action"] + (": " + a["detail"] if a["detail"] else ""), "kind": "audit"}
        for a in await db.aall("SELECT * FROM audit_log ORDER BY id DESC LIMIT 15")
    ] + [
        {"time": j["finished"], "who": j["user_name"], "kind": j["status"],
         "text": "{} \"{}\"".format({"done": "Finished", "failed": "Failed:", "cancelled": "Cancelled"}[j["status"]], j["name"])}
        for j in await db.aall("SELECT j.name, j.status, j.finished, u.name AS user_name FROM jobs j JOIN users u ON u.id = j.user_id "
                        "WHERE j.status IN ('done', 'failed', 'cancelled') AND j.finished IS NOT NULL ORDER BY j.finished DESC LIMIT 15")
    ]

    return {
        "days": days,
        "current": current,
        "previous": previous,
        "calendar": calendar,
        "series": {
            "videos": await offload(series, "generations", "AND kind = 'video'"),
            "images": await offload(series, "generations", "AND kind = 'image'"),
            "done": await offload(series, "jobs", "AND status = 'done'"),
            "failed": await offload(series, "jobs", "AND status = 'failed'"),
            "cancelled": await offload(series, "jobs", "AND status = 'cancelled'"),
            "gpu_minutes": [round(v / 60, 1) for v in await offload(series, "jobs", "AND status = 'done'", "SUM(extract(epoch FROM finished - started))")],
            "credits": [-v for v in await offload(series, "credit_events", "AND " + SPEND, "SUM(amount)")],
            "signups": await offload(series, "users"),
            "active_users": await offload(series, "jobs", "", "COUNT(DISTINCT user_id)"),
        },
        "top_users": await db.aall(
            "SELECT u.id, u.name, u.email, COUNT(*) AS jobs, SUM(CASE WHEN j.status = 'done' THEN j.cost ELSE 0 END) AS credits, "
            "SUM(CASE WHEN j.status = 'done' THEN extract(epoch FROM j.finished - j.started) ELSE 0 END) AS gpu_seconds "
            "FROM jobs j JOIN users u ON u.id = j.user_id WHERE j.created > ? GROUP BY u.id ORDER BY credits DESC, jobs DESC LIMIT 6", (since,)),
        "top_workflows": await db.aall(
            "SELECT workflow, COUNT(*) AS jobs, " + DONE_FAILED + ", "
            "AVG(CASE WHEN status = 'done' THEN extract(epoch FROM finished - started) END) AS avg_seconds "
            "FROM jobs WHERE created > ? GROUP BY workflow ORDER BY jobs DESC LIMIT 6", (since,)),
        "failures": await db.aall(
            "SELECT substr(error, 1, 140) AS error, COUNT(*) AS jobs, MAX(created) AS last_seen FROM jobs "
            "WHERE status = 'failed' AND created > ? GROUP BY substr(error, 1, 140) ORDER BY jobs DESC, last_seen DESC LIMIT 5", (since,)),
        "queue": {"running": running, "waiting": waiting, "paused": await offload(state.jobs.paused),
                  "waiting_total": (await db.aone("SELECT COUNT(*) n FROM jobs WHERE status = 'queued'"))["n"]},
        "model_server": {"online": model["online"], "since": model["since"] if model["url"] else None},
        "health": {"model": model["online"], "disk_free": shutil.disk_usage(state.output_dir).free,
                   "last_backup": backup.newest(state.backup_dir), "backups_on": state.settings.backup_keep > 0,
                   "alerts": len(await db.aall("SELECT id FROM alerts WHERE ended IS NULL")), "maintenance": bool(closed)},
        "online": await offload(_online, state),
        "signups": signups,
        "economics": {"workflows": money["workflows"][:6], "totals": money["totals"], "unmeasured": money["unmeasured"]},
        "announcement": await offload(current_announcement, db),
        "attention": attention,
        "activity": sorted(activity, key=lambda a: a["time"], reverse=True)[:14],
        "totals": {"users": (await db.aone("SELECT COUNT(*) n FROM users"))["n"],
                   "online": state.hub.online(),
                   "items": (await db.aone("SELECT COUNT(*) n FROM generations"))["n"],
                   # people's old credits (closed at go-live) and the organizations' balances, apart
                   "credits_held": (await db.aone("SELECT SUM(credits) n FROM users"))["n"] or 0,
                   "org_credits_held": (await db.aone("SELECT SUM(credits) n FROM organizations WHERE deleted IS NULL"))["n"] or 0},
    }


# ---------------------------------------------------------------- users

USER_ROWS = (
    "SELECT u.id, u.email, u.name, u.role, u.credits, u.disabled, u.mfa_enabled, u.created, "
    "(SELECT COUNT(*) FROM generations g WHERE g.user_id = u.id) AS generations, "
    "(SELECT COUNT(*) FROM jobs j WHERE j.user_id = u.id) AS jobs, "
    "(SELECT MAX(j.created) FROM jobs j WHERE j.user_id = u.id) AS last_job, "
    # the last sign-in to Studio (never the console's own: Task 35 fix 17, as Studio accounts showed it)
    "(SELECT MAX(s.created) FROM sessions s WHERE s.user_id = u.id AND s.console = 0) AS last_sign_in, "
    # spent: of their own old credits (no organization's); org_used: what they used of organizations' credits
    "(SELECT -COALESCE(SUM(c.amount), 0) FROM credit_events c WHERE c.user_id = u.id AND c.org_id IS NULL AND c.{0}) AS spent, "
    "(SELECT -COALESCE(SUM(c.amount), 0) FROM credit_events c WHERE c.user_id = u.id AND c.org_id IS NOT NULL AND c.{0}) AS org_used "
    "FROM users u ").format(SPEND)


USERS_PAGE = 500   # people one page of the Users list holds at most (`limit`): each row counts their work


@router.get("/users")
async def list_users(request: Request, q: str = "", show: str = "", limit: int = USERS_PAGE, offset: int = 0,
                     user: dict = Depends(admin_user)):
    """`show` narrows the list: "admins", "disabled" or "no_credits". A page of `limit` people (at most USERS_PAGE) from
    `offset`, the oldest accounts first; "next_offset" is where the next page starts (null after the last)."""
    where, params = [], []
    if q.strip():
        where.append("(u.name LIKE ? ESCAPE '\\' OR u.email LIKE ? ESCAPE '\\')")
        params += [_like(q)] * 2
    if show in ("admins", "disabled", "no_credits"):
        where.append({"admins": "u.role != 'user'", "disabled": "u.disabled = 1", "no_credits": "u.credits <= 0"}[show])
    limit, offset = max(1, min(limit, USERS_PAGE)), max(0, offset)
    sql = USER_ROWS + ("WHERE " + " AND ".join(where) if where else "") + " ORDER BY u.created, u.id LIMIT ? OFFSET ?"
    rows = await request.app.state.db.aall(sql, params + [limit + 1, offset])
    return {"users": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None}


@router.get("/users/{user_id}")
async def user_detail(user_id: int, request: Request, user: dict = Depends(admin_user)):
    db = request.app.state.db
    found = await db.aone(USER_ROWS + "WHERE u.id = ?", (user_id,))
    if found is None:
        raise HTTPException(404, "No such user.")
    stats = await db.aone(
        "SELECT " + DONE_FAILED + ", " + COUNT_IF.format("status = 'cancelled'") + " AS cancelled, "
        "SUM(CASE WHEN status = 'done' THEN extract(epoch FROM finished - started) ELSE 0 END) AS gpu_seconds FROM jobs WHERE user_id = ?", (user_id,))
    state = request.app.state
    # their organizations: role, and what is left of their limits there (credits.standing); no credits of their own
    orgs_of = await offload(state.credits.standings, user_id)
    return {
        "user": found,
        "orgs": [dict(v, ref=k) for k, v in orgs_of.items()],
        "stats": {k: v or 0 for k, v in stats.items()},
        "storage_bytes": ((await db.aone("SELECT SUM(size) n FROM generations WHERE user_id = ?", (user_id,)))["n"] or 0)
        + ((await db.aone("SELECT SUM(size) n FROM assets WHERE user_id = ?", (user_id,)))["n"] or 0),
        "assets": (await db.aone("SELECT COUNT(*) n FROM assets WHERE user_id = ?", (user_id,)))["n"],
        # projects and modules, never a project's Assets (project_assets.py)
        "projects": (await db.aone("SELECT COUNT(*) n FROM projects WHERE user_id = ? AND kind = 'module'", (user_id,)))["n"],
        "jobs": await db.aall("SELECT id, name, workflow, summary, status, error, cost, created, started, finished FROM jobs "
                       "WHERE user_id = ? ORDER BY created DESC LIMIT 12", (user_id,)),
        "credits": await db.aall("SELECT c.amount, c.reason, c.note, c.created, c.model, c.cost_usd, j.name AS job_name, o.name AS org_name "
                          "FROM credit_events c LEFT JOIN jobs j ON j.id = c.job_id LEFT JOIN organizations o ON o.id = c.org_id "
                          "WHERE c.user_id = ? ORDER BY c.id DESC LIMIT 12", (user_id,)),
        "items": await db.aall("SELECT id, kind, name, created FROM generations WHERE user_id = ? ORDER BY created DESC LIMIT 8", (user_id,)),
        "sessions": await offload(_sessions, db, user_id, token_hash(request.cookies.get(CONSOLE_COOKIE, ""))),
    }


def _sessions(db, user_id, mine):
    """Where a user is signed in: each session's site, start, last use, address and browser. `key` names it (the first
    characters of its hash, never the whole); `here` is this console's own."""
    found = []
    for row in db.all("SELECT token_hash, console, created, expires, seen, ip, agent FROM sessions "
                      "WHERE user_id = ? AND expires > ? ORDER BY COALESCE(seen, created) DESC", (user_id, time.time())):
        hashed = row.pop("token_hash")
        found.append(dict(row, key=hashed[:12], here=hashed == mine))
    return found


@router.post("/users/{user_id}/view")
async def start_view(user_id: int, request: Request, user: dict = Depends(admin_user)):
    """A one-time code to open the studio as this user, read only (api/auth.view_as): to see what they see. An admin's
    alone, and never of another admin's account; it is written in the audit log when it is used."""
    state = request.app.state
    if user["role"] != "admin":
        raise HTTPException(403, "Only an admin can view the studio as someone.")
    target = await state.db.aone("SELECT email, role, disabled FROM users WHERE id = ?", (user_id,))
    if target is None:
        raise HTTPException(404, "No such user.")
    if target["role"] == "admin" or user_id == user["id"]:
        raise HTTPException(400, "Not an admin's account.")
    if target["disabled"]:
        raise HTTPException(400, "The account is disabled: there is no studio to see.")
    code = new_token()
    state.view_codes = {k: v for k, v in state.view_codes.items() if v["expires"] > time.time()}   # forget the stale ones
    state.view_codes[token_hash(code)] = {"user_id": user_id, "admin_id": user["id"], "expires": time.time() + 120}
    return {"code": code, "path": "/api/auth/view/" + code, "port": state.settings.port}


@router.post("/users/{user_id}/sign-out")
async def sign_out_user(user_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """End a user's sessions: one ({key}: the first characters of its hash, as the user's details list it) or all of them,
    in the studio and the console. This console's own session is kept."""
    db = request.app.state.db
    target = await db.aone("SELECT email, role FROM users WHERE id = ?", (user_id,))
    if target is None:
        raise HTTPException(404, "No such user.")
    if user["role"] != "admin" and target["role"] == "admin" and user_id != user["id"]:
        raise HTTPException(403, "Only an admin can sign an admin out.")
    mine = token_hash(request.cookies.get(CONSOLE_COOKIE, ""))
    key = str(body.get("key") or "")
    if key and not re.match(r"^[0-9a-f]{12}$", key):
        raise HTTPException(400, "No such session.")
    ended = await db.achange("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?" + (" AND token_hash LIKE ?" if key else ""),
                      (user_id, mine, *([key + "%"] if key else [])))
    if not key:
        request.app.state.hub.drop(user_id)   # their open pages stop getting updates at once
    await offload(audit.record, request, user, "Signed a user out", target["email"], "one session" if key else "everywhere")
    return {"ended": ended}


@router.put("/users/{user_id}")
async def update_user(user_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Change a user's role, add credits (negative takes them away), disable the account, set a new
    password, or turn off their two-step sign-in (when they have lost their phone)."""
    state = request.app.state
    target = await state.db.aone("SELECT email, role FROM users WHERE id = ?", (user_id,))
    if target is None:
        raise HTTPException(404, "No such user.")
    if "add_credits" in body or "daily_cap" in body:   # nobody has credits or a daily limit of their own any more (Task 5)
        raise HTTPException(400, PERSON_CREDITS)
    problem = staff.user_fields_problem(user["role"], body)
    if problem:
        raise HTTPException(403, problem)
    if user["role"] != "admin" and target["role"] == "admin":
        raise HTTPException(403, "Only an admin can change an admin's account.")
    email = target["email"]
    if ("role" in body or "disabled" in body) and user_id == user["id"]:
        raise HTTPException(400, "You can't change your own role or disable yourself.")
    if "role" in body:
        if body["role"] not in (*staff.roles(), "user"):
            raise HTTPException(400, "The role must be one of: {}.".format(", ".join((*staff.roles(), "user"))))
        await state.db.arun("UPDATE users SET role = ? WHERE id = ?", (body["role"], user_id))
        await offload(audit.record, request, user, "Changed role", email, "now " + body["role"])
    if "disabled" in body:
        await offload(people.set_disabled, state, user_id, bool(body["disabled"]))   # off: signed out everywhere at once
        await offload(audit.record, request, user, "Disabled account" if body["disabled"] else "Enabled account", email)
    if "password" in body:
        if password_problem(str(body["password"])):
            raise HTTPException(400, password_problem(str(body["password"])))
        await state.db.arun("UPDATE users SET password_hash = ? WHERE id = ?", (await new_hash(str(body["password"])), user_id))
        if user_id != user["id"]:
            await state.db.arun("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            state.hub.drop(user_id)
        await offload(audit.record, request, user, "Set a new password", email)
    if body.get("mfa_off"):
        await state.db.arun("UPDATE users SET mfa_enabled = 0, mfa_secret = '', mfa_step = 0, mfa_recovery = '[]' WHERE id = ?", (user_id,))
        await state.db.arun("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        state.hub.drop(user_id)
        await offload(audit.record, request, user, "Turned off two-step sign-in", email)
    return {"ok": True, "credits": await offload(state.credits.balance, user_id)}


# ---------------------------------------------------------------- jobs

def job_filter(status="", q="", org="", project="", slowest=""):
    """The WHERE of the Jobs list and its export (jobs j, users u): `status` active, done, failed, cancelled or empty
    for all; `q` the job's name or model or the person's name or email; `org` an organization's ref, or "none" for the
    jobs of no organization (older ones); `project` a project's id: its own jobs and its modules' (Task 35A fix 16);
    `slowest` the step that took longest (Task 56: job_steps.SLOWEST). Returns (clause, params)."""
    where, params = [], []
    if status == "active":
        where.append("j.status IN ('queued', 'running')")
    elif status in ("done", "failed", "cancelled"):
        where.append("j.status = ?")
        params.append(status)
    if q.strip():
        where.append("(j.name LIKE ? ESCAPE '\\' OR j.workflow LIKE ? ESCAPE '\\' OR u.name LIKE ? ESCAPE '\\' OR u.email LIKE ? ESCAPE '\\')")
        params += [_like(q)] * 4
    if org == "none":
        where.append("j.org_id IS NULL")
    elif org.strip():
        where.append("j.org_id = (SELECT id FROM organizations WHERE ref = ?)")
        params.append(org.strip())
    if str(project).strip().isdigit():
        where.append("j.project_id IN (SELECT id FROM projects WHERE id = ? OR parent_id = ?)")
        params += [int(project)] * 2
    if slowest in job_steps.SLOWEST:
        where.append("j.slowest_step = ?")
        params.append(slowest)
    return ("WHERE " + " AND ".join(where) if where else ""), params


def sees_orgs(user):
    """Whether this console role may see organizations' names and refs outside their own section (Task 35A review):
    those who read organizations (admins) or the credit log (which names them: Finance, Support). A Moderator never
    saw an organization's name, and still doesn't."""
    return staff.sees(user["role"], "organizations") or staff.sees(user["role"], "credits")


@router.get("/jobs/filters")
async def job_filters(request: Request, org: str = "", user: dict = Depends(admin_user)):
    """What the Jobs list's filters offer: every organization (deleted ones too, their jobs stay, for those who read
    organizations), and the projects of `org` (its top-level projects, not their modules), with how many jobs each
    has. Nothing for a role that doesn't see organizations (sees_orgs)."""
    db = request.app.state.db
    if not sees_orgs(user):
        return {"organizations": [], "projects": []}
    deleted = "" if staff.sees(user["role"], "organizations") else "WHERE o.deleted IS NULL "
    organizations = await db.aall("SELECT o.ref, o.name, o.deleted FROM organizations o " + deleted +
                                  "ORDER BY lower(o.name), o.id LIMIT 1000")
    projects = []
    if org.strip() and org != "none":
        projects = await db.aall(
            "SELECT p.id, p.ref, p.name, p.deleted IS NOT NULL AS deleted, (SELECT COUNT(*) FROM jobs j WHERE j.project_id IN "
            "(SELECT m.id FROM projects m WHERE m.id = p.id OR m.parent_id = p.id)) AS jobs "
            "FROM projects p JOIN organizations o ON o.id = p.org_id WHERE o.ref = ? AND p.parent_id IS NULL "
            "ORDER BY lower(p.name), p.id LIMIT 1000", (org.strip(),))
    return {"organizations": organizations, "projects": projects}


@router.get("/jobs")
async def list_jobs(request: Request, status: str = "", q: str = "", org: str = "", project: str = "", offset: int = 0,
                    slowest: str = "", user: dict = Depends(admin_user)):
    """Every user's jobs, newest first, 50 at a time, as job_filter says, each with its organization and project (the
    project a module is in), and its slowest step and how long it took (Task 56)."""
    state = request.app.state
    orgs_shown = sees_orgs(user)
    if not orgs_shown:   # no filtering by what this role can't see
        org = project = ""
    clause, params = job_filter(status, q, org, project, slowest)
    total = (await state.db.aone("SELECT COUNT(*) n FROM jobs j JOIN users u ON u.id = j.user_id " + clause, params))["n"]
    jobs = await state.db.aall(
        "SELECT j.id, j.name, j.workflow, j.summary, j.status, j.error, j.cost, j.created, j.started, j.finished, "
        "j.steps AS step_record, j.slowest_step, u.id AS user_id, u.name AS user_name, u.email AS user_email, o.ref AS org_ref, o.name AS org_name, "
        "COALESCE(top.id, p.id) AS project_id, COALESCE(top.name, p.name) AS project_name "
        "FROM jobs j JOIN users u ON u.id = j.user_id LEFT JOIN organizations o ON o.id = j.org_id "
        "LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN projects top ON top.id = p.parent_id "
        "{} ORDER BY j.created DESC LIMIT 50 OFFSET ?".format(clause), params + [max(0, offset)])
    for job in jobs:
        live = state.jobs.live.get(job["id"], {})
        took = job_steps.lengths(dict(job, steps=job.pop("step_record", None)))   # the record, never sent as it is
        job.update(step=live.get("step", 0), steps=live.get("steps", 0), clip=live.get("clip", 0),
                   clips=live.get("clips", 0), node=live.get("node", ""), explained=errors.explain(job["error"]),
                   slowest_seconds=took.get(job["slowest_step"]) if job["slowest_step"] else None)
        if not orgs_shown:
            job.pop("org_ref", None)
            job.pop("org_name", None)
    return {"jobs": jobs, "total": total, "orgs_shown": orgs_shown, "step_names": list(job_steps.SLOWEST)}


@router.get("/jobs/{job_id}")
async def job_detail(job_id: str, request: Request, user: dict = Depends(admin_user)):
    db = request.app.state.db
    job = await db.aone("SELECT j.*, u.name AS user_name, u.email AS user_email FROM jobs j JOIN users u ON u.id = j.user_id "
                 "WHERE j.id = ?", (job_id,))
    if job is None:
        raise HTTPException(404, "No such job.")
    job["settings"] = json.loads(job["settings"])
    job["items"] = await db.aall("SELECT id, kind, name, filename, size FROM generations WHERE job_id = ?", (job_id,))
    job["explained"] = errors.explain(job["error"])
    # Task 56: where its time went, the usual length of each step for its model, and since when steps are recorded
    since = await offload(job_steps.recorded_from, db)
    job["time"] = job_steps.timeline(job, since=since)
    job["usual"] = await offload(job_steps.usual_kept, db, job["workflow"], job["id"]) if job["time"] else {}
    job["recorded_from"] = since
    job["now"] = time.time()
    job.pop("steps", None)
    return job


@router.post("/jobs/{job_id}/front")
async def job_to_front(job_id: str, request: Request, user: dict = Depends(admin_user)):
    """Put a waiting job ahead of the others."""
    state = request.app.state
    job = await state.db.aone("SELECT j.status, j.name, u.email FROM jobs j JOIN users u ON u.id = j.user_id WHERE j.id = ?", (job_id,))
    if job is None:
        raise HTTPException(404, "No such job.")
    if job["status"] != "queued":
        raise HTTPException(400, "Only a waiting job can be moved.")
    await offload(state.jobs.to_front, job_id)
    await offload(audit.record, request, user, "Moved a job to the front", job["email"], job["name"])
    return {"ok": True}


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Run a failed or cancelled job again, for its user, with the same settings. Its first run was refunded, so the
    retry is charged like a new job, unless the admin makes it free ({"free": true}) when the failure was the studio's."""
    state = request.app.state
    job = await state.db.aone("SELECT j.*, u.email, u.disabled FROM jobs j JOIN users u ON u.id = j.user_id WHERE j.id = ?", (job_id,))
    if job is None:
        raise HTTPException(404, "No such job.")
    if job["status"] not in ("failed", "cancelled"):
        raise HTTPException(400, "Only a failed or cancelled job can be run again.")
    if job["disabled"]:
        raise HTTPException(400, "This user's account is disabled.")
    free = body.get("free") is True
    cost = 0 if free else job["cost"]
    # Paid by the organization of the job's project, for its person (a Studio admin decides it: not held to their limits;
    # the balance holds). One in an older project or none is run again only for free, and nothing paid is sent for it.
    payer = await offload(state.credits.payer_for, {"id": job["user_id"]}, job["project_id"]) if cost else None
    # past the person's limits only on a Studio admin's word; another staff role's run again holds them as any job does
    new_id = await offload(state.jobs.add, job["user_id"], job["name"], job["workflow"], json.loads(job["settings"]), job["summary"],
                            job["est_seconds"], cost, job["project_id"], job["seconds_requested"], payer=payer,
                            note="Run again by an admin", cap=user["role"] != "admin")
    await offload(audit.record, request, user, "Ran a job again", job["email"], "{} · {}".format(job["name"], "free" if free else "{} cr".format(units.shown(cost))))
    return {"id": new_id, "credits": cost}


@router.put("/queue")
async def pause_queue(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Pause or resume the renders. A job already running finishes; edits and motion graphics keep running."""
    paused = body.get("paused") is True
    await offload(request.app.state.jobs.pause, paused)
    await offload(audit.record, request, user, "Paused the renders" if paused else "Resumed the renders")
    return {"paused": paused}


@router.delete("/jobs/{job_id}")
async def cancel_job(job_id: str, request: Request, confirm: bool = False, user: dict = Depends(admin_user)):
    """Cancel any user's waiting or running job. The user gets the credits back, except for a paid model's clip that was
    sent: it is made and charged anyway, so the answer is a 409 asking first, and with `confirm` the studio only stops
    waiting for it (jobs.JobManager.remove)."""
    from ..jobs import StillCharged
    state = request.app.state
    job = await state.db.aone("SELECT j.user_id, j.status, j.name, u.email FROM jobs j JOIN users u ON u.id = j.user_id WHERE j.id = ?", (job_id,))
    if job is None:
        raise HTTPException(404, "No such job.")
    if job["status"] not in ("queued", "running"):
        raise HTTPException(400, "This job has already finished.")
    try:
        await offload(state.jobs.remove, job["user_id"], job_id, confirm)
    except StillCharged as asked:
        raise HTTPException(409, str(asked), headers={"X-Scene-Confirm": "still-charged"})
    await offload(audit.record, request, user, "Stopped waiting for a paid job" if confirm else "Cancelled a job", job["email"], job["name"])
    return {"ok": True}


# ---------------------------------------------------------------- library (all users)

def _item(request, item_id):
    row = request.app.state.db.one(
        "SELECT g.*, u.name AS user_name, u.email AS user_email FROM generations g JOIN users u ON u.id = g.user_id "
        "WHERE g.id = ?", (item_id,))
    if row is None:
        raise HTTPException(404, "No such item.")
    return row, request.app.state.outputs.folder(row["user_id"]) / row["filename"]


@router.get("/library")
async def list_library(request: Request, kind: str = "", q: str = "", owner: str = "", project: str = "", offset: int = 0,
                       user: dict = Depends(admin_user)):
    """Every user's items. `owner` is a user id; `project` is a project id or "none"."""
    where, params = [], []
    if kind in KINDS:
        where.append("g.kind = ?")
        params.append(kind)
    if owner.isdigit():
        where.append("g.user_id = ?")
        params.append(int(owner))
    if project == "none":
        where.append("g.project_id IS NULL")
    elif project.isdigit():
        where.append("g.project_id = ?")
        params.append(int(project))
    if q.strip():
        where.append("(g.name LIKE ? ESCAPE '\\' OR g.settings::text LIKE ? ESCAPE '\\' OR u.name LIKE ? ESCAPE '\\' OR u.email LIKE ? ESCAPE '\\')")
        params += [_like(q)] * 4
    clause = "WHERE " + " AND ".join(where) if where else ""
    db = request.app.state.db
    total = (await db.aone("SELECT COUNT(*) n FROM generations g JOIN users u ON u.id = g.user_id " + clause, params))["n"]
    items = await db.aall(
        "SELECT g.id, g.job_id, g.kind, g.name, g.filename, g.workflow, g.summary, g.seconds, g.size, g.created, g.settings, "
        "g.context, g.project_id, p.name AS project_name, j.cost, u.id AS user_id, u.name AS user_name, u.email AS user_email "
        "FROM generations g JOIN users u ON u.id = g.user_id LEFT JOIN projects p ON p.id = g.project_id "
        "LEFT JOIN jobs j ON j.id = g.job_id {} ORDER BY g.created DESC LIMIT 50 OFFSET ?".format(clause),
        params + [max(0, offset)])
    for item in items:
        item["settings"] = json.loads(item["settings"])
        item["context"] = json.loads(item["context"])
    return {
        "items": items, "total": total,
        # What the filters offer: people who have items, and their projects.
        "owners": await db.aall("SELECT u.id, u.name, u.email, COUNT(*) AS items FROM generations g JOIN users u ON u.id = g.user_id "
                         "GROUP BY u.id ORDER BY lower(u.name)"),
        # a project's Assets is named as its project's Assets, never as a module of its own
        "projects": await db.aall("SELECT p.id, CASE WHEN p.kind = 'assets' THEN pp.name || ' › Assets' ELSE p.name END AS name, p.user_id, "
                                  "u.name AS user_name FROM projects p JOIN users u ON u.id = p.user_id LEFT JOIN projects pp ON pp.id = p.parent_id "
                                  "ORDER BY lower(COALESCE(pp.name, p.name)), p.kind DESC, lower(p.name)"),
    }


@router.get("/library/{item_id}/file")
async def library_file(item_id: int, request: Request, download: bool = False, user: dict = Depends(admin_user)):
    _, path = await offload(_item, request, item_id)
    if not path.is_file():
        raise HTTPException(404, "The file is missing from storage.")
    return FileResponse(path, filename=path.name if download else None)


@router.get("/library/{item_id}/poster")
async def library_poster(item_id: int, request: Request, user: dict = Depends(admin_user)):
    return await poster_response(request, (await offload(_item, request, item_id))[1])


@router.delete("/library/{item_id}")
async def delete_library_item(item_id: int, request: Request, user: dict = Depends(admin_user)):
    """Remove an item from its owner's library. An approved item is locked here too (Task 57): its project's Manager or
    above unlocks it first. Content that breaks the rules is removed with Moderation's "removed", which still works."""
    row, path = await offload(_item, request, item_id)
    approval.refuse_locked(row)
    # the row first, only while it is not approved (approved meanwhile: refused, nothing removed), then its files
    if await request.app.state.db.aone("DELETE FROM generations WHERE id = ? AND approval <> 'approved' RETURNING id", (item_id,)) is None:
        still = await request.app.state.db.aone("SELECT name, approval FROM generations WHERE id = ?", (item_id,))
        if still is None:   # deleted meanwhile
            raise HTTPException(404, "No such item.")
        approval.refuse_locked(still)   # approved meanwhile
        raise HTTPException(409, "It changed meanwhile. Look again.")
    await offload(approval.forget, request.app.state.db, [item_id])
    await offload(media.remove_result, path)
    state = request.app.state   # what the Premiere export keeps of it goes too (layers.py)
    await offload(layers.forget_item, await offload(state.outputs.folder, row["user_id"]), state.jobs.tmp_dir / "premiere-layers",
                  row["user_id"], item_id)
    from .library import tell_items   # Task 47: everyone in its project takes it out of their lists (its maker in none)
    await offload(tell_items, state, row["project_id"], {"what": "deleted", "ids": [item_id]}, row["user_id"])
    await offload(audit.record, request, user, "Deleted a library item", row["user_email"], row["name"])
    return {"ok": True}



# ---------------------------------------------------------------- the Home page's showcase (showcase.py)

def _showcase(request):
    data = showcase.load(request.app.state.db)
    return {"sections": data["sections"], "items": data["items"], "limit": showcase.MAX_ITEMS}


@router.get("/showcase")
async def get_showcase(request: Request, user: dict = Depends(admin_user)):
    return await offload(_showcase, request)


@router.post("/showcase")
async def add_to_showcase(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Put a library item on every user's Home page: {item_id, section?, name?}. Its file is copied."""
    try:
        row, path = await offload(_item, request, int(body.get("item_id") or 0))
        item = await offload(showcase.add, request.app.state.db, request.app.state.showcase_dir, row, path, body.get("section") or "", body.get("name") or "")
    except (TypeError, ValueError) as error:
        raise HTTPException(400, str(error) or "No such item.")
    await offload(audit.record, request, user, "Added to the Home page", row["user_email"], item["name"])
    return await offload(_showcase, request)


@router.post("/showcase/upload")
async def upload_to_showcase(request: Request, user: dict = Depends(admin_user)):
    """Upload a picture or a video for "Made on Scene.ai" (Task 35A fix 14: the console fills every place by upload
    only, never from anyone's library). Multipart "file", "name"?, "section"?. Converted as the site media are (a video
    web-ready and muted, at most 30 s, its poster beside it; a picture a WebP), into the showcase's folder, at its end."""
    from . import site_media as site_media_api
    from .. import site_media
    state = request.app.state
    source = made = None
    try:
        try:
            await offload(showcase.room_left, state.db)
        except showcase.ShowcaseError as error:
            raise HTTPException(400, str(error))
        try:
            length = int(request.headers.get("content-length") or "")
        except ValueError:
            raise HTTPException(411, "The upload's size was not given. Reload the page and try again.")
        if length > site_media.MAX_VIDEO_BYTES + site_media_api.FORM_SLACK:
            raise HTTPException(413, "This file is larger than {} MB, the most a video may be.".format(
                site_media.MAX_VIDEO_BYTES // site_media.MB))
        async with site_media_api._receiving_gate():
            form = await request.form(max_files=1, max_fields=4)
            try:
                upload = form.get("file")
                if not hasattr(upload, "filename"):
                    raise HTTPException(400, "Choose a file to upload.")
                words = {k: form.get(k) if isinstance(form.get(k), str) else "" for k in ("name", "section")}
                kind, suffix = site_media.kind_of(upload.filename)
                label = site_media.display_name(upload.filename)
                if (upload.size or 0) > site_media.most_bytes(kind):
                    raise site_media.too_large(label, kind)
                source = await asyncio.to_thread(site_media.receive, upload.file, state.site_media_work, suffix,
                                                 site_media.most_bytes(kind), label, kind)
            finally:
                await form.close()
        made = await asyncio.to_thread(site_media.make, source, kind, suffix, label, state.showcase_dir, state.site_media_work)
        try:
            item = await offload(showcase.add_upload, state.db, made, words["section"], words["name"])
        except showcase.ShowcaseError as error:
            await asyncio.to_thread(site_media.delete_files, state.showcase_dir, made)
            raise HTTPException(400, str(error))
        finally:
            site_media.made_listed(made["key"])
    except site_media.SiteMediaError as error:
        raise site_media_api._refused(error)
    finally:
        if source is not None:
            await asyncio.to_thread(source.unlink, True)
    await offload(audit.record, request, user, "Uploaded to the Home page", item["section"] or "All",
                  "{} ({}, {} × {}) as {}".format(item["name"], item["kind"], item["width"], item["height"], item["key"]))
    return await offload(_showcase, request)


@router.put("/showcase")
async def change_showcase(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Sections, order, names and sections of the items: see showcase.change."""
    items = body.get("items")
    if items is not None and not (isinstance(items, list) and all(isinstance(i, dict) for i in items)):
        raise HTTPException(400, "items is a list of {key, name?, section?, show_prompt?}.")
    if "sections" in body and not isinstance(body["sections"], list):
        raise HTTPException(400, "sections is a list of names.")
    await offload(showcase.change, request.app.state.db, body)
    await offload(audit.record, request, user, "Changed the Home page")
    return await offload(_showcase, request)


@router.delete("/showcase/{key}")
async def remove_from_showcase(key: str, request: Request, user: dict = Depends(admin_user)):
    try:
        item = await offload(showcase.remove, request.app.state.db, request.app.state.showcase_dir, key)
    except showcase.ShowcaseError as error:
        raise HTTPException(404, str(error))
    await offload(audit.record, request, user, "Took off the Home page", "", item["name"])
    return await offload(_showcase, request)


@router.get("/showcase/{key}/file")
async def showcase_file(key: str, request: Request, user: dict = Depends(admin_user)):
    item = await offload(showcase.find, request.app.state.db, key)
    path = item and showcase.path_of(request.app.state.showcase_dir, item)
    if not path or not path.is_file():
        raise HTTPException(404, "No such item on the Home page.")
    return FileResponse(path)


@router.get("/showcase/{key}/poster")
async def showcase_poster(key: str, request: Request, user: dict = Depends(admin_user)):
    item = await offload(showcase.find, request.app.state.db, key)
    if not item:
        raise HTTPException(404, "No such item on the Home page.")
    return await poster_response(request, showcase.path_of(request.app.state.showcase_dir, item))

# ---------------------------------------------------------------- credits

# Every reason the credit log names: an organization's charges, refunds and grants, and a person's old rows (welcome,
# invite and admin grant credits from before organizations, and "old credits closed").
REASONS = ("generation", "agent", "refund", "admin grant", "welcome", "invite", "old credits closed")


PERIODS = ("today", "7d", "month", "all")
CREDIT_PAGE = 50


def period_bounds(state, period="", start="", end=""):
    """The [from, to) of a credit log's date filter, in seconds, in the studio's time zone (Task 35A fix 7): "today",
    "7d" (today and the six days before), "month" (this calendar month), or a custom `start` and `end` (YYYY-MM-DD,
    both days included; either may be left out). None for no bound. A date that isn't one is refused."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    day, tomorrow, month, later = state.credits.periods()
    if period == "today":
        return day, tomorrow
    if period == "7d":
        zone = ZoneInfo(state.db.time_zone)
        first = datetime.fromtimestamp(day, zone).date() - timedelta(days=6)
        return datetime(first.year, first.month, first.day, tzinfo=zone).timestamp(), tomorrow
    if period == "month":
        return month, later
    if not (start or end):
        return None, None
    zone = ZoneInfo(state.db.time_zone)

    def midnight(text, after=False):
        if not text:
            return None
        try:
            found = date.fromisoformat(str(text)[:10])
        except ValueError:
            raise HTTPException(400, "A date is written YYYY-MM-DD, for example 2026-12-28.")
        found += timedelta(days=1 if after else 0)
        return datetime(found.year, found.month, found.day, tzinfo=zone).timestamp()
    low, high = midnight(start), midnight(end, after=True)
    if low is not None and high is not None and low >= high:
        raise HTTPException(400, "The first day is after the last day.")
    return low, high


def credit_filter(state, reason="", q="", org="", period="", start="", end=""):
    """The WHERE of the credit log and its export (credit_events c, users u, organizations o): `reason` one of REASONS,
    or "before" (the rows of a person's own credits, from before organizations: sign-up, invite, admin grants and
    their closing); `q` a person's name or email or an organization's name or ref; `org` one organization's ref; and
    the dates of period_bounds. Returns (clause, params), the clause "" or "WHERE ..."."""
    where, params = [], []
    if reason in REASONS:
        where.append("c.reason = ?")
        params.append(reason)
    elif reason == "before":
        where.append("c.org_id IS NULL")
    if q.strip():
        where.append("(u.name ILIKE ? ESCAPE '\\' OR u.email ILIKE ? ESCAPE '\\' OR o.name ILIKE ? ESCAPE '\\' OR o.ref = ?)")
        params += [_like(q)] * 3 + [q.strip()]
    if org.strip():
        where.append("o.ref = ?")
        params.append(org.strip())
    low, high = period_bounds(state, period, start, end)
    if low is not None:
        where.append("c.created >= to_timestamp(?)")
        params.append(low)
    if high is not None:
        where.append("c.created < to_timestamp(?)")
        params.append(high)
    return ("WHERE " + " AND ".join(where) if where else ""), params


CREDIT_JOINS = ("FROM credit_events c JOIN users u ON u.id = c.user_id LEFT JOIN jobs j ON j.id = c.job_id "
                "LEFT JOIN organizations o ON o.id = c.org_id ")


@router.get("/credits")
async def credit_log(request: Request, reason: str = "", q: str = "", org: str = "", period: str = "", start: str = "",
                     end: str = "", offset: int = 0, only: str = "", user: dict = Depends(admin_user)):
    """The credit log, 50 events a page from `offset`, newest first, of every organization and person, with the
    organization that paid (empty for a person's own old credits), filtered as credit_filter says (Task 35A: the
    Organizations section's Credit log tab, and an organization's own log). `total` is how many match and `matched`
    their sum. The summary is the whole studio's, whatever the filter."""
    state = request.app.state
    db = state.db
    clause, params = credit_filter(state, reason, q, org, period, start, end)

    def total(condition):
        return db.one("SELECT SUM(amount) n FROM credit_events WHERE " + condition)["n"] or 0

    summary = {"welcome": await offload(total, "reason = 'welcome'"),
               "granted": await offload(total, "reason = 'admin grant' AND org_id IS NOT NULL"),
               "charged": -await offload(total, "reason IN ('generation', 'agent')"), "refunded": await offload(total, "reason = 'refund'"),
               "held": (await db.aone("SELECT SUM(credits) n FROM organizations WHERE deleted IS NULL"))["n"] or 0,
               "people_held": (await db.aone("SELECT SUM(credits) n FROM users"))["n"] or 0}
    if only == "summary":   # the Organizations section's tiles
        return {"summary": summary}
    counted = await db.aone("SELECT COUNT(*) n, COALESCE(SUM(c.amount), 0) amount " + CREDIT_JOINS + clause, params)
    return {
        "events": await db.aall(
            "SELECT c.id, c.amount, c.reason, c.note, c.job_id, c.created, c.charged_at, c.model, c.cost_usd, "
            "u.name AS user_name, u.email AS user_email, o.ref AS org_ref, o.name AS org_name, "
            "j.name AS job_name, j.workflow, (j.provider->>'cost_usd')::double precision AS job_cost_usd "
            + CREDIT_JOINS + clause + " ORDER BY c.id DESC LIMIT ? OFFSET ?", params + [CREDIT_PAGE, max(0, offset)]),
        "total": counted["n"], "matched": counted["amount"], "page": CREDIT_PAGE,
        "reasons": list(REASONS), "summary": summary,
    }


# ---------------------------------------------------------------- organizations' credits (Task 5)

ORG_SORT = {"balance": "o.credits", "name": "lower(o.name)", "used": "used_month", "members": "members", "created": "o.created"}


@router.get("/organizations")
async def organizations_list(request: Request, sort: str = "balance", order: str = "asc", q: str = "", user: dict = Depends(admin_user)):
    """Every organization not deleted, with its owner, members, balance and use this month (charges less refunds, in the
    studio's time zone), sortable (`sort`: balance, name, used, members, created) so the empty ones come first."""
    db = request.app.state.db
    _, _, month, later = await offload(request.app.state.credits.periods)
    where, params = "", [month, later]
    if q.strip():
        where, params = "AND (o.name ILIKE ? OR o.ref = ?) ", params + [_like(q), q.strip()]
    rows = await db.aall(
        "SELECT o.id, o.ref, o.name, o.credits, o.created, o.switched_off, w.name AS owner_name, w.email AS owner_email, "
        "o.plan_id, o.plan_name, o.plan_given, "   # the plan it has (Task 29 Fix 7), shown in its row
        "(SELECT COUNT(*) FROM organization_members x WHERE x.org_id = o.id) AS members, "
        "(SELECT COUNT(*) FROM projects p WHERE p.org_id = o.id) AS projects, "
        "(SELECT GREATEST(0, -COALESCE(SUM(c.amount), 0)) FROM credit_events c WHERE c.org_id = o.id AND c.reason IN ('generation', 'agent', 'refund') "
        "AND COALESCE(c.charged_at, c.created) >= to_timestamp(?) AND COALESCE(c.charged_at, c.created) < to_timestamp(?)) AS used_month "
        "FROM organizations o LEFT JOIN organization_members m ON m.org_id = o.id AND m.role = 'owner' LEFT JOIN users w ON w.id = m.user_id "
        "WHERE o.deleted IS NULL " + where + "ORDER BY {} {}, o.id LIMIT 500".format(ORG_SORT.get(sort, "o.credits"), "DESC" if order == "desc" else "ASC"),
        params)
    for row in rows:   # the day its plan was given, in the studio's time zone (Task 29 Fix 7)
        row["plan_given_words"] = org_plan.given_words(row["plan_given"], db.time_zone)
    return {"organizations": rows}


async def _org_row(db, ref):
    row = await db.aone("SELECT * FROM organizations WHERE ref = ?", (ref,))
    if row is None:
        raise HTTPException(404, "No such organization.")
    return row


@router.get("/organizations/{ref}/usage")
async def organization_detail(ref: str, request: Request, user: dict = Depends(admin_user)):
    """One organization for the console: its balance, people (role, used today and this month), and use by person and
    model with our real cost in dollars (agent messages: their tokens; jobs: what the provider charged), and its log."""
    state, db = request.app.state, request.app.state.db
    org = await _org_row(db, ref)
    day, tomorrow, month, later = await offload(state.credits.periods)
    people_ = await db.aall(
        "SELECT m.user_id, m.role, m.joined, u.name, u.email, "
        "GREATEST(0, -COALESCE(SUM(c.amount) FILTER (WHERE COALESCE(c.charged_at, c.created) >= to_timestamp(?) "
        "AND COALESCE(c.charged_at, c.created) < to_timestamp(?)), 0)) AS used_today, "
        "GREATEST(0, -COALESCE(SUM(c.amount) FILTER (WHERE COALESCE(c.charged_at, c.created) >= to_timestamp(?) "
        "AND COALESCE(c.charged_at, c.created) < to_timestamp(?)), 0)) AS used_month "
        "FROM organization_members m JOIN users u ON u.id = m.user_id LEFT JOIN credit_events c ON c.org_id = m.org_id "
        "AND c.user_id = m.user_id AND c.reason IN ('generation', 'agent', 'refund') WHERE m.org_id = ? "
        "GROUP BY m.user_id, m.role, m.joined, u.name, u.email ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 WHEN 'manager' THEN 1 WHEN 'member' THEN 2 ELSE 3 END, u.name",
        (day, tomorrow, month, later, org["id"]))
    usage = await db.aall(
        "SELECT u.name, u.email, COALESCE(c.model, j.workflow, c.reason) AS model, -SUM(c.amount) AS credits, "
        "SUM(COALESCE(c.cost_usd, CASE WHEN c.amount < 0 THEN (j.provider->>'cost_usd')::double precision END)) AS cost_usd, "
        "COUNT(*) AS events, MAX(c.created) AS last "
        "FROM credit_events c JOIN users u ON u.id = c.user_id LEFT JOIN jobs j ON j.id = c.job_id "
        "WHERE c.org_id = ? AND c.reason IN ('generation', 'agent', 'refund') GROUP BY u.name, u.email, COALESCE(c.model, j.workflow, c.reason) "
        "ORDER BY credits DESC LIMIT 500", (org["id"],))
    log = await db.aall(
        "SELECT c.id, c.amount, c.reason, c.note, c.created, c.charged_at, c.model, c.cost_usd, c.job_id, u.name AS user_name, "
        "u.email AS user_email, j.workflow, (j.provider->>'cost_usd')::double precision AS job_cost_usd FROM credit_events c "
        "JOIN users u ON u.id = c.user_id LEFT JOIN jobs j ON j.id = c.job_id WHERE c.org_id = ? ORDER BY c.id DESC LIMIT 300",
        (org["id"],))
    return {"organization": dict({k: org[k] for k in ("ref", "name", "credits", "created", "switched_off", "deleted", "member_day",
                                                      "member_month", "admin_day", "admin_month", "model_source")},
                                 **org_plan.console_row(org, db.time_zone)),
            "people": people_, "usage": usage, "log": log}


@router.get("/organizations/{ref}/people/{user_id}")
async def organization_person(ref: str, user_id: int, request: Request, user: dict = Depends(admin_user)):
    """One person's use in one organization (Task 35A fix 6, the part of their page opened from its People): by model,
    the credits, our real cost in dollars, how many times and the last, as "Who used what" said it; with their role
    there (None once they left: what they used stays)."""
    db = request.app.state.db
    org = await _org_row(db, ref)
    person = await db.aone("SELECT id, name, email FROM users WHERE id = ?", (user_id,))
    if person is None:
        raise HTTPException(404, "No such user.")
    role = await db.aone("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], user_id))
    usage = await db.aall(
        "SELECT COALESCE(c.model, j.workflow, c.reason) AS model, -SUM(c.amount) AS credits, "
        "SUM(COALESCE(c.cost_usd, CASE WHEN c.amount < 0 THEN (j.provider->>'cost_usd')::double precision END)) AS cost_usd, "
        "COUNT(*) AS events, MAX(c.created) AS last "
        "FROM credit_events c LEFT JOIN jobs j ON j.id = c.job_id "
        "WHERE c.org_id = ? AND c.user_id = ? AND c.reason IN ('generation', 'agent', 'refund') "
        "GROUP BY COALESCE(c.model, j.workflow, c.reason) ORDER BY credits DESC LIMIT 500", (org["id"], user_id))
    return {"organization": {"ref": org["ref"], "name": org["name"]}, "person": person,
            "role": role["role"] if role else None, "usage": usage}


# ---------------------------------------------------------------- Join (31 Dec: one admin, org_join_emails)

@router.get("/organizations/{ref}/join")
async def organization_join_state(ref: str, request: Request, user: dict = Depends(admin_user)):
    """Whether the signed-in admin may join organizations (admin_join.allowed); if so, their role here and its projects."""
    from .. import admin_join
    if not admin_join.allowed(request.app.state.settings, user):
        return {"allowed": False}
    return await offload(admin_join.state, request.app.state.db, ref, user["id"])


@router.post("/organizations/{ref}/join")
async def organization_join(ref: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """The admin joins the organization as a listed member ({role}: manager, member or viewer), or changes their role."""
    from .. import admin_join
    state = request.app.state
    admin_join.require(state.settings, user)
    org, was = await offload(admin_join.join, state.db, ref, user, str(body.get("role") or ""))
    role = orgs_labels(body.get("role"))
    await offload(audit.record, request, user, "Joined an organization" if was is None else "Changed own role in an organization",
                  org["ref"], "{} as {}".format(org["name"], role))
    return await offload(admin_join.state, state.db, ref, user["id"])


@router.post("/organizations/{ref}/leave")
async def organization_leave(ref: str, request: Request, user: dict = Depends(admin_user)):
    from .. import admin_join
    state = request.app.state
    admin_join.require(state.settings, user)
    org = await offload(admin_join.leave, state.db, ref, user["id"])
    await offload(audit.record, request, user, "Left an organization", org["ref"], org["name"])
    return await offload(admin_join.state, state.db, ref, user["id"])


@router.post("/organizations/{ref}/projects/{project_id}/join")
async def organization_project_join(ref: str, project_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """The admin joins one of the organization's projects ({role}: viewer, creator or manager)."""
    from .. import admin_join
    state = request.app.state
    admin_join.require(state.settings, user)
    org, project = await offload(admin_join.join_project, state.db, ref, project_id, user, str(body.get("role") or ""))
    await offload(audit.record, request, user, "Joined a project", org["ref"],
                  "{} in {} as {}".format(project["name"], org["name"], str(body.get("role"))))
    return await offload(admin_join.state, state.db, ref, user["id"])


@router.post("/organizations/{ref}/projects/{project_id}/leave")
async def organization_project_leave(ref: str, project_id: int, request: Request, user: dict = Depends(admin_user)):
    from .. import admin_join
    state = request.app.state
    admin_join.require(state.settings, user)
    org, project = await offload(admin_join.leave_project, state.db, ref, project_id, user["id"])
    await offload(audit.record, request, user, "Left a project", org["ref"], "{} in {}".format(project["name"], org["name"]))
    return await offload(admin_join.state, state.db, ref, user["id"])


def orgs_labels(role):
    from .. import orgs
    return orgs.LABELS.get(str(role or ""), str(role or ""))


@router.post("/organizations/{ref}/credits")
async def organization_credits(ref: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Add credits to an organization, or take them (a negative amount; never below 0), with a note. The only way credits
    are given (Task 5). Audited; its people's open pages see the new balance.

    From a plan (Task 29 Fix 7): {"plan": id, "expect": the plan_seq the console saw, "amount" and "price_inr" as it
    showed them, "note"}: the plan's credits and bonus are added and it becomes the organization's current plan, in one
    transaction (org_plan.give). A free amount, or taking credits, never changes the current plan."""
    state = request.app.state
    org = await _org_row(state.db, ref)
    note = " ".join(str(body.get("note") or "").split())[:200]
    if not note:
        raise HTTPException(400, "Write a note: it shows in the credit log.")
    if body.get("plan") is not None:
        # a plan has its own cap (org_plan.PLAN_MOST), not the free amount's: its amount is checked against the plan.
        # Task 34: "open_models" (the tick box, for an organization on ComfyUI models only) changes it to Both in the
        # same transaction; the audit line names both.
        from .. import model_rules, orgs
        report = {}
        made, balance, plan = await offload(org_plan.give, state.db, state.credits, org["id"], body["plan"], user["id"], note,
                                            body.get("expect"), body.get("amount"), body.get("price_inr"), None,
                                            body.get("open_models") is True, report)
        opened = report.get("models_opened", False)
        if opened:   # its people's open pages first (a failed audit write never leaves them untold): paid models are theirs now
            for person in await offload(orgs.user_ids, state.db, org["id"]):
                state.say(person, {"org_changed": ref})
                state.notify(person, org=org["id"])   # Task 47: that organization's credits (org_changed reloads the rest)
        await offload(audit.record, request, user, "Gave a plan to an organization", "{} ({})".format(org["name"], ref),
                      "{} · ₹{} · +{} · {}{}".format(plan["name"], "{:,.2f}".format(plan["price_inr"]).rstrip("0").rstrip("."),
                                                       units.credits_text(made), note,
                                                       " · models: {} → {}".format(model_rules.WORDS["comfyui"], model_rules.WORDS["both"])
                                                       if opened else ""))
        if opened:   # also under Task 31's action, so every change of an organization's models is found by one name
            await offload(audit.record, request, user, "Changed which models an organization may use",
                          "{} ({})".format(org["name"], ref),
                          "{} → {}; with plan {}".format(model_rules.WORDS["comfyui"], model_rules.WORDS["both"], plan["name"]))
        return {"credits": balance, "made": made, "plan": plan, "models_opened": opened,
                **({"model_source": "both"} if opened else {})}
    amount = people.credits_amount(body.get("amount"))   # a whole number, never 0
    made, balance = await offload(state.credits.grant, org["id"], amount, user["id"], note)
    await offload(audit.record, request, user, "Added credits to an organization" if made >= 0 else "Took credits from an organization",
                  "{} ({})".format(org["name"], ref), "{}{}{}".format("+" if made > 0 else "", units.credits_text(made), " · " + note if note else ""))
    return {"credits": balance, "made": made}


@router.post("/organizations/{ref}/plan/clear")
async def organization_plan_clear(ref: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """The organization has no plan any more (Task 29 Fix 7): {"expect": the plan_seq the console saw}. Its balance and
    credit log stay. Audited."""
    state = request.app.state
    org = await _org_row(state.db, ref)
    had = await offload(org_plan.clear, state.db, state.credits, org["id"], body.get("expect"))
    if had is not None:
        await offload(audit.record, request, user, "Cleared an organization's plan", "{} ({})".format(org["name"], ref), had["name"])
    return {"cleared": had is not None}


@router.put("/organizations/{ref}/switch")
async def organization_switch(ref: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Turn an organization off (nothing paid starts in it, and its waiting work stops before its next paid call) or on
    again. Audited; its people's pages are told."""
    from .. import orgs
    state = request.app.state
    org = await _org_row(state.db, ref)
    off = body.get("off") is True
    await state.db.arun("UPDATE organizations SET switched_off = ?, switched_off_by = ? WHERE id = ?",
                        (time.time() if off else None, user["id"] if off else None, org["id"]))
    await offload(audit.record, request, user, "Turned an organization off" if off else "Turned an organization on",
                  "{} ({})".format(org["name"], ref))
    for person in await offload(orgs.user_ids, state.db, org["id"]):
        state.say(person, {"org_changed": ref})
        state.notify(person, org=org["id"])   # Task 47: its credits say switched_off; the jobs are told by their own
    return {"switched_off": off}


# ---------------------------------------------------------------- which models an organization may use (Task 31)

async def _models_for(state, org, choice):
    """What the console shows for a model choice: the models it allows now by group (only those on for the whole
    Studio: this choice only narrows), the groups it leaves with no model (with the words), the models that fit
    neither kind (refused when narrowed), and how many waiting jobs it would stop."""
    from .. import model_rules
    listed = [w for w in await state.catalog.listing() if not w.get("error")]
    ids = [w["id"] for w in listed]
    for_admins = await offload(state.credits.enabled_of, ids, {"role": "admin"})
    for_everyone = await offload(state.credits.enabled_of, ids, None)
    providers = getattr(state.catalog, "providers", None)
    groups = {key: {"group": key, "label": label, "models": []} for key, label, _ in model_rules.GROUPS}
    had, has, neither = set(), set(), []
    for w in listed:
        if w["id"] not in for_admins:
            continue   # off for the whole Studio: off here too
        wf = providers.get(w["id"]) if providers is not None else None
        source, group = model_rules.source_of(wf), model_rules.group_of(wf, w["id"])
        if source is None:
            neither.append({"id": w["id"], "title": w["title"]})
        if w["id"] in for_everyone:
            had.add(group)
        if model_rules.allows(choice, source):
            groups[group]["models"].append({"id": w["id"], "title": w["title"], "source": source,
                                            "admins_only": w["id"] not in for_everyone})
            if w["id"] in for_everyone:
                has.add(group)
    waiting = await offload(state.jobs.waiting_disallowed, org["id"], choice)
    return {"choice": choice, "words": model_rules.WORDS[choice],
            "groups": [g for g in groups.values() if g["models"] or g["group"] in had],
            "empty": [{"group": key, "words": model_rules.empty_words(key)} for key, _, _ in model_rules.GROUPS
                      if key in had and key not in has],
            "neither": neither, "waiting": len(waiting), "new_orgs": model_rules.NEW_ORG_WORDS,
            "not_covered": "Not covered by this choice: the agent's own thinking on Claude, and edits that use no generation "
                           "model, such as cutting, captions and export."}


@router.get("/organizations/{ref}/models")
async def organization_models(ref: str, request: Request, source: str = "", user: dict = Depends(admin_user)):
    """The organization's model choice, and what a choice (`source`, else its own) would allow, before saving."""
    from .. import model_rules
    state = request.app.state
    org = await _org_row(state.db, ref)
    if org["deleted"]:
        raise HTTPException(404, "No such organization.")
    choice = source or org["model_source"]
    if choice not in model_rules.CHOICES:
        raise HTTPException(400, "Choose Both, ComfyUI models only or Paid API models only.")
    return dict(await _models_for(state, org, choice), current=org["model_source"])


@router.put("/organizations/{ref}/models")
async def organization_models_set(ref: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Which models the organization may use: "both", "comfyui" or "paid" (only a Studio admin, only here). Body:
    {"source", "was": the choice the console showed}: a change made meanwhile by someone else is refused. Its waiting
    jobs whose model it no longer allows stop, with their credits back once; jobs already sent finish. Audited with the
    old and new value; its people's pages are told."""
    from .. import model_rules, orgs
    state = request.app.state
    org = await _org_row(state.db, ref)
    if org["deleted"]:
        raise HTTPException(404, "No such organization.")
    new, was = body.get("source"), body.get("was")
    if new not in model_rules.CHOICES:
        raise HTTPException(400, "Choose Both, ComfyUI models only or Paid API models only.")
    if was is not None and was != org["model_source"]:
        raise HTTPException(409, "Someone changed this organization's models meanwhile. Look again, then choose.")
    old = org["model_source"]
    if new == old:
        return {"model_source": old, "stopped": 0}
    changed = await state.db.achange("UPDATE organizations SET model_source = ? WHERE id = ? AND model_source = ?",
                                     (new, org["id"], old))
    if not changed:
        raise HTTPException(409, "Someone changed this organization's models meanwhile. Look again, then choose.")
    ended = await offload(state.jobs.stop_disallowed, org["id"])
    for job in ended:   # a plan's step it was is "not made", with the reason
        await state.jobs.tell_ended(job, "failed")
    stopped = len(ended)
    await offload(audit.record, request, user, "Changed which models an organization may use", "{} ({})".format(org["name"], ref),
                  "{} → {}; {} waiting job{} stopped".format(model_rules.WORDS[old], model_rules.WORDS[new], stopped,
                                                           "" if stopped == 1 else "s"))
    for person in await offload(orgs.user_ids, state.db, org["id"]):
        state.say(person, {"org_changed": ref})
        state.notify(person, org=org["id"])   # Task 47: the stopped jobs were told one by one (stop_disallowed)
    return {"model_source": new, "stopped": stopped}


# ---------------------------------------------------------------- workflows, system, audit

@router.get("/workflows")
async def workflow_report(request: Request, user: dict = Depends(admin_user)):
    """Each model offered now (a provider's, as a workflow): who it is offered to, an example price, the resolutions
    switched off, and how much it is used."""
    state = request.app.state
    usage = {r["workflow"]: r for r in await state.db.aall(
        "SELECT workflow, COUNT(*) AS jobs, " + DONE_FAILED + ", "
        "AVG(CASE WHEN status = 'done' THEN extract(epoch FROM finished - started) END) AS avg_seconds, MAX(created) AS last_used "
        "FROM jobs GROUP BY workflow")}
    switches = await offload(state.credits.resolutions_off)
    items = await state.catalog.listing()
    for item in items:
        used = usage.get(item["id"], {})
        item.update(jobs=used.get("jobs", 0), done=used.get("done", 0) or 0, failed=used.get("failed", 0) or 0,
                    avg_seconds=used.get("avg_seconds"), last_used=used.get("last_used"),
                    audience=versions.audience(await offload(state.credits.pricing, item["id"])),
                    example=await offload(state.credits.cost, item["id"], 5), resolutions_off=switches.get(item["id"], []))
    return {"workflows": items, "new_admins_only": await state.db.asetting("new_workflows_admins_only", "0") == "1",
            "resolutions_off": switches}


@router.get("/workflows/record")
async def workflow_record(request: Request, days: int = 30, user: dict = Depends(admin_user)):
    """Task 54: how each model has done in the last 7, 30 or 90 days (model_record.py): usual and slow time (by
    resolution and length), the wait in the queue, finished against failed (the user's content and settings apart),
    why it failed, how often its results were made again and Task 50's clear problems. With the Economics section
    (admins, finance): its real cost to the studio against the credits charged, for a finished job. Each number with
    the jobs it stands on; under 20, none. Kept 5 minutes."""
    from .. import model_record
    state = request.app.state
    days = days if days in model_record.RANGES else 30
    found = await offload(model_record.numbers, state.db, days)
    models = {w: dict(item) for w, item in found["models"].items()}
    if staff.sees(user["role"], "economics"):   # money is for the roles that read Economics, as today
        money = model_record.recall(("cost", days))
        if money is None:
            money = model_record.remember(("cost", days), _record_costs(
                await offload(_economics, state, days, {w["id"]: w for w in await state.catalog.listing()})))
        for wid, cost in money.items():
            models.setdefault(wid, {})["cost"] = cost
    return {"days": days, "at": found["at"], "enough": model_record.ENOUGH, "models": models}


def _record_costs(report):
    """{workflow: {"jobs", "cost_inr", "charged_inr", "credits", "partial"}}: of _economics, for a finished job, what it
    cost the studio (electricity, hardware, the provider) and what was charged; None under model_record.ENOUGH."""
    from .. import model_record
    found = {}
    for row in report["workflows"]:
        if row["id"] == AGENT:
            continue
        done = int(row.get("done") or 0)
        costs = [row.get("electricity_inr"), row.get("hardware_inr"), row.get("provider_inr")]
        enough = done >= model_record.ENOUGH
        found[row["id"]] = {"jobs": done, "partial": any(c is None for c in costs),
                            "cost_inr": round(sum(c or 0 for c in costs) / done, 2) if enough else None,
                            "charged_inr": round(row["revenue_inr"] / done, 2) if enough else None,
                            "credits": round(row["credits"] / done, 1) if enough else None}
    return found


@router.put("/workflows/audience")
async def workflow_audience(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Offer a workflow to everyone, to admins alone (to try it before users see it), or to nobody."""
    state = request.app.state
    workflow, audience = str(body.get("workflow") or ""), body.get("audience")
    if not await state.catalog.known(workflow):
        raise HTTPException(404, "There is no model named '{}'.".format(workflow))
    if audience not in versions.AUDIENCES:
        raise HTTPException(400, "Offer it to everyone, admins or nobody.")
    await offload(versions.set_audience, state.db, workflow, audience)
    await offload(audit.record, request, user, "Changed who a workflow is offered to", workflow,
                 {"everyone": "everyone", "admins": "admins only", "off": "switched off"}[audience])
    return {"workflow": workflow, "audience": audience}


@router.put("/workflows/settings")
async def workflow_settings(body: dict, request: Request, user: dict = Depends(admin_user)):
    """{new_admins_only}: whether a model a provider key newly offers is offered to admins alone until one offers it
    to everyone (providers/workflows.ProviderWorkflows)."""
    hold = body.get("new_admins_only") is True
    await request.app.state.db.aset_setting("new_workflows_admins_only", "1" if hold else "0")
    await offload(audit.record, request, user, "New workflows start for admins only" if hold else "New workflows start for everyone")
    return {"new_admins_only": hold}


@router.put("/workflows/marks")
async def workflow_marks(body: dict, request: Request, user: dict = Depends(admin_user)):
    """{workflow, featured, new}: Featured puts a model first in the agent's model picker; NEW gives it a badge there."""
    from ..providers.workflows import set_mark
    state = request.app.state
    workflow = str(body.get("workflow") or "")
    if not await state.catalog.known(workflow):
        raise HTTPException(404, "There is no model named '{}'.".format(workflow))
    mark = await offload(set_mark, state.db, workflow, body.get("featured") is True, body.get("new") is True)
    said = [w for w, on in (("Featured", mark["featured"]), ("New", mark["new"])) if on]
    await offload(audit.record, request, user, "Marked a model in the picker", workflow, ", ".join(said) or "no marks")
    return {"workflow": workflow, **mark}


@router.get("/workflows/resolutions")
async def workflow_resolutions(request: Request, user: dict = Depends(admin_user)):
    """The resolutions switched off, for each kind and each workflow: {"tiers", "kinds", "off": {kind or id: [tier]}}."""
    return {"tiers": list(credits_module.TIERS), "kinds": list(KINDS) + ["upscaler"], "off": await offload(request.app.state.credits.resolutions_off)}


@router.put("/workflows/resolutions")
async def set_workflow_resolutions(body: dict, request: Request, user: dict = Depends(admin_user)):
    """{key: a kind ("video") or a workflow id, off: ["1080", ...]}: switch those resolutions off for every workflow of the
    kind, or for the one workflow. A job asked at one of them is made at the next one allowed, and says so."""
    state = request.app.state
    key, off = str(body.get("key") or ""), body.get("off")
    if key not in KINDS and key != "upscaler" and not await state.catalog.known(key):
        raise HTTPException(404, "There is no model or kind named '{}'.".format(key))
    if not isinstance(off, list) or any(str(t) not in credits_module.TIERS for t in off):
        raise HTTPException(400, "Name the resolutions to switch off: 480, 720 or 1080.")
    if len({str(t) for t in off}) == len(credits_module.TIERS):
        raise HTTPException(400, "Leave at least one resolution on. To stop a model, switch it off instead.")
    tiers = await offload(state.credits.set_resolutions_off, key, off)
    await offload(audit.record, request, user, "Switched resolutions off" if tiers else "Switched every resolution on", key,
                 ", ".join(t + "p" for t in tiers) or "all on")
    return {"key": key, "off": tiers}


# A prompt for a test run of a workflow whose own prompt is empty.
SAMPLE = {"video": "A red fox trots through fresh snow at dawn. Soft golden light; the camera follows at its side.",
          "image": "A red fox sitting in fresh snow at dawn, soft golden light, fine detail.",
          "audio": "A calm piano piece with soft strings, slow and warm."}


@router.post("/workflows/test")
async def test_run(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Run a workflow once with its own settings and a sample prompt: free, first in the queue, and allowed under
    maintenance. The result goes to the admin's library."""
    state = request.app.state
    wf = await state.catalog.load(str(body.get("workflow") or ""))
    schema = workflows.describe(wf)
    settings = {"workflow": wf["id"], "values": {}, "options": {}, "refs": {}, "test": True}
    needed = [r["label"] for r in schema["refs"] if r["id"] in workflows.refs_in_use(schema, settings) and r.get("required")]
    if needed:
        raise HTTPException(400, "It needs a file to test with ({}). Try it from Create in the studio.".format(", ".join(needed)))
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    if "prompt" in roles and not roles["prompt"]["default"]:
        settings["values"][roles["prompt"]["id"]] = SAMPLE.get(wf["id"].split("/", 1)[0], SAMPLE["image"])
    _, ctx = workflows.build_prompt(wf, dict(settings, clips=1))   # a setting that is wrong fails here, not in the queue
    ctx = dict(workflows.context(schema, settings), seed=ctx.get("seed"))
    if "prompt" in roles:
        settings["prompt"] = str(settings["values"].get(roles["prompt"]["id"], roles["prompt"]["default"]) or "")
        needs_caption(wf, settings, roles["prompt"]["id"])
    workflows.job_facts(schema, settings, ctx)   # details (the defaults), the options that applied, the model's name
    estimate = workflows.estimate(wf, settings, await offload(state.jobs.history))
    job_id = await offload(state.jobs.add, user["id"], "Test · " + schema["title"], wf["id"], settings, workflows.summary(schema, ctx),
                            estimate["minutes"] * 60 if estimate["minutes"] else None, 0, during_maintenance=True)
    await state.db.arun("UPDATE jobs SET priority = 100 WHERE id = ?", (job_id,))
    await offload(audit.record, request, user, "Test run of a workflow", wf["id"])
    return {"id": job_id, "name": "Test · " + schema["title"]}


@router.get("/system")
async def system(request: Request, user: dict = Depends(admin_user)):
    state, db = request.app.state, request.app.state.db
    storage = state.storage_dir
    model = await health.model_server(state)
    disk = shutil.disk_usage(storage)
    try:
        ffmpeg = media.ffmpeg_path()
    except media.MediaError:
        ffmpeg = None
    closed = await offload(health.maintenance, db)
    return {
        "model_server": model,
        "checks": await health.checks(state),   # every check in one answer: database, Claude, programs, disk, backup, Langfuse
        "maintenance": dict(closed, on=True, left=(await db.aone("SELECT COUNT(*) n FROM jobs WHERE status IN ('queued', 'running')"))["n"])
                       if closed else {"on": False},
        "alerts": await db.aall("SELECT * FROM alerts WHERE ended IS NULL ORDER BY started"),
        "app": {"version": __version__, "python": platform.python_version(), "os": "{} {}".format(platform.system(), platform.release()),
                "uptime_seconds": time.time() - state.started, "ffmpeg": bool(ffmpeg),
                "online_users": state.hub.online(), "open_connections": sum(len(s) for s in state.hub.sockets.values())},
        "storage": {"folder": str(storage), "disk_total": disk.total, "disk_free": disk.free,
                    "database": await state.db.offload(state.db.size), "database_kind": state.db.kind,
                    "library": (await db.aone("SELECT SUM(size) n FROM generations"))["n"] or 0,
                    "assets": (await db.aone("SELECT SUM(size) n FROM assets"))["n"] or 0,
                    "backup_folder": str(state.backup_dir), "last_backup": backup.newest(state.backup_dir)},
        "counts": {name: (await db.aone("SELECT COUNT(*) n FROM " + name))["n"]
                   for name in ("users", "sessions", "jobs", "generations", "assets", "projects", "credit_events", "audit_log")},
        # Every table's rows (PostgreSQL's estimate) and size with its indexes, biggest first: what grows.
        "tables": await db.aall("SELECT c.relname AS name, GREATEST(c.reltuples, 0)::bigint AS rows, "
                                "pg_total_relation_size(c.oid) AS bytes FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                "WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY bytes DESC"),
        "restore_test": await offload(backup.last_restore_test, db),
        "retention_days": state.settings.retention_days,
    }


@router.get("/backups")
async def list_backups(request: Request, user: dict = Depends(admin_user)):
    """The dated copies in the backup folder, newest first, and how they are made."""
    state = request.app.state
    folder = state.backup_dir
    copies = []
    if folder.is_dir():   # the daily copies only: a go-live copy (scene_before_*) is listed apart, never as one of them
        for f in folder.iterdir():
            if f.is_file() and (backup.DAILY.match(f.name) or backup.DAILY_CONFIG.match(f.name)):
                info = f.stat()
                copies.append({"name": f.name, "what": "settings (config.json)" if f.suffix == ".enc" else "database",
                               "bytes": info.st_size, "made": info.st_mtime})
    copies.sort(key=lambda c: c["made"], reverse=True)
    db = state.db
    # Only what is kept is read here: the sizes are counted once a day by the schedule (backup.sizes), never on a page load.
    return {"folder": str(folder), "keep": state.settings.backup_keep, "on": state.settings.backup_keep > 0,
            "database_kind": state.db.kind, "storage": str(state.storage_dir), "copies": copies, "check": await offload(backup.last_check, db),
            "made": (await offload(backup.copies_made, db))[:14], "files": await offload(backup.last_files_copy, db),
            "verify": await offload(backup.last_verify, db), "sizes": await offload(backup.last_sizes, db),
            "restore": {"on": bool(state.settings.restore_test_url), "last": await offload(backup.last_restore_test, db),
                        "running": bool(getattr(state, "restore_running", None) and not state.restore_running.done())},
            "go_live": await asyncio.to_thread(backup.go_live_copies, folder),
            "warnings": await offload(backup.warnings, db, state.settings)}


@router.post("/backups")
async def back_up_now(request: Request, user: dict = Depends(admin_user)):
    """Make today's copy now, in place of today's earlier one."""
    state = request.app.state
    if state.settings.backup_keep <= 0:
        raise HTTPException(400, "Backups are switched off on this installation (backup_keep is 0 in config.json).")
    try:
        target = await asyncio.to_thread(backup.make_noted, state.db, state.backup_dir, state.settings.config_file, state.settings.backup_keep)
        files = await asyncio.to_thread(backup.copy_files_noted, state.db, state.backup_dir, state.backup_files, state.settings.backup_keep)
    except Exception as error:
        raise HTTPException(400, "The backup failed: {}".format(error))
    await offload(audit.record, request, user, "Backed up the database and files", target.name)
    return {"ok": True, "name": target.name, "bytes": target.stat().st_size, "files": files}


def _folder_size(folder):
    """(files, bytes) of everything under a folder; a folder that is not there is (0, 0)."""
    files = total = 0
    for root, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
                files += 1
            except OSError:
                pass
    return files, total


@router.post("/backups/check")
async def check_backup(request: Request, user: dict = Depends(admin_user)):
    """Read the newest copy of the database back, to know it would serve if it were needed."""
    state = request.app.state
    found = await asyncio.to_thread(backup.check, state.db, state.backup_dir)
    await offload(audit.record, request, user, "Checked the newest backup", found.get("copy", ""), "whole" if found["ok"] else found.get("detail", ""))
    return found


@router.post("/backups/restore-test")
async def run_restore_test(request: Request, user: dict = Depends(admin_user)):
    """Run the restore test now (Task 43), in the background: Studio admins only. The result is the Backups card's
    `restore.last`, as the weekly one's."""
    state = request.app.state
    if user["role"] != "admin":
        raise HTTPException(403, "Only a Studio admin can run the restore test.")
    url = state.settings.restore_test_url
    if not url:
        raise HTTPException(400, "Restore test is off: set SCENE_RESTORE_TEST_URL in scene.env first (docs/restore.md).")
    running = getattr(state, "restore_running", None)
    if running is not None and not running.done():
        return {"started": False, "running": True}

    async def run():
        try:
            await asyncio.to_thread(backup.restore_test, state.db, state.backup_dir, url)
        except Exception as error:   # kept by restore_test itself when it can; never stops the studio
            print("The restore test could not run: {}".format(error))
    state.restore_running = asyncio.create_task(run())
    await offload(audit.record, request, user, "Started the restore test", "")
    return {"started": True, "running": True}


@router.get("/audit/verify")
async def verify_audit(request: Request, user: dict = Depends(admin_user)):
    """Check the seals of the audit log: whether any entry was changed or taken out."""
    return await offload(audit.verify, request.app.state.db)


@router.get("/storage")
async def storage_report(request: Request, user: dict = Depends(admin_user)):
    """Disk space per user (their finished work and saved assets), the largest files, and the reference files each
    user added to jobs (kept by the studio, references.keep_reference). Task 55B: storage by organization and by
    project, their total, and the bin (trash.storage). Task 48: the preview videos' count, size and making time."""
    state, db = request.app.state, request.app.state.db
    people = []
    for person in await db.aall("SELECT id, name, email FROM users ORDER BY id"):
        files, used = await asyncio.to_thread(_folder_size, await offload(state.outputs.folder, person["id"]))
        asset_files, asset_bytes = await asyncio.to_thread(_folder_size, state.assets_dir / str(person["id"]))
        people.append(dict(person, files=files, bytes=used, asset_files=asset_files, asset_bytes=asset_bytes))
    people.sort(key=lambda p: p["bytes"] + p["asset_bytes"], reverse=True)
    largest = await db.aall("SELECT g.id, g.name, g.kind, g.size, g.created, g.filename, u.name AS user_name, u.email AS user_email "
                     "FROM generations g JOIN users u ON u.id = g.user_id WHERE g.size IS NOT NULL ORDER BY g.size DESC LIMIT 12")
    uploads = await db.aall("SELECT u.name AS user_name, u.email AS user_email, COUNT(*) AS files, MAX(x.created) AS newest "
                     "FROM uploads x JOIN users u ON u.id = x.user_id GROUP BY u.id ORDER BY files DESC")
    return {"people": people, "largest": largest,
            # Task 55B: by organization and by project (generations.size), and Recently deleted's size
            **await offload(trash.storage, state),
            "previews": await offload(previews.summary, db),   # Task 48: the small preview videos, and their making time
            "render_server": {"by_user": uploads, "total": sum(u["files"] for u in uploads),
                              "newest": await db.aall("SELECT name, created FROM uploads ORDER BY created DESC LIMIT 10")}}


@router.get("/audit")
async def audit_log(request: Request, q: str = "", user: dict = Depends(admin_user)):
    sql, params = "SELECT * FROM audit_log", []
    if q.strip():
        sql += " WHERE actor_name LIKE ? ESCAPE '\\' OR actor_email LIKE ? ESCAPE '\\' OR action LIKE ? ESCAPE '\\' OR target LIKE ? ESCAPE '\\'"
        params = [_like(q)] * 4
    return {"entries": await request.app.state.db.aall(sql + " ORDER BY id DESC LIMIT 300", params)}


# ---------------------------------------------------------------- servers and APIs

@router.get("/endpoints")
async def list_endpoints(request: Request, fresh: bool = False, user: dict = Depends(admin_user)):
    """Langfuse, with whether it answers (endpoints.py): as found in the last few seconds, or now (`fresh`, the
    section's Check again)."""
    state = request.app.state
    found = await health.remembered(state, "endpoints", lambda: endpoints.status(state), fresh)
    return {"kinds": endpoints.KINDS, "endpoints": found}


def _endpoints_changed(state):
    health.forget(state, "endpoints")   # the section shows the change at once


@router.post("/endpoints")
async def add_endpoint(body: dict, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    try:
        row = endpoints.clean(body)
    except ValueError as error:
        raise HTTPException(400, str(error))
    await state.db.arun("INSERT INTO endpoints (kind, name, url, api_key, models, slots, active, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (row["kind"], row["name"], row["url"], vault.seal(row["api_key"]), row["models"], row["slots"], row["active"], time.time()))
    await offload(_endpoints_changed, state)
    await offload(audit.record, request, user, "Added a server", row["name"], "{} at {}".format(endpoints.KINDS[row["kind"]], row["url"]))
    return {}


@router.put("/endpoints/{endpoint_id}")
async def change_endpoint(endpoint_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    before = await state.db.aone("SELECT * FROM endpoints WHERE id = ?", (endpoint_id,))
    if before is None:
        raise HTTPException(404, "There is no such server.")
    if not str(body.get("api_key") or "").strip():
        body = {k: v for k, v in body.items() if k != "api_key"}   # left empty: the key it has is kept
    try:
        row = endpoints.clean(body, before)
    except ValueError as error:
        raise HTTPException(400, str(error))
    await state.db.arun("UPDATE endpoints SET kind = ?, name = ?, url = ?, api_key = ?, models = ?, slots = ?, active = ? WHERE id = ?",
                 (row["kind"], row["name"], row["url"], vault.seal(row["api_key"]), row["models"], row["slots"], row["active"], endpoint_id))
    await offload(_endpoints_changed, state)
    await offload(audit.record, request, user, "Changed a server", row["name"], "{} at {}{}".format(
        endpoints.KINDS[row["kind"]], row["url"], "" if row["active"] else ", off"))
    return {}


@router.delete("/endpoints/{endpoint_id}")
async def remove_endpoint(endpoint_id: int, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    before = await state.db.aone("SELECT * FROM endpoints WHERE id = ?", (endpoint_id,))
    if before is None:
        raise HTTPException(404, "There is no such server.")
    await state.db.arun("DELETE FROM endpoints WHERE id = ?", (endpoint_id,))
    await offload(_endpoints_changed, state)
    await offload(audit.record, request, user, "Removed a server", before["name"], before["url"])
    return {}


# ---------------------------------------------------------------- the Claude connection (claude_connection.py)

async def _claude_connection(state, fresh=False):
    """The Servers section's Claude connection card: what is picked (never a key) and how it is now."""
    return {"connection": await offload(claude_connection.public, state.db, state.settings),
            "status": await health.model_server(state, fresh)}


@router.get("/chatgpt/status")
async def chatgpt_status(request: Request, user: dict = Depends(admin_user)):
    return await request.app.state.agent.chatgpt.manage("status")


@router.post("/chatgpt/{action}")
async def chatgpt_action(action: str, request: Request, user: dict = Depends(admin_user)):
    if action not in ("login", "logout", "cancel", "check"):
        raise HTTPException(404, "Unknown connection action.")
    connection = request.app.state.agent.chatgpt
    try:
        if action == "cancel":
            await connection.close()
            return await connection.manage("status")
        result = await connection.manage(action)
    except Exception:
        raise HTTPException(502, "Could not reach Codex. Check the CLI installation and ChatGPT device sign-in settings.")
    if action in ("login", "logout"):
        await offload(audit.record, request, user, "ChatGPT " + action, "", "")
    return result


@router.get("/claude-connection")
async def get_claude_connection(request: Request, fresh: bool = False, user: dict = Depends(admin_user)):
    return await _claude_connection(request.app.state, fresh)


@router.post("/claude-connection/test")
async def test_claude_connection(request: Request, user: dict = Depends(admin_user)):
    """The connection in use, checked now (the console's Check): Claude on this PC, its sign-in asked again; with a key,
    the key asked of Anthropic's API. Either way `claude -v` here."""
    state = request.app.state
    found = await claude_connection.status(run_claude=True, db=state.db)
    health.forget(state, "model")
    return dict(await _claude_connection(state, fresh=True), test=found)


@router.post("/claude-connection/signin")
async def start_claude_signin(request: Request, user: dict = Depends(admin_user)):
    """Sign Claude Code on this PC in to a Claude account: starts `claude auth login` here and returns {"link"}, the
    claude.com page to sign in on; its code then goes to /signin/code."""
    try:
        found = await claude_connection.login_start()
    except claude.Failed as error:
        raise HTTPException(502, str(error))
    await offload(audit.record, request, user, "Started signing Claude Code in", "", "")
    return found


@router.post("/claude-connection/signin/code")
async def finish_claude_signin(body: dict, request: Request, user: dict = Depends(admin_user)):
    """The code claude.com showed, to the waiting sign-in. Answers the card as GET does, once it went through."""
    state = request.app.state
    try:
        said = await claude_connection.login_code((body or {}).get("code"))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except claude.Failed as error:
        raise HTTPException(409, str(error))
    health.forget(state, "model")
    await offload(audit.record, request, user, "Signed Claude Code in", said.get("account") or "", said.get("plan") or "")
    return await _claude_connection(state, fresh=True)


@router.delete("/claude-connection/signin")
async def cancel_claude_signin(request: Request, user: dict = Depends(admin_user)):
    await claude_connection.login_cancel()
    return {}


@router.post("/claude-connection/signout")
async def claude_signout(request: Request, user: dict = Depends(admin_user)):
    """Sign Claude Code on this PC out (`claude auth logout`). Answers the card as GET does."""
    state = request.app.state
    before = await claude_connection.signin()
    try:
        await claude_connection.logout()
    except claude.Failed as error:
        raise HTTPException(502, str(error))
    health.forget(state, "model")
    await offload(audit.record, request, user, "Signed Claude Code out", before.get("account") or "", "")
    return await _claude_connection(state, fresh=True)


# ---------------------------------------------------------------- settings

@router.get("/comfyui")
async def comfyui_address(request: Request, user: dict = Depends(admin_user)):
    return {"url": await request.app.state.db.asetting(connection.SETTING, "")}


@router.put("/comfyui")
async def save_comfyui(body: dict, request: Request, user: dict = Depends(admin_user)):
    try:
        url = "" if body.get("url") == "" else connection.address(body.get("url"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    await request.app.state.db.aset_setting(connection.SETTING, url)
    await offload(audit.record, request, user, "Changed ComfyUI address", url or "Cleared")
    return {"url": url}


@router.post("/comfyui/test")
async def test_comfyui(body: dict, user: dict = Depends(admin_user)):
    try:
        url = connection.address(body.get("url"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        return await asyncio.wait_for(connection.check(url), timeout=8)
    except (asyncio.TimeoutError, httpx.RequestError) as exc:
        raise HTTPException(502, "Cannot reach ComfyUI. Check the LAN address, port and firewall.") from exc
    except (ValueError, httpx.HTTPStatusError) as exc:
        raise HTTPException(502, "The server did not return ComfyUI system and queue information.") from exc


# ---------------------------------------------------------------- the second render machine (render_machines.py)

@router.get("/render-machine")
async def render_machine(request: Request, user: dict = Depends(admin_user)):
    """Zoro as a render machine: its address, on or off, whether a token is kept (never the token)."""
    return await offload(render_machines.public, request.app.state.db)


@router.put("/render-machine")
async def save_render_machine(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Add or change the render machine: {"url"?, "token"?, "on"?, "tailscale"?}. The token is kept encrypted and never
    answered."""
    body = body if isinstance(body, dict) else {}
    for flag in ("on", "tailscale"):
        if flag in body and not isinstance(body[flag], bool):
            raise HTTPException(400, "{} is true or false.".format(flag))
    state = request.app.state
    try:
        saved = await offload(render_machines.save, state.db, body.get("url"), body.get("token"), body.get("on"),
                              body.get("tailscale"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    what = [w for w, given in (("address", "url" in body), ("token", bool(body.get("token"))),
                               ("switched " + ("on" if body.get("on") else "off"), "on" in body),
                               ("Tailscale " + ("yes" if body.get("tailscale") else "no"), "tailscale" in body)) if given]
    await offload(audit.record, request, user, "Changed the render machine", saved["url"] or "no address", ", ".join(what) or "nothing")
    if getattr(state, "jobs", None) is not None:
        state.jobs._wake()   # the edit lane looks again (switched on: a waiting render may go now)
    return saved


@router.post("/render-machine/test")
async def test_render_machine(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Ask the render service's health with the saved token (or a token given here, before it is saved)."""
    body = body if isinstance(body, dict) else {}
    db = request.app.state.db
    saved = await offload(render_machines.read, db)
    try:
        tailscale = body["tailscale"] if isinstance(body.get("tailscale"), bool) else saved["tailscale"]
        url = render_machines.address(body.get("url") or saved["url"], tailscale)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    token = str(body.get("token") or "").strip() or await offload(render_machines.secret, db)
    if not token:
        raise HTTPException(400, "Add the token the render service showed when it was set up.")
    if not render_machines.render_wire.TOKEN.match(token):
        raise HTTPException(400, "That isn't a render service token.")
    answer = await render_machines.Machine(url, token).health(fresh=True)
    if "install" not in answer:
        raise HTTPException(502, "The render machine doesn't answer ({}). Check its address, the service, the token and the "
                                 "firewall.".format(str(answer.get("said") or "no answer")[:160]))
    mine = await asyncio.to_thread(render_machines.render_wire.install_stamp)
    return {"ok": bool(answer.get("ok")), "said": answer.get("said") or "", "comfy_busy": bool(answer.get("comfy_busy")),
            "rendering": bool(answer.get("rendering")), "same_install": answer.get("install") == mine,
            "hyperframes": str((answer.get("install") or {}).get("hyperframes", "")), "workers": answer.get("workers")}


@router.get("/settings")
async def get_settings(request: Request, user: dict = Depends(admin_user)):
    return await offload(_settings, request.app.state)


@router.put("/settings")
async def put_settings(body: dict, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    before = await offload(_settings, state)
    if "allow_signup" in body:
        await state.db.aset_setting("allow_signup", "1" if body["allow_signup"] else "0")
    # "signup_credits" and "daily_cap" are no longer settings (Task 5: no welcome credits, no personal 24-hour limit):
    # sent by an older page, they are ignored, without an error.
    if "admin_mfa" in body:
        # Turning it on locks out every admin without two-step sign-in, so the one who turns it on must have it.
        if body["admin_mfa"] and not user["mfa_enabled"]:
            raise HTTPException(400, "Turn on two-step sign-in for your own account first (Settings, Two-step sign-in), "
                                     "so this does not lock you out.")
        await state.db.aset_setting("admin_mfa", "1" if body["admin_mfa"] else "0")
    if "langfuse_words" in body:
        await state.db.aset_setting("langfuse_words", "1" if body["langfuse_words"] else "0")
    if "langfuse_owns_words" in body:
        await state.db.aset_setting("langfuse_owns_words", "1" if body["langfuse_owns_words"] else "0")
    if "langfuse_grade_share" in body:
        await state.db.aset_setting("langfuse_grade_share", _number(body, "langfuse_grade_share", 100))
    after = await offload(_settings, state)
    changed = ["{}: {} to {}".format(k.replace("_", " "), before[k], after[k]) for k in after if after[k] != before[k]]
    if changed:
        await offload(audit.record, request, user, "Changed settings", "", "; ".join(changed))
    return after


@router.get("/admins")
async def admins_without_mfa(request: Request, user: dict = Depends(admin_user)):
    """The admins, and whether each has two-step sign-in: who would be locked out if it were required."""
    return {"admins": await request.app.state.db.aall("SELECT id, name, email, role, mfa_enabled FROM users WHERE role != 'user' AND disabled = 0 ORDER BY id"),
            "roles": [{"id": r, "label": staff.label(r), "about": staff.about(r)} for r in staff.roles()]}


# ---------------------------------------------------------------- projects

# A project's own rows and its modules' (a module is a project inside a project, with a NeuralCore of its own).
IN_PROJECT = "({0}.project_id = p.id OR {0}.project_id IN (SELECT m.id FROM projects m WHERE m.parent_id = p.id))"


@router.get("/projects")
async def list_projects(request: Request, q: str = "", user: dict = Depends(admin_user)):
    """Every user's projects, the most recently used first: their modules, NeuralCore, items, jobs and space. `q` finds
    a project by its name, its owner, or its id or one of its modules' (PRJ..., MOD..., from a link)."""
    where, params = "p.parent_id IS NULL", []
    if q.strip():
        where += (" AND (LOWER(p.name) LIKE ? ESCAPE '\\' OR LOWER(u.name) LIKE ? ESCAPE '\\' OR LOWER(u.email) LIKE ? ESCAPE '\\'"
                  " OR p.ref = ? OR p.id IN (SELECT m.parent_id FROM projects m WHERE m.ref = ?))")
        params = [_like(q.lower())] * 3 + [q.strip()] * 2   # lower case on both sides: PostgreSQL's LIKE minds case
    # Sorted outside: PostgreSQL takes a column's alias (last_job) in ORDER BY alone, not inside an expression.
    rows = await request.app.state.db.aall(
        "SELECT * FROM (SELECT p.id, p.ref, p.name, p.created, u.id AS user_id, u.name AS user_name, u.email AS user_email, "
        "(SELECT COUNT(*) FROM projects m WHERE m.parent_id = p.id AND m.kind = 'module') AS modules, "
        "(SELECT COUNT(*) FROM assets a WHERE " + IN_PROJECT.format("a") + ") AS kit, "
        "(SELECT COUNT(*) FROM generations g WHERE " + IN_PROJECT.format("g") + ") AS items, "
        "(SELECT COALESCE(SUM(g.size), 0) FROM generations g WHERE " + IN_PROJECT.format("g") + ") AS bytes, "
        "(SELECT COUNT(*) FROM jobs j WHERE " + IN_PROJECT.format("j") + ") AS jobs, "
        "(SELECT MAX(j.created) FROM jobs j WHERE " + IN_PROJECT.format("j") + ") AS last_job "
        "FROM projects p JOIN users u ON u.id = p.user_id WHERE " + where + ") AS listed ORDER BY COALESCE(last_job, created) DESC LIMIT 200", params)
    return {"projects": rows}


@router.get("/projects/{project_id}")
async def project_detail(project_id: int, request: Request, user: dict = Depends(admin_user)):
    """One project: its owner, its modules, its NeuralCore (the entries the agent and the canvas use by name) and its
    latest items."""
    db = request.app.state.db
    project = await db.aone("SELECT p.*, u.name AS user_name, u.email AS user_email FROM projects p JOIN users u ON u.id = p.user_id "
                     "WHERE p.id = ?", (project_id,))
    if project is None:
        raise HTTPException(404, "No such project.")
    # its modules, then its Assets ("kind": "assets"), whose NeuralCore is the project's assets
    modules = await db.aall("SELECT m.id, m.ref, m.name, m.kind, m.created, (SELECT COUNT(*) FROM generations g WHERE g.project_id = m.id) AS items, "
                     "(SELECT COUNT(*) FROM jobs j WHERE j.project_id = m.id) AS jobs FROM projects m WHERE m.parent_id = ? ORDER BY (m.kind = 'assets'), m.id",
                     (project["parent_id"] or project_id,))
    root = project["parent_id"] or project_id
    return {"project": project, "modules": modules,
            "kit": [dict({k: e[k] for k in ("id", "name", "type", "kind", "about", "use_note", "always", "named", "origin", "size", "created")},
                         module=where["name"] if where["id"] != root else "")   # each module's NeuralCore is its own
                    for where in [{"id": root, "name": ""}, *modules] for e in await offload(kit.entries, db, project["user_id"], where["id"])],
            "items": await db.aall("SELECT g.id, g.kind, g.name, g.filename, g.created FROM generations g, projects p WHERE p.id = ? AND "
                            + IN_PROJECT.format("g") + " ORDER BY g.created DESC LIMIT 12", (root,))}


@router.get("/assets/{asset_id}/file")
async def asset_file(asset_id: int, request: Request, user: dict = Depends(admin_user)):
    """A kit entry's file, for its picture in the console."""
    state = request.app.state
    row = await state.db.aone("SELECT user_id, filename FROM assets WHERE id = ?", (asset_id,))
    path = row and (state.assets_dir / str(row["user_id"]) / row["filename"]).resolve()
    if not path or not path.is_relative_to(state.assets_dir.resolve()) or not path.is_file():
        raise HTTPException(404, "No such file.")
    return FileResponse(path)


# ---------------------------------------------------------------- moderation

@router.get("/moderation")
async def moderation_queue(request: Request, show: str = "review", user: dict = Depends(admin_user)):
    """What was made in the last 30 days and has no verdict yet, flagged first (its prompt has a listed word); or the
    verdicts (`show` "done"), the refused prompts (`show` "refused") or the plans the content check flagged (`show`
    "checked", content_check.py); and the word list."""
    db, found = request.app.state.db, await offload(moderation.settings, request.app.state.db)
    if show == "checked":
        rows = await db.aall("SELECT m.*, u.name AS user_name, u.email AS user_email FROM moderation m LEFT JOIN users u ON u.id = m.user_id "
                      "WHERE m.kind = 'content_check' ORDER BY m.id DESC LIMIT 200")
        return {"show": show, "items": rows, **found}
    if show == "refused":
        rows = await db.aall("SELECT m.*, u.name AS user_name, u.email AS user_email FROM moderation m LEFT JOIN users u ON u.id = m.user_id "
                      "WHERE m.kind = 'refused' ORDER BY m.id DESC LIMIT 200")
        return {"show": show, "items": rows, **found}
    if show == "done":
        rows = await db.aall("SELECT m.*, u.name AS user_name, u.email AS user_email FROM moderation m LEFT JOIN users u ON u.id = m.user_id "
                      "WHERE m.kind = 'review' ORDER BY m.id DESC LIMIT 200")
        return {"show": show, "items": rows, **found}
    rows = await db.aall("SELECT g.id, g.kind, g.name, g.filename, g.settings, g.created, u.id AS user_id, u.name AS user_name, u.email AS user_email "
                  "FROM generations g JOIN users u ON u.id = g.user_id WHERE g.created > ? AND g.run = '' AND NOT EXISTS "
                  "(SELECT 1 FROM moderation m WHERE m.generation_id = g.id) ORDER BY g.created DESC LIMIT 300", (time.time() - 30 * DAY,))
    items = []
    for row in rows:
        prompt = moderation.prompt_of(row.pop("settings"))
        items.append(dict(row, prompt=prompt[:400], words=moderation.matches(prompt + " " + row["name"], found["words"]) if found["mode"] != "off" else []))
    items.sort(key=lambda i: (not i["words"], -i["created"]))
    return {"show": "review", "items": items, "flagged": sum(1 for i in items if i["words"]), **found}


@router.post("/moderation/{item_id}")
async def moderate(item_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """A verdict on one item: {verdict: "fine"} takes it off the queue; "removed" deletes it from its owner's library."""
    state, verdict = request.app.state, body.get("verdict")
    if verdict not in ("fine", "removed"):
        raise HTTPException(400, "The verdict is fine or removed.")
    row, path = await offload(_item, request, item_id)
    prompt = moderation.prompt_of((await state.db.aone("SELECT settings FROM generations WHERE id = ?", (item_id,)))["settings"])
    words = ", ".join(moderation.matches(prompt + " " + row["name"], (await offload(moderation.settings, state.db))["words"]))
    await state.db.arun("INSERT INTO moderation (kind, generation_id, user_id, verdict, words, prompt, by_name, created) "
                 "VALUES ('review', ?, ?, ?, ?, ?, ?, ?)", (item_id, row["user_id"], verdict, words, prompt[:1000], user["name"], time.time()))
    if verdict == "removed":
        await offload(media.remove_result, path)
        await offload(layers.forget_item, await offload(state.outputs.folder, row["user_id"]), state.jobs.tmp_dir / "premiere-layers",
                      row["user_id"], item_id)
        await state.db.arun("DELETE FROM generations WHERE id = ?", (item_id,))   # approved or not (Task 57): broken rules
        await offload(approval.forget, state.db, [item_id])
        from .library import tell_items   # Task 47: everyone in its project takes it out of their lists
        await offload(tell_items, state, row["project_id"], {"what": "deleted", "ids": [item_id]}, row["user_id"])
    await offload(audit.record, request, user, "Moderated an item: " + verdict, row["user_email"], row["name"])
    return {"ok": True}


@router.put("/moderation/settings")
async def moderation_settings(body: dict, request: Request, user: dict = Depends(admin_user)):
    """The words (a list, or one per line) and what is done about them: off, flag or refuse."""
    words = body.get("words")
    words = words.splitlines() if isinstance(words, str) else words if isinstance(words, list) else []
    if body.get("mode") not in moderation.MODES:
        raise HTTPException(400, "The mode is off, flag or refuse.")
    found = await offload(moderation.save, request.app.state.db, words, body["mode"])
    await offload(audit.record, request, user, "Changed the moderation words", "", "{} words, {}".format(len(found["words"]), found["mode"]))
    return found


# ---------------------------------------------------------------- search

@router.get("/search")
async def search(request: Request, q: str = "", user: dict = Depends(admin_user)):
    """People, jobs, projects and workflows whose name (or email, or id) has `q` in it: a few of each, for the console's
    search (Ctrl+K)."""
    state, db = request.app.state, request.app.state.db
    text = q.strip()
    if len(text) < 2:
        return {"users": [], "jobs": [], "projects": [], "workflows": []}
    like = _like(text.lower())   # lower case on both sides: PostgreSQL's LIKE minds case
    low = text.lower()
    found = {
        "users": await db.aall("SELECT id, name, email, role, disabled FROM users WHERE LOWER(name) LIKE ? ESCAPE '\\' OR LOWER(email) LIKE ? ESCAPE '\\' "
                        "ORDER BY name LIMIT 6", (like, like)),
        "jobs": await db.aall("SELECT j.id, j.name, j.status, j.created, u.name AS user_name FROM jobs j JOIN users u ON u.id = j.user_id "
                       "WHERE LOWER(j.name) LIKE ? ESCAPE '\\' OR j.id = ? ORDER BY j.created DESC LIMIT 6", (like, text)),
        # (a project's Assets is never found as a project or module of its own: every project has one named "Assets")
        # with the project it is in and that project's organization: the console opens its jobs (Task 35A: no Projects section)
        # deleted: in Recently deleted (Task 55), itself or its project; the console marks it
        "projects": await db.aall("SELECT p.id, p.name, p.parent_id, u.name AS user_name, COALESCE(p.parent_id, p.id) AS top, o.ref AS org_ref, "
                           "(p.deleted IS NOT NULL OR t.deleted IS NOT NULL) AS deleted "
                           "FROM projects p JOIN users u ON u.id = p.user_id LEFT JOIN projects t ON t.id = COALESCE(p.parent_id, p.id) "
                           "LEFT JOIN organizations o ON o.id = t.org_id "
                           "WHERE LOWER(p.name) LIKE ? ESCAPE '\\' AND p.kind = 'module' ORDER BY p.id DESC LIMIT 6", (like,)),
        "workflows": [{"id": w["id"], "title": w["title"]} for w in await state.catalog.listing()
                      if low in w["id"].lower() or low in w["title"].lower()][:6],
    }
    if not sees_orgs(user):   # a project's organization only for those who see organizations (Task 35A review)
        for project in found["projects"]:
            project.pop("org_ref", None)
    return found


# ---------------------------------------------------------------- the agent's models

CALL_STATS = ("COUNT(*) AS calls, " + COUNT_IF.format("error != ''") + " AS errors, AVG(seconds) AS avg_seconds, "
              "SUM(seconds) AS seconds, SUM(prompt_tokens) AS prompt_tokens, SUM(cached_tokens) AS cached_tokens, "
              "SUM(answer_tokens) AS answer_tokens, SUM(CASE WHEN error = '' THEN seconds ELSE 0 END) AS answered_seconds")


def _speed(row):
    """Answer tokens a second, over the calls that were answered: how fast a model writes."""
    return dict(row, tokens_per_second=round(row["answer_tokens"] / row["answered_seconds"], 1) if row.get("answered_seconds") else None)


@router.get("/agent")
async def agent_report(request: Request, days: int = 7, user: dict = Depends(admin_user)):
    """How the agent's models did in the last `days` days, by model and by what they were asked for; the latest runs (a
    run: the calls made for one turn of the agent); and the models chosen for its roles."""
    state, db = request.app.state, request.app.state.db
    days = days if days in (1, 7, 30) else 7
    since = time.time() - days * DAY
    try:
        models = await state.agent.models()
    except AgentError:
        models = []
    calls = await db.aall("SELECT c.*, u.name AS user_name, u.email AS user_email FROM agent_calls c LEFT JOIN users u ON u.id = c.user_id "
                   "ORDER BY c.id DESC LIMIT 600")
    latest = sorted(_runs_of(calls).values(), key=lambda r: r["started"], reverse=True)[:40]
    if staff.sees(user["role"], "sessions"):   # the session each run was in links there (Sessions is admins' only)
        await _with_sessions(db, latest)
    return {
        "days": days,
        "roles": await offload(roles.chosen, db), "configured": getattr(state.agent, "configured", {}), "models": models,
        "context": await offload(sessions.context_settings, db),   # Task 39B: the ceiling and the stage-end floor, in tokens
        "repeats": await offload(sessions.repeats_by_day, db, days),   # Task 58A: reads asked again, a day
        # Task 58B: soft targets for each kind of turn, and the turns over them, a day
        "targets": await offload(turn_targets.targets, db), "target_words": turn_targets.WORDS,
        "review_goal": turn_targets.REVIEW_GOAL, "over_target": await offload(turn_targets.over_by_day, db, days),
        "totals": _speed(await db.aone("SELECT " + CALL_STATS + " FROM agent_calls WHERE started > ?", (since,))),
        "by_model": [_speed(r) for r in await db.aall("SELECT model, " + CALL_STATS + " FROM agent_calls WHERE started > ? "
                                                "GROUP BY model ORDER BY calls DESC", (since,))],
        "by_purpose": [_speed(r) for r in await db.aall("SELECT purpose, " + CALL_STATS + " FROM agent_calls WHERE started > ? "
                                                  "GROUP BY purpose ORDER BY calls DESC", (since,))],
        "runs": [dict(r, trace=None if r["run"].startswith("call-") else langfuse_trace.trace_id(r["run"]),
                      target=turn_targets.of_run(state.traces.folder, r["run"])) for r in latest],
        # the failed calls of the period, newest first (Task 35A: the Failed tile opens them). Not "failed": the page reads
        # a "failed" in an answer as a late error (packages/shared/src/api/client.ts)
        "failed_calls": await db.aall("SELECT c.id, c.run, c.purpose, c.model, c.asked, c.tool, c.error, c.started, c.seconds, "
                                "u.name AS user_name, u.email AS user_email FROM agent_calls c LEFT JOIN users u ON u.id = c.user_id "
                                "WHERE c.started > ? AND c.error != '' ORDER BY c.id DESC LIMIT 200", (since,)),
        # where a run's trace opens in Langfuse ({url}/project/{project}/traces/{trace}), when one is in use
        "langfuse": await state.traces.langfuse.link(),
    }


def _runs_of(calls):
    """Calls (agent_calls rows with user_name and user_email) as runs: the calls of one turn of the agent together."""
    runs = {}
    for call in sorted(calls, key=lambda c: c["id"]):
        key = call["run"] or "call-{}".format(call["id"])
        run = runs.setdefault(key, {"run": key, "started": call["started"], "calls": 0, "seconds": 0.0, "tokens": 0, "errors": 0,
                                     "purposes": [], "models": [], "tools": [], "user_id": call["user_id"],
                                     "user_name": call["user_name"], "user_email": call["user_email"]})
        run["calls"] += 1
        run["seconds"] = max(run["seconds"], call["started"] + call["seconds"] - run["started"])
        run["tokens"] += call["prompt_tokens"] + call["answer_tokens"]
        run["errors"] += bool(call["error"])
        for field, value in (("purposes", call["purpose"]), ("models", call["model"] or call["asked"]), ("tools", call["tool"])):
            if value and value not in run[field]:
                run[field].append(value)
        run["user_name"] = run["user_name"] or call["user_name"]
        run["user_id"] = run["user_id"] or call["user_id"]
    return runs


RUN_SLACK = 3   # seconds around a run in which its session's events are looked for


async def _with_sessions(db, runs):
    """Each run's likely Claude session (Task 35A fix 15), as "session": its ref, or None. A call does not name its
    session, so it is the session of the run's person with the most events while the run went on (the turn's message,
    what Claude wrote, its tools): a best match, which the page says. A run of no person, or with no Claude session (a
    caption, a check), has none. One query for all the runs."""
    for run in runs:
        run["session"] = None
    asked = [(n, r) for n, r in enumerate(runs) if r.get("user_id")]
    if not asked:
        return runs
    values = ", ".join("(CAST(? AS integer), CAST(? AS bigint), to_timestamp(?), to_timestamp(?))" for _ in asked)
    params = [x for n, r in asked for x in (n, r["user_id"], r["started"] - RUN_SLACK, r["started"] + r["seconds"] + RUN_SLACK)]
    found = await db.aall(
        "SELECT r.n, s.ref, COUNT(*) AS events FROM (VALUES " + values + ") AS r(n, uid, lo, hi) "
        "JOIN claude_sessions s ON s.user_id = r.uid JOIN claude_events e ON e.session_id = s.id "
        "AND e.at >= r.lo AND e.at <= r.hi GROUP BY r.n, s.ref", params)
    best = {}
    for row in found:
        was = best.get(row["n"])
        if was is None or (row["events"], was[1]) > (was[0], row["ref"]):
            best[row["n"]] = (row["events"], row["ref"])
    for n, (_, ref) in best.items():
        runs[n]["session"] = ref
    return runs


async def session_runs(db, session):
    """The runs that went on in a Claude session (the other way round from _with_sessions): its person's runs while it
    was in use whose events are this session's, newest first, at most 40."""
    calls = await db.aall(
        "SELECT c.*, u.name AS user_name, u.email AS user_email FROM agent_calls c LEFT JOIN users u ON u.id = c.user_id "
        "WHERE c.user_id = ? AND c.started >= ? AND c.started <= ? ORDER BY c.id DESC LIMIT 2000",
        (session["user_id"], session["started"] - RUN_SLACK, session["active"] + RUN_SLACK))
    runs = sorted(_runs_of(calls).values(), key=lambda r: r["started"], reverse=True)
    await _with_sessions(db, runs)
    return [dict(r, trace=None if r["run"].startswith("call-") else langfuse_trace.trace_id(r["run"]))
            for r in runs if r["session"] == session["ref"]][:40]


@router.get("/skill-quality")
async def skill_quality(request: Request, days: int = 7, org: int = 0, user: dict = Depends(admin_user)):
    """Task 37E: per skill, in the last `days` days (1, 7 or 30), for one organization (`org`) or all: how often it ran,
    its turns finished or failed, its jobs' failures and retakes, and its grade (skill_stats.py). Titles only, never a
    skill's text; users' own skills as one group. An admin's only (staff.ADMIN_ONLY "skill-quality")."""
    return await offload(skill_stats.report, request.app.state.db, days, org or None)


@router.get("/agent/runs/{run}")
async def agent_run(run: str, request: Request, user: dict = Depends(admin_user)):
    """The calls of one run, in order."""
    db = request.app.state.db
    if run.startswith("call-") and run[5:].isdigit():
        found = await db.aall("SELECT * FROM agent_calls WHERE id = ?", (int(run[5:]),))
    else:
        found = await db.aall("SELECT * FROM agent_calls WHERE run = ? ORDER BY id", (run,))
    if not found:
        raise HTTPException(404, "No such run.")
    # Task 58A: each call's rounds (what each call to the model was for, and its tokens), kept as long as the call
    found = [dict(call, rounds=await offload(request.app.state.traces.rounds, call["id"])) for call in found]
    for call in found:   # Task 59: how each cut the call planned was to open and end (built-in card, motion step, ...)
        try:
            call["cut_routes"] = await _cut_routes(request.app.state, call["id"])
        except Exception as problem:   # words Langfuse could not give back, a row that can't be read: the view still opens
            print("Cut routes of call {} not read: {}".format(call["id"], problem))
            call["cut_routes"] = []
    who = await db.aone("SELECT name, email FROM users WHERE id = ?", (found[0]["user_id"],)) if found[0]["user_id"] else None
    return {"run": run, "calls": found, "user": who, "trace": None if run.startswith("call-") else langfuse_trace.trace_id(run),
            "langfuse": await request.app.state.traces.langfuse.link()}


async def _cut_routes(state, call_id):
    """Task 59: the routes of the assemble steps of a call's answer (agent.cut_routes), read from its kept words; [] when
    it planned no cut or its words are gone. An ending named by library id is read from its row."""
    kept = await _exchange(state, call_id)   # as the call's words are read (Langfuse, when it keeps them alone)
    answer = (kept or {}).get("answer") if isinstance(kept, dict) else None
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except ValueError:
            answer = None
    steps = answer.get("steps") if isinstance(answer, dict) else None
    if not isinstance(steps, list) or not any(isinstance(s, dict) and s.get("tool") == agent.ASSEMBLE_TOOL for s in steps):
        return []
    ids = [i for i in (agent.ending_use(s) for s in steps if isinstance(s, dict) and s.get("tool") == agent.ASSEMBLE_TOOL) if i and i > 0]
    rows = {}
    if ids:
        for row in await state.db.aall("SELECT id, workflow, settings FROM generations WHERE id IN ({})".format(", ".join("?" * len(ids))), tuple(ids)):
            try:   # one row that can't be read never takes the run view down: its ending is then said without its route
                rows[row["id"]] = (row["workflow"], row["settings"] if isinstance(row["settings"], dict) else json.loads(row["settings"] or "{}"))
            except (TypeError, ValueError):
                continue
    return agent.cut_routes(steps, rows)


async def _exchange(state, call_id):
    """A call's words: from its file while it is kept here, else from Langfuse when it keeps them alone (owns_words)."""
    kept = await offload(state.traces.exchange, call_id)
    if not kept and state.traces.langfuse is not None:
        kept = await state.traces.langfuse.exchange(call_id)
    return kept


@router.get("/agent/calls/{call_id}")
async def agent_call(call_id: int, request: Request, user: dict = Depends(admin_user)):
    """One call and its words: the messages sent and the answer, while they are kept (a week)."""
    state = request.app.state
    row = await state.db.aone("SELECT * FROM agent_calls WHERE id = ?", (call_id,))
    if row is None:
        raise HTTPException(404, "No such call.")
    return dict(row, exchange=await _exchange(state, call_id))


@router.post("/agent/calls/{call_id}/replay")
async def replay_call(call_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Ask a model the same as this call asked, to compare: {model}. Pictures are not kept, so they are not sent again."""
    state = request.app.state
    kept = await _exchange(state, call_id)
    if not kept:
        raise HTTPException(404, "The words of this call are no longer kept: they are kept for a week.")
    pictures = sum(int(m.get("images") or 0) for m in kept["messages"])
    messages = [{k: v for k, v in m.items() if k != "images"} for m in kept["messages"]]
    model = str(body.get("model") or "").strip() or None
    started = time.time()
    from .. import claude, payer as payer_lock
    if user["role"] != "admin":   # a paid call the studio pays for: Studio admins only, never another staff role
        raise HTTPException(403, "Only a Studio admin can replay a call.")
    claude.PAYER.set(payer_lock.STUDIO)   # a Studio admin's console tool: open on a paid key (payer.py, listed in docs)
    answer = await state.agent.chat(messages, kept["format"], model=model, purpose="replay")
    await offload(audit.record, request, user, "Replayed an agent call", str(call_id), answer.get("_model") or "")
    return {"model": answer.get("_model"), "seconds": round(time.time() - started, 2), "usage": answer.get("_usage"),
            "answer": {k: v for k, v in answer.items() if not k.startswith("_")}, "pictures_left_out": pictures}


@router.post("/agent/calls/{call_id}/dataset")
async def call_to_dataset(call_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Keep this call in a Langfuse dataset, to test the agent's prompts and models against later: {dataset, note?}.
    The dataset is made when it is not there. What was sent is the item's input, the answer what is expected."""
    state = request.app.state
    row = await state.db.aone("SELECT id, run FROM agent_calls WHERE id = ?", (call_id,))
    if row is None:
        raise HTTPException(404, "No such call.")
    name = " ".join(str(body.get("dataset") or "").split())[:100]
    if not name:
        raise HTTPException(400, "Name the dataset.")
    kept = await _exchange(state, call_id)
    if not kept:
        raise HTTPException(404, "The words of this call are no longer kept: they are kept for a week.")
    sender = state.traces.langfuse
    if not await offload(sender.words):
        raise HTTPException(400, "Words are not sent to Langfuse (Settings, Langfuse). Turn that on to keep calls in a dataset.")
    try:
        item = await sender.to_dataset(name, kept["messages"], kept["answer"], row["run"], str(body.get("note") or "").strip()[:500])
    except LookupError as error:
        raise HTTPException(400, str(error))
    except httpx.HTTPStatusError as error:
        raise HTTPException(502, "Langfuse refused it ({}): {}".format(error.response.status_code, error.response.text[:200]))
    except httpx.HTTPError as error:
        raise HTTPException(502, "Langfuse did not answer ({}).".format(type(error).__name__))
    await offload(audit.record, request, user, "Kept an agent call in a Langfuse dataset", str(call_id), name)
    return {"dataset": name, "item": item.get("id")}


@router.put("/agent/targets")
async def agent_targets(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Task 58B: the soft targets in tokens read, {kind: tokens} (turn_targets.KINDS). Nothing is stopped by them."""
    state = request.app.state
    before = await offload(turn_targets.targets, state.db)
    try:
        found = await offload(turn_targets.save, state.db, body)
    except ValueError as error:
        raise HTTPException(400, str(error))
    changed = ["{}: {:,} to {:,}".format(k, before[k], found[k]) for k in found if found[k] != before[k]]
    if changed:
        await offload(audit.record, request, user, "Changed the agent's token targets", "", "; ".join(changed))
    return {"targets": found}


@router.put("/agent/context")
async def agent_context(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Task 39B: when an agent tab's Claude session is compacted besides 90 % of its window: {"ceiling", "stage_floor"}
    in tokens (sessions.CONTEXT_SETTINGS). Takes effect from the next message."""
    state = request.app.state
    before = await offload(sessions.context_settings, state.db)
    try:
        found = await offload(sessions.save_context_settings, state.db, body)
    except ValueError as error:
        raise HTTPException(400, str(error))
    changed = ["{}: {:,} to {:,}".format(k, before[k], found[k]) for k in found if found[k] != before[k]]
    if changed:
        await offload(audit.record, request, user, "Changed when agent sessions are compacted", "", "; ".join(changed))
    return {"context": found}


@router.put("/agent/roles")
async def agent_roles(body: dict, request: Request, user: dict = Depends(admin_user)):
    """The models for the agent's roles: {main, fast, vision}; an empty one follows config.json. Takes effect at once."""
    state = request.app.state
    before = await offload(roles.chosen, state.db)
    found = await offload(roles.save, state.db, state.agent, body)
    changed = ["{}: {} to {}".format(role, before[role] or "config.json", found[role] or "config.json") for role in found if found[role] != before[role]]
    if changed:
        await offload(audit.record, request, user, "Changed the agent's models", "", "; ".join(changed))
    return {"roles": found, "configured": getattr(state.agent, "configured", {})}


# ---------------------------------------------------------------- guardrails: the studio's stop and the limits

@router.get("/guardrails")
async def get_guardrails(request: Request, user: dict = Depends(admin_user)):
    return await offload(guardrails.shown, request.app.state.db)


@router.put("/guardrails")
async def set_guardrails(body: dict, request: Request, user: dict = Depends(admin_user)):
    """{"stop": true/false, "text"?, "limits"?: {name: number}} (guardrails.py). The stop takes effect at once."""
    try:
        found = await offload(guardrails.save, request.app.state.db, body, user.get("name") or user.get("email") or "")
    except ValueError as error:
        raise HTTPException(400, str(error))
    await offload(audit.record, request, user, "Changed the guardrails", "", json.dumps(body, ensure_ascii=False)[:200])
    return found


# ---------------------------------------------------------------- maintenance and alerts

@router.put("/maintenance")
async def set_maintenance(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Turn maintenance mode on ({on: true, text}) or off. While it is on, new jobs are refused and their credits given
    back; the waiting and running ones still finish, and the studio shows the message."""
    db = request.app.state.db
    if body.get("on") is True:
        text = " ".join(str(body.get("text") or "").split())[:300] or "The studio is under maintenance. New jobs can start again soon."
        await db.aset_setting("maintenance", json.dumps({"text": text, "since": (await offload(health.maintenance, db) or {}).get("since") or time.time()}))
        await offload(audit.record, request, user, "Turned on maintenance mode", "", text[:200])
    else:
        await db.aset_setting("maintenance", "{}")
        await offload(audit.record, request, user, "Turned off maintenance mode")
    closed = await offload(health.maintenance, db)
    return dict(closed, on=True) if closed else {"on": False}


@router.get("/alerts")
async def alerts(request: Request, user: dict = Depends(admin_user)):
    """What the watcher found: the alerts still open and the latest ones, and where they are sent."""
    db = request.app.state.db
    return {"open": await db.aall("SELECT * FROM alerts WHERE ended IS NULL ORDER BY started"),
            "recent": await db.aall("SELECT * FROM alerts ORDER BY started DESC LIMIT 40"),
            "phone": phone.shown(await offload(phone.config, db)), "every": health.CHECK_EVERY, "confirm": health.CONFIRM}


@router.put("/alerts/phone")
async def set_phone(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Where alerts go: {telegram_token, telegram_chat, ntfy_url}. A token left empty keeps the saved one; `telegram:
    false` removes Telegram."""
    db = request.app.state.db
    found = await offload(phone.config, db)
    if body.get("telegram") is False:
        found.update(telegram_token="", telegram_chat="")
    else:
        token = str(body.get("telegram_token") or "").strip()
        if token:
            if not re.match(r"^\d+:[\w-]{20,}$", token):
                raise HTTPException(400, "That doesn't look like a bot token. @BotFather gives one like 123456789:AAH…")
            found["telegram_token"] = token
        if "telegram_chat" in body:
            chat = str(body.get("telegram_chat") or "").strip()
            if chat and not re.match(r"^-?\d{1,20}$|^@\w{4,}$", chat):
                raise HTTPException(400, "A chat is a number (or @channel name).")
            found["telegram_chat"] = chat
    if "ntfy_url" in body:
        url = str(body.get("ntfy_url") or "").strip()
        if url and not re.match(r"^https?://[^\s/]+/[\w.-]+$", url):
            raise HTTPException(400, "An ntfy address is the server and a topic, for example https://ntfy.sh/scene-alerts-7f3k.")
        found["ntfy_url"] = url
    await offload(phone.save, db, found)
    await offload(audit.record, request, user, "Changed the phone alerts")
    return phone.shown(found)


@router.post("/alerts/telegram-chat")
async def find_telegram_chat(request: Request, user: dict = Depends(admin_user)):
    """The admin's chat with their bot, from the newest message they sent it, saved as where alerts go."""
    db = request.app.state.db
    found = await offload(phone.config, db)
    if not found["telegram_token"]:
        raise HTTPException(400, "Save the bot's token first.")
    async with httpx.AsyncClient(timeout=10) as http:
        chat = await phone.telegram_chat(http, found["telegram_token"])
    if chat is None:
        raise HTTPException(400, "No message found. Open your bot in Telegram, press Start or send it any message, then try again.")
    found["telegram_chat"] = chat
    phone.save(db, found)
    return phone.shown(found)


@router.post("/alerts/test")
async def test_alert(request: Request, user: dict = Depends(admin_user)):
    """Send a test alert everywhere alerts go, and say what happened on each."""
    db = request.app.state.db
    async with httpx.AsyncClient(timeout=10) as http:
        results = await phone.send(http, db, "test", "A test from the admin console, sent by {}. Alerts will arrive like this.".format(user["name"]))
    if not results:
        raise HTTPException(400, "Nowhere to send it yet: set up Telegram or ntfy first.")
    return {"results": results}


@router.get("/announcement")
async def announcement(request: Request, user: dict = Depends(admin_user)):
    return await offload(current_announcement, request.app.state.db)


@router.put("/announcement")
async def set_announcement(body: dict, request: Request, user: dict = Depends(admin_user)):
    """A message every user sees at the top of the studio: {text, level: info|warning, hours: 0 for until removed}.
    Empty text removes it."""
    db = request.app.state.db
    text = " ".join(str(body.get("text") or "").split())[:300]
    if not text:
        await db.aset_setting("announcement", "{}")
        await offload(audit.record, request, user, "Removed the announcement")
        return {}
    hours = _number(body, "hours", 24 * 30) if body.get("hours") not in (None, "") else 0
    found = {"text": text, "level": "warning" if body.get("level") == "warning" else "info",
             "until": time.time() + hours * 3600 if hours else None, "set": time.time()}
    await db.aset_setting("announcement", json.dumps(found))
    await offload(audit.record, request, user, "Published an announcement", "", text[:200])
    return await offload(current_announcement, db)


# ---------------------------------------------------------------- pricing

# What an admin may set on a credit package and on a server: field -> type.
# Task 15: "description", one short line on the plan's card (credit_plans.DESCRIPTION_MOST), and "popular" (one plan at most).
PACKAGE_FIELDS = {"name": str, "price_inr": float, "credits": int, "bonus_credits": int, "active": bool, "description": str,
                  "popular": bool}
SERVER_FIELDS = {"name": str, "cpu": str, "gpu": str, "vram_gb": float, "role": str, "renders": bool, "idle_power_w": float,
                 "generation_power_w": float, "max_power_w": float, "preferred_workflows": str, "supported_workflows": str,
                 "purchase_price_inr": float, "purchase_date": str, "life_months": float, "salvage_value_inr": float,
                 "productive_hours": float, "active": bool}
REQUIRED = ("name", "price_inr", "credits", "bonus_credits")   # a number left empty anywhere else means "not known yet"
TABLES = {"packages": ("credit_packages", PACKAGE_FIELDS, "credit package"), "servers": ("servers", SERVER_FIELDS, "server")}


def _amount(value, label, empty=None, maximum=1e9):
    """A number an admin typed, or `empty` when the box was left blank."""
    if value is None or str(value).strip() == "":
        return empty
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise HTTPException(400, "{} must be a number.".format(label))
    if not 0 <= value <= maximum:
        raise HTTPException(400, "{} must be between 0 and {:g}.".format(label, maximum))
    return value


def _row(body, fields):
    """The fields of `body` that the table has, each as its type."""
    row = {}
    for key, kind in fields.items():
        if key not in body:
            continue
        label = key.replace("_", " ").capitalize()
        if kind is bool:
            row[key] = 1 if body[key] else 0
        elif kind is str:
            row[key] = " ".join(str(body[key] or "").split())[:300]
        else:
            row[key] = _amount(body[key], label, 0 if key in REQUIRED else None)
            if kind is int and row[key] is not None:
                if row[key] != int(row[key]):   # a package's credits: stored units, typed with one decimal at most
                    raise HTTPException(400, "{}: a number of credits with at most one decimal.".format(label))
                row[key] = int(row[key])
        if key == "name" and not row[key]:
            raise HTTPException(400, "Give it a name.")
        if key == "description" and fields is PACKAGE_FIELDS:
            row[key] = " ".join(str(body[key] or "").split())
            if len(row[key]) > credit_plans.DESCRIPTION_MOST:
                raise HTTPException(400, "Keep the description to {} characters.".format(credit_plans.DESCRIPTION_MOST))
    return row


POPULAR_TAKEN = "Another plan was just marked Popular: reload."


def _write_pricing_row(db, name, row, row_id=None):
    """Insert (row_id None) or change a row of a pricing list, in one transaction. Returns (the new row's id or None,
    the names of the credit packages whose Popular mark it took).

    A credit package (Task 15): one at most is Popular (the database's index, credit_packages_one_popular, refuses a
    second). Marking one takes the mark from any other; a package that is (or is being) switched off is never Popular,
    so switching one off takes its mark away. Two admins marking two plans at the same moment: the second gets a 409."""
    taken = []
    try:
        with db.transaction():
            if name == "credit_packages":
                was = db.one("SELECT active FROM credit_packages WHERE id = ? FOR UPDATE", (row_id,)) if row_id else None
                active = row.get("active", was["active"] if was else 1)
                if not active:
                    row["popular"] = 0
                if row.get("popular"):
                    taken = [r["name"] for r in db.all(
                        "UPDATE credit_packages SET popular = 0 WHERE popular = 1 AND id <> ? RETURNING name", (row_id or 0,))]
            if row_id is None:
                return db.run("INSERT INTO {} ({}) VALUES ({})".format(name, ", ".join(row), ", ".join("?" * len(row))),
                              tuple(row.values())), taken
            db.run("UPDATE {} SET {} WHERE id = ?".format(name, ", ".join(key + " = ?" for key in row)), (*row.values(), row_id))
            return None, taken
    except db.psycopg.errors.UniqueViolation as error:
        if getattr(error.diag, "constraint_name", None) == "credit_packages_one_popular":
            raise HTTPException(409, POPULAR_TAKEN)
        raise


def _popular_words(taken):
    """The audit line's detail when a package took the Popular mark from others (both plans named), else ""."""
    return "Marked Popular; taken from {}".format(", ".join(taken)) if taken else ""


async def _pricing_items(state):
    """The workflow listing for the Pricing section: each model with its provider's price, a starting point for the
    studio's."""
    items = await state.catalog.listing()
    for item in items:
        wf = await state.catalog.load(item["id"])
        provider = wf["profile"].get("provider") or {}
        item["provider_price"] = provider_workflows.price_words(provider.get("pricing") or {})
        if (provider.get("limits") or {}).get("paid"):   # OpenRouter's: dollars a video token, as OpenRouter lists them now
            item["paid_usd"] = (provider.get("pricing") or {}).get("usd") or {}
            item["paid_model"] = provider.get("model")
        if (provider.get("limits") or {}).get("eleven_model"):   # ElevenLabs': our cost from its plan's price
            item["eleven_model"] = provider.get("model")
    return items


def _eleven_costs(credits, item, own):
    """An ElevenLabs model's cost to the studio beside its price, in Studio credits: a voiceover's for 1,000 characters,
    a sound effect's for one job, with a warning when the price is below cost or missing."""
    from ..providers import elevenlabs
    speech = item.get("eleven_model") == elevenlabs.SPEECH
    usd = elevenlabs.USD_PER_1000_CHARACTERS if speech else elevenlabs.USD_PER_SOUND
    cost = usd * credits.inr_per_usd * 1000 / credits.inr_per_1000 if credits.inr_per_1000 else 0.0
    if speech:
        price = own.get("credits_per_1000_chars")
        unit = "1,000 characters"
    else:
        price = credits.cost(item["id"], elevenlabs.SOUND_DEFAULT_SECONDS)
        unit = "sound effect"
    warnings, least = [], credits.least_markup
    if price is None:
        warnings.append("No price for each 1,000 characters: a voiceover is priced as 5 seconds of audio.")
    elif price < cost * least:
        warnings.append("Below cost (under cost × {:g}): {} credits a {} against a cost of about {}.".format(
            least, units.shown(price, 2), unit, units.shown(cost, 2)))
    return {"unit": unit, "usd": usd, "cost": round(cost, 1), "price": price,
            "margin": round((price - cost) / cost * 100) if price is not None and cost else None, "warnings": warnings}


def _picture_costs(credits, item, model, listed):
    """A paid picture model's cost to the studio beside its price, one picture at each size and quality (with no picture
    given), each picture given and the job, and warnings: no price table, a size priced below cost or not at all,
    OpenRouter's listed price no longer ours."""
    from ..providers import openrouter, openrouter_images
    entry = openrouter_images.IMAGES[model]
    table = credits.image_table(item["id"])
    per_usd = credits.inr_per_usd * 1000 / credits.inr_per_1000 if credits.inr_per_1000 else 0
    rows, warnings = [], []
    if table is None:
        warnings.append("No price of its own: jobs on it are refused until one is set.")
    for k, ours in entry["usd"].items():
        resolution, _, quality = k.partition("|")
        usd = float(listed.get(k, ours))
        cost = (usd + float(entry.get("per_job") or 0)) * per_usd
        price = credits.table_price(table, {"resolution": resolution, "quality": quality}) if table else None
        rows.append({"resolution": " ".join(x for x in (resolution, quality) if x) or "any", "cost": round(cost, 1),
                     "price": price, "usd": usd, "unit": "image",
                     "margin": round((price - cost) / cost * 100) if price is not None and cost else None})
        if table is not None and price is None:
            warnings.append("No price at {}: jobs at that size are refused.".format(rows[-1]["resolution"]))
        elif price is not None and price < cost * credits.least_markup:
            warnings.append("Below cost at {} (under cost × {:g}): {} credits a picture against a cost of {}.".format(
                rows[-1]["resolution"], credits.least_markup, units.shown(price, 2), units.shown(cost, 2)))
        if abs(usd - ours) > ours * 1e-6:
            warnings.append("OpenRouter now lists ${} a picture at {} (our table: ${}).".format(
                openrouter.dollars(usd), rows[-1]["resolution"], openrouter.dollars(ours)))
    each = max([openrouter_images.per_ref(entry, r.split("|")[0]) for r in entry["usd"]] or [0])
    if each and table is not None:
        given = table.get("per_reference") or 0
        given = max(given.values(), default=0) if isinstance(given, dict) else given
        rows.append({"resolution": "each picture given", "cost": round(each * per_usd, 1), "price": given, "usd": each,
                     "unit": "image", "margin": round((given - each * per_usd) / (each * per_usd) * 100) if given else None})
        if float(given or 0) < each * per_usd * credits.least_markup:
            warnings.append("Below cost for each picture given (under cost × {:g}): {} credits against {}.".format(
                credits.least_markup, units.shown(given or 0, 2), units.shown(each * per_usd, 2)))
    return {"rows": rows, "warnings": list(dict.fromkeys(warnings))}


def _paid_costs(credits, item, own_factors, per_second):
    """A paid model's (OpenRouter's) cost to the studio beside its price, both in credits a second at each resolution,
    and warnings: a price below cost, no price, OpenRouter's listed price no longer our table's."""
    from ..providers import openrouter, openrouter_images
    model, listed = item.get("paid_model"), item.get("paid_usd") or {}
    if model in openrouter_images.IMAGES:
        return _picture_costs(credits, item, model, listed)
    if model not in openrouter.MODELS:
        return None
    entry = openrouter.MODELS[model]
    table = entry["usd"]
    factors = credits.factors(item["id"])["resolution"]
    unit = "a video token" if entry["unit"] == "video_token" else "a megapixel-second" if entry["unit"] == "megapixel_second" \
        else "a second"
    rows, warnings = [], []
    for resolution in table:   # the model's own resolutions (480p, 720p, 768p, 1080p, 2K), in the unit it is billed in
        usd = listed.get(resolution, table[resolution])
        cost = openrouter.credits_per_second_cost(model, resolution, credits.inr_per_usd, credits.inr_per_1000, {resolution: usd})
        tier = openrouter.tier(resolution)
        price = per_second * (factors.get(tier, 1.0) if tier else 1.0) if per_second is not None else None
        rows.append({"resolution": resolution or "any", "cost": round(cost, 1), "price": round(price, 1) if price is not None else None,
                     "usd": usd, "unit": entry["unit"],
                     "margin": round((price - cost) / cost * 100) if price is not None and cost else None})
        if price is None:
            warnings.append("No price of its own: jobs on it are refused until one is set.")
        elif price < cost * credits.least_markup:
            warnings.append("Below cost at {} (under cost × {:g}): {} credits a second against a cost of {}.".format(
                resolution or "any size", credits.least_markup, units.shown(price, 2), units.shown(cost, 2)))
        if abs(float(usd) - table[resolution]) > table[resolution] * 1e-6:
            warnings.append("OpenRouter now lists ${} {}{} (our table: ${}).".format(
                openrouter.dollars(usd), unit, " at " + resolution if resolution else "", openrouter.dollars(table[resolution])))
    if entry.get("usd_per_image"):   # what OpenRouter adds for each picture given, beside our price of one (Task 9)
        own = credits._json(own_factors or "{}").get(credits_module.PER_PICTURE)
        cost = float(entry["usd_per_image"]) * credits.credits_per_usd
        rows.append({"resolution": "each picture given", "cost": round(cost, 1), "price": own, "usd": entry["usd_per_image"],
                     "unit": "image", "margin": round((own - cost) / cost * 100) if own is not None and cost else None})
    return {"rows": rows, "warnings": list(dict.fromkeys(warnings))}


def _pricing(state, items):
    """Everything the Pricing section shows. `items` is the workflow listing."""
    credits, db = state.credits, state.db
    listed = []
    for item in items + [{"id": MOTION, "kind": "motion", "title": "Motion graphics"},
                         {"id": OVERLAY, "kind": "overlay", "title": "Motion graphics over a video"},
                         {"id": CAPTURE, "kind": "capture", "title": "Website capture"}]:
        own = credits.pricing(item["id"]) or {}
        base, per_second, multiplier = credits.rate_for(item["id"])
        listed.append({
            "id": item["id"], "kind": item["kind"], "title": item["title"], "error": item.get("error"),
            "credits_per_second": own.get("credits_per_second"), "base_credits": own.get("base_credits"),
            # a voiceover priced by its characters (migration 0031): credits for each 1,000, and the least a job costs
            "credits_per_1000_chars": own.get("credits_per_1000_chars"), "min_credits": own.get("min_credits"),
            "eleven": _eleven_costs(credits, item, own) if item.get("eleven_model") else None,
            "resolution_multiplier": own.get("resolution_multiplier", 1), "quality_multiplier": own.get("quality_multiplier", 1),
            "preferred_server": own.get("preferred_server", ""), "fallback_servers": own.get("fallback_servers", ""),
            "enabled": bool(own.get("enabled", 1)), "admins_only": bool(own.get("admins_only")),
            "own_factors": credits._json(own.get("factors") or "{}"),
            # A generation workflow: its models, each with its resolutions and the provider's prices (a starting
            # point), and the studio's own price of each model at each resolution (credits.model_prices).
            "models": item.get("model_catalog") or [], "model_prices": credits.model_prices(item["id"]) if item.get("model_catalog") else {},
            "provider_price": item.get("provider_price") or "",
            # a paid model (OpenRouter's): what a second costs us beside what it is sold for, and warnings
            "paid": _paid_costs(credits, item, own.get("factors"), own.get("credits_per_second")) if item.get("paid_model") else None,
            # What it comes to: the rate in force, and the price of one image or of five seconds.
            "base": base, "per_second": per_second, "multiplier": multiplier,
            "example": credits.character_cost(item["id"], 1000) if own.get("credits_per_1000_chars") is not None
            else credits.cost(item["id"], 5)})
    return {"rates": credits.rates(), "per_job": list(PER_JOB), "inr_per_1000_credits": credits.inr_per_1000,
            "electricity_inr_per_kwh": credits.electricity_rate, "inr_per_usd": credits.inr_per_usd,
            # Task 9: the landed dollar (a note below LOW_INR_PER_USD) and the three markups
            "low_inr_per_usd": credits_module.LOW_INR_PER_USD, "paid_markup": credits.paid_markup,
            "agent_markup": credits.agent_markup, "least_markup": credits.least_markup, "workflows": listed,
            "packages": db.all("SELECT * FROM credit_packages ORDER BY price_inr, id"),
            "servers": db.all("SELECT * FROM servers ORDER BY id")}


@router.get("/pricing")
async def get_pricing(request: Request, user: dict = Depends(admin_user)):
    """The credit rates, each workflow's own pricing, the credit packages and the servers."""
    return await offload(_pricing, request.app.state, await _pricing_items(request.app.state))


@router.get("/pricing/llm")
async def get_llm_pricing(request: Request, user: dict = Depends(admin_user)):
    """What a message to the agent costs with each model it can use (and any model that has a price but is not there now)."""
    state = request.app.state
    try:
        models = await state.agent.models()
    except AgentError:
        models = []
    prices = await offload(state.credits.llm_prices)
    # A Claude model with no flat price is charged by its tokens: "tokens" is Anthropic's price per million of each kind, in $.
    tokens = lambda m: dict(zip(("input", "output", "cache_read", "cache_write"), state.credits.token_prices(m) or ())) or None
    return {"models": [{"model": m, "credits": prices.get(m, 0), "available": m in models, "tokens": tokens(m)}
                       for m in [*models, *(p for p in prices if p not in models)]],
            "inr_per_1000_credits": await offload(lambda: state.credits.inr_per_1000),
            "inr_per_usd": await offload(lambda: state.credits.inr_per_usd),
            "agent_markup": await offload(lambda: state.credits.agent_markup)}


@router.put("/pricing/llm")
async def put_llm_pricing(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Set what a message to the agent costs with one model: {"model", "credits"}; 0 makes it free."""
    state = request.app.state
    model = str(body.get("model") or "").strip()[:120]
    if not model:
        raise HTTPException(400, "Name the model.")
    value = _amount(body.get("credits"), "Credits per message", maximum=1e5)   # stored units, typed in credits (Task 8)
    if value is None or value != int(value):
        raise HTTPException(400, "Credits per message: a number of credits with at most one decimal.")
    before = await offload(state.credits.llm_cost, model)
    await offload(state.credits.set_llm_price, model, int(value))
    if int(value) != before:
        await offload(audit.record, request, user, "Changed agent model pricing", model, "{} cr to {} cr a message".format(units.shown(before), units.shown(int(value))))
    return await get_llm_pricing(request, user)


MARKUPS = ("paid_markup", "agent_markup", "least_markup")   # Task 9: our cost times these


@router.put("/pricing")
async def put_pricing(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Change the rate of a kind, the price of electricity, or the rupees a US dollar buys (what Claude's tokens are
    charged at). What a credit is worth is fixed (Task 8: 1 credit = ₹1, inr_per_1000_credits 100 for 1,000 stored
    units): a new value is refused. A rate is in stored units, typed in credits with two decimals at most."""
    state = request.app.state
    changed = []
    given = body.get("rates") if isinstance(body.get("rates"), dict) else {}
    values = {"rate_" + kind: given[kind] for kind in RATES if kind in given}
    values.update({key: body[key] for key in ("inr_per_1000_credits", "electricity_inr_per_kwh", "inr_per_usd") + MARKUPS if key in body})
    before = {**{"rate_" + k: v for k, v in (await offload(state.credits.rates)).items()},
              **await offload(lambda: {"inr_per_1000_credits": state.credits.inr_per_1000,
                                       "electricity_inr_per_kwh": state.credits.electricity_rate,
                                       "inr_per_usd": state.credits.inr_per_usd, "paid_markup": state.credits.paid_markup,
                                       "agent_markup": state.credits.agent_markup, "least_markup": state.credits.least_markup})}
    for key, value in values.items():
        label = key.replace("rate_", "").replace("_", " ")
        value = _amount(value, label.capitalize(), maximum=1e6)
        if value is None:
            raise HTTPException(400, "{} can't be left empty.".format(label.capitalize()))
        if key in MARKUPS and not 1 <= value <= 10:   # a markup below 1 would sell below cost
            raise HTTPException(400, "{} must be between 1 and 10.".format(label.capitalize()))
        if key == "inr_per_usd" and value <= 0:
            raise HTTPException(400, "Rupees per US dollar must be above 0.")
        values[key] = value
    paid = values.get("paid_markup", before["paid_markup"])
    if values.get("least_markup", before["least_markup"]) > paid:   # the least can't be above what paid models are priced at
        raise HTTPException(400, "The least markup can't be above the markup for paid models ({:g}).".format(paid))
    for key, value in values.items():
        label = key.replace("rate_", "").replace("_", " ")
        if key == "inr_per_1000_credits" and value != before[key]:
            raise HTTPException(400, "What a credit is worth is fixed: 1 credit = ₹1.")
        if key.startswith("rate_") and value != before[key] and not units.fits(value, 2):
            raise HTTPException(400, "{}: a number of credits with at most two decimals.".format(label.capitalize()))
        if value != before[key]:
            await state.db.aset_setting(key, value)
            changed.append("{}: {} to {}".format(label, units.credits_text(before[key], 2), units.credits_text(value, 2))
                           if key.startswith("rate_") else "{}: {:g} to {:g}".format(label, before[key], value))
    if changed:
        await offload(audit.record, request, user, "Changed pricing", "", "; ".join(changed))
    return await offload(_pricing, state, await _pricing_items(state))


@router.put("/pricing/workflow")
async def put_workflow_pricing(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Give one workflow its own pricing, or switch it off. A rate left empty follows the rate of the workflow's kind."""
    state = request.app.state
    workflow = str(body.get("workflow") or "")
    if workflow not in (MOTION, OVERLAY, CAPTURE) and not await state.catalog.known(workflow):
        raise HTTPException(404, "There is no model named '{}'.".format(workflow))
    row = {
        "credits_per_second": _amount(body.get("credits_per_second"), "Credits per second", maximum=1e6),
        "base_credits": _amount(body.get("base_credits"), "Base credits", maximum=1e6),
        "resolution_multiplier": _amount(body.get("resolution_multiplier"), "Resolution multiplier", 1, 1000),
        "quality_multiplier": _amount(body.get("quality_multiplier"), "Quality multiplier", 1, 1000),
        "preferred_server": " ".join(str(body.get("preferred_server") or "").split())[:80],
        "fallback_servers": " ".join(str(body.get("fallback_servers") or "").split())[:200],
        "enabled": 0 if body.get("enabled") is False else 1,
    }
    for key, label in (("credits_per_1000_chars", "Credits per 1,000 characters"), ("min_credits", "Least credits a job")):
        if key in body:   # a voiceover's price by its characters: changed only when sent, so other forms keep it
            row[key] = _amount(body.get(key), label, maximum=1e6)
    # prices are in stored units, typed in credits with two decimals at most (Task 8); one saved unchanged keeps its value
    stored = await offload(state.credits.pricing, workflow) or {}
    for key, label in (("credits_per_second", "Credits per second"), ("base_credits", "Base credits"),
                       ("credits_per_1000_chars", "Credits per 1,000 characters"), ("min_credits", "Least credits a job")):
        if row.get(key) is not None and row[key] != stored.get(key) and not units.fits(row[key], 2):
            raise HTTPException(400, "{}: a number of credits with at most two decimals.".format(label))
    await state.db.arun("INSERT INTO workflow_pricing (workflow, {}) VALUES (?, {}) ON CONFLICT (workflow) DO UPDATE SET {}".format(
        ", ".join(row), ", ".join("?" * len(row)), ", ".join("{0} = excluded.{0}".format(key) for key in row)),
                 (workflow, *row.values()))
    await offload(state.credits.pricing_changed)
    base, per_second, multiplier = await offload(state.credits.rate_for, workflow)
    await offload(audit.record, request, user, "Changed workflow pricing", workflow, "{} cr + {} cr/s × {:g}{}".format(
        units.shown(base, 2), units.shown(per_second, 2), multiplier, "" if row["enabled"] else " · switched off"))
    return await offload(_pricing, state, await _pricing_items(state))


# ---------------------------------------------------------------- resolution and quality factors

def _tier_times(db, days=90):
    """How long the renders of each resolution and quality took, from the jobs of the last `days` days that finished:
    seconds of render per second of video asked for, and seconds a picture. {"resolution": {tier: (average, jobs)},
    "quality": {...}}."""
    found = {"resolution": {}, "quality": {}}
    for job in db.all("SELECT workflow, settings, started, finished, seconds_requested FROM jobs WHERE status = 'done' "
                      "AND started IS NOT NULL AND finished IS NOT NULL AND created > ?", (time.time() - days * DAY,)):
        try:
            settings = json.loads(job["settings"])
        except ValueError:
            continue
        took = job["finished"] - job["started"]
        per = took / job["seconds_requested"] if job["seconds_requested"] else took
        tier = credits_module.RESOLUTION_TIER.get(settings.get("resolution") if isinstance(settings.get("resolution"), int) else None)
        if tier and not job["workflow"].startswith("image/"):
            found["resolution"].setdefault(tier, []).append(per)
        quality = (settings.get("options") or {}).get("quality")
        if quality:
            found["quality"].setdefault(str(quality), []).append(per)
    return {group: {k: (sum(v) / len(v), len(v)) for k, v in tiers.items()} for group, tiers in found.items()}


def _suggested(times):
    """Factors in proportion to how long each tier took, against 720p and final (or high): what each costs the GPU."""
    suggested = {}
    for group, reference in (("resolution", ("720",)), ("quality", ("final", "high"))):
        base = next((times[group][r][0] for r in reference if r in times[group]), None)
        if base:
            suggested[group] = {tier: round(avg / base, 2) for tier, (avg, _) in times[group].items()}
    return suggested


@router.get("/pricing/factors")
async def get_factors(request: Request, user: dict = Depends(admin_user)):
    """The studio's resolution and quality factors, what they began as, and factors suggested by how long renders of
    each took, with how many jobs each suggestion stands on."""
    state = request.app.state
    times = await offload(_tier_times, state.db)
    return {"factors": await offload(state.credits.factors), "defaults": credits_module.FACTORS, "suggested": _suggested(times),
            "samples": {group: {tier: n for tier, (_, n) in tiers.items()} for group, tiers in times.items()},
            "rates": await offload(state.credits.rates)}


def _factor_table(body):
    """{"resolution": {...}, "quality": {...}} with each factor a number from 0 to 20; a factor left empty is dropped."""
    found = {}
    for group in ("resolution", "quality"):
        given = body.get(group) if isinstance(body.get(group), dict) else {}
        values = {}
        for key, value in given.items():
            if key not in credits_module.FACTORS[group] or value in (None, ""):
                continue
            number = _amount(value, "The {} factor for {}".format(group, key), 0, 20)
            values[key] = number
        found[group] = values
    return found


@router.put("/pricing/factors")
async def put_factors(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Set the studio's resolution and quality factors; a factor left out goes back to where it began."""
    state = request.app.state
    before = await offload(state.credits.factors)
    await state.db.aset_setting("price_factors", json.dumps(_factor_table(body)))
    after = await offload(state.credits.factors)
    changed = ["{} {}: {:g} to {:g}".format(group, key, before[group][key], after[group][key])
               for group in after for key in after[group] if before[group].get(key) != after[group][key]]
    if changed:
        await offload(audit.record, request, user, "Changed the price factors", "", "; ".join(changed))
    return await get_factors(request, user)


@router.put("/pricing/workflow/factors")
async def put_workflow_factors(body: dict, request: Request, user: dict = Depends(admin_user)):
    """A workflow's own resolution and quality factors over the studio's: {workflow, resolution: {...}, quality: {...}};
    empty ones follow the studio's."""
    state = request.app.state
    workflow = str(body.get("workflow") or "")
    if not await state.catalog.known(workflow):
        raise HTTPException(404, "There is no model named '{}'.".format(workflow))
    table = _factor_table(body)
    # What else the row's factors hold stays as it is: a generation workflow's model prices, a picture model's price
    # table, a video model's price a picture given and its length factors (Task 9)
    stored = credits_module.Credits._json(((await offload(state.credits.pricing, workflow)) or {}).get("factors") or "{}")
    kept = {k: v for k, v in stored.items() if k not in table and v not in (None, {}, [])}
    own = json.dumps(dict(table, **kept)) if any(table.values()) or kept else ""
    await state.db.arun("INSERT INTO workflow_pricing (workflow, factors) VALUES (?, ?) ON CONFLICT (workflow) DO UPDATE SET factors = excluded.factors",
                 (workflow, own))
    await offload(state.credits.pricing_changed)
    await offload(audit.record, request, user, "Changed a workflow's price factors", workflow, own or "follows the studio's")
    return {"workflow": workflow, "factors": await offload(state.credits.factors, workflow), "own": table}


# ---------------------------------------------------------------- Task 9: prices that cover their real cost

async def _listed_dollars(state):
    """{workflow id: OpenRouter's current dollars at each resolution or size}, as the catalog last read them."""
    return {item["id"]: item["paid_usd"] for item in await _pricing_items(state) if item.get("paid_usd")}


@router.get("/pricing/reprice")
async def reprice_preview(request: Request, user: dict = Depends(admin_user)):
    """Reprice paid models, the preview: each paid model's cost, today's price and the new one (repricing.preview).
    Nothing changes here."""
    state = request.app.state
    return await offload(repricing.preview, state, await _listed_dollars(state))


@router.post("/pricing/reprice")
async def reprice_apply(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Reprice the paid models ticked in the preview: {"workflows": [...], "token": the preview's, "confirm": true}.
    What is written is exactly what that preview showed: when the prices are no longer those (the dollar, a markup or
    OpenRouter's listed price changed since), nothing is written and a 409 asks for a new preview. Each change goes to
    the audit log with its old and new price; a model left out keeps its price."""
    state = request.app.state
    if body.get("confirm") is not True:
        raise HTTPException(400, "Confirm the new prices first.")
    token = str(body.get("token") or "")
    if not token:
        raise HTTPException(400, "Preview the new prices first.")
    wanted = [str(w) for w in body.get("workflows") or [] if isinstance(w, str)]
    known = {w for w, *_ in repricing.paid_models()}
    unknown = [w for w in wanted if w not in known]
    if unknown:
        raise HTTPException(400, "Not a paid model: {}.".format(", ".join(unknown[:5])))
    try:
        done = await offload(repricing.apply, state, wanted, await _listed_dollars(state), token)
    except repricing.Changed as changed:
        raise HTTPException(409, str(changed))
    for workflow, name, before, after in done:
        await offload(audit.record, request, user, repricing.REPRICED, workflow, "{}: {} to {}".format(name, before, after))
    preview = await offload(repricing.preview, state, await _listed_dollars(state))
    return dict(preview, repriced=[w for w, *_ in done])


@router.get("/pricing/h3")
async def h3_preview(request: Request, user: dict = Depends(admin_user)):
    """Apply suggested H3 prices, the preview: today's price of MiniMax H3 on our server beside the suggested one."""
    return await offload(repricing.h3_preview, request.app.state)


@router.post("/pricing/h3")
async def h3_apply(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Write the suggested H3 prices ({"confirm": true}), with the old and new in the audit log."""
    state = request.app.state
    if body.get("confirm") is not True:
        raise HTTPException(400, "Confirm the new prices first.")
    before, after = await offload(repricing.h3_apply, state)
    await offload(audit.record, request, user, "Applied suggested H3 prices", repricing.H3, "{} to {}".format(before, after))
    return await offload(repricing.h3_preview, state)


@router.get("/economics")
async def economics(request: Request, days: int = 30, user: dict = Depends(admin_user)):
    """What each workflow earned and what it cost, from the jobs of the last `days` days (Task 9): electricity (the
    time a job ran, at the power of its server), the server's hardware for each hour of rendering, what a paid provider
    charged (each job's cost_usd at the landed dollar, failed and cancelled ones too), and the agent's tokens. Credits
    spent from old personal (welcome) credits are history, apart: nobody paid for them."""
    state = request.app.state
    return await offload(_economics, state, days if days in RANGES else 30, {w["id"]: w for w in await state.catalog.listing()})


def hardware_per_hour(server):
    """What one hour of rendering costs of a server's hardware, in rupees: (purchase price − salvage value) over its
    life in months × its productive hours a month. None while any of these is not set."""
    price, months, hours = server.get("purchase_price_inr"), server.get("life_months"), server.get("productive_hours")
    if not price or not months or not hours:
        return None
    return max(0.0, float(price) - float(server.get("salvage_value_inr") or 0)) / (float(months) * float(hours))


AGENT = "agent"   # the Economics row of messages to the agent


def _economics(state, days, titles):
    db = state.db
    since = time.time() - days * DAY
    servers = db.all("SELECT * FROM servers ORDER BY id")
    watts = {s["name"]: s["generation_power_w"] for s in servers}
    hourly = {s["name"]: hardware_per_hour(s) for s in servers}
    rendering = next((s for s in servers if s["renders"] and s["active"]), None)   # for jobs from before servers were recorded
    usual = rendering["generation_power_w"] if rendering else None
    usual_hourly = hardware_per_hour(rendering) if rendering else None
    per_kwh, per_credit, per_usd = state.credits.electricity_rate, state.credits.inr_per_1000 / 1000, state.credits.inr_per_usd

    found = {}
    for row in db.all(
            "SELECT workflow, server, COALESCE((provider->>'paid')::boolean, false) AS paid, (org_id IS NULL) AS old, "
            "COUNT(*) AS jobs, " + DONE_FAILED + ", "
            + COUNT_IF.format("status = 'cancelled'") + " AS cancelled, SUM(retries) AS retries, SUM(output_size) AS output_bytes, "
            "SUM(CASE WHEN started IS NOT NULL THEN extract(epoch FROM finished - started) ELSE 0 END) AS run_seconds, "
            "SUM(CASE WHEN status = 'done' THEN extract(epoch FROM finished - started) ELSE 0 END) AS done_seconds, "
            "SUM(CASE WHEN status = 'done' THEN seconds_requested ELSE 0 END) AS seconds_made, "
            "SUM(CASE WHEN status = 'done' THEN cost ELSE 0 END) AS credits, "
            "SUM(CASE WHEN status != 'done' THEN cost ELSE 0 END) AS refunded, "
            # what a paid provider charged, also for a job that failed or was cancelled after it was sent
            "SUM(COALESCE((provider->>'cost_usd')::double precision, 0)) AS cost_usd "
            "FROM jobs WHERE created > ? AND status IN ('done', 'failed', 'cancelled') GROUP BY 1, 2, 3, 4", (since,)):
        item = found.setdefault(row["workflow"], {"id": row["workflow"], "electricity_inr": 0.0, "hardware_inr": 0.0,
                                                   "provider_inr": 0.0, "measured": True, "hardware_known": True, "old_credits": 0})
        for key in ("jobs", "done", "failed", "cancelled", "retries", "output_bytes", "run_seconds", "done_seconds", "seconds_made", "refunded"):
            item[key] = item.get(key, 0) + (row[key] or 0)
        if row["old"]:   # paid with a person's old (welcome) credits: history, not income
            item["old_credits"] += row["credits"] or 0
            item.setdefault("credits", 0)
        else:
            item["credits"] = item.get("credits", 0) + (row["credits"] or 0)
        item["provider_inr"] += float(row["cost_usd"] or 0) * per_usd
        if row["paid"]:   # made by a paid provider: no GPU of ours ran it
            continue
        power = watts[row["server"]] if row["server"] in watts else usual
        if power:
            item["electricity_inr"] += (row["run_seconds"] or 0) / 3600 * power / 1000 * per_kwh
        elif row["run_seconds"]:
            item["measured"] = False   # it ran on a server whose power is not known
        rate = hourly[row["server"]] if row["server"] in hourly else usual_hourly
        if rate is not None:
            item["hardware_inr"] += (row["run_seconds"] or 0) / 3600 * rate
        elif row["run_seconds"]:
            item["hardware_known"] = False   # its server's purchase price, life or hours are not set

    rows = []
    for item in found.values():
        known = titles.get(item["id"], {})
        done, runs = item["done"], item["done"] + item["failed"]
        item.update(
            title=edits.TITLES.get(item["id"]) or known.get("title") or item["id"],
            kind=item["id"].split("/", 1)[0],
            success_rate=round(100 * done / runs, 1) if runs else None,
            runs_per_success=round(runs / done, 2) if done else None,          # 1.08 means 108 runs for 100 results
            avg_seconds=item["done_seconds"] / done if done else None,
            render_ratio=item["done_seconds"] / item["seconds_made"] if item["seconds_made"] else None,   # seconds of GPU per second made
            revenue_inr=item["credits"] * per_credit,
            electricity_inr=item["electricity_inr"] if item["measured"] else None,
            hardware_inr=item["hardware_inr"] if item["hardware_known"] else None, token_inr=0.0)
        rows.append(item)
    rows.sort(key=lambda r: (-r["credits"], -r["jobs"]))

    # the agent: credits its messages took, and what Anthropic charged for their tokens (0 on a subscription)
    agent = db.one("SELECT COALESCE(-SUM(amount) FILTER (WHERE org_id IS NOT NULL), 0) AS credits, "
                   "COALESCE(-SUM(amount) FILTER (WHERE org_id IS NULL), 0) AS old, COALESCE(SUM(cost_usd), 0) AS cost_usd, "
                   "COUNT(*) AS jobs FROM credit_events WHERE reason = 'agent' AND created > to_timestamp(?)", (since,))
    if agent and agent["jobs"]:
        rows.append({"id": AGENT, "title": "Agent messages", "kind": AGENT, "jobs": agent["jobs"], "done": agent["jobs"], "failed": 0,
                     "cancelled": 0, "retries": 0, "output_bytes": 0, "run_seconds": 0, "done_seconds": 0, "seconds_made": 0,
                     "credits": int(agent["credits"]), "refunded": 0, "old_credits": int(agent["old"]),
                     "success_rate": None, "runs_per_success": None, "avg_seconds": None, "render_ratio": None,
                     "revenue_inr": int(agent["credits"]) * per_credit, "electricity_inr": 0.0, "hardware_inr": 0.0,
                     "provider_inr": 0.0, "token_inr": float(agent["cost_usd"] or 0) * per_usd, "measured": True, "hardware_known": True})
    for item in rows:
        costs = [item["electricity_inr"], item["hardware_inr"], item["provider_inr"], item["token_inr"]]
        item["profit_inr"] = item["revenue_inr"] - sum(c or 0 for c in costs)
        item["margin_inr"] = item["revenue_inr"] - item["electricity_inr"] if item["electricity_inr"] is not None else None
        item["partial"] = any(c is None for c in costs)   # a cost not known: the profit counts only what is

    def total(key):
        return sum(r[key] or 0 for r in rows)

    revenue, electricity = total("revenue_inr"), total("electricity_inr")
    profit = total("profit_inr")
    runs = total("done") + total("failed")
    # every credit ever spent from old personal (welcome) credits, less what came back: history, nobody paid for it
    old = db.one("SELECT COALESCE(-SUM(amount), 0) AS spent FROM credit_events WHERE org_id IS NULL AND reason IN ('generation', 'agent', 'refund')")
    no_hardware = [s["name"] for s in servers if s["active"] and s["renders"] and hardware_per_hour(s) is None]
    return {"days": days, "workflows": rows,
            "totals": {"jobs": total("jobs"), "done": total("done"), "failed": total("failed"), "cancelled": total("cancelled"),
                       "credits": total("credits"), "refunded": total("refunded"), "revenue_inr": revenue, "electricity_inr": electricity,
                       "hardware_inr": total("hardware_inr"), "provider_inr": total("provider_inr"), "token_inr": total("token_inr"),
                       "profit_inr": profit, "profit_percent": round(100 * profit / revenue, 1) if revenue else None,
                       "margin_inr": revenue - electricity, "margin_percent": round(100 * (revenue - electricity) / revenue, 1) if revenue else None,
                       "run_seconds": total("run_seconds"), "output_bytes": total("output_bytes"),
                       "old_credits": total("old_credits"), "old_credits_ever": max(0, int(old["spent"] or 0)) if old else 0,
                       "failure_rate": round(100 * total("failed") / runs, 1) if runs else None},
            "electricity_inr_per_kwh": per_kwh, "inr_per_1000_credits": state.credits.inr_per_1000, "inr_per_usd": per_usd,
            "hardware": {s["name"]: hardware_per_hour(s) for s in servers if s["renders"]}, "no_hardware": no_hardware,
            "unmeasured": [s["name"] for s in servers if s["active"] and not s["generation_power_w"]]}


@router.get("/pricing/packages/suggested")
async def suggested_plans(request: Request, user: dict = Depends(admin_user)):
    """Add suggested plans, the preview (Task 15): the three plans it would make, and whether any plan exists (then the
    button is not offered and nothing would be made)."""
    exists = await request.app.state.db.aone("SELECT 1 AS found FROM credit_packages LIMIT 1") is not None
    return {"plans": [dict(p, popular=bool(p["popular"])) for p in credit_plans.SUGGESTED], "exists": exists}


@router.get("/pricing/packages/active")
async def active_plans(request: Request, user: dict = Depends(admin_user)):
    """The plans on offer, as their cards show them, for Add credits' "From a plan" (Task 29 Fix 7)."""
    return {"plans": await offload(credit_plans.active, request.app.state.db)}


@router.post("/pricing/packages/suggested")
async def add_suggested_plans(request: Request, user: dict = Depends(admin_user)):
    """Add suggested plans, confirmed after the preview: made only while there are no plans, once (two clicks at once
    make them once). {"made": [ids]}: empty when plans existed already."""
    made = await offload(credit_plans.add_suggested, request.app.state.db)
    if made:
        await offload(audit.record, request, user, "Added the suggested credit plans", "",
                      ", ".join(p["name"] for p in credit_plans.SUGGESTED))
    return {"made": made}


@router.post("/pricing/{table}")
async def add_pricing_row(table: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Add a credit package or a server."""
    if table not in TABLES:
        raise HTTPException(404, "No such list.")
    name, fields, what = TABLES[table]
    row = dict(_row(dict({"name": ""}, **body), fields), created=time.time())
    new_id, taken = await offload(_write_pricing_row, request.app.state.db, name, row)
    await offload(audit.record, request, user, "Added a " + what, row["name"], _popular_words(taken))
    return {"id": new_id}


@router.put("/pricing/{table}/{row_id}")
async def change_pricing_row(table: str, row_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    if table not in TABLES:
        raise HTTPException(404, "No such list.")
    name, fields, what = TABLES[table]
    found = await request.app.state.db.aone("SELECT name FROM {} WHERE id = ?".format(name), (row_id,))
    if found is None:
        raise HTTPException(404, "No such {}.".format(what))
    row = _row(body, fields)
    if row:
        _, taken = await offload(_write_pricing_row, request.app.state.db, name, row, row_id)
        await offload(audit.record, request, user, "Changed a " + what, row.get("name", found["name"]), _popular_words(taken))
    return {"ok": True}


@router.delete("/pricing/{table}/{row_id}")
async def delete_pricing_row(table: str, row_id: int, request: Request, user: dict = Depends(admin_user)):
    if table not in TABLES:
        raise HTTPException(404, "No such list.")
    name, _, what = TABLES[table]
    found = await request.app.state.db.aone("SELECT name FROM {} WHERE id = ?".format(name), (row_id,))
    if found is None:
        raise HTTPException(404, "No such {}.".format(what))
    await request.app.state.db.arun("DELETE FROM {} WHERE id = ?".format(name), (row_id,))
    await offload(audit.record, request, user, "Deleted a " + what, found["name"])
    return {"ok": True}


# ---------------------------------------------------------------- export

# Each export is SQL with {created} where the time of the row goes, written as text the way the database knows how.
EXPORTS = {
    "users": "SELECT u.id, u.name, u.email, u.role, u.credits, u.disabled, {created} AS created_utc, "
             "(SELECT COUNT(*) FROM jobs j WHERE j.user_id = u.id) AS jobs, "
             "(SELECT COUNT(*) FROM generations g WHERE g.user_id = u.id) AS items FROM users u ORDER BY u.id",
    "jobs": "SELECT j.id, u.email AS user, j.name, j.workflow, j.summary, j.status, j.cost AS credits, "
            "j.credits_required, j.credits_reserved, j.credits_consumed, j.credits_refunded, j.seconds_requested, j.server, "
            "j.retries, j.output_size, "
            "{created} AS created_utc, round(CAST(extract(epoch FROM j.started - j.created) AS NUMERIC), 1) AS wait_seconds, "
            "round(CAST(extract(epoch FROM j.finished - j.started) AS NUMERIC), 1) AS run_seconds, j.error, "
            "o.ref AS organization, o.name AS organization_name, COALESCE(top.name, p.name) AS project, "
            "j.slowest_step, j.steps AS _steps, j.created AS _created, j.started AS _started, j.finished AS _finished "
            "FROM jobs j JOIN users u ON u.id = j.user_id LEFT JOIN organizations o ON o.id = j.org_id "
            "LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN projects top ON top.id = p.parent_id "
            "{where} ORDER BY j.created DESC",
    "credits": "SELECT c.id, u.email AS user, o.ref AS organization, o.name AS organization_name, c.amount, c.reason, c.job_id, "
               "c.project_id AS module, c.model, c.cost_usd, c.note, {created} AS created_utc "
               "FROM credit_events c JOIN users u ON u.id = c.user_id LEFT JOIN organizations o ON o.id = c.org_id {where} ORDER BY c.id DESC",
    "audit": "SELECT id, actor_email AS actor, action, target, detail, ip, {created} AS created_utc "
             "FROM audit_log ORDER BY id DESC",
}


# The credit columns of each export, and their headers there: shown credits, not stored units (Task 8).
CREDIT_COLUMNS = {"users": {"credits": units.CSV_HEADER},
                  "jobs": {"credits": units.CSV_HEADER, **{k: k + " (1 = INR 1)" for k in (
                      "credits_required", "credits_reserved", "credits_consumed", "credits_refunded")}},
                  "credits": {"amount": units.CSV_HEADER}}


def _cell(value):
    """Text that a spreadsheet would run as a formula is written as plain text instead."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _with_steps(row, since):
    """A row of the Jobs export with its steps' record (the _ columns) turned into one column per step."""
    job = {"steps": row.pop("_steps", None), "created": row.pop("_created", None), "finished": row.pop("_finished", None),
           "started": row.pop("_started", None), "status": row.get("status")}
    return dict(row, slowest_step=row.get("slowest_step") or "", **job_steps.csv_columns(job, since))


@router.get("/export/{name}.csv")
async def export(name: str, request: Request, user: dict = Depends(admin_user)):
    if name not in EXPORTS:
        raise HTTPException(404, "No such export.")
    state = request.app.state
    db = state.db
    table = {"users": "u", "jobs": "j", "credits": "c"}.get(name)
    # Task 35A: the Jobs list's and the Credit log's export follow the filters they show (the same query words)
    asked = request.query_params
    clause, params = "", []
    if name == "jobs":
        clause, params = job_filter(asked.get("status", ""), asked.get("q", ""), asked.get("org", ""), asked.get("project", ""),
                                    asked.get("slowest", ""))
    elif name == "credits":
        clause, params = credit_filter(state, asked.get("reason", ""), asked.get("q", ""), asked.get("org", ""),
                                       asked.get("period", ""), asked.get("start", ""), asked.get("end", ""))
    if name == "jobs" and not sees_orgs(user):
        clause, params = job_filter(asked.get("status", ""), asked.get("q", ""), slowest=asked.get("slowest", ""))
    rows = await db.aall(EXPORTS[name].format(created=db.utc_text(table + ".created" if table else "created"), where=clause), params)
    if name == "jobs" and not sees_orgs(user):   # no organization columns for a role that doesn't see them
        rows = [{k: v for k, v in row.items() if k not in ("organization", "organization_name")} for row in rows]
    if name == "jobs":   # Task 56: one column per step (its seconds), from the record each job kept
        since = await offload(job_steps.recorded_from, db)
        rows = [_with_steps(row, since) for row in rows]
    out = io.StringIO()
    writer = csv.writer(out)
    if rows:   # credits in shown credits (Task 8: 1 credit = ₹1), not the stored units
        money = CREDIT_COLUMNS.get(name, {})
        writer.writerow([money.get(k, k) for k in rows[0].keys()])
        writer.writerows([units.csv_credits(v) if k in money else _cell(v) for k, v in row.items()] for row in rows)
    await offload(audit.record, request, user, "Exported data", name + ".csv", "{} rows".format(len(rows)))
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="scene_{}_{}.csv"'.format(name, date.today().isoformat())})


# ---------------------------------------------------------------- skills: the recipes the agent follows, as files

@router.get("/skills")
async def admin_list_skills(user: dict = Depends(admin_user)):
    """Every skill with its full recipe, for the admin console's Skills section."""
    return {"skills": [_skill_row(s) for s in skills.load()]}


def _skill_row(s):
    """A Studio skill as the console shows it (Task 37A): its "Use when" description, stage, uses and mark in place of
    the trigger words, which no longer pick a skill; "kind" says whether users see it (skill) or only the agent."""
    kind = "guide" if s.get("guide") else "note" if s.get("note") else "craft" if s.get("craft") else "skill"
    return {"id": s["id"], "title": s["title"], "desc": s["desc"], "version": s["version"], "description": s.get("description") or "",
            "stage": s.get("stage") or "", "uses": skills.uses_text(s), "mark": s.get("mark") or "", "kind": kind,
            "hidden": skills.hidden(s), "text": s["text"]}


@router.post("/skills")
async def admin_create_skill(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Make a new skill. The id becomes the file name and the /command, and must not already be in use."""
    sid = skills._line(body.get("id")).lower()
    if skills.find(sid) or skills.file_there(sid):   # also a file there that is not a Studio skill (Task 37A review)
        raise HTTPException(400, "A skill with the id “{}” already exists.".format(sid))
    try:
        saved = skills.save(body)
    except ValueError as err:
        raise HTTPException(400, str(err))
    await offload(audit.record, request, user, "Created skill", saved["id"], saved["title"])
    return {"skill": _skill_row(saved)}


@router.put("/skills/{skill_id}")
async def admin_update_skill(skill_id: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Change a skill's title, description, "Use when" description, version or steps. The id (file name) stays the same."""
    if not skills.find(skill_id):
        raise HTTPException(404, "No such skill.")
    try:
        saved = skills.save({**body, "id": skill_id})
    except ValueError as err:
        raise HTTPException(400, str(err))
    await offload(audit.record, request, user, "Edited skill", saved["id"], saved["title"])
    return {"skill": _skill_row(saved)}


@router.delete("/skills/{skill_id}")
async def admin_delete_skill(skill_id: str, request: Request, user: dict = Depends(admin_user)):
    """Delete a skill file for good."""
    if not skills.remove(skill_id):
        raise HTTPException(404, "No such skill.")
    await offload(audit.record, request, user, "Deleted skill", skill_id)
    for owner in await offload(user_skills.studio_deleted, request.app.state.db, skill_id):   # an upload it came from: theirs alone again
        request.app.state.tell_skills(owner)
    return {"ok": True}


# Skills drafted in a chat before Task 37C ("make this a skill" makes the user's own skill now): they wait here until an
# admin publishes or discards them. Each is checked for Studio's skill text again before it is published.

@router.get("/skills/drafts")
async def admin_list_skill_drafts(user: dict = Depends(admin_user)):
    """The drafts waiting, newest first, with who drafted each."""
    return {"drafts": skills.drafts(), "can_publish": user["role"] == "admin"}


@router.post("/skills/drafts/{draft_id}/publish")
async def admin_publish_skill_draft(draft_id: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Make a draft a skill the agent uses, with the admin's changes to its title, desc, words or text. Admins only."""
    if user["role"] != "admin":
        raise HTTPException(403, "Only an admin can publish a skill.")
    changes = {k: v for k, v in (body or {}).items() if k in ("title", "desc", "description", "text")}
    draft = next((d for d in await offload(skills.drafts) if d["id"] == str(draft_id)), None)
    if draft is not None:   # Task 37C: a draft may hold a Studio skill's text (made before the check): never published so
        merged = dict(draft, **{k: str(v) for k, v in changes.items() if isinstance(v, str)})
        problem = await offload(user_skills.studio_copy, merged["text"], merged["title"],
                                merged.get("description") or merged.get("desc") or "")
        if problem:
            raise HTTPException(400, problem)
    try:
        saved = await offload(skills.publish, draft_id, changes)
    except ValueError as err:
        raise HTTPException(400, str(err))
    await offload(audit.record, request, user, "Published skill", saved["id"], saved["title"])
    return {"skill": _skill_row(saved)}


@router.delete("/skills/drafts/{draft_id}")
async def admin_discard_skill_draft(draft_id: str, request: Request, user: dict = Depends(admin_user)):
    if not skills.discard(draft_id):
        raise HTTPException(404, "No such draft.")
    await offload(audit.record, request, user, "Discarded skill draft", draft_id)
    return {"ok": True}


# Skills users uploaded (user_skills.py): the requests to publish one, and every one there is. Staff who may read Skills
# can look; only an admin publishes, declines or turns one off. Reading someone's private skill is written in the audit log.

def _admin_only(user):
    if user["role"] != "admin":
        raise HTTPException(403, "Only an admin can do this.")


def _revision(body):
    revision = (body or {}).get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool):
        raise HTTPException(400, "Say which revision you read (\"revision\").")
    return revision


@router.get("/skills/uploaded/requests")
async def admin_skill_requests(request: Request, user: dict = Depends(admin_user)):
    """The uploaded skills waiting for approval, oldest first, each whole: who sent it, when, its text, what was left
    out, what to look at, and for one published before, what changed and whether an admin edited the studio copy."""
    return {"requests": await offload(user_skills.requests, request.app.state.db), "can_publish": user["role"] == "admin"}


@router.get("/skills/uploaded")
async def admin_uploaded_skills(request: Request, user: dict = Depends(admin_user)):
    """Every uploaded skill: owner, title, status, updated, turned off or not. No text: View opens one."""
    return {"skills": await offload(user_skills.every, request.app.state.db), "can_change": user["role"] == "admin"}


@router.get("/skills/uploaded/{row_id}")
async def admin_uploaded_skill(row_id: int, request: Request, user: dict = Depends(admin_user)):
    found = await offload(user_skills.for_admin_one, request.app.state.db, row_id)
    if found is None:
        raise HTTPException(404, "No such skill.")
    if found["status"] != "submitted":   # not sent to the admins: reading it is written down
        await offload(audit.record, request, user, "Read a user's skill", "/" + found["id"], "{} ({})".format(found["owner_email"], found["status"]))
    return {"skill": found}


@router.post("/skills/uploaded/{row_id}/publish")
async def admin_publish_uploaded_skill(row_id: int, request: Request, body: dict, user: dict = Depends(admin_user)):
    """{"revision": the one read, "id"?, "title"?, "desc"?, "text"?, "overwrite"?}: publish it as a studio skill, for
    everyone. 409 when it changed since that revision (nothing is published), or when an admin edited the studio copy
    since (then again with "overwrite": true)."""
    _admin_only(user)
    revision = _revision(body)
    try:
        row, saved = await offload(user_skills.publish, request.app.state.db, row_id, revision,
                                   {k: body.get(k) for k in ("id", "title", "desc", "text") if isinstance(body.get(k), str)},
                                   None, body.get("overwrite") is True)
    except LookupError:
        raise HTTPException(404, "No such skill.")
    except user_skills.Conflict as error:
        raise HTTPException(409, str(error))   # an edited studio copy: the console warns, then sends "overwrite"
    except ValueError as error:
        raise HTTPException(400, str(error))
    await offload(audit.record, request, user, "Published an uploaded skill", "/" + saved["id"],
                  "from /{} of {} (revision {}), v{}".format(row["id"], row["owner_email"], revision, saved["version"]))
    request.app.state.tell_skills(row["owner_id"])
    return {"skill": row, "published": {"id": saved["id"], "title": saved["title"], "version": saved["version"]}}


@router.post("/skills/uploaded/{row_id}/decline")
async def admin_decline_uploaded_skill(row_id: int, request: Request, body: dict, user: dict = Depends(admin_user)):
    """{"note": what the user is told, "revision"?}."""
    _admin_only(user)
    note = " ".join(str(body.get("note") or "").split())
    if not note:
        raise HTTPException(400, "Say why, in a note the user will see.")
    try:
        row = await offload(user_skills.decline, request.app.state.db, row_id, note, body.get("revision") if isinstance(body.get("revision"), int) else None)
    except LookupError:
        raise HTTPException(404, "No such skill.")
    except user_skills.Conflict as error:
        raise HTTPException(409, str(error))
    await offload(audit.record, request, user, "Declined an uploaded skill", "/" + row["id"], "{}: {}".format(row["owner_email"], note))
    request.app.state.tell_skills(row["owner_id"])
    return {"skill": row}


@router.post("/skills/uploaded/{row_id}/block")
async def admin_block_uploaded_skill(row_id: int, request: Request, body: dict, user: dict = Depends(admin_user)):
    """{"blocked": true}: turn it off (it can't be used, and a conversation using it stops it); false: on again."""
    _admin_only(user)
    if not isinstance(body.get("blocked"), bool):
        raise HTTPException(400, "Say \"blocked\": true or false.")
    try:
        row = await offload(user_skills.set_blocked, request.app.state.db, row_id, body["blocked"])
    except LookupError:
        raise HTTPException(404, "No such skill.")
    await offload(audit.record, request, user, "Turned off an uploaded skill" if body["blocked"] else "Turned on an uploaded skill",
                  "/" + row["id"], row["owner_email"])
    request.app.state.tell_skills(row["owner_id"])
    return {"skill": row}


# ---------------------------------------------------------------- roles of the staff (staff.py)

@router.get("/roles")
async def list_roles(request: Request, user: dict = Depends(admin_user)):
    """The staff roles, what each may see and change, how many people have each, and the areas there are to give."""
    db = request.app.state.db
    counts = {r["role"]: r["n"] for r in await db.aall("SELECT role, COUNT(*) AS n FROM users GROUP BY role")}
    return {"roles": [dict(r, people=counts.get(r["id"], 0)) for r in staff.described()],
            "areas": [{"id": a, "label": label} for a, label in staff.AREAS.items()]}


@router.put("/roles/{role_id}")
async def save_role(role_id: str, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Make a role (role_id "new") or change one: {"label", "about", "read": [area], "write": [area]}."""
    try:
        saved = await offload(staff.save, request.app.state.db, None if role_id == "new" else role_id, body)
    except ValueError as error:
        raise HTTPException(400, str(error))
    await offload(audit.record, request, user, "Saved a role", saved, "sees {}; changes {}".format(", ".join(body.get("read") or []) or "nothing",
                                                                                ", ".join(body.get("write") or []) or "nothing"))
    return {"id": saved, "roles": staff.described()}


@router.delete("/roles/{role_id}")
async def delete_role(role_id: str, request: Request, user: dict = Depends(admin_user)):
    """Delete a role no one has. A built-in one can be deleted too; it comes back only by making it again."""
    db = request.app.state.db
    if role_id not in staff.roles() or role_id == "admin":
        raise HTTPException(404, "No such role.")
    if await db.aone("SELECT 1 FROM users WHERE role = ?", (role_id,)):
        raise HTTPException(400, "Some people have this role. Give them another one first.")
    await offload(staff.delete, db, role_id)
    await offload(audit.record, request, user, "Deleted a role", role_id)
    return {"roles": staff.described()}



# ---------------------------------------------------------------- the agent tabs' Claude sessions (sessions.py)

def _session_state(row):
    """What a session is doing now: "answering" (Claude is working on a message), "live" (its program is running,
    waiting for the next message), "idle" (closed; the next message opens it again) or "deleted" (its tab is gone)."""
    if row["status"] == "deleted":
        return "deleted"
    entry = claude.live.get("{}:{}:{}".format(row["user_id"], row["run"], row["project_id"] or 0))
    if entry is None:
        return "idle"
    return "answering" if entry.lock.locked() else "live"


def _session_out(request, row):
    """A session row as the console shows it, with what it is doing now, how full it is, and, while Claude Code runs
    here (either local connection), the command that opens it in a terminal: from the folder its sessions run in
    (Claude Code finds a session by its folder)."""
    hosted = (getattr(request.app.state.agent, "services", None) or {}).get("claude") or {}
    out = dict(row, state=_session_state(row), percent=round(100 * sessions.fullness(row["context_tokens"], row["context_window"])))
    if row["claude_id"] and hosted.get("home"):
        out["resume"] = 'cd "{}" && claude --resume {}'.format(hosted["home"], row["claude_id"])
    return out


@router.get("/sessions")
async def list_sessions(request: Request, q: str = "", state: str = "", user: dict = Depends(admin_user)):
    """Every agent tab's Claude session, the most recently active first: who, where, which model, how full its context
    is and what it is doing now. `state` keeps only answering, live, idle or deleted ones."""
    rows = [_session_out(request, row) for row in await offload(sessions.listing, request.app.state.db, q)]
    if state:
        rows = [row for row in rows if row["state"] == state]
    counts = {}
    for row in rows:
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    return {"sessions": rows, "counts": counts}


@router.get("/sessions/{ref}")
async def session_detail(ref: str, request: Request, after: int = 0, user: dict = Depends(admin_user)):
    """One session and what happened in it after the event `after` (0: from the start), at most 500 events at a time."""
    db = request.app.state.db
    row = await offload(sessions.one, db, ref)
    if row is None:
        raise HTTPException(404, "No such session.")
    found = await offload(sessions.events, db, row["id"], after)
    # the runs that went on in it (Task 35A fix 15), with the first page of its events only
    runs = await session_runs(db, row) if not after else None
    return {"session": _session_out(request, row), "events": found, "more": len(found) == 500, "runs": runs}


# ---------------------------------------------------------------- organizations: restoring a deleted one (Task 4)

@router.get("/organizations/deleted")
async def deleted_organizations(request: Request, user: dict = Depends(admin_user)):
    """Organizations their Owner deleted (a soft delete, orgs.delete), newest first, for a Studio admin to restore."""
    rows = await request.app.state.db.aall(
        "SELECT o.ref, o.name, o.created, o.deleted, d.name AS deleted_by, w.name AS owner_name, w.email AS owner_email, "
        "(SELECT COUNT(*) FROM projects p WHERE p.org_id = o.id) AS projects "
        "FROM organizations o LEFT JOIN users d ON d.id = o.deleted_by "
        "LEFT JOIN organization_members m ON m.org_id = o.id AND m.role = 'owner' LEFT JOIN users w ON w.id = m.user_id "
        "WHERE o.deleted IS NOT NULL ORDER BY o.deleted DESC LIMIT 200")
    return {"organizations": rows}


@router.post("/organizations/{ref}/restore")
async def restore_organization(ref: str, request: Request, user: dict = Depends(admin_user)):
    """Restore a deleted organization: its projects and people open again as before. Audited."""
    from .. import orgs
    state = request.app.state
    row = await state.db.aone("UPDATE organizations SET deleted = NULL, deleted_by = NULL WHERE ref = ? AND deleted IS NOT NULL "
                              "RETURNING id, name", (ref,))
    if row is None:
        raise HTTPException(404, "No deleted organization has this id.")
    await offload(audit.record, request, user, "Restored an organization", ref, row["name"])
    for person in await offload(orgs.user_ids, state.db, row["id"]):
        state.say(person, {"org_changed": ref})
        state.notify(person, library_changed=True)
    return {"ok": True}
