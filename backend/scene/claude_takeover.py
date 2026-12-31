"""Claude account cooldowns, interrupted turns and monthly API spending."""

import time

from . import claude, claude_accounts, credits
from .db import as_everyone, offload
from .providers import registry

REST = 15 * 60               # seconds an account that ran out rests when Claude gave no reset time
RESERVE = {"call": 0.25, "turn": 2.0}   # US dollars a call reserves on a key's budget while it runs: an estimate
WARN = 0.8                   # the share of a budget at which the admins are told
OUT = ("limit", "billing", "signed_out", "budget")   # account errors that stop the message
ORGANIZATION = ("limit", "billing")   # an API key out for these: its organization is (its limits and credit are shared)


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


def _clock(when):
    """A reset time as the chat says it: "14:30", or "26 Dec, 09:00" when it is not within the day."""
    if not when:
        return ""
    return time.strftime("%H:%M" if when - time.time() < 20 * 3600 else "%d %b, %H:%M", time.localtime(when))


HEAD = {"limit": "{} reached its limit", "billing": "{} can't pay for more messages", "signed_out": "{} is signed out",
        "budget": "{} has spent its monthly budget", "resting": "{} is resting after reaching its limit",
        "out": "{} can't answer now"}


def _head(account, reason):
    return HEAD.get(reason, HEAD["out"]).format((account or {}).get("label") or "Claude")


def _back(reason, until):
    return " It is back at {}.".format(_clock(until)) if until and reason in ("limit", "billing", "resting") else ""


def out_words(account, reason, until):
    return "{}.{}".format(_head(account, reason), _back(reason, until))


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
