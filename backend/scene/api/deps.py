"""Shared request helpers: who is signed in, and how often they may ask."""

import asyncio
import time

from fastapi import Depends, HTTPException, Request

from .. import claude, orgs, staff
from ..db import act_for, act_for_everyone, offload
from ..security import LIMITS, client_address, token_hash

COOKIE = "scene_session"
# The admin console's sign-in. A browser sends both cookies to both sites (a cookie is kept per host, not per port), so
# each session also records which site it is for, and neither opens the other.
CONSOLE_COOKIE = "scene_console"
SEEN_EVERY = 300   # seconds: how often a session's last use is written down
# Set by migration 0053 (seconds since 1970): for the first idle_minutes after it, a Studio page loaded before it (one
# with no activity ping) still counts as used when it sends a change (a request other than GET), so nobody typing in a
# tab opened before the go-live is cut off two hours later. After that window, only the ping counts.
GRACE_KEY = "idle_signout_from"


def idle_words(minutes):
    """"2 hours" or "90 minutes": how long away signs someone out, in words."""
    if minutes % 60 == 0:
        return "{} hour{}".format(minutes // 60, "" if minutes == 60 else "s")
    return "{} minute{}".format(minutes, "" if minutes == 1 else "s")


def _in_grace(db, idle_minutes, now):
    try:
        since = float(db.setting(GRACE_KEY, "0") or 0)
    except (TypeError, ValueError):
        return False
    return 0 < since <= now < since + idle_minutes * 60


def session_user(db, token, console=False, idle_minutes=None, acts=False):
    """(the signed-in user or None, whether the session just ended for being idle). A Studio session (not the console's,
    not an admin's "view as") whose `active` (written only at sign-in and by the page's activity ping, auth.activity)
    is older than `idle_minutes` is deleted here (Task 36): background requests write `seen`, never `active`, so only
    a person at the keyboard keeps it. 0 turns the idle sign-out off. The 30 days of `expires` stay the outer limit.
    `idle_minutes` is the studio's setting (config.idle_minutes): a Studio caller must pass it. `acts`: the request
    changes something (not a GET), which counts as use only in the go-live window (GRACE_KEY)."""
    if not console and idle_minutes is None:
        raise TypeError("session_user: pass the studio's idle_minutes (settings.idle_minutes)")
    if not token:
        return None, False
    hashed, now = token_hash(token), time.time()
    user = db.one(
        "SELECT u.id, u.email, u.name, u.role, u.credits, u.created, u.mfa_enabled, s.seen AS session_seen, "
        "s.active AS session_active, s.created AS session_created, s.view_as AS session_view_as, "
        "v.name AS viewer FROM sessions s JOIN users u ON u.id = s.user_id LEFT JOIN users v ON v.id = s.view_as "
        "WHERE s.token_hash = ? AND s.expires > ? AND s.console = ? AND u.disabled = 0",
        (hashed, now, int(console)))
    if not user:
        return None, False
    active, created, view_as = user.pop("session_active"), user.pop("session_created"), user.pop("session_view_as")
    if not console and view_as is None and idle_minutes > 0:
        left = (active or created) + idle_minutes * 60 - now
        if left <= 0:
            db.run("DELETE FROM sessions WHERE token_hash = ?", (hashed,))
            return None, True
        if acts and now - (active or created) > 60 and _in_grace(db, idle_minutes, now):
            db.run("UPDATE sessions SET active = ? WHERE token_hash = ?", (now, hashed))
            left = idle_minutes * 60
        user["idle_left"] = int(left)   # seconds until it ends unless the person comes back (the page's timer starts there)
    if (user.pop("session_seen") or 0) < now - SEEN_EVERY:   # when it was last used, written now and then, not every time
        db.run("UPDATE sessions SET seen = ? WHERE token_hash = ?", (now, hashed))
    viewer = user.pop("viewer")
    if viewer:   # an admin looking at the studio as this user (api/admin.view_as): read only
        user["viewing"] = {"by": viewer}
    return user, False


def user_for_token(db, token, console=False, idle_minutes=None):
    """The signed-in user of a session's token, or None (session_user)."""
    return session_user(db, token, console, idle_minutes)[0]


async def current_user(request: Request):
    """The signed-in user. From here on the request's statements see only that user's rows (row-level security).
    Async on purpose: a dependency run in a thread could not pass that on to the request."""
    idle = request.app.state.settings.idle_minutes
    user, away = await offload(session_user, request.app.state.db, request.cookies.get(COOKIE), False, idle,
                               request.method not in ("GET", "HEAD", "OPTIONS"))
    if user is None:
        raise HTTPException(401, "You were signed out after {} away.".format(idle_words(idle)) if away else "Please sign in.")
    if user.get("viewing") and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise HTTPException(403, "This is a read-only view of {}'s studio: nothing can be changed or made.".format(user["name"]))
    act_for(user["id"])
    orgs.VIEWING.set(user["id"] if user.get("viewing") else None)   # viewing as someone: no Studio admin rights (orgs.py)
    claude.CALLER.set({"id": user["id"], "role": user["role"]})   # whose Claude subscription a call may run on
    return user


def admin_problem(db, user):
    """Why this user may not use the admin console, or None. The console is for the staff: admins and the roles of
    staff.py, each of which sees part of it."""
    if not staff.is_staff(user):
        return "Only an admin can do this."
    # When the studio asks it of admins, a staff member without two-step sign-in can't use the console until they turn it on.
    if not user["mfa_enabled"] and db.setting("admin_mfa", "0") == "1":
        return ("This studio asks admins to use two-step sign-in. Turn it on in the studio's Settings, "
                "then sign in to the admin console again.")
    return None


async def admin_user(request: Request):
    """An admin signed in to the admin console, whose requests see every user's rows: the console is about all of
    them. A sign-in to the studio is not enough."""
    db = request.app.state.db
    user = await offload(user_for_token, db, request.cookies.get(CONSOLE_COOKIE), console=True)
    if user is None:
        raise HTTPException(401, "Please sign in to the admin console.")
    problem = await offload(admin_problem, db, user)
    if problem:
        raise HTTPException(403, problem)
    if "/api/admin/" in request.url.path and not staff.may(user["role"], request.url.path, request.method):
        raise HTTPException(403, "Your role ({}) can't do this. Ask an admin.".format(staff.label(user["role"])))
    act_for_everyone()
    claude.CALLER.set({"id": user["id"], "role": user["role"]})
    return user


def project_ref(value):
    """A project's id as a request gives it (a number, or digits from a form), 0 for none: anything else is refused here,
    before it reaches a query that can't compare it (a list, an object, a word)."""
    if value in (None, "", 0, False):
        return 0
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2 ** 31:
        return value
    if isinstance(value, str) and value.isdigit() and 0 < int(value) < 2 ** 31:
        return int(value)
    raise HTTPException(400, "That is not a project's id.")


async def json_object(request: Request):
    """A request's body as a JSON object; anything else (not JSON, a list, a number) is the request's fault."""
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "The request's body is not JSON.")
    if not isinstance(body, dict):
        raise HTTPException(400, "The request's body is not a JSON object.")
    return body


