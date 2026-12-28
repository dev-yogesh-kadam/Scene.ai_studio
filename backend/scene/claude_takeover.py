"""Automatic takeover, Claude to Claude (migration 0030; docs/claude-on-this-pc.md, "Takeover").

A chat runs on its account (claude_accounts.py). When that account can't answer, its usage limit reached ("limit"),
it can't pay ("billing"), it is signed out or its key refused ("signed_out"), or a key's monthly budget is spent
("budget"), the chat goes on, on the next Anthropic **API key** by priority. Never on another subscription, and never on
another family of models: only keys of the Anthropic provider are looked at (claude_accounts.every). Anything else
(an ordinary error, a call the policy refused, a long answer, Stop) is never taken over. Anthropic overloaded is waited
out on the same account: another account doesn't help there (workspace, OVERLOADED_WAITS).

- **Where to** (`successor`): a key that is on and works, is not resting, has a monthly budget with room for a turn
  (RESERVE["turn"]) and has the chat's model (its models as the provider last listed them; a key never checked is
  tried). A key whose organization ran out (its limits and its credit are the organization's) takes the others of that
  organization out with it.
- **Resting** (`rest`): the account that ran out rests until the reset time Claude reported, else REST seconds, so the
  next messages don't try it first (claude_account_rests: it survives a restart). A refused key is marked
  invalid instead, until an admin checks it again.
- **Money** (`Spending`, claude.SPEND): with a budget, each call the agent makes on the key reserves an estimate first
  (RESERVE), so calls at once can't pass the budget together, and settles what its tokens cost after (credits.
  CLAUDE_PRICES: an estimate). A key without a budget never takes over, and its use is not counted. At WARN of the
  budget the admins are told (health.problems: an alert); at 100% the key is not used for the agent.
- **Settings** (settings rows, the console): `claude_takeover` "auto" (take over at once) or "ask" (the chat stops and
  offers the key); `claude_takeover_return` "1": a moved chat returns to its own account on its first message after it
  is back, "0": it stays on the key.

The functions here touch the database: async code runs them through db.offload."""

import time

from . import claude, claude_accounts, credits
from .db import as_everyone, offload
from .providers import registry

MODE, RETURN = "claude_takeover", "claude_takeover_return"   # settings rows
MODES = ("auto", "ask")
REST = 15 * 60               # seconds an account that ran out rests when Claude gave no reset time
RESERVE = {"call": 0.25, "turn": 2.0}   # US dollars a call reserves on a key's budget while it runs: an estimate
WARN = 0.8                   # the share of a budget at which the admins are told
OUT = ("limit", "billing", "signed_out", "budget")   # what takes a chat to an API key
ORGANIZATION = ("limit", "billing")   # an API key out for these: its organization is (its limits and credit are shared)


# ---------------------------------------------------------------- settings

def settings_of(db):
    """{"mode": "auto" | "ask", "return_home": bool}."""
    mode = db.setting(MODE, "auto")
    return {"mode": mode if mode in MODES else "auto", "return_home": db.setting(RETURN, "1") != "0"}


def save_settings(db, body):
    """Change {"mode", "return_home"} (either). Returns what changed, in words for the audit log."""
    said, now = [], settings_of(db)
    if "mode" in body:
        if body["mode"] not in MODES:
            raise ValueError("Takeover is auto or ask.")
        if body["mode"] != now["mode"]:
            db.set_setting(MODE, body["mode"])
            said.append("takeover: {}".format("take over automatically" if body["mode"] == "auto" else "ask me first"))
    if "return_home" in body:
        back = bool(body["return_home"])
        if back != now["return_home"]:
            db.set_setting(RETURN, "1" if back else "0")
            said.append("moved chats return to their account: {}".format("yes" if back else "no"))
    return said


# ---------------------------------------------------------------- budgets

def month(now=None):
    return time.strftime("%Y-%m", time.localtime(now or time.time()))


def _number(value):
    return float(value or 0)


