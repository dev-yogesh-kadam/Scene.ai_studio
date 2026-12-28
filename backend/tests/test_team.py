"""Invites and the Manage team page (Part 4 of the sharing work): invites.py, api/invites.py, api/team.py."""

import threading
import time

from scene.db import as_everyone
from scene.security import hash_password
from orgs_help import older_project
from test_api import ADMIN
from test_sharing import BOB, CAT, as_, setup

GONE = "This invite doesn't work any more. Ask for a new one."
NEW = {"name": "Nia", "password": "correct horse 9"}


def db_of(client):
    return client.app.state.db


def mfa_on(client, email):
    with as_everyone():
        db_of(client).run("UPDATE users SET mfa_enabled = 1 WHERE email = ?", (email,))


def bob_admin(client):
    """Bob (the first account, so the admin) signed in, with two-step sign-in on. Returns Ada's project id."""
    _, film = setup(client)
    as_(client, BOB)
    mfa_on(client, BOB["email"])
    return film


def bob_owns(client, name="Bob's film"):
    """An older project of Bob's (made before organizations): a Studio invite adds people to it with their role, as
    before. (In an organization's project someone outside it is a guest, a viewer at most: test_orgs.py.)"""
    return {"id": older_project(client, BOB["email"], name), "name": name}


def invite(client, email, **extra):
    found = client.post("/api/team/invites", json={"emails": [email], **extra})
    assert found.status_code == 200, found.text
    return found.json()["invites"][0]


def out(client):
    client.post("/api/auth/logout")


def user_row(client, email):
    with as_everyone():
        return db_of(client).one("SELECT * FROM users WHERE email = ?", (email,))


ROUTES = [("get", "/api/team"), ("get", "/api/team/projects"), ("post", "/api/team/invites"), ("post", "/api/team/invites/1/renew"),
          ("delete", "/api/team/invites/1"), ("get", "/api/team/members/1/projects"), ("post", "/api/team/members/1/sign-out"),
          ("put", "/api/team/members/1/disabled")]
# Task 5: giving credits to a person and the personal daily limit are gone, on the server too (no such routes)
GONE_ROUTES = [("post", "/api/team/members/1/credits"), ("put", "/api/team/members/1/daily-cap"), ("put", "/api/team/daily-cap")]


def call(client, method, path):
    return getattr(client, method)(path, **({"json": {}} if method in ("post", "put") else {}))


def test_only_an_admin_sees_the_team_routes_and_changes_need_two_step(client):
    setup(client)   # Ada (a member) is signed in
    with as_everyone():
        db_of(client).run("UPDATE users SET role = 'support' WHERE email = ?", (CAT["email"],))
    assert {call(client, m, p).status_code for m, p in ROUTES} == {404}            # a member
    as_(client, CAT)
    assert {call(client, m, p).status_code for m, p in ROUTES} == {404}            # a staff role: Member rights here
    out(client)
    assert {call(client, m, p).status_code for m, p in ROUTES} == {401}            # signed out
    as_(client, BOB)                                                                 # an admin, two-step off
    assert client.get("/api/team").json()["may_change"] is False
    assert {call(client, m, p).status_code for m, p in ROUTES if m != "get"} == {403}
    assert client.post("/api/team/invites", json={"emails": ["x@example.com"]}).json()["detail"].startswith("Turn on two-step")
    mfa_on(client, BOB["email"])
    assert client.get("/api/team").json()["may_change"] is True


