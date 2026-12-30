"""Invites to the studio (migration 0036): a private link an admin makes on the Manage team page and sends by hand.

The studio sends no email, so an invite is a link, /join#<token>, that the admin copies and sends. The part after # never
reaches the server's or the tunnel's logs; the join page takes it out of the address bar and posts it. Only the token's
hash is kept, the link is shown once, and "New link" replaces the token (the old link ends).

An invite is tied to its email. Joining makes a Member (`user`) account with that email whatever the request says and
adds the person to its projects, in one transaction with the invite row locked: two clicks can't make two accounts. No
invite gives credits or a limit any more (Task 5: credits belong to organizations); one made earlier that carries
credits (invites.credits, daily_cap) still works, but adds none. Someone who already has an account signs in to it and
accepts: projects and roles. An email matching at an ordinary
sign-up never uses an invite: emails aren't verified, so only the private link counts.

Every check is made again at joining: the inviter must still be an enabled admin (else the invite is refused), and still
the owner or a manager of each project (else that project is skipped, and the person told); only an owner gives Manager.

An invite to an organization (`org_id`, `org_role`, migration 0039; roles of Task 32) is made by its Owner or a Studio
admin (as Manager, Creator or Viewer) or a Manager (as Creator or Viewer: orgs.RULES), from the organization's settings,
with an optional project of the organization. It never carries credits or a daily limit. At most one open invite per
email and organization (Studio invites keep their own one per email), and at most orgs.INVITES_PER_DAY new ones a day
per organization, counted in the database together with the people added straight by email (`add_person`). At joining
the inviter must still be in the organization (or a Studio admin) with a role that may invite to that role; a new
account is made only while sign-up is open (api/invites.py), is not counted in the day's sign-ups from its address, and
like every new account gets no credits.

Adding by email (`add_person`, Task 32): someone who already has an account is in the organization at once, with the
role given, checked again with the organization's row locked; a second press finds them in it already; a disabled
account is refused; an open invite of theirs to the organization closes. Someone with no account gets an invite link
instead (the route makes it). Nothing gives credits or limits.
"""

import secrets
import time

from fastapi import HTTPException

from . import orgs, sharing
from .db import as_everyone
from .security import token_hash

DAYS = 7
LIFETIME = DAYS * 86400
GONE = "This invite doesn't work any more. Ask for a new one."
MOST_AT_ONCE = 20
NEW_ACCOUNTS_PER_DAY = 50   # new accounts one organization's invites may make in a day (counted in the database)


def _new_token():
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def _check_projects(db, admin, projects):
    """[(project_id, role)] an admin may invite to: each a top-level project they own or manage, Manager only from its
    owner. Raises on the first that isn't."""
    found = []
    for entry in projects or []:
        try:
            project_id, role = int(entry.get("project_id")), str(entry.get("role") or "viewer")
        except (TypeError, ValueError, AttributeError):
            raise HTTPException(400, "Pick a project and a role.")
        if role not in sharing.ROLES:
            raise HTTPException(400, "Pick a role: viewer, creator or manager.")
        here = sharing.require_people(db, admin, project_id)
        if role == "manager" and here["role"] != "owner":
            raise HTTPException(403, "Only the project's owner can make someone a manager.")
        found.append((here["top_id"], role, here["org_id"]))
    return found


def _studio_places(db, admin, projects):
    """_check_projects for a Studio invite: older projects only. An organization's project is reached through an
    invite to its organization (its settings), never a Studio invite."""
    found = _check_projects(db, admin, projects)
    if any(org_id for _, _, org_id in found):
        raise HTTPException(400, "This project belongs to an organization: invite people to it from the organization's "
                                 "settings instead.")
    return [(project_id, role) for project_id, role, _ in found]