def budgets(db, now=None):
    """{key id: {"monthly_usd", "spent_usd", "reserved_usd", "share"}} this month (a row of an earlier month: nothing
    spent yet)."""
    this = month(now)
    with as_everyone():
        rows = db.all("SELECT * FROM claude_key_budgets")
    found = {}
    for row in rows:
        current = row["month"] == this
        spent, reserved = (_number(row["spent_usd"]), _number(row["reserved_usd"])) if current else (0.0, 0.0)
        budget = _number(row["monthly_usd"])
        found[row["key_id"]] = {"monthly_usd": budget, "spent_usd": round(spent, 4), "reserved_usd": round(reserved, 4),
                                "share": round(spent / budget, 4) if budget else 1.0}
    return found


def set_budget(db, key_id, monthly_usd):
    """A key's monthly budget for the agent (US dollars), or None to remove it (the key no longer takes over)."""
    if monthly_usd in (None, "", 0):
        with as_everyone():
            db.run("DELETE FROM claude_key_budgets WHERE key_id = ?", (int(key_id),))
        return None
    try:
        amount = round(float(monthly_usd), 2)
    except (TypeError, ValueError):
        raise ValueError("A budget is an amount in US dollars.")
    if not 0 < amount <= 1_000_000:
        raise ValueError("A budget is more than $0 a month.")
    with as_everyone():
        db.run("INSERT INTO claude_key_budgets (key_id, monthly_usd, month, changed) VALUES (?, ?, ?, ?) "
               "ON CONFLICT (key_id) DO UPDATE SET monthly_usd = EXCLUDED.monthly_usd, changed = EXCLUDED.changed",
               (int(key_id), amount, month(), time.time()))
    return amount


def reserve(db, key_id, amount, now=None):
    """Hold `amount` of the key's budget for a call: True when it fits, False when the budget has no room, None when
    the key has no budget (its use is not counted). One statement, so two calls at once can't both take the last room;
    a new month starts the count again."""
    this = month(now)
    with as_everyone():
        row = db.one(
            "UPDATE claude_key_budgets SET "
            "spent_usd = CASE WHEN month = ? THEN spent_usd ELSE 0 END, "
            "reserved_usd = CASE WHEN month = ? THEN reserved_usd ELSE 0 END + ?, month = ? "
            "WHERE key_id = ? AND (CASE WHEN month = ? THEN spent_usd + reserved_usd ELSE 0 END) + ? <= monthly_usd "
            "RETURNING key_id", (this, this, amount, this, int(key_id), this, amount))
        if row is not None:
            return True
        return False if db.one("SELECT key_id FROM claude_key_budgets WHERE key_id = ?", (int(key_id),)) else None


def settle(db, key_id, reserved, spent, now=None):
    """A call ended: its reservation let go, what it spent counted (in the month it is now)."""
    this = month(now)
    with as_everyone():
        db.run("UPDATE claude_key_budgets SET "
               "reserved_usd = CASE WHEN month = ? THEN GREATEST(reserved_usd - ?, 0) ELSE 0 END, "
               "spent_usd = CASE WHEN month = ? THEN spent_usd ELSE 0 END + ?, month = ? WHERE key_id = ?",
               (this, reserved, this, spent, this, int(key_id)))


def usd(model, tokens):
    """What Anthropic charges for a call's tokens ({"prompt", "cached", "written", "answer"}), in US dollars: an
    estimate from credits.CLAUDE_PRICES (0 for a model not priced there)."""
    name = str(model or "").lower()
    if not tokens:
        return 0.0
    return credits.Credits.token_usd(name if name.startswith("claude/") else "claude/" + name, tokens) or 0.0


BUDGET_SPENT = ("The API key {} has spent its monthly budget for the agent (${:,.2f}, an estimate). An admin can raise it in "
                "Servers & APIs → Providers → Claude accounts.")