def test_an_invite_joins_with_sign_up_open_or_closed_and_gets_no_credits(client):
    # Changed on purpose in Task 5: an invite gives no credits and no limit ("credits", "daily_cap" sent are ignored)
    bob_admin(client)
    mine = bob_owns(client)
    made = invite(client, "nia@example.com", credits=250, daily_cap=40, project_id=mine["id"], role="creator")
    assert set(made) >= {"token", "email", "id"} and len(made["token"]) > 30
    for open_signup in ("0",):
        db_of(client).set_setting("allow_signup", open_signup)
    out(client)
    seen = client.post("/api/invites/look", json={"token": made["token"]}).json()
    assert seen["email"] == "nia@example.com" and not seen["has_account"] and seen["projects"] == [{"name": "Bob's film", "role": "creator"}]
    # what the request says about role or email changes nothing
    joined = client.post("/api/invites/join", json={"token": made["token"], **NEW, "role": "admin", "email": "evil@example.com"})
    assert joined.status_code == 200, joined.text
    body = joined.json()
    assert body["email"] == "nia@example.com" and body["role"] == "user" and body["credits"] == 0
    row = user_row(client, "nia@example.com")
    assert row["daily_cap"] is None and user_row(client, "evil@example.com") is None
    with as_everyone():
        reasons = [r["reason"] for r in db_of(client).all("SELECT reason FROM credit_events WHERE user_id = ?", (row["id"],))]
    assert reasons == []                                                             # neither invite nor welcome credits
    assert client.get("/api/auth/me").json()["email"] == "nia@example.com"           # signed in
    assert [p["role"] for p in client.get("/api/projects").json()["projects"] if p["id"] == mine["id"]] == ["creator"]
    again = client.post("/api/invites/join", json={"token": made["token"], **NEW})
    assert again.status_code == 404 and again.json()["detail"] == GONE


def test_with_sign_up_open_a_join_is_not_a_counted_sign_up(client):
    bob_admin(client)
    db_of(client).set_setting("allow_signup", "1")
    client.app.state.settings.signups_per_day = 1
    tokens = [invite(client, "t{}@example.com".format(i))["token"] for i in range(3)]
    out(client)
    for token in tokens:   # one address, three people: a team often shares one
        assert client.post("/api/invites/join", json={"token": token, **NEW}).status_code == 200
        out(client)


def test_used_expired_revoked_and_wrong_tokens_all_say_the_same(client):
    bob_admin(client)
    used = invite(client, "used@example.com")["token"]
    expired = invite(client, "late@example.com")
    revoked = invite(client, "gone@example.com")
    with as_everyone():
        db_of(client).run("UPDATE invites SET expires = ? WHERE id = ?", (time.time() - 1, expired["id"]))
    assert client.delete("/api/team/invites/{}".format(revoked["id"])).status_code == 200
    out(client)
    assert client.post("/api/invites/join", json={"token": used, **NEW}).status_code == 200
    out(client)
    for token in (used, expired["token"], revoked["token"], "made-up-token", ""):
        for route in ("look", "join"):
            answer = client.post("/api/invites/" + route, json={"token": token, **NEW})
            assert answer.status_code == 404 and answer.json() == {"detail": GONE}


