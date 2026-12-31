"""How the studio reaches Claude Code (claude.py), as an admin picks it in the console's Servers & APIs → Providers,
"The agent uses":

- "this_pc" (Claude on this PC): the `claude` on this PC runs here, with the account Claude Code is signed in with.
- "api_key": the same `claude`, with an Anthropic API key.

What is in use comes from the first that has it: a SCENE_* environment variable (the console can't change those), the
console's choice (the provider registry; on a database without one, the `settings` table, its key sealed with
vault.py), config.json. A change takes
effect on the next call to Claude, with no restart: apply() sets it in claude.CONNECTION, here and, through
shared.on_changed("settings"), in every other process of the app (main.py). The keys never go back to a page.

Every user may use the agent and sign up (as the admin chose, api/auth.signup_open) whichever is in use.

The console signs Claude Code here in and out (login_start, login_code, login_cancel, logout): `claude auth login`
runs here and gives a link to claude.com; the admin signs in there, in their own browser on any machine, and pastes
the code Anthropic's page shows back into the console, which writes it to the waiting `claude`. It is the same
sign-in as `claude` then /login in a terminal on this PC, so it is also the one this PC's own Claude Code uses.

Since several accounts (claude_accounts.py), all of this is per account: a subscription's sign-in, status, waiting
sign-in and limits are its own Claude Code folder's (CLAUDE_CONFIG_DIR; "" is Claude Code's own, the first account's).
Each function takes the account (or its folder); none of them swaps a global."""

import asyncio
import json
import os
import re
import subprocess
import threading
import time

import httpx

from . import claude, vault
from .db import offload

MODES = {claude.LOCAL_SIGNIN: "Claude on this PC", claude.API_KEY: "Anthropic API key"}
PERSONAL = (claude.LOCAL_SIGNIN,)   # the modes that run on a personal Claude subscription
FIELDS = ("claude_connection", "anthropic_api_key")
KEYS = ("anthropic_api_key",)
TESTING = "Personal Claude subscription"
ANTHROPIC = "https://api.anthropic.com"   # where an API key is checked (key_works)
CHECK_WAIT = 10   # seconds a check of the connection may take
VERSION_EVERY = 600   # seconds the version of the `claude` here is known for before `claude -v` is run again
SIGNIN_EVERY = 300    # seconds what `claude auth status` said is known for before it is asked again
LIMITS_SETTING = "claude_plan_limits"   # the plan's limits as last reported (claude.LIMITS), kept across restarts
_versions = {}   # the claude program -> (when it was asked, its version)
_signins = {}    # (the claude program, an account's folder) -> (when it was asked, what it said: {"signed_in", "account", "plan"})


def _registry(db, settings):
    """The connection as the provider registry has it (providers/registry.py, migration 0015), or None: a stand-in
    database with no registry (a test's), or a registry with no Claude provider. Since 0015 the registry is where the
    console keeps it; the settings rows are kept beside it for the code of before."""
    if getattr(db, "kind", "") != "postgres":
        return None
    from .providers import registry
    try:
        return registry.claude_values(db, settings)
    except Exception as error:   # the tables are not there (a database behind its migrations): the settings, as before
        print("The provider registry could not be read for the Claude connection: {}".format(error))
        return None


def current(db, settings):
    """{field of FIELDS: its value in use}, and "fixed": the fields an environment variable sets. An environment
    variable wins; then the provider registry; then (a database without one) the console's settings rows; then
    config.json."""
    fixed = set(getattr(settings, "from_environment", None) or ()) & set(FIELDS)
    registered = _registry(db, settings)
    found = {}
    for field in FIELDS:
        value = getattr(settings, field, "")
        if field not in fixed:
            if registered is not None:
                value = registered[field] or ("" if field in KEYS else value)
            else:
                saved = db.setting(field)
                if saved is not None:
                    value = vault.reveal(saved) if field in KEYS else saved
        found[field] = str(value or "").strip()
    if registered is not None and "claude_connection" not in fixed:
        found["claude_connection"] = claude.LOCAL_SIGNIN
    if found["claude_connection"] not in MODES:
        found["claude_connection"] = claude.LOCAL_SIGNIN
    found["fixed"] = sorted(fixed)
    return found


