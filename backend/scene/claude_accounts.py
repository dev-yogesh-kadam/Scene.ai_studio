"""The agent's Claude accounts (migration 0028; docs/claude-on-this-pc.md, "Accounts").

An account is a Claude subscription signed in on this PC, or an Anthropic API key:

- A subscription is a key row of the Claude on this PC provider (kind claude_local) with no secret: its label, its
  owner (`owner_id`, the Studio user it serves; none: admins only unless explicitly shared), its Claude Code folder (`config_dir`, under
  <storage>/claude-accounts/<id>; "" is Claude Code's own, kept by the first account so old sessions resume), the
  email it is signed in as, active, status, last error, its calls at once (`max_concurrent`) and its usage windows
  (`info.limits`).
- An API key is a key of the Anthropic provider, as before (registry.py), the environment's SCENE_ANTHROPIC_API_KEY
  included (id -1).

Who may use which (rule of the brief, checked on the server): an API key, anyone; a subscription, its owner or everyone if explicitly shared. A
chat keeps its account (its thread's "account", across days and restarts) until that account can't be used or the
person picks another. A new chat takes the person's default (users.claude_account, picked in Settings), else their own
first subscription, else the API key first by priority. Work with no chat behind it (claude.PICK: for_work) runs on
the API key when there is one, else on a subscription available to the caller.

An account as calls use it is claude.py's dict ({"id", "kind", "label", "api_key", "config_dir", "limit", "owner_id",
"refused"}, plus what the console shows). Its key is in it only to start Claude Code: public() is what any page sees.
The functions here touch the database: async code runs them through db.offload."""

import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from . import claude
from .db import as_everyone
from .providers import registry

FOLDER = "claude-accounts"   # under storage_dir: each subscription's Claude Code folder
NOT_SET_UP = "The agent isn't set up for your account yet. Ask an admin."
NOT_YOURS = claude.NOT_YOURS
NO_SUCH = "That Claude account is not there any more, or it is switched off. Pick another."
SWITCHED = ("This chat now runs on {}. It starts a new Claude session that carries the whole conversation, so the next "
            "message uses more tokens.")


def subscriptions_off(settings):
    """The environment fixes the connection to the API key (SCENE_CLAUDE_CONNECTION=api_key): no subscription is used."""
    fixed = set(getattr(settings, "from_environment", None) or ())
    return "claude_connection" in fixed and str(getattr(settings, "claude_connection", "") or "") == claude.API_KEY


def _provider(db, kind):
    return next((r for r in registry.providers(db) if r["kind"] == kind), None)