class Spending:
    """claude.SPEND: each call the agent makes on an API key with a budget reserves first and settles after."""

    def __init__(self, db):
        self.db = db

    async def reserve(self, account, model, size):
        if not account or account.get("kind") != claude.KEY or not isinstance(account.get("id"), int) or account["id"] <= 0:
            return None
        amount = RESERVE.get(size, RESERVE["turn"])
        fits = await offload(reserve, self.db, account["id"], amount)
        if fits is None:
            return None
        if not fits:
            budget = (await offload(budgets, self.db)).get(account["id"], {})
            error = claude.Failed(BUDGET_SPENT.format(account.get("label") or "", budget.get("monthly_usd") or 0))
            error.reason, error.account = "budget", account
            raise error
        return (account["id"], amount)

    async def settle(self, held, model, tokens):
        key_id, amount = held
        try:
            await offload(settle, self.db, key_id, amount, usd(model, tokens) if tokens else 0.0)
        except Exception as error:   # the count is an estimate: a failure to keep it never fails the answer
            print("A Claude key's spend was not counted: {}".format(type(error).__name__))


# ---------------------------------------------------------------- resting, and where a chat goes

def resting(account, now=None):
    """Whether the account is resting (ran out; its reset time not passed): its "rest_until" (claude_accounts.every
    reads it from claude_account_rests)."""
    until = (account or {}).get("rest_until")
    return bool(until and until > (now or time.time()))


def rests(db):
    """{account id: (until, reason)} of the accounts resting or rested (claude_account_rests)."""
    with as_everyone():
        return {r["key_id"]: (float(r["until"]), r["reason"]) for r in db.all("SELECT key_id, until, reason FROM claude_account_rests")}


def wake(db, account_id):
    """The account is not resting any more (an admin checked it again, or it answered)."""
    with as_everyone():
        db.run("DELETE FROM claude_account_rests WHERE key_id = ?", (int(account_id),))


def _organization(account):
    return str(((account or {}).get("info") or {}).get("organization") or "")


def rest(db, settings, account, reason, resets_at=None, now=None):
    """The account that ran out rests until `resets_at` (when Claude said), else REST seconds from now; an API key out
    for its organization's limit or credit takes that organization's other keys with it. A refused key is marked
    invalid instead (an admin checks it again). Returns the time it rests until, or None."""
    now = now or time.time()
    if not account or not isinstance(account.get("id"), int) or account["id"] <= 0 or reason == "budget":
        return None
    if account.get("kind") == claude.KEY and reason == "signed_out":
        registry.mark(db, account["id"], status="invalid", error="Anthropic refused the API key.")
        return None
    until = resets_at if isinstance(resets_at, (int, float)) and resets_at > now else now + REST
    ids = [account["id"]]
    organization = _organization(account)
    if account.get("kind") == claude.KEY and reason in ORGANIZATION and organization:
        ids += [a["id"] for a in claude_accounts.every(db, settings)
                if a["kind"] == claude.KEY and a["id"] > 0 and a["id"] != account["id"] and _organization(a) == organization]
    with as_everyone():
        for key_id in ids:
            db.run("INSERT INTO claude_account_rests (key_id, until, reason) VALUES (?, ?, ?) "
                   "ON CONFLICT (key_id) DO UPDATE SET until = EXCLUDED.until, reason = EXCLUDED.reason", (key_id, until, reason))
            db.run("UPDATE provider_keys SET last_error = ? WHERE id = ?", (OUT_SAID.get(reason, "")[:500], key_id))
    return until


OUT_SAID = {"limit": "Reached its usage limit.", "billing": "Could not pay for a message.", "signed_out": "Signed out."}


def _has_model(db, key_id, model):
    """Whether the key offers the model (its models as the provider last listed them); a key never listed: unknown,
    tried."""
    with as_everyone():
        rows = db.all("SELECT model_id FROM provider_models WHERE key_id = ?", (int(key_id),))
    if not rows:
        return True
    wanted = str(model or "").lower().split("/")[-1]
    names = [str(r["model_id"]).lower() for r in rows]
    return any(wanted == name or wanted in name for name in names)