def apply(db, settings):
    """Put the connection in use in claude.CONNECTION: every call to Claude after this one goes by it."""
    found = current(db, settings)
    from .claude_accounts import studio_folder
    claude.CONNECTION = {"mode": found["claude_connection"], "api_key": found["anthropic_api_key"]}
    if found["claude_connection"] == claude.LOCAL_SIGNIN:
        claude.CONNECTION["api_key"] = ""
        claude.CONNECTION["config_dir"] = str(studio_folder(settings))


def public(db, settings):
    """What the console's page is shown of the connection: never a key, only whether there is one."""
    found = current(db, settings)
    return {"mode": found["claude_connection"], "modes": MODES, "has_api_key": bool(found["anthropic_api_key"]),
            "fixed": found["fixed"], "testing": TESTING if found["claude_connection"] in PERSONAL else ""}


def save(db, settings, body):
    """Keep the console's choice: {"mode", "api_key"}, each optional; a key left blank keeps the one there is. Then apply() it. Returns what changed, in words for the audit log (never a key). Raises
    ValueError with what is wrong."""
    now = current(db, settings)
    changes = {}
    if "mode" in body:
        mode = str(body.get("mode") or "").strip()
        if mode not in MODES:
            raise ValueError("Pick Claude on this PC or the Anthropic API key.")
        changes["claude_connection"] = mode
    key = str(body.get("api_key") or "").strip()
    if key:
        changes["anthropic_api_key"] = key
    changes = {field: value for field, value in changes.items() if value != now[field]}
    for field in changes:
        if field in now["fixed"]:
            raise ValueError("{} is set by the environment variable SCENE_{}: change it there.".format(
                field.replace("_", " ").capitalize(), field.upper()))
    after = dict(now, **changes)
    for field, value in changes.items():
        db.set_setting(field, vault.seal(value) if field in KEYS else value)
    if getattr(db, "kind", "") == "postgres":   # the registry is where it is read from (current)
        from .providers import registry
        registry.save_claude(db, changes)
    apply(db, settings)
    said = []
    if "claude_connection" in changes:
        said.append("connection: {} to {}".format(MODES[now["claude_connection"]], MODES[after["claude_connection"]]))
    if "anthropic_api_key" in changes:
        said.append("a new API key")
    return said


def testing():
    """Whether the studio runs on a personal Claude subscription now: Claude on this PC."""
    return claude.CONNECTION.get("mode") in PERSONAL


# ---------------------------------------------------------------- the plan's limits, kept

def _write_limits(db, account, kept):
    if account.get("id") and getattr(db, "kind", "") == "postgres":   # an account of the registry: its own row
        from . import claude_accounts
        claude_accounts.keep_limits(db, account["id"], kept)
    else:   # the connection's (a studio with no registry): the settings row, as before
        db.set_setting(LIMITS_SETTING, json.dumps(kept))


def keep_limits(db):
    """claude.ON_LIMITS for this database: an account's limits written as they change (its row's info, or the `settings`
    table for the connection's), so the console has them after a restart and in the app's other processes. Written off
    the event loop."""
    def keep(account, kept):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            _write_limits(db, account, kept)
            return
        loop.create_task(offload(_write_limits, db, account, kept))
    return keep


def saved_limits(db, account=None):
    """An account's limits as the database last kept them ({} when none)."""
    account = claude.account_now(account)
    if account.get("id") and getattr(db, "kind", "") == "postgres":
        from . import claude_accounts
        return claude_accounts.saved_limits(db, account["id"])
    try:
        found = json.loads(db.setting(LIMITS_SETTING) or "{}")
    except (TypeError, ValueError):
        return {}
    return {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}


def _newer(kept, saved):
    for window, seen in saved.items():
        if (seen.get("seen") or 0) > (kept.get(window) or {}).get("seen", 0):
            kept[window] = seen


def load_limits(db, accounts=()):
    """At start: the limits the database kept, put in claude.LIMITS where they are newer than what is there: the
    connection's, and each account's of `accounts`."""
    for account in [None, *accounts]:
        _newer(claude.limits_of(account), saved_limits(db, account))


