"""Sign up, sign in (with an optional second step), sign out, password and two-step sign-in settings."""

import asyncio
import hmac
import json
import re
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from .. import audit, credits, vault
from ..security import (ACCOUNT_FAILURES, ACCOUNT_SECONDS, DUMMY_HASH, MAX_PASSWORD, check_totp, client_address, hash_password,
                        is_https, needs_rehash, new_recovery_codes, new_token, new_totp_secret, recovery_hash, token_hash,
                        totp_uri, verify_password)
from .deps import CONSOLE_COOKIE, COOKIE, counted, current_user, limited
from ..db import offload

router = APIRouter(prefix="/api/auth", tags=["auth"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
# Each hash takes 128 MB for a moment; a few at a time is plenty for signing in and keeps a burst from using it all.
HASHING = threading.BoundedSemaphore(4)


def _guarded(work, *args):
    with HASHING:
        return work(*args)


async def check_password(password, stored):
    """verify_password, off the event loop: a strong hash takes a noticeable moment and must not stall other requests."""
    return await asyncio.to_thread(_guarded, verify_password, password, stored)


async def new_hash(password):
    return await asyncio.to_thread(_guarded, hash_password, password)


def password_problem(password):
    if len(password) < MIN_PASSWORD:
        return "The password needs at least {} characters.".format(MIN_PASSWORD)
    if len(password) > MAX_PASSWORD:
        return "The password can have at most {} characters.".format(MAX_PASSWORD)
    return None


def signup_chosen(state):
    """Whether an admin lets strangers make accounts: the admin console's Settings when an admin has set it there, else
    allow_signup (closed by default, config.py)."""
    return state.db.setting("allow_signup", "1" if state.settings.allow_signup else "0") == "1"


def signup_open(state):
    """Whether strangers may make accounts now: as an admin chose (signup_chosen), whichever Claude connection is in use."""
    return signup_chosen(state)


def invite_fits(state, body):
    """Whether the sign-up carries the invite code, when the studio asks for one (signup_invite). Compared in constant
    time, so the answer's timing says nothing about how much of a guess was right."""
    wanted = state.settings.signup_invite.strip()
    given = str(body.get("invite") or "").strip()
    return not wanted or hmac.compare_digest(given.encode("utf-8"), wanted.encode("utf-8"))


# Headers a proxy in front of the studio adds. A request carrying any of them came from elsewhere, through the proxy,
# even when the proxy runs on this computer (the tunnel, nginx, Tailscale).
FORWARDED = ("cf-connecting-ip", "x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded", "true-client-ip")
LOCAL_NAMES = ("localhost", "127.0.0.1", "[::1]")


def on_this_machine(request):
    """A request from a browser on the computer the studio runs on, not one that came in through a proxy or tunnel:
    from this machine's own address, addressed to it by a local name, with nothing a proxy adds."""
    address = request.client.host if request.client else ""
    host = request.headers.get("host", "").lower()
    named = host.split("]")[0] + "]" if host.startswith("[") else host.split(":")[0]   # without the port
    return (address in ("127.0.0.1", "::1") and named in LOCAL_NAMES
            and not any(header in request.headers for header in FORWARDED))


def shown(state, user):
    """The signed-in user as the studio's page gets it. An admin also gets where the admin console is, a site of its
    own (api/console.py), for the studio's link to it: its address, or its port on the host the studio was opened at.
    Only role admin (Task 29 Fix 8): other staff still sign in to the console at its own address, and never in an
    admin's read-only view of someone's studio. The studio's public address goes with it, for the links they copy
    ("" = the address their browser opened it at)."""
    user = dict(user, public_url=state.settings.public_url.strip().rstrip("/"))
    # The idle sign-out (Task 36) the page keeps a timer for: none in an admin's read-only view (its own hour).
    idle = 0 if user.get("viewing") else max(state.settings.idle_minutes, 0)
    user.update(idle_minutes=idle, idle_left=user.get("idle_left", idle * 60) if idle else 0)
    if user["role"] == "admin" and not user.get("viewing") and state.settings.console_port:
        return dict(user, console={"url": state.settings.console_url, "port": state.settings.console_port})
    return user


def new_session(request, user_id, console=False, view_as=None):
    """A new session of the studio or the admin console: (its token, how many seconds it lasts)."""
    state = request.app.state
    token = new_token()
    lifetime = VIEW_SECONDS if view_as else state.settings.console_hours * 3600 if console else state.settings.session_days * 86400
    state.db.run("DELETE FROM sessions WHERE expires < ?", (time.time(),))
    now = time.time()   # signing in is a person at the keyboard: `active` starts here (deps.session_user)
    state.db.run("INSERT INTO sessions (token_hash, user_id, created, expires, console, ip, agent, seen, view_as, active) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (token_hash(token), user_id, now, now + lifetime, int(console), client_address(request),
                  request.headers.get("user-agent", "")[:200], now, view_as, now))
    return token, lifetime


def start_session(request, response, user_id, console=False, view_as=None):
    """Sign a user in to the studio, or to the admin console (`console`): a session of that site and its cookie.
    `view_as`: an admin viewing the studio as this user, read only, for an hour."""
    state = request.app.state
    token, lifetime = new_session(request, user_id, console, view_as)
    # Over https the cookie is marked Secure, so the browser never sends it over plain http. The console's is sent
    # only by its own pages: no link from elsewhere arrives signed in.
    response.set_cookie(CONSOLE_COOKIE if console else COOKIE, token, max_age=lifetime, httponly=True,
                        samesite="strict" if console else "lax", secure=state.settings.secure_cookies or is_https(request))


@router.get("/state")
async def auth_state(request: Request):
    """What the sign-in page needs to know before anyone is signed in."""
    state = request.app.state
    first_run = await state.db.aone("SELECT 1 FROM users LIMIT 1") is None
    found = {"first_run": first_run, "signup_open": first_run or await offload(signup_open, state)}
    if not first_run and found["signup_open"] and state.settings.signup_invite.strip():
        found["invite_required"] = True   # the sign-up form asks for the invite code (sent as "invite")
    return found


@router.post("/register", dependencies=[limited("register", 10, 3600, by="address")])
async def register(body: dict, request: Request, response: Response):
    state = request.app.state
    email = str(body.get("email", "")).strip().lower()[:254]
    name = str(body.get("name", "")).strip()[:80] or email.split("@")[0]
    password = str(body.get("password", ""))
    first_run = await state.db.aone("SELECT 1 FROM users LIMIT 1") is None
    if not first_run and not await offload(signup_open, state):
        raise HTTPException(403, "New accounts are closed. Ask an admin for access.")
    if not first_run and not invite_fits(state, body):
        await offload(audit.record, request, None, "Refused a new account", email[:254], "no or wrong invite code")
        raise HTTPException(403, "New accounts need an invite code. Ask an admin for one.")
    # The first account is the admin. On an installation that is already on the internet, a stranger must not be the
    # one to make it.
    if first_run and state.settings.first_account_local and not on_this_machine(request):
        raise HTTPException(403, "The first account can only be made on the computer the studio runs on. "
                                 "Open http://localhost:{} there.".format(state.settings.port))
    if not EMAIL.match(email):
        raise HTTPException(400, "Enter a valid email address.")
    if password_problem(password):
        raise HTTPException(400, password_problem(password))
    if await state.db.aone("SELECT 1 FROM users WHERE email = ?", (email,)):
        raise HTTPException(409, "There is already an account with this email.")
    # At most signups_per_day new accounts a day from one address, against abuse (accounts get no credits of their own).
    limit = state.settings.signups_per_day
    made = (await state.db.aone("SELECT COUNT(*) n FROM audit_log WHERE action = 'Created account' AND ip = ? AND created > ?",
                        (client_address(request), time.time() - 86400)))["n"]
    if not first_run and limit and made >= limit:
        await offload(audit.record, request, None, "Refused a new account", email, "too many from this address today")
        raise HTTPException(429, "Too many new accounts were made from here today. Try again tomorrow, or ask an admin.")
    # The first account owns the installation.
    user_id = await state.db.arun("INSERT INTO users (email, name, password_hash, role, created) VALUES (?, ?, ?, ?, ?)",
                           (email, name, await new_hash(password), "admin" if first_run else "user", time.time()))
    # No credits: a new account has none (8-organization-credits-only.md); it creates or joins an organization to make things.
    await offload(start_session, request, response, user_id)
    user = await state.db.aone("SELECT id, email, name, role, credits FROM users WHERE id = ?", (user_id,))
    await offload(audit.record, request, user, "Created account", email)
    return shown(state, user)


def _second_step(db, user, code):
    """Whether `code` is the user's current authenticator code or one of their unused recovery codes. A code is
    used up either way: an authenticator code by its time step, a recovery code by being struck off the list."""
    step = check_totp(vault.reveal(user["mfa_secret"]), code, user["mfa_step"])
    if step is not None:
        db.run("UPDATE users SET mfa_step = ? WHERE id = ?", (step, user["id"]))
        return True
    left = json.loads(user["mfa_recovery"] or "[]")
    hashed = recovery_hash(code)
    if code and hashed in left:
        left.remove(hashed)
        db.run("UPDATE users SET mfa_recovery = ? WHERE id = ?", (json.dumps(left), user["id"]))
        return True
    return False


async def check_sign_in(request, body, failed="Failed sign-in"):
    """The account whose email and password (and second step, when it is on) are in `body`. Raises when they are
    wrong; returns (None, the answer to send) when the second step's code is missing or wrong. A wrong one goes into
    the audit log as `failed`."""
    state = request.app.state
    email = str(body.get("email", "")).strip().lower()[:254]
    key = "{}|{}".format(email, client_address(request))
    account = "account|" + email
    if await counted(state.throttle.blocked, key):
        raise HTTPException(429, "Too many wrong passwords. Wait a minute and try again.")
    if await counted(state.throttle.blocked, account, ACCOUNT_FAILURES, ACCOUNT_SECONDS):
        raise HTTPException(429, "Too many wrong passwords for this account. Wait a few minutes and try again.")
    user = await state.db.aone("SELECT * FROM users WHERE email = ?", (email,))
    password = str(body.get("password", ""))
    # An email with no account is checked against a made-up hash, so it takes as long as a wrong password.
    right = await check_password(password, user["password_hash"] if user else DUMMY_HASH)
    if user is None or not right:
        await counted(state.throttle.fail, key)
        await counted(state.throttle.fail, account)
        await offload(audit.record, request, None, failed, email)
        raise HTTPException(401, "Wrong email or password.")
    await counted(state.throttle.clear, key)
    if user["disabled"]:
        raise HTTPException(403, "This account is disabled. Ask an admin for access.")
    if user["mfa_enabled"]:
        code = str(body.get("code") or "").strip()
        if not code:
            return None, JSONResponse({"detail": "Enter the 6-digit code from your authenticator app.", "mfa_required": True}, status_code=401)
        # Five wrong codes lock the account's second step for a minute, from wherever they come.
        second = "mfa|{}".format(user["id"])
        if await counted(state.throttle.blocked, second):
            raise HTTPException(429, "Too many wrong codes. Wait a minute and try again.")
        if not await offload(_second_step, state.db, user, code):
            await counted(state.throttle.fail, second)
            await offload(audit.record, request, None, failed, email, "wrong code")
            return None, JSONResponse({"detail": "That code is not right. Try the newest one.", "mfa_required": True}, status_code=401)
        await counted(state.throttle.clear, second)
    if needs_rehash(user["password_hash"]):   # hashed with the older, weaker settings
        await state.db.arun("UPDATE users SET password_hash = ? WHERE id = ?", (await new_hash(password), user["id"]))
    return user, None


@router.post("/login", dependencies=[limited("login", 20, 300, by="address")])
async def login(body: dict, request: Request, response: Response):
    user, answer = await check_sign_in(request, body)
    if answer:
        return answer
    await offload(start_session, request, response, user["id"])
    await offload(audit.record, request, user, "Signed in", user["email"])
    return shown(request.app.state, {k: user[k] for k in ("id", "email", "name", "role", "credits")})


VIEW_SECONDS = 3600


@router.get("/view/{code}")
async def view_as(code: str, request: Request):
    """Open the studio as a user, read only, with the one-time code an admin was given in the console
    (api/admin.start_view). The code works once, within two minutes."""
    state = request.app.state
    found = state.view_codes.pop(token_hash(code), None)
    if not found or found["expires"] < time.time():
        return RedirectResponse("/signin", status_code=303)
    target = await state.db.aone("SELECT * FROM users WHERE id = ? AND disabled = 0", (found["user_id"],))
    admin = await state.db.aone("SELECT * FROM users WHERE id = ?", (found["admin_id"],))
    if not target or not admin:
        return RedirectResponse("/signin", status_code=303)
    response = RedirectResponse("/projects", status_code=303)
    await offload(start_session, request, response, target["id"], view_as=admin["id"])
    await offload(audit.record, request, admin, "Viewed the studio as a user", target["email"], "read only, for an hour")
    return response


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        await request.app.state.db.arun("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.post("/active", dependencies=[limited("active", 120, 600)])
async def activity(request: Request, user: dict = Depends(current_user)):
    """A person is at the keyboard (Task 36): the page sends this at most once every few minutes while someone moves
    the mouse, types, scrolls or touches a Studio tab, and when they choose Stay signed in. The only thing that writes
    `sessions.active`, which every request compares (deps.session_user); a ping after the idle limit is already a 401
    there, so it can't bring a session back."""
    idle = request.app.state.settings.idle_minutes
    await request.app.state.db.arun("UPDATE sessions SET active = ? WHERE token_hash = ? AND console = 0 AND view_as IS NULL",
                                    (time.time(), token_hash(request.cookies.get(COOKIE))))
    return {"ok": True, "idle_minutes": max(idle, 0), "idle_left": max(idle, 0) * 60}


def credit_notice(db, user):
    """Task 8: whether the account was made before credits moved to organizations and 1 credit became ₹1: before the mark
    scripts/close_personal_credits.py --apply writes at go-live (credits.CLOSED_MARK, the go-live moment). It is told so
    once. No mark (not live yet), no notice; an account made after it, none."""
    closed = db.one("SELECT value FROM settings WHERE key = ?", (credits.CLOSED_MARK,))
    try:
        since = float(closed["value"]) if closed else None
    except (TypeError, ValueError):
        since = None
    return since is not None and float(user.get("created") or 0) < since


@router.get("/me")
async def me(request: Request, user: dict = Depends(current_user)):
    return dict(shown(request.app.state, user), credit_notice=await offload(credit_notice, request.app.state.db, user))


async def _confirm_password(request, user, password):
    """Check the signed-in user's password before a change to how they sign in. Wrong ones count like sign-ins."""
    state = request.app.state
    key = "confirm|{}".format(user["id"])
    if await counted(state.throttle.blocked, key):
        raise HTTPException(429, "Too many wrong passwords. Wait a minute and try again.")
    stored = (await state.db.aone("SELECT password_hash FROM users WHERE id = ?", (user["id"],)))["password_hash"]
    if not await check_password(str(password or ""), stored):
        await counted(state.throttle.fail, key)
        raise HTTPException(400, "The current password is wrong.")
    await counted(state.throttle.clear, key)


def _sign_out_others(request, user):
    request.app.state.db.run("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                             (user["id"], token_hash(request.cookies.get(COOKIE, ""))))


@router.put("/password", dependencies=[limited("password", 10, 600)])
async def change_password(body: dict, request: Request, user: dict = Depends(current_user)):
    await _confirm_password(request, user, body.get("current"))
    new = str(body.get("new", ""))
    if password_problem(new):
        raise HTTPException(400, password_problem(new))
    await request.app.state.db.arun("UPDATE users SET password_hash = ? WHERE id = ?", (await new_hash(new), user["id"]))
    await offload(_sign_out_others, request, user)
    await offload(audit.record, request, user, "Changed password", user["email"])
    return {"ok": True}


# ---------------------------------------------------------------- two-step sign-in

def _mfa(db, user):
    return db.one("SELECT mfa_secret, mfa_enabled, mfa_step, mfa_recovery FROM users WHERE id = ?", (user["id"],))


@router.get("/mfa")
async def mfa_status(request: Request, user: dict = Depends(current_user)):
    row = await offload(_mfa, request.app.state.db, user)
    return {"enabled": bool(row["mfa_enabled"]), "recovery_left": len(json.loads(row["mfa_recovery"] or "[]"))}


@router.post("/mfa/setup", dependencies=[limited("mfa", 10, 300)])
async def mfa_setup(body: dict, request: Request, user: dict = Depends(current_user)):
    """Start turning two-step sign-in on: a new secret for the authenticator app. It is not used until a code from
    the app confirms it was added (POST /api/auth/mfa/enable)."""
    db = request.app.state.db
    if (await offload(_mfa, db, user))["mfa_enabled"]:
        raise HTTPException(400, "Two-step sign-in is already on.")
    await _confirm_password(request, user, body.get("password"))
    secret = new_totp_secret()
    await db.arun("UPDATE users SET mfa_secret = ?, mfa_step = 0 WHERE id = ?", (vault.seal(secret), user["id"]))
    return {"secret": secret, "uri": totp_uri(secret, user["email"])}


@router.post("/mfa/enable", dependencies=[limited("mfa", 10, 300)])
async def mfa_enable(body: dict, request: Request, user: dict = Depends(current_user)):
    db = request.app.state.db
    row = await offload(_mfa, db, user)
    if row["mfa_enabled"]:
        raise HTTPException(400, "Two-step sign-in is already on.")
    if not row["mfa_secret"]:
        raise HTTPException(400, "Start again: set up the authenticator app first.")
    step = await offload(check_totp, vault.reveal(row["mfa_secret"]), body.get("code"))
    if step is None:
        raise HTTPException(400, "That code is not right. Check the app shows Scene.ai and try the newest code.")
    codes = new_recovery_codes()
    await db.arun("UPDATE users SET mfa_enabled = 1, mfa_step = ?, mfa_recovery = ? WHERE id = ?",
           (step, json.dumps([recovery_hash(c) for c in codes]), user["id"]))
    await offload(_sign_out_others, request, user)
    await offload(audit.record, request, user, "Turned on two-step sign-in", user["email"])
    return {"recovery_codes": codes}


@router.post("/mfa/disable", dependencies=[limited("mfa", 10, 300)])
async def mfa_disable(body: dict, request: Request, user: dict = Depends(current_user)):
    db = request.app.state.db
    row = await offload(_mfa, db, user)
    if not row["mfa_enabled"]:
        return {"ok": True}
    await _confirm_password(request, user, body.get("password"))
    if not await offload(_second_step, db, dict(row, id=user["id"]), str(body.get("code") or "").strip()):
        raise HTTPException(400, "That code is not right. Use the newest code from the app, or a recovery code.")
    await db.arun("UPDATE users SET mfa_enabled = 0, mfa_secret = '', mfa_step = 0, mfa_recovery = '[]' WHERE id = ?", (user["id"],))
    await offload(audit.record, request, user, "Turned off two-step sign-in", user["email"])
    return {"ok": True}