def successor(db, settings, account, reason, model, now=None):
    """The API key a chat on `account` goes on, after it ran out for `reason`: (key account, "") or (None, why): "none"
    (no API key), "budget" (no key with a budget that has room), "model" (no key has the model), "resting"."""
    now = now or time.time()
    keys = [a for a in claude_accounts.every(db, settings)
            if a["kind"] == claude.KEY and claude_accounts.works(a) and a["id"] != (account or {}).get("id")]
    if not keys:
        return None, "none"
    organization = _organization(account) if (account or {}).get("kind") == claude.KEY and reason in ORGANIZATION else ""
    awake = [a for a in keys if not resting(a, now) and not (organization and _organization(a) == organization)]
    if not awake:
        return None, "resting"
    room = budgets(db, now)
    funded = [a for a in awake if a["id"] in room
              and room[a["id"]]["spent_usd"] + room[a["id"]]["reserved_usd"] + RESERVE["turn"] <= room[a["id"]]["monthly_usd"]]
    if not funded:
        return None, "budget"
    found = next((a for a in funded if _has_model(db, a["id"], model)), None)
    return (found, "") if found else (None, "model")


def _clock(when):
    """A reset time as the chat says it: "14:30", or "26 Dec, 09:00" when it is not within the day."""
    if not when:
        return ""
    return time.strftime("%H:%M" if when - time.time() < 20 * 3600 else "%d %b, %H:%M", time.localtime(when))


HEAD = {"limit": "{} reached its limit", "billing": "{} can't pay for more messages", "signed_out": "{} is signed out",
        "budget": "{} has spent its monthly budget", "resting": "{} is resting after reaching its limit",
        "out": "{} can't answer now"}
WHY = {"none": "There is no API key to continue on.",
       "resting": "The API keys are resting too.",
       "budget": "No API key has a monthly budget with room left (an admin sets one in Servers & APIs → Providers).",
       "model": "No API key has {model}. Choose another model.",
       "": ""}


def _head(account, reason):
    return HEAD.get(reason, HEAD["out"]).format((account or {}).get("label") or "Claude")


def _back(reason, until):
    return " It is back at {}.".format(_clock(until)) if until and reason in ("limit", "billing", "resting") else ""


def out_words(account, reason, until, why, model=""):
    """What the chat says when its account ran out and nothing takes over: which account, when it is back, why no key
    can go on."""
    return "{}.{} {}".format(_head(account, reason), _back(reason, until), WHY.get(why, "").format(model=model or "this model")).strip()


def asking_words(account, reason, until, key):
    """Ask me first: the account is out, and the key that could go on is offered."""
    return "{}.{} Continue on the API key{}? It is billed per use.".format(
        _head(account, reason), _back(reason, until), "" if (key or {}).get("label") in ("", None, "API key") else " ({})".format(key["label"]))


def line(account, reason, key):
    """The one line the chat shows when it moves: "Main account reached its limit. Continuing on the API key." """
    return "{}. Continuing on the API key{}.".format(
        _head(account, reason), "" if (key or {}).get("label") in ("", None, "API key") else " ({})".format(key["label"]))


CONTINUE = ("{why} Before it stopped you had already done this:\n{done}\nDon't do any of it again: nothing may be rendered "
            "or charged twice. Go on from there and finish your answer to the message:\n{message}")
AGAIN = "{why} Answer the message:\n{message}"
MOVED = "The account you were answering on ran out in the middle of this message, and you now go on, on another one."
WAITED = "Your answer to this message was cut off (Anthropic was overloaded for a moment)."
INTERRUPTED = ("Your answer to the last message was cut off when its account ran out. Before it stopped you had already "
               "done this:\n{done}\nDon't do any of it again: nothing may be rendered or charged twice.")


def continuing(done, message, overloaded=False):
    """The message the next try is sent: what was done already, and to go on; never the message as if nothing happened."""
    why = WAITED if overloaded else MOVED
    if done:
        return CONTINUE.format(why=why, done="\n".join("- " + d for d in done), message=message)
    return AGAIN.format(why=why, message=message)


def interrupted(done):
    """Sent before the next message of a chat whose last one was cut off after its tools ran (nothing took over then)."""
    return INTERRUPTED.format(done="\n".join("- " + d for d in done or []))