async def status(run_claude=False, db=None, account=None):
    """How the connection in use is: {"mode", "online", "detail" (why not, and the fix), "claude_version", "signed_in",
    "key_works" (the API key), "running" (calls answering now), "limit" (the most at once), "testing"}, and for Claude
    on this PC also "account" (the email it is signed in as), "plan" (pro, max ...), "session" and "week" (the plan's
    limits: claude.plan_windows).
    - Claude on this PC: `claude -v` and `claude auth status --json` here (each kept for a while: no call to Claude,
      nothing spent); the limits from the last call that reported them (db: also those another process kept).
    - An API key: the key asked of Anthropic's API (a list of one model: no tokens) and `claude -v` here.
    run_claude: the console's Check, which asks the sign-in again, not from what was kept. account: the account to tell
    of (claude.account_now: the connection's when none is given); "running" is then its calls, and "running_all" every
    call of this PC."""
    account = claude.account_now(account)
    subscription = account["kind"] == claude.SUBSCRIPTION
    found = {"mode": claude.LOCAL_SIGNIN if subscription else claude.API_KEY, "online": False, "detail": "", "claude_version": "",
             "signed_in": None, "key_works": None, "running": claude.running_on(account) if account.get("id") else claude.RUNNING["answering"],
             "running_all": claude.RUNNING["answering"], "limit": account.get("limit") or claude.PARALLEL,
             "testing": TESTING if subscription else ""}
    if subscription:
        await _local_status(found, run_claude, db, account)
    else:
        await _key_status(found, {"api_key": account.get("api_key") or ""})
    return found


async def _local_version(found):
    """found["claude_version"] from `claude -v` here, kept for VERSION_EVERY. False (and found["detail"]) when there is
    no `claude` or it would not run."""
    program = claude.find()
    if not program:
        found["detail"] = claude.NOT_INSTALLED
        return False
    seen = _versions.get(program)
    if seen and time.time() - seen[0] < VERSION_EVERY:
        found["claude_version"] = seen[1]
        return True
    try:
        found["claude_version"] = await version()
    except (claude.Busy, claude.Failed) as error:
        found["detail"] = str(error)
        return False
    _versions[program] = (time.time(), found["claude_version"])
    return True


async def _local_status(found, fresh, db, account):
    found.update(account="", plan="", **claude.plan_windows(await _limits(db, account)))
    if not await _local_version(found):
        return
    said = await signin(fresh, account)
    found.update(signed_in=said["signed_in"], account=said["account"], plan=said["plan"])
    if said["signed_in"] is not True:
        found["detail"] = claude.SIGNED_OUT_HERE if said["signed_in"] is False else \
            "Claude Code did not say whether it is signed in (claude auth status). Press Check again."
    found["online"] = not found["detail"]


async def _limits(db, account=None):
    """An account's limits (claude.limits_of), with any window another process kept in the database since (saved_limits)."""
    kept = dict(claude.limits_of(account))
    if db is not None:
        try:
            saved = await offload(saved_limits, db, account)
        except Exception:   # the card shows what this process saw
            saved = {}
        for window, seen in saved.items():
            if (seen.get("seen") or 0) > (kept.get(window) or {}).get("seen", 0):
                kept[window] = seen
    return kept


def folder_of(account=None):
    """The Claude Code folder of a subscription (its CLAUDE_CONFIG_DIR; "" is Claude Code's own), from an account, or a
    folder given as it is."""
    if isinstance(account, str):
        return account
    return str(claude.account_now(account).get("config_dir") or "")


