"""An organization's usage page (Task 6, 4.2): what was used today, this month and between two chosen dates, by person,
by project and by model. The Owner and Admins see everyone's; a Member only their own.

Used means charges less refunds, each refund on the day and month of the charge it gives back (charged_at), by the
calendar day and month in settings.time_zone: the same counting as the limits (credits.used), so the two always show
the same number. Each table is one query. Models are named as they are offered ("MiniMax H3"), never by a workflow.

The low balance warning: the balance below 20% of what it was just after the last time a Studio admin added credits
(a top-up). The page shows it once per top-up (its id)."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .db import as_everyone

MOST_DAYS = 400       # the longest stretch of dates one page may ask for
LOW_SHARE = 0.2       # warn below this share of the balance after the last top-up
AT = "COALESCE(c.charged_at, c.created)"
# edit/html: a motion film (a page, a project, a batch's row), priced as a motion graphic of its length
EDITS = {"edit/motion": "Motion graphics", "edit/overlay": "Titles over a video", "edit/html": "Motion graphics",
         "edit/capture": "Website capture"}


def _day(text, zone):
    try:
        found = date.fromisoformat(str(text))
    except ValueError:
        raise HTTPException(400, "Dates are written as 2026-12-31.")
    return datetime(found.year, found.month, found.day, tzinfo=zone)


def stretch(db, credits_api, start=None, end=None, now=None):
    """(from, to) in seconds: the chosen dates, `start` and `end` included, in the studio's time zone. By default this
    month up to today."""
    zone = ZoneInfo(db.time_zone)
    day, tomorrow, month, _ = credits_api.periods(now)
    first = _day(start, zone).timestamp() if start else month
    if end:
        last = _day(end, zone)
        nxt = last.date() + timedelta(days=1)
        upto = datetime(nxt.year, nxt.month, nxt.day, tzinfo=zone).timestamp()
    else:
        upto = tomorrow
    if upto <= first:
        raise HTTPException(400, "The first date comes after the last.")
    if upto - first > MOST_DAYS * 86400 + 7200:
        raise HTTPException(400, "Choose at most {} days.".format(MOST_DAYS))
    return first, upto


def _sums(clamp=False):
    """The three columns of a table: used today, this month, and in the chosen dates (charges less refunds)."""
    def one(name):
        found = "-COALESCE(SUM(c.amount) FILTER (WHERE {at} >= to_timestamp(?) AND {at} < to_timestamp(?)), 0)".format(at=AT)
        return "{} AS {}".format("GREATEST(0, {})".format(found) if clamp else found, name)
    return ", ".join(one(n) for n in ("today", "month", "chosen"))


def _model_label(state, key):
    kind, _, value = key.partition(":")
    if kind == "m":
        return value
    if kind == "plan":
        return "Agent plans (reserved at approval)"
    if kind == "w":
        if value in EDITS:
            return EDITS[value]
        if value.startswith("edit/"):
            return "Edits"
        from .bug_reports import model_name
        return model_name(state, value)
    return {"agent": "Agent messages", "generation": "Generations", "refund": "Refunds"}.get(value, value or "Other")


def usage(state, org, user, start=None, end=None, now=None):
    """The usage tables of `org` (orgs.require's row, with the reader's role): {"from", "to", "everyone": whether the
    reader sees everyone's, "totals": {"today", "month", "chosen"}, "people", "projects", "models"}."""
    db, credits_api = state.db, state.credits
    first, upto = stretch(db, credits_api, start, end, now)
    day, tomorrow, month, later = credits_api.periods(now)
    everyone = org["role"] == "owner"   # the Owner (or a Studio admin there) sees everyone's; anyone else their own
    values = (day, tomorrow, month, later, first, upto)
    where = "c.org_id = ? AND c.reason IN ('generation', 'agent', 'refund') AND {at} >= to_timestamp(?) AND {at} < to_timestamp(?)".format(at=AT)
    args = (org["id"], min(month, first), max(later, upto))
    if not everyone:
        where += " AND c.user_id = ?"
        args += (user["id"],)
    with as_everyone():
        people = db.all(
            "SELECT c.user_id, u.name, u.email, m.role, {} FROM credit_events c JOIN users u ON u.id = c.user_id "
            "LEFT JOIN organization_members m ON m.org_id = c.org_id AND m.user_id = c.user_id WHERE {} "
            "GROUP BY c.user_id, u.name, u.email, m.role ORDER BY chosen DESC, u.name".format(_sums(clamp=True), where), values + args)
        projects = db.all(
            "SELECT t.id, t.name, c.project_id IS NULL AS none, {} FROM credit_events c LEFT JOIN projects p ON p.id = c.project_id "
            "LEFT JOIN projects t ON t.id = COALESCE(p.parent_id, p.id) WHERE {} "
            "GROUP BY t.id, t.name, c.project_id IS NULL ORDER BY chosen DESC, t.name".format(_sums(), where), values + args)
        models = db.all(
            "SELECT CASE WHEN c.model IS NOT NULL THEN 'm:' || c.model WHEN c.plan_id IS NOT NULL THEN 'plan:' "
            "WHEN j.workflow IS NOT NULL THEN 'w:' || j.workflow ELSE 'r:' || c.reason END AS key, {} "
            "FROM credit_events c LEFT JOIN jobs j ON j.id = c.job_id WHERE {} GROUP BY 1".format(_sums(), where), values + args)
    keep = lambda r: {k: int(r[k]) for k in ("today", "month", "chosen")}   # noqa: E731
    shown_projects = [dict(keep(r), id=r["id"], name=r["name"] or ("No project" if r["none"] else "A deleted project"))
                      for r in projects]
    merged = {}
    for r in models:   # two workflows offered under one name are one row
        label = _model_label(state, r["key"])
        row = merged.setdefault(label, {"name": label, "today": 0, "month": 0, "chosen": 0})
        for k in ("today", "month", "chosen"):
            row[k] += int(r[k])
    shown_people = [dict(keep(r), user_id=r["user_id"], name=r["name"], email=r["email"] if everyone else None,
                         role=r["role"], member=r["role"] is not None) for r in people]
    totals = {k: sum(r[k] for r in shown_people) for k in ("today", "month", "chosen")}
    return {"from": first, "to": upto, "everyone": everyone, "totals": totals, "people": shown_people,
            "projects": shown_projects, "models": sorted(merged.values(), key=lambda r: (-r["chosen"], r["name"]))}


def low_balance(db, org_id):
    """The low balance warning, or None: {"topup": the id of the last top-up, "after": the balance just after it,
    "balance"} when the balance is under 20% of that. Only an Owner or Admin is shown it."""
    with as_everyone():
        row = db.one(
            "SELECT g.id, o.credits, o.credits - COALESCE((SELECT SUM(amount) FROM credit_events x WHERE x.org_id = o.id "
            "AND x.id > g.id), 0) AS after FROM organizations o JOIN LATERAL (SELECT id FROM credit_events WHERE org_id = o.id "
            "AND reason = 'admin grant' AND amount > 0 ORDER BY id DESC LIMIT 1) g ON true WHERE o.id = ?", (org_id,))
    if row is None or row["after"] <= 0 or row["credits"] >= LOW_SHARE * row["after"]:
        return None
    return {"topup": row["id"], "after": int(row["after"]), "balance": int(row["credits"])}