def create(db, admin, email, projects):
    """Make an invite for `email` (or renew the open one: a new token, 7 more days, these settings). Returns (token,
    invite id, renewed). The token is not kept: show its link once. It carries no credits and no limit."""
    credits, daily_cap = 0, None
    email = str(email or "").strip().lower()
    if not sharing_email(email):
        raise HTTPException(400, "{} is not an email address.".format(email or "That"))
    places = _studio_places(db, admin, projects)
    token, hashed = _new_token()
    now = time.time()
    with db.transaction(), as_everyone():
        open_one = db.one("SELECT id FROM invites WHERE email = ? AND org_id IS NULL AND used_at IS NULL AND revoked_at IS NULL FOR UPDATE",
                          (email,))
        if open_one:
            invite_id = open_one["id"]
            db.run("UPDATE invites SET token_hash = ?, credits = ?, daily_cap = ?, invited_by = ?, created = ?, expires = ? WHERE id = ?",
                   (hashed, credits, daily_cap, admin["id"], now, now + LIFETIME, invite_id))
            db.run("DELETE FROM invite_projects WHERE invite_id = ?", (invite_id,))
        else:
            invite_id = db.run("INSERT INTO invites (email, token_hash, credits, daily_cap, invited_by, created, expires) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?)", (email, hashed, credits, daily_cap, admin["id"], now, now + LIFETIME))
        for project_id, role in places:
            db.run("INSERT INTO invite_projects (invite_id, project_id, role) VALUES (?, ?, ?) "
                   "ON CONFLICT (invite_id, project_id) DO UPDATE SET role = EXCLUDED.role", (invite_id, project_id, role))
    return token, invite_id, bool(open_one)


def sharing_email(email):
    from .api.auth import EMAIL   # the same rule as signing up
    return bool(EMAIL.match(email)) and len(email) <= 254


def renew(db, invite_id, org_id=None):
    """A new link for an open invite (the old one ends), for 7 more days. Returns (token, email). `org_id`: an invite of
    that organization (None: a Studio invite); another's is not found."""
    token, hashed = _new_token()
    now = time.time()
    with as_everyone():
        row = db.one("UPDATE invites SET token_hash = ?, created = ?, expires = ? WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL "
                     "AND org_id IS NOT DISTINCT FROM ? RETURNING email", (hashed, now, now + LIFETIME, invite_id, org_id))
    if row is None:
        raise HTTPException(404, "This invite was used or revoked.")
    return token, row["email"]


def _org_invite(db, org, actor, invite_id):
    """An open invite of this organization that `actor` may change (renew or revoke): one to a role they may give
    themselves (orgs.may_invite). Inside the caller's transaction, with the organization's row and the invite locked."""
    if db.one("SELECT 1 FROM organizations WHERE id = ? AND deleted IS NULL FOR UPDATE", (org["id"],)) is None:
        raise HTTPException(404, orgs.NO_SUCH)
    mine = orgs.acting_role(db, org["id"], actor["id"])
    row = db.one("SELECT id, email, org_role FROM invites WHERE id = ? AND org_id = ? AND used_at IS NULL AND revoked_at IS NULL "
                 "FOR UPDATE", (invite_id, org["id"]))
    if row is None:
        raise HTTPException(404, "This invite was used or revoked.")
    if mine is None or not orgs.may_invite(mine, orgs.effective(row["org_role"])):
        raise HTTPException(403, "Only the Owner can change an invite as Manager.")
    return row


def renew_for_org(db, org, actor, invite_id):
    """A new link for an organization's open invite, by someone who may give its role; they become its inviter (the
    one checked again at joining). Returns (token, email)."""
    token, hashed = _new_token()
    now = time.time()
    with db.transaction(), as_everyone():
        row = _org_invite(db, org, actor, invite_id)
        db.run("UPDATE invites SET token_hash = ?, invited_by = ?, created = ?, expires = ? WHERE id = ?",
               (hashed, actor["id"], now, now + LIFETIME, row["id"]))
    return token, row["email"]


