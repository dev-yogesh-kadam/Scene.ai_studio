"""Asking for more (Task 6, migration 0041): a person stopped by their daily or monthly limit in an organization asks for
more, and the people who set their limits decide. The one place these rules are kept; api/orgs.py's routes ask them.

- Anyone with a limit in that period may ask (the Owner has none). One waiting request per person and organization:
  asking again updates it (how much, the note, `asks`). A higher limit can't help when the balance is what stops them:
  that is refused, and the page doesn't offer it.
- A Member's request goes to the Admins and the Owner, an Admin's to the Owner (orgs.may_set_limit, the same rule as
  setting limits). Nobody decides their own. The decider's role is checked again inside the decision's transaction,
  with the rows locked, so two people deciding at once decide it once.
- Choices: "allow" (until the day or month ends: a raise on the member's row, counted by credits.limits_of only before
  its end, the next midnight or the 1st in settings.time_zone), "for_good" (the person's own limit becomes what it is
  now plus the amount), "decline". The amount may be changed before approving. Approving changes only a limit: no
  credit moves and the balance stays as it is. Raising the daily limit doesn't raise the monthly one (`still_stops`
  says so before approving).
- Studio sends no email: requests show only inside Studio (a count on the organization menu, the request at the top of
  the members list), kept current by the live connection.

A module's (or a project's) credit limit (Task 14, module_limits.py): a Member stopped by it asks too, `period`
"module" (the module, or a project's own canvas) or "project" (the whole project), with its `project_id`. It goes to
the Owner and Admins, who choose a new limit for it ("for_good", `limit`) or decline; "for today" isn't offered, this
limit has no day. Approving changes only that limit. The Owner and Admins don't ask: they set it themselves.

Rows are locked in the order a charge takes them (credits._lock: the members, then the organization), and a request's
row after its members' rows (orgs._forget closes a leaver's requests with the members locked first)."""

import time

from fastapi import HTTPException

from . import orgs
from . import units
from .db import as_everyone

PERIODS = ("day", "month")
SCOPES = ("module", "project")   # a module's or a project's credit limit (Task 14)
CHOICES = ("allow", "for_good", "decline")
NOTE_MOST = 200
WORDS = {"day": "daily", "month": "monthly"}
NO_SUCH = "No such request."
DECIDED = "This request was already decided."


def _clean_note(note):
    text = " ".join(str(note or "").split())
    if len(text) > NOTE_MOST:
        raise HTTPException(400, "A note is at most 200 characters.")
    return text


def _amount(value):
    number = orgs.limit_value(value)
    if not number:
        raise HTTPException(400, "Ask for at least 0.1 credit.")
    return number


def _left(standing, period):
    return standing["left_today" if period == "day" else "left_month"]