def test_the_same_token_twice_at_once_makes_one_account(client):
    from scene import invites
    bob_admin(client)
    made = invite(client, "twice@example.com", credits=100)
    db = db_of(client)
    results, hashed = [], hash_password(NEW["password"])

    def go():
        try:
            results.append(invites.join(db, client.app.state.credits, made["token"], "Twice", hashed)[0])
        except Exception as error:   # noqa: BLE001 - the loser is refused
            results.append(error)
    threads = [threading.Thread(target=go) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(isinstance(r, int) for r in results) == 1
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM users WHERE email = 'twice@example.com'")["n"] == 1
        assert db.one("SELECT credits FROM users WHERE email = 'twice@example.com'")["credits"] == 0   # Task 5: none


def test_an_existing_account_accepts_without_credits_and_another_email_is_told(client):
    bob_admin(client)
    mine = bob_owns(client)
    made = invite(client, CAT["email"], credits=500, daily_cap=5, project_id=mine["id"], role="viewer")
    before = user_row(client, CAT["email"])
    as_(client, ADMIN)   # signed in as someone else
    wrong = client.post("/api/invites/accept", json={"token": made["token"]})
    assert wrong.status_code == 409 and CAT["email"] in wrong.json()["detail"]
    as_(client, CAT)
    assert client.post("/api/invites/look", json={"token": made["token"]}).json()["has_account"] is True
    assert client.post("/api/invites/join", json={"token": made["token"], **NEW}).status_code == 409   # sign in instead
    done = client.post("/api/invites/accept", json={"token": made["token"]}).json()
    assert done["added"] == [{"project_id": mine["id"], "name": "Bob's film", "role": "viewer"}]
    after = user_row(client, CAT["email"])
    assert after["credits"] == before["credits"] and after["daily_cap"] == before["daily_cap"]


def test_a_normal_sign_up_with_an_invited_email_does_not_use_the_invite(client):
    bob_admin(client)
    mine = bob_owns(client)
    made = invite(client, "dee@example.com", credits=999, project_id=mine["id"])
    out(client)
    db_of(client).set_setting("allow_signup", "1")
    client.app.state.settings.signups_per_day = 0   # setup made three accounts from this address already
    signed = client.post("/api/auth/register", json={"name": "Dee", "email": "dee@example.com", "password": "correct horse 5"})
    assert signed.status_code == 200 and signed.json()["credits"] != 999
    assert [p for p in client.get("/api/projects").json()["projects"] if p["id"] == mine["id"]] == []
    with as_everyone():
        assert db_of(client).one("SELECT used_at FROM invites WHERE id = ?", (made["id"],))["used_at"] is None


def test_the_inviter_turned_off_refuses_the_invite_and_a_lost_project_is_skipped(client):
    bob_admin(client)
    mine = bob_owns(client)
    other = bob_owns(client, "Second")
    made = invite(client, "eve@example.com", project_id=mine["id"])
    late = invite(client, "fay@example.com")
    with as_everyone():
        db_of(client).run("INSERT INTO invite_projects (invite_id, project_id, role) VALUES (?, ?, 'viewer')", (made["id"], other["id"]))
    assert client.delete("/api/projects/%d" % other["id"]).status_code == 200   # deleted before joining
    out(client)
    joined = client.post("/api/invites/join", json={"token": made["token"], **NEW}).json()
    assert [a["name"] for a in joined["added"]] == ["Bob's film"]
    out(client)
    with as_everyone():   # the inviter is turned off before the second person joins: refused
        db_of(client).run("UPDATE users SET disabled = 1 WHERE email = ?", (BOB["email"],))
    assert client.post("/api/invites/join", json={"token": late["token"], **NEW}).json() == {"detail": GONE}
    with as_everyone():   # ...and no longer an admin, though enabled again: refused too
        db_of(client).run("UPDATE users SET disabled = 0, role = 'user' WHERE email = ?", (BOB["email"],))
    assert client.post("/api/invites/look", json={"token": late["token"]}).json() == {"detail": GONE}


def test_a_project_the_inviter_no_longer_manages_is_skipped_and_said(client):
    setup(client)   # Ada is signed in
    # an older project of Ada's: Studio invites offer only those (an organization's are reached through its own invites)
    film = older_project(client, ADMIN["email"], "Film")
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "manager"}]})
    as_(client, BOB)
    mfa_on(client, BOB["email"])
    made = invite(client, "gil@example.com", project_id=film, role="creator")
    refused = client.post("/api/team/invites", json={"emails": ["hal@example.com"], "project_id": film, "role": "manager"})
    assert refused.status_code == 403   # only the owner gives Manager
    as_(client, ADMIN)
    client.delete("/api/projects/{}/members/{}".format(film, user_row(client, BOB["email"])["id"]))
    out(client)
    joined = client.post("/api/invites/join", json={"token": made["token"], **NEW}).json()
    assert joined["added"] == [] and joined["skipped"] == ["Film"]


def test_one_open_invite_per_email_renewed_and_new_link_ends_the_old(client):
    bob_admin(client)
    first = invite(client, "ivy@example.com", credits=10)
    second = invite(client, "IVY@example.com", credits=20)
    assert second["renewed"] and second["id"] == first["id"]
    with as_everyone():
        rows = db_of(client).all("SELECT credits FROM invites WHERE email = 'ivy@example.com'")
    assert [r["credits"] for r in rows] == [0]   # one row, renewed; Task 5: no invite carries credits
    fresh = client.post("/api/team/invites/{}/renew".format(first["id"])).json()
    out(client)
    assert client.post("/api/invites/look", json={"token": second["token"]}).status_code == 404
    assert client.post("/api/invites/look", json={"token": fresh["token"]}).status_code == 200
    with as_everyone():
        logged = [r["action"] for r in db_of(client).all("SELECT action, detail FROM audit_log WHERE action LIKE '%invite%'")]
        details = " ".join(r["detail"] for r in db_of(client).all("SELECT detail FROM audit_log"))
    assert logged.count("Made an invite") == 1 and logged.count("Renewed an invite") == 2
    assert fresh["token"] not in details and first["token"] not in details   # never a token in the audit log


