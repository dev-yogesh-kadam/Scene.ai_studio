"""One isolated Claude subscription for this Studio installation."""

import json
import os
import re
import subprocess
import time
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
    """Use only the original subscription slot. Leave legacy keys and subscriptions untouched."""
    local = _provider(db, "claude_local")
    rows = registry.keys(db, local["id"]) if local and not subscriptions_off(settings) else []
    if not rows:
        return []
    account = account_of(min(rows, key=lambda row: row["id"]), claude.SUBSCRIPTION, bool(local["active"]))
    account.update(label="Studio Claude", config_dir=str(studio_folder(settings)), owner_id=None,
                   info={**account["info"], "shared": True})
    found = [account]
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
    return [a for a in every(db, settings) if works(a) and may_use(a, user)]


def default_for(db, settings, user, accounts=None):
    return next(iter(usable(db, settings, user) if accounts is None else accounts), None)


def refused(text):
    """An account that is none: a call on it is refused with `text` (claude.guarded)."""
    return {"id": None, "kind": claude.KEY, "label": "", "api_key": "", "config_dir": "", "limit": None, "owner_id": None,
            "refused": text}


def for_chat(db, settings, user, wanted=None, kept=None):
    """Ignore previous per-user defaults and old chat assignments."""
    account = default_for(db, settings, user)
    if account is None:
        return refused(NOT_SET_UP), ""
    if wanted not in (None, "") and str(wanted) != str(account["id"]):
        raise PermissionError("Studio uses one Claude account.")
    return account, "moved" if kept is not None and str(kept) != str(account["id"]) else ""


def for_work(db, settings, caller=None):
    return default_for(db, settings, caller) or refused(NOT_SET_UP)


def picker(account, user_accounts):
    """What the agent's model picker shows: the chat's account and the ones the person may switch to. Members with no
    choice see no account names (an empty list, and no label)."""
    choice = len(user_accounts) > 1
    return {"account": public(account) if choice and account and account.get("id") is not None else None,
            "accounts": [public(a) for a in user_accounts] if choice else []}


def public(account):
    """An account as a page may see it: never a key, nor its folder."""
    return {"id": account["id"], "kind": account["kind"], "label": account["label"]}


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



def studio_folder(settings):
    return root(settings) / "studio"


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


def change_subscription(db, account_id, body):
    """Set the connection state and concurrency limit."""
    row = registry.key(db, account_id)
    local = _provider(db, "claude_local")
    if row is None or local is None or row["provider_id"] != local["id"]:
        raise LookupError("There is no such Claude subscription.")
    said = []
    plain = {k: body[k] for k in ("active", "max_concurrent") if k in body}
    if plain:
        after = registry.change_key(db, row["id"], plain)
        said += ["{}: {}".format(k, after[k]) for k in plain if after[k] != row[k]]
    return said


def mark_status(db, account_id, status, error=""):
    """A subscription's sign-in as last seen ("ok" signed in, "invalid" signed out)."""
    if account_id and account_id > 0:
        registry.mark(db, account_id, status=status, error=error)


FIRST_MADE = "claude_first_account"   # a settings row: the first account was made once (by migration 0028 or seed)


def seed(db):
    """Keep the existing slot for session references, or create it on a new Studio."""
    local = _provider(db, "claude_local")
    if local is None:
        return
    if not registry.keys(db, local["id"]):
        with as_everyone():
            db.run("INSERT INTO provider_keys (provider_id, label, secret, last4, active, priority, status, last_error, info, created, "
                   "config_dir) VALUES (?, 'Studio Claude', '', '', 1, 0, 'unknown', '', '{}', ?, '')", (local["id"], time.time()))
    db.set_setting(FIRST_MADE, "1")