def _json(value):
    if isinstance(value, dict):
        return value
    try:
        found = json.loads(value) if value else {}
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _when(value):
    """A time as a number of seconds (the database gives TIMESTAMPTZ as a datetime), or None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return value.timestamp()
    except AttributeError:
        return None


def account_of(row, kind, provider_active=True):
    """An account from a key row of its provider (a subscription's or the Anthropic provider's)."""
    return {"id": row["id"], "kind": kind, "label": row["label"] or ("Claude subscription" if kind == claude.SUBSCRIPTION else "API key"),
            "api_key": registry.secret_of(row) if kind == claude.KEY else "", "config_dir": row.get("config_dir") or "",
            "limit": row.get("max_concurrent"), "owner_id": row.get("owner_id"), "refused": "",
            "active": bool(row["active"]) and provider_active, "status": row.get("status") or "unknown",
            "priority": row.get("priority") or 0, "email": row.get("email") or "", "last4": row.get("last4") or "",
            "cooldown_until": _when(row.get("cooldown_until")), "last_error": row.get("last_error") or "",
            "fixed": bool(row.get("fixed")), "info": _json(row.get("info"))}


def every(db, settings):
    """Every account, subscriptions first (by id), then API keys (fixed first, then by priority)."""
    found = []
    local = _provider(db, "claude_local")
    if local is not None and not subscriptions_off(settings):
        found += [account_of(r, claude.SUBSCRIPTION, bool(local["active"])) for r in sorted(registry.keys(db, local["id"]), key=lambda r: r["id"])]
    anthropic = _provider(db, "anthropic")
    if anthropic is not None:
        found += [account_of(r, claude.KEY, bool(anthropic["active"]))
                  for r in registry.fixed_keys(settings, anthropic) + registry.keys(db, anthropic["id"])]
    # an account that ran out rests till then (claude_takeover.rest; migration 0030), whatever else marks its row
    with as_everyone():
        rested = {r["key_id"]: r for r in db.all("SELECT key_id, until, reason FROM claude_account_rests")}
    for account in found:
        kept = rested.get(account["id"])
        account["rest_until"], account["rest_reason"] = (float(kept["until"]), kept["reason"]) if kept else (None, "")
    return found


def by_id(db, settings, account_id):
    try:
        wanted = int(account_id)
    except (TypeError, ValueError):
        return None
    return next((a for a in every(db, settings) if a["id"] == wanted), None)


def may_use(account, user):
    """Whether `user` ({"id", "role"}) may use the account: an API key, anyone; a subscription, its owner (while it has
    none, admins or all signed-in users if shared)."""
    return claude.may_run(account, user)


def works(account):
    """On, and a key not found invalid."""
    return account["active"] and not (account["kind"] == claude.KEY and account["status"] == "invalid") \
        and not (account["kind"] == claude.KEY and not account["api_key"])


def usable(db, settings, user):
    """The accounts `user` may pick for a chat now."""
    return [a for a in every(db, settings) if works(a) and may_use(a, user)]


def _first_key(accounts):
    return next((a for a in accounts if a["kind"] == claude.KEY), None)


def default_for(db, settings, user, accounts=None):
    """The account a new chat of `user` takes: their default when they may still use it, else their own first
    subscription, else the API key first by priority, else (an admin, with a subscription no one owns yet) that one.
    None: nothing is set up for them."""
    accounts = usable(db, settings, user) if accounts is None else accounts
    with as_everyone():
        row = db.one("SELECT claude_account FROM users WHERE id = ?", (int(user["id"]),))
    chosen = (row or {}).get("claude_account")
    found = next((a for a in accounts if chosen is not None and a["id"] == chosen), None)
    owned = next((a for a in accounts if a["kind"] == claude.SUBSCRIPTION and str(a["owner_id"]) == str(user["id"])), None)
    return found or owned or _first_key(accounts) or next(iter(accounts), None)


def refused(text):
    """An account that is none: a call on it is refused with `text` (claude.guarded)."""
    return {"id": None, "kind": claude.KEY, "label": "", "api_key": "", "config_dir": "", "limit": None, "owner_id": None,
            "refused": text}


def for_chat(db, settings, user, wanted=None, kept=None):
    """The account a chat runs on: (account, what changed: "" | "picked" | "moved"). wanted: the account the person
    picked for it now (raises PermissionError when they may not use it); kept: the one its thread has. A kept account
    that can no longer be used gives way to the default ("moved"). Nothing set up: a refused account (NOT_SET_UP)."""
    accounts = usable(db, settings, user)
    if wanted not in (None, ""):
        found = next((a for a in accounts if str(a["id"]) == str(wanted)), None)
        if found is None:
            other = by_id(db, settings, wanted)
            raise PermissionError(NOT_YOURS if other is not None and works(other) else NO_SUCH)
        return found, "" if kept is not None and str(kept) == str(found["id"]) else "picked"
    if kept not in (None, ""):
        found = next((a for a in accounts if str(a["id"]) == str(kept)), None)
        if found is not None:
            return found, ""
    chosen = default_for(db, settings, user, accounts)
    if chosen is None:
        return refused(NOT_SET_UP), ""
    return chosen, "moved" if kept not in (None, "") else ""


def for_work(db, settings, caller=None):
    """The account of work with no chat behind it (claude.PICK): the API key first by priority, else a subscription the
    caller may use (their own; an admin, one no one owns). None to run for: only an API key will do."""
    accounts = [a for a in every(db, settings) if works(a)]
    key = _first_key(accounts)
    if key is not None:
        return key
    if caller is not None:
        mine = [a for a in accounts if a["kind"] == claude.SUBSCRIPTION and may_use(a, caller)]
        owned = next((a for a in mine if str(a["owner_id"]) == str(caller.get("id"))), None)
        if owned or mine:
            return owned or mine[0]
    return refused(NOT_SET_UP)


def picker(account, user_accounts):
    """What the agent's model picker shows: the chat's account and the ones the person may switch to. Members with no
    choice see no account names (an empty list, and no label)."""
    choice = len(user_accounts) > 1
    return {"account": public(account) if choice and account and account.get("id") is not None else None,
            "accounts": [public(a) for a in user_accounts] if choice else []}


def public(account):
    """An account as a page may see it: never a key, nor its folder."""
    return {"id": account["id"], "kind": account["kind"], "label": account["label"]}


def set_default(db, settings, user, account_id):
    """The account `user`'s new chats take (Settings). None clears it. Raises PermissionError for one they may not use."""
    if account_id in (None, ""):
        chosen = None
    else:
        found = next((a for a in usable(db, settings, user) if str(a["id"]) == str(account_id)), None)
        if found is None:
            raise PermissionError(NOT_YOURS)
        chosen = found["id"]
    with as_everyone():
        db.run("UPDATE users SET claude_account = ? WHERE id = ?", (chosen, int(user["id"])))
    return chosen