def revoke_for_org(db, org, actor, invite_id):
    """Revoke an organization's open invite, by someone who may give its role. Returns its email."""
    with db.transaction(), as_everyone():
        row = _org_invite(db, org, actor, invite_id)
        db.run("UPDATE invites SET revoked_at = ? WHERE id = ?", (time.time(), row["id"]))
    return row["email"]


def revoke(db, invite_id, org_id=None):
    with as_everyone():
        row = db.one("UPDATE invites SET revoked_at = ? WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL "
                     "AND org_id IS NOT DISTINCT FROM ? RETURNING email", (time.time(), invite_id, org_id))
    if row is None:
        raise HTTPException(404, "This invite was used or revoked already.")
    return row["email"]


def open_invites(db, org_id=None):
    """The invites not used nor revoked, newest first, each with its projects (name, role) and whether it expired: the
    Studio's (org_id None), or one organization's (with its role)."""
    with as_everyone():
        rows = db.all("SELECT i.id, i.email, i.credits, i.daily_cap, i.org_role, i.created, i.expires, u.name AS invited_by "
                      "FROM invites i LEFT JOIN users u ON u.id = i.invited_by WHERE i.used_at IS NULL AND i.revoked_at IS NULL "
                      "AND i.org_id IS NOT DISTINCT FROM ? ORDER BY i.created DESC", (org_id,))
        places = db.all("SELECT ip.invite_id, ip.project_id, ip.role, p.name FROM invite_projects ip JOIN projects p ON p.id = ip.project_id "
                        "WHERE p.deleted IS NULL AND ip.invite_id IN (SELECT id FROM invites WHERE used_at IS NULL AND revoked_at IS NULL "
                        "AND org_id IS NOT DISTINCT FROM ?)", (org_id,))
    now = time.time()
    for row in rows:
        row["projects"] = [{"id": p["project_id"], "name": p["name"], "role": p["role"]} for p in places if p["invite_id"] == row["id"]]
        row["expired"] = row["expires"] < now
        row.pop("credits", None)     # no invite gives credits or a limit any more: not shown as if it did
        row.pop("daily_cap", None)
        if org_id is None:
            row.pop("org_role", None)
    return rows


def create_for_org(db, org, inviter, email, role, project=None):
    """Invite `email` to the organization as `role` (and, optionally, to one of its projects as {"project_id",
    "role"}), or renew the open invite of that email there. Returns (token, invite id, renewed). The token is shown
    once. The inviter's role (orgs.may_invite) and the day's count are checked with the organization's row locked."""
    email = str(email or "").strip().lower()
    if not sharing_email(email):
        raise HTTPException(400, "{} is not an email address.".format(email or "That"))
    if role not in orgs.GIVEN:
        raise HTTPException(400, "Pick a role: manager, member (Creator) or viewer.")
    places = []
    if project:
        places = [(project_id, role_) for project_id, role_, org_id in _check_projects(db, inviter, [project])]
        top, _ = sharing.top_of(db, places[0][0])
        if not top or top.get("org_id") != org["id"]:
            raise HTTPException(400, "Pick a project of this organization.")
    token, hashed = _new_token()
    now = time.time()
    with db.transaction(), as_everyone():
        if db.one("SELECT 1 FROM organizations WHERE id = ? AND deleted IS NULL FOR UPDATE", (org["id"],)) is None:
            raise HTTPException(404, orgs.NO_SUCH)
        mine = orgs.acting_role(db, org["id"], inviter["id"])
        if mine is None or not orgs.may_invite(mine, role):
            raise HTTPException(403, "Only the Owner invites Managers." if role == "manager" and mine == "manager"
                                else "Ask the Owner or a Manager to invite people.")
        open_one = db.one("SELECT id, org_role FROM invites WHERE email = ? AND org_id = ? AND used_at IS NULL AND revoked_at IS NULL "
                          "FOR UPDATE", (email, org["id"]))
        if open_one and not orgs.may_invite(mine, orgs.effective(open_one["org_role"])):
            # an open invite to a role this person may not give (a Manager's invite by the Owner): theirs to leave be
            raise HTTPException(403, "{} has an open invite as {} from the Owner. Only the Owner can change it.".format(
                email, orgs.LABELS.get(orgs.effective(open_one["org_role"]), "Manager")))
        if open_one:
            invite_id = open_one["id"]
            db.run("UPDATE invites SET token_hash = ?, org_role = ?, invited_by = ?, created = ?, expires = ? WHERE id = ?",
                   (hashed, role, inviter["id"], now, now + LIFETIME, invite_id))
            db.run("DELETE FROM invite_projects WHERE invite_id = ?", (invite_id,))
        else:
            if _added_today(db, org["id"]) >= orgs.INVITES_PER_DAY:
                raise HTTPException(429, TOO_MANY)
            invite_id = db.run("INSERT INTO invites (email, token_hash, invited_by, created, expires, org_id, org_role) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?)", (email, hashed, inviter["id"], now, now + LIFETIME, org["id"], role))
        for project_id, project_role in places:
            db.run("INSERT INTO invite_projects (invite_id, project_id, role) VALUES (?, ?, ?)", (invite_id, project_id, project_role))
    return token, invite_id, bool(open_one)