async def signin(fresh=False, account=None):
    """Who Claude Code here is signed in as in an account's folder (folder_of), from `claude auth status --json` (it
    reads its own files: no call to Claude), kept for SIGNIN_EVERY: {"signed_in": True | False | None (it did not say),
    "account": its email, "plan": its subscription (pro, max ...)}. Run with no key or token in its environment, as the
    calls of a subscription are, so it says what they would use."""
    program, folder = claude.find(), folder_of(account)
    seen = _signins.get((program, folder))
    if seen and not fresh and time.time() - seen[0] < SIGNIN_EVERY:
        return seen[1]
    found = {"signed_in": None, "account": "", "plan": ""}
    environment = _quiet_environment(folder)
    try:
        process = await asyncio.create_subprocess_exec(
            *claude.RUN_WITH, program, "auth", "status", "--json", stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            output, _ = await asyncio.wait_for(process.communicate(), CHECK_WAIT * 2)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            output = b""
        said = json.loads(output.decode("utf-8", "replace") or "null")
    except (OSError, ValueError):
        said = None
    if isinstance(said, dict):
        logged_in = said.get("loggedIn")
        found["signed_in"] = logged_in if isinstance(logged_in, bool) else None
        if found["signed_in"]:
            found["account"] = str(said.get("email") or "")[:200]
            found["plan"] = str(said.get("subscriptionType") or "")[:40]
    _signins[(program, folder)] = (time.time(), found)
    return found


async def _key_status(found, connection):
    if not await _local_version(found):
        return
    if not connection["api_key"]:
        found["detail"] = claude.NO_API_KEY
        return
    try:
        async with httpx.AsyncClient(timeout=CHECK_WAIT) as http:
            answer = await http.get(ANTHROPIC + "/v1/models", params={"limit": 1},
                                    headers={"x-api-key": connection["api_key"], "anthropic-version": "2023-06-01"})
    except httpx.HTTPError as error:
        found["detail"] = "Anthropic's API did not answer ({}).".format(type(error).__name__)
        return
    if answer.status_code in (401, 403):
        found["key_works"], found["detail"] = False, "Anthropic refused the API key: paste a working one."
    elif answer.status_code != 200:
        found["detail"] = "Anthropic's API answered {} to the check of the key.".format(answer.status_code)
    else:
        found["key_works"] = True
    found["online"] = not found["detail"]


async def version():
    """Claude Code's version, from `claude -v` here, whatever key there is or not, since -v needs none. "" when it
    printed none."""
    ran = await claude._run(["-v"], "", None, CHECK_WAIT * 2, program=claude.LocalProgram())
    words = str(ran.stdout or "").split()
    return words[0][:40] if words else ""


# ---------------------------------------------------------------- signing in and out from the console
#
# The sign-in waiting for its code is a plain process with a thread reading its output, not an asyncio one: the code
# may come in a request served on another event loop than the one that started it.

LOGIN_LINK = re.compile(r"(https://\S+/oauth/authorize\?\S+)\s")   # the link `claude auth login` prints, whole
LOGIN_CODE = re.compile(r"[A-Za-z0-9._~#=+/-]{8,512}")   # what Anthropic's page shows to paste (code#state)
LOGIN_SHOWS = 30    # seconds `claude auth login` may take to print its link
LOGIN_ENDS = 60     # seconds it may take to finish once the code is written
LOGIN_OPEN = 900    # seconds a sign-in may wait for its code before it is stopped
NO_LOGIN = "No sign-in is waiting for a code (it ended, or the studio restarted): press Sign in again."
# The sign-ins waiting for their code, one per account's folder (folder_of): {"process", "output" (a list of text),
# "reader", "link", "started"}. A sign-in to one account never touches another's.
_login = {}
_login_lock = threading.Lock()


def _quiet_environment(folder=""):
    """This process's environment with no key, token or CLAUDECODE, and the account's folder as CLAUDE_CONFIG_DIR (""
    keeps Claude Code's own, as the studio was started): what `claude` here signs in and out with, as signin() asks and
    a subscription's calls run."""
    environment = {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and k not in claude.KEY_VARIABLES}
    if folder:
        environment[claude.CONFIG_VARIABLE] = folder
    return environment


def _read_all(process, output):
    while True:
        piece = process.stdout.read1(4096) if hasattr(process.stdout, "read1") else process.stdout.read(1)
        if not piece:
            return
        output.append(piece.decode("utf-8", "replace"))


def _cancel(folder=""):
    with _login_lock:
        found = _login.pop(folder, None) or {}
    process = found.get("process")
    if process is not None and process.poll() is None:
        process.kill()
        process.wait(5)
    if found.get("reader") is not None:
        found["reader"].join(5)


async def login_cancel(account=None):
    """Stops the sign-in waiting for its code in an account's folder, if there is one."""
    await asyncio.to_thread(_cancel, folder_of(account))


def _last_words(output):
    """The last line `claude auth login` printed that is not its link or its prompt for the code: why it failed."""
    lines = [line.strip() for line in "".join(output).splitlines()]
    lines = [line for line in lines if line and not line.startswith(("Paste code", "If the browser", "Opening browser"))]
    return lines[-1][:300] if lines else ""


def _start(folder):
    _cancel(folder)
    program = claude.find()
    if not program:
        raise claude.Failed(claude.NOT_INSTALLED)
    environment = _quiet_environment(folder)
    environment["BROWSER"] = "none"   # the link goes to the console, not to a browser on this PC
    try:
        process = subprocess.Popen([*claude.RUN_WITH, program, "auth", "login", "--claudeai"], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        raise claude.Failed("Claude Code can't be started ({}). {}".format(error, claude.NOT_INSTALLED))
    output = []
    reader = threading.Thread(target=_read_all, args=(process, output), daemon=True)
    reader.start()
    with _login_lock:
        _login[folder] = {"process": process, "output": output, "reader": reader, "started": time.time()}
    waited = 0.0
    while waited < LOGIN_SHOWS:
        found = LOGIN_LINK.search("".join(output))
        if found:
            with _login_lock:
                _login[folder]["link"] = found.group(1)
            timer = threading.Timer(LOGIN_OPEN, _stop_if, (folder, process))
            timer.daemon = True   # never keeps the studio from stopping
            timer.start()
            return {"link": found.group(1)}
        if not reader.is_alive():
            break
        time.sleep(0.1)
        waited += 0.1
    said = _last_words(output)
    _cancel(folder)
    raise claude.Failed("Claude Code did not give a sign-in link{}.".format(" ({})".format(said) if said else ""))


async def login_start(account=None):
    """Starts `claude auth login` here (a Claude subscription: --claudeai) in an account's folder (folder_of) and
    returns {"link"}: the page on claude.com to sign in on, which then shows a code for login_code. A sign-in already
    waiting in that folder is stopped first; one in another folder goes on."""
    return await asyncio.to_thread(_start, folder_of(account))


def _stop_if(folder, process):
    """LOGIN_OPEN later: the sign-in is stopped if it is the same one and still waits."""
    if (_login.get(folder) or {}).get("process") is process:
        _cancel(folder)


def login_waiting(account=None):
    """The sign-in waiting for its code in an account's folder, {"link"}, or None."""
    found = _login.get(folder_of(account)) or {}
    process = found.get("process")
    if process is None or process.poll() is not None or not found.get("link"):
        return None
    return {"link": found["link"]}


def _write_code(folder, code):
    with _login_lock:
        found = _login.get(folder) or {}
        process, output, reader = found.get("process"), found.get("output"), found.get("reader")
    if process is None or process.poll() is not None:
        _cancel(folder)
        raise claude.Failed(NO_LOGIN)
    try:
        process.stdin.write((code + "\n").encode("utf-8"))
        process.stdin.flush()
        process.wait(LOGIN_ENDS)
    except (subprocess.TimeoutExpired, OSError):
        pass
    reader.join(5)
    ended = process.poll()
    _cancel(folder)
    return ended, _last_words(output)


async def login_code(code, account=None):
    """Writes the code Anthropic's page showed to the waiting `claude auth login`, waits for it to end, and returns
    what Claude Code here is signed in as now (signin, asked again). Raises ValueError for text that can't be a code,
    claude.Failed when no sign-in waits or it did not go through (with what Claude Code said)."""
    code = str(code or "").strip()
    if not LOGIN_CODE.fullmatch(code):
        raise ValueError("Paste the code the claude.com page shows after you sign in, whole.")
    ended, words = await asyncio.to_thread(_write_code, folder_of(account), code)
    said = await signin(True, folder_of(account))
    if ended == 0 and said["signed_in"]:
        return said
    raise claude.Failed("The sign-in did not go through{}. Press Sign in to get a new link.".format(
        " ({})".format(words) if words else ""))


async def logout(account=None):
    """Signs an account's Claude Code out (`claude auth logout` in its folder) and returns what signin says now. Its
    chats stop working until someone signs it in again; other accounts are not touched."""
    folder = folder_of(account)
    await login_cancel(folder)
    program = claude.find()
    if not program:
        raise claude.Failed(claude.NOT_INSTALLED)

    def run():
        return subprocess.run([*claude.RUN_WITH, program, "auth", "logout"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=_quiet_environment(folder),
                              timeout=CHECK_WAIT * 2, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        ran = await asyncio.to_thread(run)
    except subprocess.TimeoutExpired:
        raise claude.Failed("Claude Code did not sign out in time: press Sign out again.")
    except OSError as error:
        raise claude.Failed("Claude Code can't be started ({}). {}".format(error, claude.NOT_INSTALLED))
    said = await signin(True, folder)
    if said["signed_in"]:
        raise claude.Failed("Claude Code is still signed in ({}).".format(
            ran.stdout.decode("utf-8", "replace").strip()[:300] or "it said nothing"))
    return said