def ask(db, credits_api, org, user, period, amount, note="", project_id=None):
    """A person asks for `amount` more credits of their daily or monthly limit in `org` (orgs.require's row, with their
    role), or of a module's or project's credit limit (`project_id`). A waiting request of theirs is updated instead.
    Returns (the request's row, made: True when new)."""
    if period in SCOPES:
        return _ask_scope(db, credits_api, org, user, period, amount, note, project_id)
    if period not in PERIODS:
        raise HTTPException(400, "Ask for today's limit (day) or this month's (month).")
    amount, note = _amount(amount), _clean_note(note)
    if org["role"] == "owner":
        raise HTTPException(403, "The Owner has no limit to raise.")
    standing = credits_api.standing(org["id"], user["id"])
    if standing["switched_off"]:   # nothing paid starts there: a higher limit won't help either
        from .credits import SWITCHED_OFF
        raise HTTPException(403, SWITCHED_OFF.format(org["name"]))
    if standing[period + "_limit"] is None:
        raise HTTPException(409, "You have no {} limit in {}: there is nothing to raise.".format(WORDS[period], org["name"]))
    if standing["balance"] <= _left(standing, period):
        raise HTTPException(409, "A higher limit won't help: {} has {} credits left. Ask its owner.".format(
            org["name"], units.shown(standing["balance"])))
    now = time.time()
    with db.transaction(), as_everyone():
        # the person's own row first (as a charge locks it): two asks of theirs at once update one request
        if db.one("SELECT 1 FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], user["id"])) is None:
            raise HTTPException(403, orgs.LEFT)
        waiting = db.one("SELECT id FROM limit_requests WHERE org_id = ? AND user_id = ? AND project_id IS NULL "
                         "AND state = 'waiting' FOR UPDATE", (org["id"], user["id"]))
        if waiting:
            db.run("UPDATE limit_requests SET period = ?, amount = ?, note = ?, asks = asks + 1, updated = ? WHERE id = ?",
                   (period, amount, note, now, waiting["id"]))
            request_id = waiting["id"]
        else:
            request_id = db.run("INSERT INTO limit_requests (org_id, user_id, period, amount, note, created, updated) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?)", (org["id"], user["id"], period, amount, note, now, now))
        return db.one("SELECT * FROM limit_requests WHERE id = ?", (request_id,)), not waiting


def _scope_row(db, org, user, period, project_id):
    """The module (or project) a request names, with its limit and use: refused when it is not this organization's, or
    the person can't make things there."""
    from . import module_limits, sharing
    if isinstance(project_id, bool) or not isinstance(project_id, int):
        raise HTTPException(400, "Name the module: its id.")
    role, here, top = sharing.role_in(db, user["id"], project_id)
    if top is None or role is None or top.get("org_id") != org["id"]:
        raise HTTPException(404, "No such project.")
    if sharing.RANK[role] < sharing.RANK["creator"]:
        raise HTTPException(403, "Only people who can make things in this project ask about its credit limit.")
    with as_everyone():
        row = db.one("SELECT * FROM projects WHERE id = ?", (top["id"] if period == "project" else here["id"],))
    limit = row["project_limit"] if period == "project" else row["credit_limit"]
    used = (module_limits.project_used(db, org["id"], row["id"]) if period == "project"
            else module_limits.module_used(db, org["id"], row["id"]))
    name = row["name"] if period == "project" else module_limits.name_of(row)
    return row, limit, used, name


def _ask_scope(db, credits_api, org, user, period, amount, note, project_id):
    amount, note = _amount(amount), _clean_note(note)
    if org["role"] in ("owner", "admin"):
        raise HTTPException(409, "You can set this credit limit yourself: Set credit limit, on the project page or in Analytics.")
    row, limit, used, name = _scope_row(db, org, user, period, project_id)
    if limit is None:
        raise HTTPException(409, "{} has no credit limit: there is nothing to raise.".format(name if period == "module" else "This project"))
    standing = credits_api.standing(org["id"], user["id"])
    if standing["switched_off"]:
        from .credits import SWITCHED_OFF
        raise HTTPException(403, SWITCHED_OFF.format(org["name"]))
    if standing["balance"] <= max(0, limit - used):
        raise HTTPException(409, "A higher limit won't help: {} has {} credits left. Ask its owner.".format(org["name"], units.shown(standing["balance"])))
    now = time.time()
    with db.transaction(), as_everyone():
        if db.one("SELECT 1 FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE", (org["id"], user["id"])) is None:
            raise HTTPException(403, orgs.LEFT)
        # one waiting request per person, place and kind: a module's and the whole project's on the same main canvas
        # are two (the unique index limit_requests_one_waiting keys on both)
        waiting = db.one("SELECT id FROM limit_requests WHERE org_id = ? AND user_id = ? AND project_id = ? AND period = ? "
                         "AND state = 'waiting' FOR UPDATE", (org["id"], user["id"], row["id"], period))
        if waiting:
            db.run("UPDATE limit_requests SET period = ?, amount = ?, note = ?, asks = asks + 1, updated = ? WHERE id = ?",
                   (period, amount, note, now, waiting["id"]))
            request_id = waiting["id"]
        else:
            request_id = db.run("INSERT INTO limit_requests (org_id, user_id, project_id, period, amount, note, created, updated) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (org["id"], user["id"], row["id"], period, amount, note, now, now))
        return db.one("SELECT * FROM limit_requests WHERE id = ?", (request_id,)), not waiting


def still_stops_scope(standing, amount, org_name):
    """What would still stop the person after a module's (or project's) limit is raised by `amount`: their own day and
    month, and the balance, in words (a list)."""
    found = []
    if standing["left_today"] is not None and standing["left_today"] < amount:
        found.append("Their daily limit would still stop them: {} credits left today.".format(units.shown(standing["left_today"])))
    if standing["left_month"] is not None and standing["left_month"] < amount:
        found.append("Their monthly limit would still stop them: {} credits left this month.".format(units.shown(standing["left_month"])))
    if standing["balance"] < amount:
        found.append("{} has only {} credits left: a higher limit won't add credits.".format(org_name, units.shown(standing["balance"])))
    return found


def still_stops(standing, period, amount, org_name):
    """What would still stop the person after `amount` more of their `period` limit, in words (a list): raising the
    daily limit doesn't raise the monthly one, and no limit adds credits to the balance."""
    after = (_left(standing, period) or 0) + amount
    found = []
    if period == "day" and standing["left_month"] is not None and standing["left_month"] < after:
        found.append("Their monthly limit would still stop them: {} credits left this month.".format(units.shown(standing["left_month"])))
    if period == "month" and standing["left_today"] is not None and standing["left_today"] < after:
        found.append("Their daily limit still holds: {} credits left today.".format(units.shown(standing["left_today"])))
    if standing["balance"] < after:
        found.append("{} has only {} credits left: a higher limit won't add credits.".format(org_name, units.shown(standing["balance"])))
    return found


def _shown(row, credits_api=None, org=None, db=None):
    found = {k: row[k] for k in ("id", "period", "amount", "note", "state", "asks", "created", "updated", "decision",
                                 "granted", "decided")}
    for k in ("name", "email", "role", "decided_by_name"):
        if k in row:
            found[k] = row[k]
    found["user_id"] = row["user_id"]
    if row["period"] in SCOPES and db is not None:   # the module or project it names: its limit and use now
        from . import module_limits
        with as_everyone():
            place = db.one("SELECT * FROM projects WHERE id = ?", (row["project_id"],))
        if place is not None:
            limit = place["project_limit"] if row["period"] == "project" else place["credit_limit"]
            used = (module_limits.project_used(db, row["org_id"], place["id"]) if row["period"] == "project"
                    else module_limits.module_used(db, row["org_id"], place["id"]))
            found["scope"] = {"id": place["id"], "ref": place["ref"], "limit": limit, "used": used,
                              "name": place["name"] if row["period"] == "project" else module_limits.name_of(place),
                              "left": None if limit is None else max(0, limit - used)}
    if credits_api is not None and org is not None:
        standing = credits_api.standing(org["id"], row["user_id"])
        found["standing"] = {k: standing[k] for k in ("balance", "day_limit", "month_limit", "used_today", "used_month",
                                                      "left_today", "left_month", "day_raise", "month_raise")}
        found["still_stops"] = (still_stops_scope(standing, row["amount"], org["name"]) if row["period"] in SCOPES
                                else still_stops(standing, row["period"], row["amount"], org["name"]))
    return found


def for_deciding(db, credits_api, org, user):
    """The waiting requests this person may decide in `org` (the Owner: everyone's; an Admin: Members', and everyone's
    about a module's or project's limit), oldest first, each with the asker's limits and use now and what would still
    stop them. Nobody sees their own here."""
    if org["role"] not in ("owner", "admin"):
        return []
    roles = ("admin", "member") if org["role"] == "owner" else ("member",)
    with as_everyone():
        rows = db.all("SELECT r.*, u.name, u.email, m.role FROM limit_requests r JOIN organization_members m "
                      "ON m.org_id = r.org_id AND m.user_id = r.user_id JOIN users u ON u.id = r.user_id "
                      "WHERE r.org_id = ? AND r.state = 'waiting' AND r.user_id <> ? AND (r.project_id IS NULL AND m.role = ANY(?) "
                      "OR r.project_id IS NOT NULL) ORDER BY r.updated, r.id", (org["id"], user["id"], list(roles)))
    return [_shown(r, credits_api, org, db) for r in rows]


def mine(db, org_id, user_id):
    """This person's latest request about their own day or month limit in the organization (waiting, or the last
    decided), or None. Their requests about a module's limit are `mine_places`'s."""
    with as_everyone():
        row = db.one("SELECT r.*, u.name AS decided_by_name FROM limit_requests r LEFT JOIN users u ON u.id = r.decided_by "
                     "WHERE r.org_id = ? AND r.user_id = ? AND r.project_id IS NULL ORDER BY r.updated DESC, r.id DESC LIMIT 1",
                     (org_id, user_id))
    return _shown(row) if row else None


def mine_places(db, org_id, user_id):
    """This person's requests about a module's or project's credit limit (Task 14): the latest of each place and kind,
    waiting ones first, newest first."""
    with as_everyone():
        rows = db.all("SELECT DISTINCT ON (r.project_id, r.period) r.*, u.name AS decided_by_name FROM limit_requests r "
                      "LEFT JOIN users u ON u.id = r.decided_by WHERE r.org_id = ? AND r.user_id = ? AND r.project_id IS NOT NULL "
                      "ORDER BY r.project_id, r.period, r.updated DESC, r.id DESC", (org_id, user_id))
    rows.sort(key=lambda r: (r["state"] != "waiting", -float(r["updated"].timestamp() if hasattr(r["updated"], "timestamp") else r["updated"])))
    return [_shown(r, db=db) for r in rows]


def shown_one(db, request_id):
    """One request as its asker sees it (after asking)."""
    with as_everyone():
        row = db.one("SELECT * FROM limit_requests WHERE id = ?", (request_id,))
    return _shown(row, db=db) if row else None


def counts(db, user_id):
    """{org_id: how many waiting requests this person may decide there}, for the organization menu's count."""
    with as_everyone():
        rows = db.all("SELECT me.org_id, COUNT(r.id) AS n FROM organization_members me "
                      "JOIN limit_requests r ON r.org_id = me.org_id AND r.state = 'waiting' "
                      "AND r.user_id <> me.user_id "
                      "JOIN organization_members m ON m.org_id = r.org_id AND m.user_id = r.user_id "
                      "WHERE me.user_id = ? AND (r.project_id IS NULL AND (me.role = 'owner' AND m.role <> 'owner' OR me.role = 'admin' AND m.role = 'member') "
                      "OR r.project_id IS NOT NULL AND me.role IN ('owner', 'admin')) "
                      "GROUP BY me.org_id", (user_id,))
    return {r["org_id"]: r["n"] for r in rows}


def deciders(db, org_id, role, scope=False):
    """Who decides a request of someone with `role`: the Owner, and for a Member the Admins too; for a module's or a
    project's limit (`scope`), the Owner and the Admins."""
    wanted = ("owner", "admin") if role == "member" or scope else ("owner",)
    with as_everyone():
        return [r["user_id"] for r in db.all("SELECT user_id FROM organization_members WHERE org_id = ? AND role = ANY(?)",
                                             (org_id, list(wanted)))]


def decide(db, credits_api, org, actor, request_id, choice, amount=None, limit=None):
    """Decide a waiting request: "allow" (until the day or month ends), "for_good", or "decline"; `amount` (optional)
    in place of what was asked. Returns {"request": its row after, "user_id": the asker, "before", "after" (their
    limit), "until"}. Raises 409 when it was decided already (two at once: the second is refused)."""
    if choice not in CHOICES:
        raise HTTPException(400, "Choose allow, for_good or decline.")
    with as_everyone():
        found = db.one("SELECT user_id, period FROM limit_requests WHERE id = ? AND org_id = ?", (request_id, org["id"]))
    if found is None:
        raise HTTPException(404, NO_SUCH)
    asker = found["user_id"]
    if asker == actor["id"]:
        raise HTTPException(403, "Nobody decides their own request.")
    if found["period"] in SCOPES:
        return _decide_scope(db, credits_api, org, actor, request_id, choice, amount, limit)
    given = None if choice == "decline" else (_amount(amount) if amount not in (None, "") else None)
    now = credits_api_clock()
    with db.transaction(), as_everyone():
        # the members' rows first (in user order, as orgs._lock takes them), then the request's
        rows = db.all("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ANY(?) ORDER BY user_id FOR UPDATE",
                      (org["id"], sorted({asker, actor["id"]})))
        by = {r["user_id"]: r for r in rows}
        request = db.one("SELECT * FROM limit_requests WHERE id = ? FOR UPDATE", (request_id,))
        if request is None:   # gone since it was read (its organization or person deleted)
            raise HTTPException(404, NO_SUCH)
        if request["state"] != "waiting":
            raise HTTPException(409, DECIDED)
        if actor["id"] not in by:
            raise HTTPException(404, orgs.NO_SUCH)
        if asker not in by:
            raise HTTPException(409, "They are no longer in this organization.")
        member = by[asker]
        if not orgs.may_set_limit(by[actor["id"]]["role"], member["role"]):
            raise HTTPException(403, "Only the Owner decides an Admin's request." if member["role"] == "admin"
                                else "Ask the Owner or an Admin: they decide requests.")
        period = request["period"]
        before = after = until = None
        if choice != "decline":
            amount_ = given or int(request["amount"])
            org_row = db.one("SELECT * FROM organizations WHERE id = ?", (org["id"],))
            index = PERIODS.index(period)
            before = credits_api.limits_of(org_row, member, now)[index]
            base = credits_api.limits_of(org_row, member, now, raised=False)[index]
            if base is None:
                raise HTTPException(409, "They have no {} limit now: there is nothing to raise.".format(WORDS[period]))
            if choice == "allow":
                _, tomorrow, _, later = credits_api.periods(now)
                until = tomorrow if period == "day" else later
                running = member[period + "_raise_until"] and member[period + "_raise_until"] > now and member[period + "_raise"]
                raise_ = min(int(member[period + "_raise"] or 0) + amount_ if running else amount_, orgs.MOST_LIMIT)
                db.run("UPDATE organization_members SET {0}_raise = ?, {0}_raise_until = ? WHERE org_id = ? AND user_id = ?".format(period),
                       (raise_, until, org["id"], asker))
            else:
                db.run("UPDATE organization_members SET {0}_rule = 'own', {0}_limit = ? WHERE org_id = ? AND user_id = ?".format(period),
                       (min(base + amount_, orgs.MOST_LIMIT), org["id"], asker))
            changed = db.one("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], asker))
            after = credits_api.limits_of(org_row, changed, now)[index]
            given = amount_
        db.run("UPDATE limit_requests SET state = ?, decision = ?, granted = ?, decided_by = ?, decided = ?, updated = ? WHERE id = ?",
               ("declined" if choice == "decline" else "allowed", choice, given, actor["id"], time.time(), time.time(), request_id))
        row = db.one("SELECT * FROM limit_requests WHERE id = ?", (request_id,))
    return {"request": _shown(row), "user_id": asker, "role": member["role"], "period": period, "before": before,
            "after": after, "until": until}


def _decide_scope(db, credits_api, org, actor, request_id, choice, amount, limit):
    """Decide a request about a module's or project's credit limit: a new limit for it ("for_good": `limit`, or its
    limit now plus `amount` or what was asked) or "decline". Only the Owner and Admins; "allow" (for today) is not
    offered: this limit has no day."""
    from . import module_limits
    if choice == "allow":
        raise HTTPException(400, "A module's credit limit has no day: choose a new limit, or decline.")
    new = None
    if choice == "for_good" and limit not in (None, ""):
        new = orgs.limit_value(limit)
    given = None if choice == "decline" or amount in (None, "") else _amount(amount)
    with db.transaction(), as_everyone():
        request = db.one("SELECT * FROM limit_requests WHERE id = ?", (request_id,))
        if request is None:
            raise HTTPException(404, NO_SUCH)
        rows = db.all("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ANY(?) ORDER BY user_id FOR UPDATE",
                      (org["id"], sorted({request["user_id"], actor["id"]})))
        by = {r["user_id"]: r for r in rows}
        request = db.one("SELECT * FROM limit_requests WHERE id = ? FOR UPDATE", (request_id,))
        if request is None:
            raise HTTPException(404, NO_SUCH)
        if request["state"] != "waiting":
            raise HTTPException(409, DECIDED)
        if actor["id"] not in by:
            raise HTTPException(404, orgs.NO_SUCH)
        if by[actor["id"]]["role"] not in ("owner", "admin"):
            raise HTTPException(403, module_limits.ONLY_ADMINS)
        asker = request["user_id"]
        if asker not in by:
            raise HTTPException(409, "They are no longer in this organization.")
        column = "project_limit" if request["period"] == "project" else "credit_limit"
        place = db.one("SELECT * FROM projects WHERE id = ? FOR NO KEY UPDATE", (request["project_id"],))
        before = place[column]
        after = before
        if choice == "for_good":
            if new is None:
                new = min((before or 0) + (given or int(request["amount"])), orgs.MOST_LIMIT)
            after = new
            db.run("UPDATE projects SET {} = ? WHERE id = ?".format(column), (new, place["id"]))
        db.run("UPDATE limit_requests SET state = ?, decision = ?, granted = ?, decided_by = ?, decided = ?, updated = ? WHERE id = ?",
               ("declined" if choice == "decline" else "allowed", choice, None if choice == "decline" else after, actor["id"],
                time.time(), time.time(), request_id))
        row = db.one("SELECT * FROM limit_requests WHERE id = ?", (request_id,))
    top_id = place["parent_id"] or place["id"]
    name = place["name"] if request["period"] == "project" else module_limits.name_of(place)
    return {"request": _shown(row, db=db), "user_id": asker, "role": by[asker]["role"], "period": request["period"],
            "before": before, "after": after, "until": None, "top_id": top_id, "name": name, "project_id": place["id"]}


def withdraw(db, org_id, user_id):
    """Inside a removal's transaction (orgs._forget): the person's waiting requests there are closed."""
    db.run("UPDATE limit_requests SET state = 'withdrawn', updated = ? WHERE org_id = ? AND user_id = ? AND state = 'waiting'",
           (time.time(), org_id, user_id))


def credits_api_clock():
    """Now, as the limits count it (credits.clock: a test moves it past midnight or the 1st)."""
    from . import credits
    return credits.clock()