TOO_MANY = ("This organization added or invited {} people in the last day, the most there may be. Try again "
            "tomorrow.".format(orgs.INVITES_PER_DAY))


ADDED = "Added someone to an organization"   # the audit line of each person added by email (api/orgs.py, api/library.py)


def _added_today(db, org_id, ref=None):
    """New invites of the organization in the last 24 hours, and people added to it straight by email: one count for
    both (orgs.INVITES_PER_DAY). The adds are counted from the audit log, which nothing removes, so removing someone
    and adding them again still counts each add."""
    since = time.time() - 86400
    if ref is None:
        ref = (db.one("SELECT ref FROM organizations WHERE id = ?", (org_id,)) or {}).get("ref", "")
    return db.one("SELECT (SELECT COUNT(*) FROM invites i WHERE i.org_id = ? AND i.created > ?) + "
                  "(SELECT COUNT(*) FROM audit_log a WHERE a.action = ? AND a.detail LIKE ? AND a.created > ?) AS n",
                  (org_id, since, ADDED, "{} %".format(ref), since))["n"]


def add_person(db, org, actor, email, role):
    """Add the account with this email to the organization as `role` at once (Task 32). Returns {"email", "result":
    "added" | "already" | "no_account" | "problem", ...}: "added" with "user_id", "name", "role"; "already" with their
    role (it does not change here); "no_account" (the caller makes an invite link); "problem" with its words. Checked
    with the organization's row locked: the actor's role may give `role` (orgs.RULES), the day's count shared with
    invites; a disabled account is refused; a second press finds them in it already; their open invite here closes."""
    email = str(email or "").strip().lower()
    if not sharing_email(email):
        return {"email": email, "result": "problem", "problem": "{} is not an email address.".format(email or "That")}
    if role not in orgs.GIVEN:
        return {"email": email, "result": "problem", "problem": "Pick a role: Manager, Creator or Viewer."}
    with db.transaction(), as_everyone():
        orgs._lock(db, org["id"])
        mine = orgs._actor_role(db, org["id"], actor["id"])
        if not orgs.may_invite(mine, role):
            return {"email": email, "result": "problem", "problem": "As {} you can't add someone as {}.".format(
                "a Manager" if mine == "manager" else orgs.LABELS.get(mine, mine), orgs.LABELS[role])}
        person = db.one("SELECT id, name, email, disabled FROM users WHERE LOWER(email) = ?", (email,))
        if person is None:
            return {"email": email, "result": "no_account"}
        if person["disabled"]:
            return {"email": email, "result": "problem", "problem": "This account is turned off: it can't be added."}
        there = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], person["id"]))
        if there is not None:
            return {"email": email, "result": "already", "user_id": person["id"], "name": person["name"],
                    "role": orgs.effective(there["role"])}
        if _added_today(db, org["id"], org.get("ref")) >= orgs.INVITES_PER_DAY:
            return {"email": email, "result": "problem", "problem": TOO_MANY}
        made = db.change("INSERT INTO organization_members (org_id, user_id, role, added_by, joined) VALUES (?, ?, ?, ?, ?) "
                         "ON CONFLICT (org_id, user_id) DO NOTHING", (org["id"], person["id"], role, actor["id"], time.time()))
        if not made:
            return {"email": email, "result": "already", "user_id": person["id"], "name": person["name"], "role": role}
        closed = db.change("UPDATE invites SET revoked_at = ? WHERE org_id = ? AND email = ? AND used_at IS NULL AND revoked_at IS NULL",
                           (time.time(), org["id"], email))
    return {"email": email, "result": "added", "user_id": person["id"], "name": person["name"], "role": role,
            "invite_closed": bool(closed)}