def chats_using(db, account_id):
    """How many chats (tab sessions not deleted) run on this account."""
    with as_everyone():
        row = db.one("SELECT count(*) AS n FROM claude_sessions WHERE account_id = ? AND status <> 'deleted'", (int(account_id),))
    return int((row or {}).get("n") or 0)


def note_session(db, row_id, account_id):
    """A tab's session row: the account it runs on now."""
    with as_everyone():
        db.run("UPDATE claude_sessions SET account_id = ? WHERE id = ?", (account_id, int(row_id)))


# ---------------------------------------------------------------- usage windows, kept in the account's row

def keep_limits(db, account_id, kept):
    with as_everyone():
        db.run("UPDATE provider_keys SET info = jsonb_set(COALESCE(info, '{}'::jsonb), '{limits}', ?::jsonb) WHERE id = ?",
               (json.dumps(kept), int(account_id)))


def saved_limits(db, account_id):
    with as_everyone():
        row = db.one("SELECT info FROM provider_keys WHERE id = ?", (int(account_id),))
    found = _json((row or {}).get("info")).get("limits")
    return {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}


# ---------------------------------------------------------------- subscriptions: folders, adding, removing

def root(settings):
    return Path(getattr(settings, "storage_dir", "") or "storage").resolve() / FOLDER