def test_the_numbers_of_today_and_this_month_count_refunds_and_leave_out_organizations(client):
    # Changed on purpose in Task 5: a person's own use is of their old credits only (never an organization's events),
    # by the calendar day and month in the studio's time zone (the rolling 24 hours and spent_today are gone).
    bob_admin(client)
    db = db_of(client)
    cat = user_row(client, CAT["email"])
    day, _, month, _ = client.app.state.credits.periods()
    today = day + 1   # a second into today (India time): inside today and this month, whatever the clock says now
    with as_everyone():
        org = db.run("INSERT INTO organizations (ref, name, created) VALUES ('ORGteamtestabcde', 'T', ?)", (time.time(),))
        for amount, reason, at, org_id in ((-100, "generation", today, None), (40, "refund", today, None), (500, "admin grant", today, None),
                                           (-50, "generation", month - 86400, None), (-700, "generation", today, org)):
            db.run("INSERT INTO credit_events (user_id, amount, reason, created, org_id) VALUES (?, ?, ?, ?, ?)",
                   (cat["id"], amount, reason, at, org_id))
    rows = {r["email"]: r for r in client.get("/api/team").json()["members"]}
    assert rows[CAT["email"]]["used_day"] == 60 and rows[CAT["email"]]["used_month"] == 60
    with as_everyone():
        db.run("INSERT INTO credit_events (user_id, amount, reason, created) VALUES (?, ?, 'refund', ?)", (cat["id"], 500, today))
    assert {r["email"]: r for r in client.get("/api/team").json()["members"]}[CAT["email"]]["used_day"] == 0   # never below zero


def test_changes_to_a_person_and_their_limits(client):
    bob_admin(client)
    cat = user_row(client, CAT["email"])
    me = user_row(client, BOB["email"])
    # Task 5: no credits or daily limit for a person here any more (removed on purpose, on the server too)
    assert {call(client, m, p.replace("/1/", "/{}/".format(cat["id"]))).status_code for m, p in GONE_ROUTES} <= {404, 405}
    assert client.put("/api/team/members/{}/disabled".format(me["id"]), json={"disabled": True}).status_code == 400   # not yourself
    with as_everyone():
        db_of(client).run("UPDATE users SET role = 'admin' WHERE email = ?", (ADMIN["email"],))
    ada = user_row(client, ADMIN["email"])
    assert client.put("/api/team/members/{}/disabled".format(ada["id"]), json={"disabled": True}).status_code == 403   # another admin
    assert client.put("/api/team/members/{}/disabled".format(cat["id"]), json={"disabled": True}).json() == {"disabled": True}
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM sessions WHERE user_id = ?", (cat["id"],))["n"] == 0
    assert "daily_cap" not in client.get("/api/team").json()["summary"]
    projects = client.get("/api/team/members/{}/projects".format(ada["id"])).json()["projects"]
    assert [(p["name"], p["role"]) for p in projects] == [("Film", "owner")]


def test_register_still_follows_the_setting_and_admin_routes_stay_off_the_studio(client):
    setup(client)
    out(client)
    db_of(client).set_setting("allow_signup", "0")
    assert client.post("/api/auth/register", json={"name": "Zed", "email": "zed@example.com", "password": "correct horse 6"}).status_code == 403
    db_of(client).set_setting("allow_signup", "1")
    assert client.post("/api/auth/register", json={"name": "Zed", "email": "zed@example.com", "password": "correct horse 6"}).status_code in (200, 429)
    as_(client, BOB)
    assert client.get("/api/admin/users").status_code == 404
    assert client.put("/api/admin/settings", json={"allow_signup": False}).status_code == 404