def _usable(db, token, lock=False):
    """The invite a token opens (row locked with `lock`), or raises GONE: used, expired, revoked and wrong alike."""
    if not token or len(token) > 200:
        raise HTTPException(404, GONE)
    row = db.one("SELECT * FROM invites WHERE token_hash = ?" + (" FOR UPDATE" if lock else ""), (token_hash(token),))
    if row is None or row["used_at"] or row["revoked_at"] or row["expires"] < time.time():
        raise HTTPException(404, GONE)
    return row


def _inviter(db, row):
    """Who made it, if they may still invite: for a Studio invite an enabled admin; for an organization's, an enabled
    account still in the organization (not deleted) with a role that may invite to the invite's role."""
    found = db.one("SELECT id, name, email, role, disabled FROM users WHERE id = ?", (row["invited_by"],)) if row["invited_by"] else None
    if not found or found["disabled"]:
        return None
    if row.get("org_id"):
        return found if orgs.may_invite(orgs.acting_role(db, row["org_id"], found["id"]), orgs.effective(row["org_role"])) else None
    return found if found["role"] == "admin" else None


def _org_of(db, row):
    return orgs.by_id(db, row["org_id"]) if row.get("org_id") else None


def _join_org(db, row, inviter, person):
    """Put the invited person in the invite's organization with its role. Someone already in it keeps the role they
    have (an invite never lowers, nor raises, a member)."""
    if not row.get("org_id"):
        return
    db.run("INSERT INTO organization_members (org_id, user_id, role, added_by, joined) VALUES (?, ?, ?, ?, ?) "
           "ON CONFLICT (org_id, user_id) DO NOTHING", (row["org_id"], person["id"], row["org_role"], inviter["id"], time.time()))


def look(db, token):
    """What the join page shows for a token: the email, whether it has an account, who invited and to which projects."""
    with as_everyone():
        row = _usable(db, token)
        inviter = _inviter(db, row)
        if inviter is None:
            raise HTTPException(404, GONE)
        places = db.all("SELECT p.name, ip.role FROM invite_projects ip JOIN projects p ON p.id = ip.project_id WHERE ip.invite_id = ? "
                        "AND p.deleted IS NULL",
                        (row["id"],))
        has_account = db.one("SELECT 1 FROM users WHERE email = ?", (row["email"],)) is not None
        org = _org_of(db, row)
    found = {"email": row["email"], "has_account": has_account, "invited_by": inviter["name"],
             "projects": [{"name": p["name"], "role": p["role"]} for p in places], "expires": row["expires"]}
    if row.get("org_id"):
        if org is None:
            raise HTTPException(404, GONE)
        found["organization"] = {"name": org["name"], "role": row["org_role"]}
    return found


