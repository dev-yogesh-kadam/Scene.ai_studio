"""Which plan an organization has (Task 29 Fix 7, migration 0047): the last credit plan a Studio admin gave it in the
console's Add credits, "From a plan". Plans are bought once (not subscriptions) and nothing can be bought online yet,
so the current plan is simply the last one given.

- `give`: adds the plan's credits and bonus to the balance and keeps the plan (its id, and its name, price, credits and
  bonus as they are now, with the date and the admin) in one transaction with the credit event: one failing leaves
  neither. The console sends the `plan_seq` it saw (`expect`), so two clicks at once give it once; and the credits and
  price it showed, so a plan changed while the window was open is refused rather than given as something else.
- `clear`: the organization has no plan any more; its balance stays.
- A free top-up and taking credits (credits.grant) never touch the plan.
- `shown`: what a person sees of it. Everyone in the organization: its name and credits. Its Owner and Admins also:
  the price and the date it was given. A Member's answer never holds them.
"""

import math
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from . import units
from .db import as_everyone

CHANGED = "The plan was just changed for this organization: reload and try again."
PLAN_CHANGED = "That plan was just changed in Pricing: reload to see it as it is now."
NOT_OFFERED = "That plan is not offered any more: pick another."
NAME_MOST = 300   # a plan's name, as Pricing keeps it (api/admin.py cuts a typed name there) and 0047's check allows
# The most one plan may give, in stored units: Pricing's own maximum for its credits and for its bonus (1e9 units each,
# api/admin._amount), together. Apart from the cap on a free amount (people.MOST_CREDITS), which is for typing.
PLAN_MOST = 2_000_000_000
COLUMNS = ("plan_id", "plan_name", "plan_price_inr", "plan_credits", "plan_bonus", "plan_given", "plan_seq")


def _number(value):
    """A finite number the console sent, or None: never a boolean, NaN or Infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        found = float(value)
    except (TypeError, ValueError):
        return None
    return found if math.isfinite(found) else None


def _whole(value):
    found = _number(value)
    return int(found) if found is not None and found == int(found) else None


def _expected(value):
    found = _whole(value)
    if found is None:
        raise HTTPException(400, "Reload the page: the console must say which plan it saw.")
    return found


def given_words(seconds, zone):
    """The day a plan was given, in the studio's time zone (settings.time_zone): "27 December 2026"."""
    if seconds is None:
        return None
    found = datetime.fromtimestamp(float(seconds), ZoneInfo(zone or "UTC"))
    return "{} {} {}".format(found.day, found.strftime("%B"), found.year)