def make_private(folder):
    """The folder readable only by the Windows user the studio runs as: its own rights, none inherited. Elsewhere,
    0700. Best effort: a folder whose rights can't be set is still used, and the console says nothing of it."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        who = _sid()
        if who:   # by its SID: a user named as the PC is (LUFI on LUFI) would be read as another account by name
            try:
                subprocess.run(["icacls", str(folder), "/inheritance:r", "/grant:r", "*{}:(OI)(CI)F".format(who)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.SubprocessError) as error:
                print("The rights of a Claude account's folder were not set: {}".format(type(error).__name__))
    else:
        os.chmod(folder, 0o700)
    return folder


_sids = []


def _sid():
    """The security id of the Windows user the studio runs as (whoami /user), or "" when it can't be read."""
    if not _sids:
        try:
            said = subprocess.run(["whoami.exe", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=20,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        except (OSError, subprocess.SubprocessError):
            said = ""
        found = re.search(r'"(S-1-[0-9-]+)"', said or "")
        _sids.append(found.group(1) if found else "")
    return _sids[0]


PENDING = re.compile(r"new-[0-9a-f]{32}")


def pending_folder(settings, pending=None):
    """The folder a new subscription signs in to before it has a row: <root>/new-<hex>."""
    pending = pending or "new-" + uuid.uuid4().hex
    if not PENDING.fullmatch(str(pending)):
        raise ValueError("That sign-in is not one this studio started.")
    return pending, root(settings) / pending


def email_taken(db, email):
    """The label of the subscription already signed in as this email, or ""."""
    local = _provider(db, "claude_local")
    if local is None or not email:
        return ""
    return next((r["label"] for r in registry.keys(db, local["id"]) if (r.get("email") or "").lower() == email.lower()), "")


def add_subscription(db, settings, pending, email, plan, label="", owner_id=None):
    """A subscription signed in to its pending folder kept: its row, then the folder moved to <root>/<id>. Raises
    ValueError when this Claude account is there already (the folder is removed)."""
    _, folder = pending_folder(settings, pending)
    taken = email_taken(db, email)
    if taken:
        shutil.rmtree(folder, ignore_errors=True)
        raise ValueError("{} is added already, as {}.".format(email, taken))
    local = _provider(db, "claude_local")
    if local is None:
        raise ValueError("Claude on this PC is not in the provider list.")
    label = " ".join(str(label or "").split())[:60] or email or "Claude subscription"
    with as_everyone():
        account_id = db.run(
            "INSERT INTO provider_keys (provider_id, label, secret, last4, active, priority, status, last_error, last_checked, info, "
            "created, owner_id, config_dir, email) VALUES (?, ?, '', '', 1, 0, 'ok', '', ?, ?, ?, ?, ?, ?)",
            (local["id"], label, time.time(), json.dumps({"plan": plan, "shared": owner_id == "everyone"}), time.time(), _owner(db, owner_id), str(folder), email[:200]))
    target = root(settings) / str(account_id)
    try:
        shutil.rmtree(target, ignore_errors=True)
        folder.rename(target)
    except OSError:   # the pending folder stays its folder
        target = folder
    with as_everyone():
        db.run("UPDATE provider_keys SET config_dir = ? WHERE id = ?", (str(target), account_id))
    return account_id


def _owner(db, owner_id):
    if owner_id in (None, "", "everyone"):
        return None
    with as_everyone():
        row = db.one("SELECT id FROM users WHERE id = ?", (int(owner_id),))
    if row is None:
        raise ValueError("There is no such Studio user to own it.")
    return row["id"]


def change_subscription(db, account_id, body):
    """Rename, switch on or off, give an owner, or a lower limit at once: {"label", "active", "owner_id", "max_concurrent"}.
    Returns what changed, in words for the audit log."""
    row = registry.key(db, account_id)
    local = _provider(db, "claude_local")
    if row is None or local is None or row["provider_id"] != local["id"]:
        raise LookupError("There is no such Claude subscription.")
    said = []
    if "owner_id" in body:
        owner = _owner(db, body.get("owner_id"))
        with as_everyone():
            shared = body["owner_id"] == "everyone"
            db.run("UPDATE provider_keys SET owner_id = ?, "
                   "info = jsonb_set(COALESCE(info, '{}'::jsonb), '{shared}', ?::jsonb) WHERE id = ?",
                   (owner, json.dumps(shared), row["id"]))
        said.append("access: everyone" if shared else "owner: user {}".format(owner) if owner else "owner: none (admins only)")
    plain = {k: body[k] for k in ("label", "active", "max_concurrent") if k in body}
    if plain:
        after = registry.change_key(db, row["id"], plain)
        said += ["{}: {}".format(k, after[k]) for k in plain if after[k] != row[k]]
    return said


def remove_subscription(db, settings, account_id):
    """A subscription removed: its row, and its folder when it is one of root()'s (never Claude Code's own)."""
    row = registry.key(db, account_id)
    local = _provider(db, "claude_local")
    if row is None or local is None or row["provider_id"] != local["id"]:
        raise LookupError("There is no such Claude subscription.")
    registry.remove_key(db, row["id"])
    folder = Path(row.get("config_dir") or "")
    if row.get("config_dir") and root(settings) in folder.resolve().parents:
        shutil.rmtree(folder, ignore_errors=True)
    with as_everyone():
        db.run("UPDATE users SET claude_account = NULL WHERE claude_account = ?", (row["id"],))
    return row


def mark_status(db, account_id, status, error=""):
    """A subscription's sign-in as last seen ("ok" signed in, "invalid" signed out)."""
    if account_id and account_id > 0:
        registry.mark(db, account_id, status=status, error=error)


def signed_in_as(db, account_id, email, plan=""):
    """A subscription seen signed in as `email`: kept in its row (so the same Claude account is never added twice), its
    plan in its info, its status ok. An email that another subscription has already is not written over it."""
    if not account_id or account_id < 0 or not email:
        return
    taken = email_taken(db, email)
    row = registry.key(db, account_id)
    if row is None or (taken and taken != row["label"]):
        return
    with as_everyone():
        db.run("UPDATE provider_keys SET email = ?, info = jsonb_set(COALESCE(info, '{}'::jsonb), '{plan}', to_jsonb(?::text)), "
               "status = 'ok', last_error = '', last_checked = ? WHERE id = ?", (email[:200], str(plan or "")[:40], time.time(), int(account_id)))


FIRST_MADE = "claude_first_account"   # a settings row: the first account was made once (by migration 0028 or seed)


def seed(db):
    """At start: Claude on this PC's first account ("Main account", Claude Code's own folder), when it has none and
    none was ever made here (a new database: migration 0028 had no provider to give it one). One removed later is not
    made again."""
    local = _provider(db, "claude_local")
    if local is None or db.setting(FIRST_MADE):
        return
    if not registry.keys(db, local["id"]):
        with as_everyone():
            db.run("INSERT INTO provider_keys (provider_id, label, secret, last4, active, priority, status, last_error, info, created, "
                   "config_dir) VALUES (?, 'Main account', '', '', 1, 0, 'unknown', '', '{}', ?, '')", (local["id"], time.time()))
    db.set_setting(FIRST_MADE, "1")