def _add_to_projects(db, row, inviter, person):
    """Add `person` to the invite's projects that the inviter still owns or manages. Returns (added, skipped names)."""
    added, skipped = [], []
    for place in db.all("SELECT ip.project_id, ip.role, p.name FROM invite_projects ip JOIN projects p ON p.id = ip.project_id "
                        "WHERE ip.invite_id = ?", (row["id"],)):
        try:
            here = sharing.require_people(db, inviter, place["project_id"])
        except HTTPException:
            skipped.append(place["name"])
            continue
        if place["role"] == "manager" and here["role"] != "owner":
            skipped.append(place["name"])
            continue
        if person["id"] == here["owner_id"]:
            continue
        done, problems = sharing.add(db, here, inviter, [{"email": person["email"], "role": place["role"]}])
        if problems:
            skipped.append(place["name"])
        else:
            added.append({"project_id": here["top_id"], "name": place["name"], "role": place["role"]})
            from . import invite_asks   # a request to invite them there (Task 33) is answered now they joined
            invite_asks.close(db, here["top_id"], person["email"], inviter)
    return added, skipped


def join(db, credits_api, token, name, password_hash, signup_open=True):
    """Make the invited person's account (a Member, with the invite's email) and use the invite. One transaction with the
    invite row locked. Returns (the new user's id, added projects, skipped project names). An organization's invite
    makes an account only while sign-up is open (`signup_open`), and never gives credits."""
    with db.transaction(), as_everyone():
        row = _usable(db, token, lock=True)
        inviter = _inviter(db, row)
        if inviter is None or (row.get("org_id") and _org_of(db, row) is None):
            raise HTTPException(404, GONE)
        if row.get("org_id") and not signup_open:
            raise HTTPException(403, "New accounts can't be made here right now. Ask the person who invited you, or sign in "
                                     "to an account you have with this email.")
        if row.get("org_id"):   # at most NEW_ACCOUNTS_PER_DAY new accounts a day from one organization's invites
            db.one("SELECT id FROM organizations WHERE id = ? FOR UPDATE", (row["org_id"],))
            since = time.time() - 86400
            made = db.one("SELECT COUNT(*) AS n FROM invites i JOIN users u ON u.id = i.used_by WHERE i.org_id = ? "
                          "AND i.used_at > ? AND u.created >= i.created", (row["org_id"], since))["n"]
            if made >= NEW_ACCOUNTS_PER_DAY:
                raise HTTPException(429, "This organization's invites made {} new accounts today, the most there may be. Try "
                                         "again tomorrow.".format(NEW_ACCOUNTS_PER_DAY))
        if db.one("SELECT 1 FROM users WHERE email = ?", (row["email"],)):
            raise HTTPException(409, "There is already an account with this email. Sign in to it to accept the invite.")
        # no credits and no limit, whatever an earlier invite carries (Task 5)
        user_id = db.run("INSERT INTO users (email, name, password_hash, role, created) VALUES (?, ?, ?, 'user', ?)",
                         (row["email"], name or row["email"].split("@")[0], password_hash, time.time()))
        person = {"id": user_id, "email": row["email"]}
        _join_org(db, row, inviter, person)
        added, skipped = _add_to_projects(db, row, inviter, person)
        db.run("UPDATE invites SET used_at = ?, used_by = ? WHERE id = ?", (time.time(), user_id, row["id"]))
    return user_id, added, skipped, row


def accept(db, token, user):
    """An existing account accepts: the invite's projects and roles, never credits nor a new limit. The account must be
    the invite's email."""
    with db.transaction(), as_everyone():
        row = _usable(db, token, lock=True)
        inviter = _inviter(db, row)
        if inviter is None:
            raise HTTPException(404, GONE)
        if row.get("org_id") and _org_of(db, row) is None:
            raise HTTPException(404, GONE)
        if user["email"].lower() != row["email"]:
            raise HTTPException(409, "This invite is for {}. You're signed in as {}.".format(row["email"], user["email"]))
        _join_org(db, row, inviter, user)
        added, skipped = _add_to_projects(db, row, inviter, user)
        db.run("UPDATE invites SET used_at = ?, used_by = ? WHERE id = ?", (time.time(), user["id"], row["id"]))
    return added, skipped, row