async def counted(method, *args):
    """A rate limit's or the sign-in throttle's answer: at once when it counts in this process, off the event loop when
    it counts in Redis (shared.py), which is a network call."""
    if getattr(method.__self__, "remote", False):
        return await offload(method, *args)
    return method(*args)


def limited(name, limit, seconds, by="user"):
    """A dependency that refuses a request over `limit` in `seconds`, counted per signed-in user (`by="user"`) or
    per visitor address (`by="address"`, for the routes used before signing in)."""
    async def check(request: Request):
        who = client_address(request) if by == "address" else (await current_user(request))["id"]
        await _refuse(request, "{}|{}".format(name, who), limit, seconds)
    return Depends(check)


async def _refuse(request, key, limit, seconds):
    limits = request.app.state.limits
    if not await counted(limits.allow, key, limit, seconds):
        raise HTTPException(429, "Too many requests. Wait a little and try again.",
                            headers={"Retry-After": str(await counted(limits.retry_after, key, seconds))})


async def refuse_over(request, name, user_id):
    """costly(name) inside a route, for one that first answers what it must not count (a message to the agent sent
    again with the same turn id, api/workspace.agent_plan_route): counted now, 429 when over."""
    await _refuse(request, "{}|{}".format(name, user_id), *LIMITS[name])


def costly(name):
    """The limit of one of the expensive paths (security.LIMITS), per signed-in user, as a route's dependency."""
    return limited(name, *LIMITS[name])


async def allowed(state, name, user_id):
    """Whether this user may use an expensive path once more now (counted when they may), for the work that does not
    arrive as a route of its own: an agent tool such as page_build."""
    return await counted(state.limits.allow, "{}|{}".format(name, user_id), *LIMITS[name])


# Requests that carry files (uploads, a generation with references) are handled a few at a time: each may hold a file of
# up to 200 MB in memory while it is checked and sent on, so many at once could use up the server's memory.
UPLOADS_AT_ONCE = 4
_uploads = None


async def _one_upload():
    global _uploads
    _uploads = _uploads or asyncio.Semaphore(UPLOADS_AT_ONCE)
    async with _uploads:
        yield


uploading = Depends(_one_upload)