def give(db, credits, org_id, plan_id, by_user_id, note, expect, amount=None, price_inr=None, now=None, open_models=False,
         report=None):
    """Give the plan `plan_id` to the organization: its credits and bonus added, the plan kept. Returns (the credits
    added, the new balance, the plan kept as `shown` gives it to an Owner).

    Task 34: `open_models` (the console's "Also open paid models (change to Both)", ticked): an organization on
    "ComfyUI models only" changes to Both in the same transaction: the credits, the plan and the change are saved
    together or not at all. `report` (a dict), when given, gets "models_opened": whether the choice changed."""
    expect = _expected(expect)
    plan_id = _whole(plan_id)
    if plan_id is None:
        raise HTTPException(400, "Pick a plan.")
    # what the window showed: always both, as finite numbers (a plan changed since is refused below)
    amount, price_inr = _whole(amount), _number(price_inr)
    if amount is None or price_inr is None:
        raise HTTPException(400, "Reload the page: the console must say the plan's credits and price as it showed them.")
    with db.transaction(), as_everyone():
        org = db.one("SELECT id, credits, plan_seq FROM organizations WHERE id = ? AND deleted IS NULL FOR NO KEY UPDATE", (org_id,))
        if org is None:
            raise HTTPException(404, "No such organization.")
        if int(org["plan_seq"]) != expect:
            raise HTTPException(409, CHANGED)
        # FOR SHARE: the plan can't be changed in Pricing between this read and the commit
        plan = db.one("SELECT id, name, price_inr, credits, bonus_credits, active FROM credit_packages WHERE id = ? FOR SHARE", (plan_id,))
        if plan is None or not plan["active"]:
            raise HTTPException(409, NOT_OFFERED)
        total = int(plan["credits"]) + int(plan["bonus_credits"])
        if total < 1:
            raise HTTPException(400, "That plan gives no credits.")
        if total > PLAN_MOST:
            raise HTTPException(400, "A plan may give at most {}: this one gives {}. Lower it in Pricing.".format(
                units.credits_text(PLAN_MOST), units.credits_text(total)))
        if len(plan["name"] or "") > NAME_MOST:
            raise HTTPException(400, "That plan's name is longer than {} characters: shorten it in Pricing.".format(NAME_MOST))
        if amount != total or abs(price_inr - float(plan["price_inr"])) > 0.005:
            raise HTTPException(409, PLAN_CHANGED)
        db.run("UPDATE organizations SET credits = credits + ?, plan_id = ?, plan_name = ?, plan_price_inr = ?, plan_credits = ?, "
               "plan_bonus = ?, plan_given = to_timestamp(?), plan_given_by = ?, plan_seq = plan_seq + 1 WHERE id = ?",
               (total, plan["id"], plan["name"], float(plan["price_inr"]), int(plan["credits"]), int(plan["bonus_credits"]),
                now or time.time(), by_user_id, org_id))
        opened = bool(open_models) and bool(db.change(
            "UPDATE organizations SET model_source = 'both' WHERE id = ? AND model_source = 'comfyui'", (org_id,)))
        credits._log(by_user_id, total, "admin grant", None, note, None, org_id=org_id)
        after = db.one("SELECT credits, " + ", ".join(COLUMNS) + " FROM organizations WHERE id = ?", (org_id,))
    credits._changed(org_id)
    if report is not None:
        report["models_opened"] = opened
    return total, int(after["credits"]), shown(after, "owner", db.time_zone)


def clear(db, credits, org_id, expect):
    """The organization has no plan any more. Its balance and credit events stay. Returns the plan it had (as an Owner
    sees it), or None when it had none."""
    expect = _expected(expect)
    with db.transaction(), as_everyone():
        org = db.one("SELECT id, " + ", ".join(COLUMNS) + " FROM organizations WHERE id = ? AND deleted IS NULL FOR NO KEY UPDATE",
                     (org_id,))
        if org is None:
            raise HTTPException(404, "No such organization.")
        if int(org["plan_seq"]) != expect:
            raise HTTPException(409, CHANGED)
        had = shown(org, "owner", db.time_zone)
        if had is None:
            return None
        db.run("UPDATE organizations SET plan_id = NULL, plan_name = NULL, plan_price_inr = NULL, plan_credits = NULL, "
               "plan_bonus = NULL, plan_given = NULL, plan_given_by = NULL, plan_seq = plan_seq + 1 WHERE id = ?", (org_id,))
    credits._changed(org_id)   # its people's pages: "No plan yet"
    return had


def shown(org, role, zone=None):
    """The organization's current plan as `role` may see it, or None when it has none. Everyone: id, name, credits and
    bonus. The Owner and Admins (and the console, as "owner"): also price_inr, given (seconds) and given_words (the
    day, in the studio's time zone `zone`)."""
    if not org or org.get("plan_name") is None:
        return None
    found = {"id": org.get("plan_id"), "name": org["plan_name"], "credits": int(org["plan_credits"]),
             "bonus_credits": int(org["plan_bonus"])}
    if role == "owner":
        found["price_inr"] = org["plan_price_inr"]
        found["given"] = org["plan_given"]
        found["given_words"] = given_words(org["plan_given"], zone)
    return found


def console_row(org, zone):
    """The plan for the console: as an Owner sees it, with the `plan_seq` its window sends back."""
    return {"plan": shown(org, "owner", zone), "plan_seq": int(org.get("plan_seq") or 0)}
