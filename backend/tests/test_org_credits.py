"""Shared credits and limits (Task 5: 2-video-links-and-organizations.md Part 3, 8-organization-credits-only.md section 2):
one balance per organization, limits per person inside it, one charging path with an explicit payer, refunds to the
payer of the charge on the day of the charge, the lock on paid APIs, no welcome or personal credits, closing old
credits, the console's organizations, and the migration."""

import importlib.util
import json
import random
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest
from fastapi import HTTPException

from orgs_help import older_project, org_balance, put_in_org, user_id
from scene import claude, credits as credits_module, orgs as orgs_module, payer as payer_lock, personal_credits, schema, units
from scene.credits import CLOSED, OverCap, NoCredits, Payer
from scene.db import as_everyone
from test_api import ADMIN, after, console, post_job, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_plans import studio  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, as_

DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}
EVE = {"name": "Eve", "email": "eve@example.com", "password": "correct horse 5"}
ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.unfunded   # organizations start at 0, as on a real studio: the tests add what they need


def db_of(client):
    return client.app.state.db


def org_row(client, ref):
    with as_everyone():
        return db_of(client).one("SELECT * FROM organizations WHERE ref = ?", (ref,))


def grant(client, ref, amount):
    """A Studio admin adds credits to an organization (the one way credits are given)."""
    db = db_of(client)
    admin = user_id(client, ADMIN["email"])
    return client.app.state.credits.grant(org_row(client, ref)["id"], amount, admin, "tests")[1]


def team(client, admin=True):
    """Ada (the first account: a Studio admin) owns North Films, Bob is its Manager (stored 'admin', read as a Manager
    since Task 32) and Cat a Creator; Eve owns South Studio; Dan is in none. Ada's project "Film" is in North, opened to
    it as creator. North has 0 credits. `admin=False`: Ada is an ordinary account (a Studio admin passes every limit of
    a person, project or module since Task 32: tests of those limits on the Owner use this). Returns (north, south,
    film)."""
    client.app.state.settings.signups_per_day = 0
    for who in (ADMIN, BOB, CAT, DAN, EVE):
        register(client, **who, org=False)
    as_(client, EVE)
    south = client.post("/api/orgs", json={"name": "South Studio"}).json()["ref"]
    as_(client, ADMIN)
    north = client.post("/api/orgs", json={"name": "North Films"}).json()["ref"]
    put_in_org(client, north, BOB, role="admin")
    put_in_org(client, north, CAT, role="member")
    film = client.post("/api/projects", json={"name": "Film", "org": north}).json()["id"]
    with as_everyone():   # Cat may make things in Film (a creator there)
        db_of(client).run("UPDATE projects SET org_open = 'creator' WHERE id = ?", (film,))
        if not admin:
            db_of(client).run("UPDATE users SET role = 'user' WHERE email = ?", (ADMIN["email"],))
    return north, south, film


def payer(client, ref, who, project=None):
    return Payer(org_row(client, ref)["id"], user_id(client, who["email"]), project, ref)


def set_limits(client, ref, **values):
    with as_everyone():
        for k, v in values.items():
            db_of(client).run("UPDATE organizations SET {} = ? WHERE ref = ?".format(k), (v, ref))


def own_limit(client, ref, who, period, rule, limit=None):
    with as_everyone():
        db_of(client).run("UPDATE organization_members SET {0}_rule = ?, {0}_limit = ? WHERE org_id = ? AND user_id = ?".format(period),
                          (rule, limit, org_row(client, ref)["id"], user_id(client, who["email"])))


def events_sum(client, **where):
    keys = " AND ".join("{} = ?".format(k) if v is not None else "{} IS NULL".format(k) for k, v in where.items())
    with as_everyone():
        return db_of(client).one("SELECT COALESCE(SUM(amount), 0) AS n FROM credit_events WHERE " + keys,
                                 tuple(v for v in where.values() if v is not None))["n"]


def money_check(client):
    """Every organization's balance is the sum of its events; every person's own credits the sum of their events of
    no organization; and each organization's use, summed by module (project_id), is the use summed whole (Task 14)."""
    db = db_of(client)
    with as_everyone():
        for org in db.all("SELECT id, credits FROM organizations"):
            assert org["credits"] == events_sum(client, org_id=org["id"]), org
            modules = db.one("SELECT COALESCE(SUM(per.n), 0) AS n FROM (SELECT SUM(amount) AS n FROM credit_events WHERE org_id = ? "
                             "AND reason IN ('generation', 'agent', 'refund') GROUP BY project_id) per", (org["id"],))["n"]
            whole = db.one("SELECT COALESCE(SUM(amount), 0) AS n FROM credit_events WHERE org_id = ? AND reason IN ('generation', 'agent', 'refund')",
                           (org["id"],))["n"]
            assert modules == whole
            # Task 14: each event names the project its module was in (top_id; kept after the module is deleted), and the
            # use of every module plus the project's own canvas is the project's use
            assert db.one("SELECT COUNT(*) AS n FROM credit_events e JOIN projects p ON p.id = e.project_id WHERE e.org_id = ? "
                          "AND e.top_id IS DISTINCT FROM COALESCE(p.parent_id, p.id)", (org["id"],))["n"] == 0
            for top in db.all("SELECT DISTINCT top_id FROM credit_events WHERE org_id = ? AND top_id IS NOT NULL", (org["id"],)):
                # module_used over the project's modules and its own canvas (by the projects table), plus what modules
                # deleted since used, equals project_used (by top_id): an event filed under the wrong project breaks it
                places = [r["id"] for r in db.all("SELECT id FROM projects WHERE id = ? OR parent_id = ?", (top["top_id"], top["top_id"]))]
                gone = db.one("SELECT COALESCE(-SUM(amount), 0) AS n FROM credit_events e WHERE org_id = ? AND top_id = ? "
                              "AND reason IN ('generation', 'agent', 'refund') AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.id = e.project_id)",
                              (org["id"], top["top_id"]))["n"]
                spent = lambda where, args: db.one("SELECT COALESCE(-SUM(amount), 0) AS n FROM credit_events WHERE org_id = ? AND "   # noqa: E731
                                                   + where + " AND reason IN ('generation', 'agent', 'refund')", (org["id"], *args))["n"]
                assert sum(spent("project_id = ?", (p,)) for p in places) + gone == spent("top_id = ?", (top["top_id"],))
                assert db.one("SELECT COUNT(*) AS n FROM credit_events WHERE org_id = ? AND top_id = ? AND project_id IS NULL",
                              (org["id"], top["top_id"]))["n"] == 0
        for person in db.all("SELECT id, credits FROM users"):
            assert person["credits"] == events_sum(client, user_id=person["id"], org_id=None), person


# ---------------------------------------------------------------- the rules: every limit at its edge, the balance


def test_each_limit_stops_at_its_exact_edge_and_the_balance_too(client):
    north, _, film = team(client)
    credits = client.app.state.credits
    grant(client, north, 1000)
    cat = payer(client, north, CAT, film)
    set_limits(client, north, member_day=100, member_month=150)
    assert credits.charge(cat, 100, "generation")                         # the whole day: allowed
    with pytest.raises(OverCap) as day:
        credits.charge(cat, 1, "generation")                              # one more: not
    assert day.value.detail == "You have 0 credits left today in North Films. This needs 0.1."   # Task 8: the words say credits (10 stored units each)
    set_limits(client, north, member_day=None)                            # no daily limit: the month holds
    assert credits.charge(cat, 50, "generation")
    with pytest.raises(OverCap) as month:
        credits.charge(cat, 1, "generation")
    assert month.value.detail.startswith("You've reached your monthly limit in North Films. It starts again on 1 ")
    own_limit(client, north, CAT, "month", "none")                         # her own: no limit
    assert credits.charge(cat, 10, "generation")
    own_limit(client, north, CAT, "day", "own", 0)                         # 0 is a real limit
    with pytest.raises(OverCap):
        credits.charge(cat, 1, "generation")
    own_limit(client, north, CAT, "day", "role")
    # the balance: exactly what is left passes, one more does not; a member is told to ask the owner
    left = org_balance(client, north)
    assert left == 1000 - 160
    with pytest.raises(NoCredits) as empty:
        credits.charge(cat, left + 1, "generation")
    assert empty.value.detail == "North Films has {} credits left. This needs {}. Ask its owner.".format(
        units.shown(left), units.shown(left + 1))   # Task 8: in credits
    assert credits.charge(cat, left, "generation") and org_balance(client, north) == 0
    with pytest.raises(NoCredits) as owner:
        credits.charge(payer(client, north, ADMIN, film), 1, "generation")
    assert owner.value.detail.endswith("Ask the Studio admin to add credits.")
    money_check(client)


def test_the_owner_has_no_limit_and_an_admin_follows_the_admins_limit(client):
    north, _, film = team(client)
    credits = client.app.state.credits
    grant(client, north, 1000)
    set_limits(client, north, member_day=0, member_month=0, admin_day=30, admin_month=None)
    assert credits.charge(payer(client, north, ADMIN, film), 500, "generation")   # the Owner: none
    own_limit(client, north, ADMIN, "day", "own", 0)                               # even one set on the row is not read
    assert credits.charge(payer(client, north, ADMIN, film), 10, "generation")
    bob = payer(client, north, BOB, film)
    assert credits.charge(bob, 30, "generation")
    with pytest.raises(OverCap):
        credits.charge(bob, 1, "generation")


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_a_studio_admin_passes_every_limit_but_not_the_balance(client):
    _, south, _ = team(client)
    credits = client.app.state.credits
    put_in_org(client, south, ADMIN, role="member")   # Ada, a Studio admin, is a Creator of Eve's organization
    grant(client, south, 500)
    set_limits(client, south, member_day=20)
    as_(client, EVE)
    project = client.post("/api/projects", json={"name": "Eve's film", "org": south}).json()["id"]
    with as_everyone():
        db_of(client).run("UPDATE projects SET org_open = 'creator' WHERE id = ?", (project,))
    ada = payer(client, south, ADMIN, project)
    assert credits.charge(ada, 20, "generation")
    assert credits.charge(ada, 1, "generation")   # Task 32: no limit of a person stops the Studio admin
    with pytest.raises(NoCredits):
        credits.charge(ada, 1000, "generation")   # the balance does
    as_(client, ADMIN)
    assert post_job(client, project_id=project).status_code == 200


def test_twenty_charges_at_once_never_pass_a_limit_or_the_balance(client):
    north, _, film = team(client)
    credits = client.app.state.credits
    grant(client, north, 150)
    set_limits(client, north, member_day=100, admin_day=1000)
    cat = payer(client, north, CAT, film)
    done, refused = [], []

    def one(who):
        try:
            credits.charge(who, 10, "generation")
            done.append(who.user_id)
        except HTTPException as e:
            refused.append(e.status_code)
    threads = [threading.Thread(target=one, args=(cat,)) for _ in range(20)]   # one person: the day holds 10 of them
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(done) == 10 and set(refused) == {429}
    assert credits.used(cat.org_id, cat.user_id)[0] == 100
    # several people at once: the 50 left are taken by 5 of 20, never more, never below 0
    people = [payer(client, north, who, film) for who in (ADMIN, BOB)]
    done.clear(), refused.clear()
    threads = [threading.Thread(target=one, args=(people[i % 2],)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(done) == 5 and set(refused) == {402} and org_balance(client, north) == 0
    money_check(client)


# ---------------------------------------------------------------- days and months in India time


def at(text):
    """Seconds of a UTC time: "2026-12-31 18:29"."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp()


def test_midnight_and_the_first_of_the_month_are_india_time(client, monkeypatch):
    north, _, film = team(client)
    credits = client.app.state.credits
    grant(client, north, 1000)
    set_limits(client, north, member_day=50, member_month=80)
    cat = payer(client, north, CAT, film)
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-31 18:29"))   # 23:59 on 31 December in India
    assert credits.charge(cat, 50, "generation")
    with pytest.raises(OverCap):
        credits.charge(cat, 1, "generation")
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-31 18:30"))   # midnight: 1 January in India
    assert credits.used(cat.org_id, cat.user_id) == (0, 0)                          # a new day and a new month
    assert credits.charge(cat, 50, "generation")
    standing = credits.standing(cat.org_id, cat.user_id)
    assert (standing["left_today"], standing["left_month"]) == (0, 30)
    assert standing["day_resets"] == at("2027-01-01 18:30") and standing["month_resets"] == at("2027-01-31 18:30")
    monkeypatch.setattr(credits_module, "clock", lambda: at("2027-01-01 18:30"))   # 2 January: the day again, not the month
    assert credits.charge(cat, 30, "generation")
    with pytest.raises(OverCap) as month:
        credits.charge(cat, 1, "generation")
    assert "starts again on 1 February" in month.value.detail


def test_a_refund_lowers_the_use_of_the_day_and_month_it_was_charged(client, monkeypatch):
    north, _, film = team(client)
    credits = client.app.state.credits
    grant(client, north, 1000)
    cat = payer(client, north, CAT, film)
    charged = at("2027-01-31 18:00")   # 23:30 on 31 January in India
    monkeypatch.setattr(credits_module, "clock", lambda: charged)
    credits.charge(cat, 40, "generation")
    monkeypatch.setattr(credits_module, "clock", lambda: at("2027-01-31 19:00"))   # after midnight, and after the 1st
    assert credits.used(cat.org_id, cat.user_id) == (0, 0)
    credits.charge(cat, 5, "generation")
    credits.refund(cat.org_id, cat.user_id, 40, charged, project_id=film)
    assert credits.used(cat.org_id, cat.user_id) == (5, 5)                  # today's use is not lowered by it
    assert credits.used(cat.org_id, cat.user_id, now=charged) == (0, 0)     # the day it was charged is
    with as_everyone():
        row = db_of(client).one("SELECT charged_at, org_id, project_id FROM credit_events WHERE reason = 'refund'")
    assert row["charged_at"] == charged and row["project_id"] == film
    money_check(client)


# ---------------------------------------------------------------- the project decides who pays; refunds to the payer


def test_the_project_decides_the_payer_whatever_the_request_claims(client):
    north, south, film = team(client)
    grant(client, north, 500)
    grant(client, south, 500)
    queued = post_job(client, project_id=film, org=south)   # the page claims South: Film is North's
    assert queued.status_code == 200, queued.text
    assert after(client, queued.json()["id"])["status"] == "done"
    assert org_balance(client, north) == 400
    assert org_row(client, south)["credits"] == 500   # South: untouched
    with as_everyone():
        job = db_of(client).one("SELECT org_id FROM jobs WHERE id = ?", (queued.json()["id"],))
        event = db_of(client).one("SELECT org_id, project_id, user_id FROM credit_events WHERE job_id = ?", (queued.json()["id"],))
    assert job["org_id"] == org_row(client, north)["id"] == event["org_id"] and event["project_id"] == film
    money_check(client)


def test_two_organizations_are_kept_apart(client):
    north, south, film = team(client)
    credits = client.app.state.credits
    grant(client, north, 300)
    grant(client, south, 200)
    as_(client, EVE)
    eve_film = client.post("/api/projects", json={"name": "Eve", "org": south}).json()["id"]
    credits.charge(payer(client, south, EVE, eve_film), 50, "generation")
    assert (org_balance(client, south), org_row(client, north)["credits"]) == (150, 300)
    assert set(credits.standings(user_id(client, EVE["email"]))) == {south}      # Eve sees only hers
    as_(client, EVE)
    assert client.get("/api/orgs/{}/credits".format(north)).status_code == 404
    with pytest.raises(HTTPException):   # nobody pays for work in another organization's project
        credits.payer_for({"id": user_id(client, EVE["email"])}, film)


def test_a_refund_goes_to_the_saved_payer_after_the_person_left(client, monkeypatch):
    from scene.jobs import JobError
    north, _, film = team(client)
    grant(client, north, 500)

    async def fails(job):
        raise JobError("The render failed.")
    monkeypatch.setattr(client.app.state.jobs, "_run", fails)   # it fails after she left: its credits come back
    client.app.state.jobs.pause(True)   # the job waits
    as_(client, CAT)
    queued = post_job(client, project_id=film).json()
    as_(client, ADMIN)
    cat = user_id(client, CAT["email"])
    assert client.delete("/api/orgs/{}/members/{}".format(north, cat)).status_code == 200   # Cat leaves (is removed)
    client.app.state.jobs.pause(False)
    with as_everyone():
        for _ in range(100):
            job = db_of(client).one("SELECT status, credits_refunded FROM jobs WHERE id = ?", (queued["id"],))
            if job["status"] not in ("queued", "running"):
                break
            time.sleep(0.1)
        refund = db_of(client).one("SELECT org_id, user_id, amount FROM credit_events WHERE job_id = ? AND reason = 'refund'",
                                   (queued["id"],))
    assert job["status"] == "failed" and job["credits_refunded"] == 100
    assert refund["org_id"] == org_row(client, north)["id"] and refund["user_id"] == cat and refund["amount"] == 100
    assert org_balance(client, north) == 500
    money_check(client)


def test_a_job_refund_is_given_once_and_a_cancel_never_races_the_worker(client):
    north, _, film = team(client)
    grant(client, north, 500)
    jobs = client.app.state.jobs
    jobs.pause(True)
    queued = post_job(client, project_id=film).json()
    with as_everyone():
        job = db_of(client).one("SELECT * FROM jobs WHERE id = ?", (queued["id"],))
    assert jobs._refund(job) == 100 and jobs._refund(job) == 0   # twice: once
    with as_everyone():   # a worker took it meanwhile: the cancel finds it running and only asks it to stop
        db_of(client).run("UPDATE jobs SET status = 'running', credits_refunded = 0, credits_reserved = cost WHERE id = ?", (queued["id"],))
        db_of(client).run("UPDATE organizations SET credits = credits - 100 WHERE ref = ?", (north,))
        db_of(client).run("INSERT INTO credit_events (user_id, amount, reason, created, org_id) VALUES (?, -100, 'generation', ?, ?)",
                          (job["user_id"], time.time(), job["org_id"]))
    assert jobs.remove(job["user_id"], queued["id"]) and jobs.live[queued["id"]]["cancel"]
    jobs.live.pop(queued["id"], None)
    with as_everyone():
        assert db_of(client).one("SELECT status FROM jobs WHERE id = ?", (queued["id"],))["status"] == "running"
        db_of(client).run("UPDATE jobs SET status = 'queued' WHERE id = ?", (queued["id"],))
    assert jobs.remove(job["user_id"], queued["id"])   # still waiting: cancelled and refunded, once
    assert org_balance(client, north) == 500
    jobs.pause(False)
    money_check(client)


# ---------------------------------------------------------------- plans and agent messages


def test_an_agent_message_is_charged_past_the_limit_but_never_below_zero(client):
    north, _, film = team(client)
    credits = client.app.state.credits
    grant(client, north, 30)
    set_limits(client, north, member_day=10)
    cat = payer(client, north, CAT, film)
    credits.check(cat, 1)                                                  # something is left before the message
    assert credits.charge_up_to(cat, 25, "agent", note="claude/opus") == 25   # past her daily limit: taken all the same
    assert credits.used(cat.org_id, cat.user_id)[0] == 25
    with pytest.raises(OverCap):
        credits.check(cat, 1)                                              # the next message is stopped before
    assert credits.charge_up_to(cat, 25, "agent") == 5 and org_balance(client, north) == 0   # never below zero
    money_check(client)


def test_an_agent_turn_is_charged_to_the_payer_saved_at_its_start_after_the_page_closed_and_the_person_left(client, monkeypatch):
    """A real turn: Cat sends a message (a turn id), her page goes away, she is removed while the model answers; the
    answer is charged to North, for Cat, in Film: the payer saved when the turn started."""
    from test_agent_turns import Page, held
    north, _, film = team(client)
    grant(client, north, 1000)
    asked, release = held(monkeypatch, client)
    as_(client, CAT)
    page = Page(client, "POST", "/api/agent/plan", {"instruction": "A dog", "run": "tab1", "turn": "turn-left-0001",
                                                    "shown": "A dog", "parts": [{"text": "A dog"}], "project_id": film})
    page.wait(lambda p: p.status == 200 and asked)   # the model is answering
    page.leave()                                      # the page closed
    cat = user_id(client, CAT["email"])
    as_(client, ADMIN)
    assert client.delete("/api/orgs/{}/members/{}".format(north, cat)).status_code == 200   # she is removed meanwhile
    release()                                         # the model's answer comes in
    db = db_of(client)
    for _ in range(200):
        with as_everyone():
            row = db.one("SELECT state, org_id FROM agent_turns WHERE id = 'turn-left-0001'")
        if row["state"] != "running":
            break
        time.sleep(0.05)
    with as_everyone():
        event = db.one("SELECT org_id, user_id, project_id, amount FROM credit_events WHERE reason = 'agent'")
    org = org_row(client, north)["id"]
    assert row["org_id"] == org and row["state"] != "running"
    assert event is not None and (event["org_id"], event["user_id"], event["project_id"]) == (org, cat, film) and event["amount"] == -168
    assert org_balance(client, north) == 1000 - 168   # Task 9: $0.134 at ₹100 × 1.25 (was 118)
    money_check(client)


def test_an_agent_turn_saves_its_payer(client, monkeypatch):
    from conftest import chat_session  # noqa: F401
    north, _, film = team(client)
    grant(client, north, 100)
    turns = client.app.state.turns
    begun = {}
    real = turns.begin

    async def begin(*args, **kwargs):
        begun.update(kwargs)
        return await real(*args, **kwargs)
    monkeypatch.setattr(turns, "begin", begin)
    client.post("/api/agent/plan", json={"instruction": "A lighthouse", "project_id": film, "turn": "turn-test-0001"},
                headers={"Accept": "application/x-ndjson"})
    assert begun.get("org_id") == org_row(client, north)["id"]
    with as_everyone():
        row = db_of(client).one("SELECT org_id FROM agent_turns WHERE id = 'turn-test-0001'")
    assert row and row["org_id"] == begun["org_id"]


# ---------------------------------------------------------------- nothing charged to a person, by any route


def test_a_person_with_old_credits_and_no_organization_starts_nothing_paid(client):
    team(client)
    as_(client, DAN)
    dan = user_id(client, DAN["email"])
    with as_everyone():
        db_of(client).run("UPDATE users SET credits = 5000 WHERE id = ?", (dan,))   # an old balance
    old = older_project(client, DAN["email"])
    credits = client.app.state.credits
    with pytest.raises(HTTPException) as person:
        credits.charge(Payer(None, dan), 10, "generation")
    assert person.value.status_code == 409
    with pytest.raises(HTTPException):
        client.app.state.jobs.add(dan, "x", "video/@seedance_2_5", {}, "", None, 100, old, 5)   # straight in: refused
    for response in (post_job(client),                                     # Create, the quick bar
                     post_job(client, project_id=old),                     # an older project
                     client.post("/api/agent/plans", json={"steps": [{"name": "a"}], "project_id": old}),   # a plan
                     client.post("/api/agent/plan", json={"instruction": "Go", "project_id": old}),        # the agent
                     client.post("/api/motion/render", json={"template": "title", "project_id": old}),     # motion
                     client.post("/api/estimate", json={"workflow": "video/@seedance_2_5", "project_id": old})):
        assert response.status_code in (400, 409) or response.json().get("payer") is None, response.text
    refused = post_job(client, project_id=old)
    assert refused.json()["detail"] == "Move this project to an organization to keep creating."
    from scene import aftercare
    item = {"id": 0, "project_id": old}
    found = client.portal.call(lambda: aftercare.retake_now(client.app.state, dan, item, {}))   # a retake
    assert "retake_not_made" in found
    with as_everyone():
        assert db_of(client).one("SELECT credits FROM users WHERE id = ?", (dan,))["credits"] == 5000
        assert db_of(client).one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0
    assert client.provider.calls == [] or not [c for c in client.provider.calls if c["op"] == "start"]


# ---------------------------------------------------------------- the lock on paid APIs


@pytest.fixture
def paid(client, monkeypatch):
    """The test provider marked a paid API (as OpenRouter and ElevenLabs are), its sends counted."""
    monkeypatch.setattr(type(client.provider), "paid_api", True, raising=False)
    client.sent = lambda: len([c for c in client.provider.calls if c["op"] == "start"])
    return client


def wait_ended(client, job_id):
    with as_everyone():
        for _ in range(150):
            job = db_of(client).one("SELECT status, error, credits_refunded FROM jobs WHERE id = ?", (job_id,))
            if job["status"] not in ("queued", "running"):
                return job
            time.sleep(0.1)
    return job


def test_no_paid_call_is_sent_for_an_org_at_0_switched_off_a_removed_member_or_no_price(paid):
    client = paid
    north, _, film = team(client)
    jobs = client.app.state.jobs
    assert post_job(client, project_id=film).status_code == 402 and client.sent() == 0   # at 0: refused, nothing sent
    grant(client, north, 1000)
    # switched off while it waits: it stops before its paid call, and its credits come back
    jobs.pause(True)
    queued = post_job(client, project_id=film).json()
    console(client).put("/api/admin/organizations/{}/switch".format(north), json={"off": True})
    jobs.pause(False)
    ended = wait_ended(client, queued["id"])
    assert ended["status"] == "failed" and "switched off" in ended["error"] and ended["credits_refunded"] == 100
    assert client.sent() == 0
    assert post_job(client, project_id=film).status_code == 403                          # nothing new starts either
    console(client).put("/api/admin/organizations/{}/switch".format(north), json={"off": False})
    # a member removed while it waits: nothing is sent for them
    jobs.pause(True)
    as_(client, CAT)
    queued = post_job(client, project_id=film).json()
    as_(client, ADMIN)
    client.delete("/api/orgs/{}/members/{}".format(north, user_id(client, CAT["email"])))
    jobs.pause(False)
    assert wait_ended(client, queued["id"])["status"] == "failed" and client.sent() == 0
    # a guest (in the project, not the organization) can't start it
    as_(client, DAN)
    assert post_job(client, project_id=film).status_code in (403, 404) and client.sent() == 0
    # a paid model with no price (0): refused at the send, never made for free
    as_(client, ADMIN)
    with as_everyone():
        job_id = jobs.add(user_id(client, ADMIN["email"]), "free?", "video/@seedance_2_5",
                          {"values": {"2:value": "She waves."}, "options": {"resolution": "720p"}}, "", None, 0, film, 5)
    assert "no price" in wait_ended(client, job_id)["error"] and client.sent() == 0
    # with everything in order it is sent
    queued = post_job(client, project_id=film).json()
    assert after(client, queued["id"])["status"] == "done" and client.sent() == 1
    money_check(client)


def test_claude_on_an_api_key_needs_a_saved_payer(client):
    north, _, film = team(client)
    check = claude.PAYER_CHECK
    assert check is not None
    run = lambda who: client.portal.call(lambda: check(who))   # noqa: E731
    with pytest.raises(claude.Failed) as nobody:
        run(None)
    assert nobody.value.args[0] == payer_lock.NO_PAYER
    ada = payer(client, north, ADMIN, film)
    with pytest.raises(claude.Failed):    # at 0 credits: nothing is sent
        run(ada)
    run(Payer(ada.org_id, ada.user_id, film, prepaid=True))   # inside a job that was charged: no balance asked
    grant(client, north, 10)
    run(ada)
    console(client).put("/api/admin/organizations/{}/switch".format(north), json={"off": True})
    with pytest.raises(claude.Failed):
        run(ada)
    run(payer_lock.STUDIO)   # a Studio admin's console tool (test run, replay)


# ---------------------------------------------------------------- no welcome or personal credits


def test_a_new_account_has_no_credits_by_every_way_in(client):
    db = db_of(client)
    db.set_setting("signup_credits", "500")   # an old setting in the database gives nothing, and breaks nothing
    first = register(client, org=False)
    assert first["credits"] == 0 and first["role"] == "admin"
    client.app.state.settings.signups_per_day = 0
    client.post("/api/auth/logout")
    assert client.post("/api/auth/register", json=BOB).json()["credits"] == 0   # open sign-up
    as_(client, ADMIN)
    client.post("/api/auth/logout")
    with as_everyone():   # an older Studio invite that carries credits and a limit: it works, and adds none
        from scene import invites
        token, invite_id, _ = invites.create(db, {"id": user_id(client, ADMIN["email"])}, "zed@example.com", [])
        db.run("UPDATE invites SET credits = 700, daily_cap = 5 WHERE id = ?", (invite_id,))
    joined = client.post("/api/invites/join", json={"token": token, "name": "Zed", "password": "correct horse 7"})
    assert joined.status_code == 200 and joined.json()["credits"] == 0
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM credit_events WHERE reason IN ('welcome', 'invite')")["n"] == 0
        assert db.one("SELECT daily_cap FROM users WHERE email = 'zed@example.com'")["daily_cap"] is None
    # the console's settings ignore both old fields, without an error
    assert console(client).put("/api/admin/settings", json={"signup_credits": 100, "daily_cap": 5}).status_code == 200
    assert "signup_credits" not in console(client).get("/api/admin/settings").json()


def test_an_old_signup_credits_in_config_json_is_ignored(tmp_path, monkeypatch):
    from scene.config import load_settings
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"signup_credits": 500, "allow_signup": True}), encoding="utf-8")
    monkeypatch.delenv("SCENE_SIGNUP_CREDITS", raising=False)
    found = load_settings(path)
    assert not hasattr(found, "signup_credits") and found.allow_signup is True
    assert any("signup_credits" in w for w in found.warnings)


def test_nobody_gives_credits_to_a_person_any_more(client):
    register(client, org=False)
    me = client.get("/api/auth/me").json()
    refused = console(client).put("/api/admin/users/%d" % me["id"], json={"add_credits": 100})
    assert refused.status_code == 400 and "organization" in refused.json()["detail"]
    assert console(client).put("/api/admin/users/%d" % me["id"], json={"daily_cap": 5}).status_code == 400
    assert console(client).post("/api/admin/credits/everyone", json={"amount": 5, "note": "x"}).status_code in (404, 405)
    assert client.post("/api/team/members/%d/credits" % me["id"], json={"amount": 5}).status_code in (404, 405)
    assert client.put("/api/team/daily-cap", json={"daily_cap": 5}).status_code in (404, 405)


# ---------------------------------------------------------------- closing old credits


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


def test_closing_old_credits_dry_run_apply_and_again(client, capsys):
    north, _, _ = team(client)
    db = db_of(client)
    grant(client, north, 300)
    with as_everyone():
        for who, amount in ((BOB, 120), (CAT, 30)):
            uid = user_id(client, who["email"])
            db.run("UPDATE users SET credits = ? WHERE id = ?", (amount, uid))
            db.run("INSERT INTO credit_events (user_id, amount, reason, created) VALUES (?, ?, 'welcome', ?)", (uid, amount, time.time()))
        history = db.one("SELECT COUNT(*) AS n FROM credit_events")["n"]
    rows, total = script("credits_report").main(db)
    assert total == 150 and "150" in capsys.readouterr().out
    script("close_personal_credits").main([], db)   # a dry run changes nothing
    with as_everyone():
        assert db.one("SELECT SUM(credits) AS n FROM users")["n"] == 150
    rows, total = script("close_personal_credits").main(["--apply"], db)
    assert total == 150 and len(rows) == 2
    with as_everyone():
        assert db.one("SELECT SUM(credits) AS n FROM users")["n"] == 0
        closed = db.all("SELECT user_id, amount FROM credit_events WHERE reason = ?", (CLOSED,))
        assert sorted(c["amount"] for c in closed) == [-120, -30]
        assert db.one("SELECT COUNT(*) AS n FROM credit_events")["n"] == history + 2   # the history stays
    assert org_balance(client, north) == 300                                       # organizations untouched
    rows, total = script("close_personal_credits").main(["--apply"], db)          # again: nothing
    assert (rows, total) == ([], 0)
    money_check(client)


def test_a_job_paid_with_old_credits_and_refunded_after_closing_leaves_the_person_at_0(client):
    team(client)
    db = db_of(client)
    dan = user_id(client, DAN["email"])
    old = older_project(client, DAN["email"])
    with as_everyone():   # a job queued before the change, paid from Dan's own credits
        db.run("UPDATE users SET credits = 100 WHERE id = ?", (dan,))
        db.run("INSERT INTO credit_events (user_id, amount, reason, created) VALUES (?, 100, 'welcome', ?)", (dan, time.time()))
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, cost, credits_required, credits_reserved, "
               "project_id, created) VALUES ('oldjob000001', ?, 'Old', 'video/@seedance_2_5', 'video', '{}', 'queued', 40, 40, 40, ?, ?)",
               (dan, old, time.time() - 60))
        db.run("UPDATE users SET credits = 60 WHERE id = ?", (dan,))
        db.run("INSERT INTO credit_events (user_id, amount, reason, created) VALUES (?, -40, 'generation', ?)", (dan, time.time() - 60))
    personal_credits.close(db, apply=True)
    with as_everyone():
        job = db.one("SELECT * FROM jobs WHERE id = 'oldjob000001'")
    assert client.app.state.jobs._refund(job) == 40
    with as_everyone():
        assert db.one("SELECT credits FROM users WHERE id = ?", (dan,))["credits"] == 0
        reasons = [r["reason"] for r in db.all("SELECT reason FROM credit_events WHERE user_id = ? ORDER BY id", (dan,))]
    assert reasons[-2:] == ["refund", CLOSED]
    money_check(client)


# ---------------------------------------------------------------- the console, and the first account on a new studio


def test_the_first_account_signs_in_makes_an_organization_and_the_console_adds_credits(client):
    register(client, org=False)
    ref = client.post("/api/orgs", json={"name": "My studio"}).json()["ref"]
    assert org_balance(client, ref) == 0
    desk = console(client)
    listed = desk.get("/api/admin/organizations?sort=balance").json()["organizations"]
    assert [(o["ref"], o["credits"], o["owner_email"]) for o in listed] == [(ref, 0, ADMIN["email"])]
    added = desk.post("/api/admin/organizations/{}/credits".format(ref), json={"amount": 5000, "note": "Launch"})
    assert added.json() == {"credits": 5000, "made": 5000}
    assert desk.post("/api/admin/organizations/{}/credits".format(ref), json={"amount": -9000, "note": "x"}).json()["credits"] == 0
    desk.post("/api/admin/organizations/{}/credits".format(ref), json={"amount": 300, "note": "Again"})
    assert org_balance(client, ref) == 300
    usage = desk.get("/api/admin/organizations/{}/usage".format(ref)).json()
    assert [e["amount"] for e in usage["log"]] == [300, -5000, 5000]
    log = desk.get("/api/admin/credits?org={}".format(ref)).json()
    assert {"agent", "invite", "old credits closed", "welcome"} <= set(log["reasons"]) and log["summary"]["held"] == 300
    audit = [e["action"] for e in desk.get("/api/admin/audit?q=organization").json()["entries"]]
    assert "Added credits to an organization" in audit and "Took credits from an organization" in audit
    queued = post_job(client)   # Quick creations of the one organization: it generates
    assert queued.status_code == 200 and after(client, queued.json()["id"])["status"] == "done"
    money_check(client)


def test_limits_are_set_by_the_owner_and_shown_to_each_as_their_own(client):
    north, _, _ = team(client)
    bob, cat = user_id(client, BOB["email"]), user_id(client, CAT["email"])
    grant(client, north, 1000)
    settings = client.put("/api/orgs/{}/limits".format(north), json={"member_day": 100, "member_month": 500,
                                                                      "admin_day": 200, "admin_month": None}).json()
    assert settings["credits"]["limits"] == {"member_day": 100, "member_month": 500, "admin_day": 200, "admin_month": None}
    assert settings["credits"]["lasts_days"] == 3   # 1,000 / (Bob, a Manager, 200 + Cat, a Creator, 100) a day
    as_(client, BOB)   # a Manager sets no limits (Task 32)
    assert client.put("/api/orgs/{}/limits".format(north), json={"admin_day": 5}).status_code == 403
    assert client.put("/api/orgs/{}/limits".format(north), json={"member_day": 50}).status_code == 403
    assert client.put("/api/orgs/{}/members/{}/limits".format(north, bob), json={"day": {"rule": "none"}}).status_code == 403
    assert client.put("/api/orgs/{}/members/{}/limits".format(north, cat),
                      json={"day": {"rule": "own", "limit": 0}}).status_code == 403
    as_(client, ADMIN)
    assert client.put("/api/orgs/{}/members/{}/limits".format(north, cat),
                      json={"day": {"rule": "own", "limit": 0}}).status_code == 200
    seen = client.get("/api/orgs/" + north).json()["credits"]
    assert seen["people"][str(cat)]["day_limit"] == 0 and seen["lasts_days"] is None or isinstance(seen["lasts_days"], int)
    as_(client, CAT)
    # Changed on purpose in Task 35 (fix 18): a Creator gets no settings page at all; her own limit is the panel's
    assert client.get("/api/orgs/" + north).status_code == 403
    assert client.put("/api/orgs/{}/limits".format(north), json={"member_day": 1}).status_code == 403
    panel = client.get("/api/orgs/{}/credits".format(north)).json()
    assert panel["balance"] == 1000 and panel["left_today"] == 0 and panel["left_month"] == 500


def test_the_would_last_line(client):
    north, _, _ = team(client)
    grant(client, north, 900)
    client.put("/api/orgs/{}/limits".format(north), json={"member_day": 100, "admin_day": 200})
    assert client.get("/api/orgs/" + north).json()["credits"]["lasts_days"] == 3   # 900 / (Bob 200 + Cat 100)
    own_limit(client, north, CAT, "day", "none")
    assert client.get("/api/orgs/" + north).json()["credits"]["lasts_days"] is None   # someone has no limit


# ---------------------------------------------------------------- a money check over a random series


def test_the_money_check_holds_after_a_random_series(client, monkeypatch):
    north, south, film = team(client)
    credits = client.app.state.credits
    rng = random.Random(5)
    grant(client, north, 2000)
    grant(client, south, 500)
    as_(client, EVE)
    eve_film = client.post("/api/projects", json={"name": "Eve", "org": south}).json()["id"]
    as_(client, ADMIN)
    module = client.post("/api/projects", json={"name": "Ep 2", "parent_id": film})
    places = [film] + ([module.json()["id"]] if module.status_code == 200 else [])
    set_limits(client, north, member_day=300, admin_day=600)
    who = [payer(client, north, p, rng.choice(places)) for p in (ADMIN, BOB, CAT)] + [payer(client, south, EVE, eve_film)]
    charges = []
    for _ in range(120):
        roll = rng.random()
        p = rng.choice(who)
        p = Payer(p.org_id, p.user_id, rng.choice(places) if p.org_id == who[0].org_id else eve_film, p.org_name)
        try:
            if roll < 0.5:
                amount = rng.randint(1, 60)
                credits.charge(p, amount, "generation")
                charges.append((p, amount, credits_module.clock()))
            elif roll < 0.65:
                credits.charge_up_to(p, rng.randint(1, 40), "agent")
            elif roll < 0.85 and charges:
                c, amount, when = charges.pop(rng.randrange(len(charges)))
                credits.refund(c.org_id, c.user_id, amount, when, project_id=c.project_id)
            elif roll < 0.95:
                credits.grant(p.org_id, rng.randint(-100, 300), user_id(client, ADMIN["email"]))
            else:   # a plan's reservation and its unused part
                credits.charge(p, 50, "generation", note="Reserved for plan 0")
                credits.refund(p.org_id, p.user_id, rng.randint(0, 50), credits_module.clock(), project_id=p.project_id)
        except HTTPException:
            pass
    money_check(client)


# ---------------------------------------------------------------- the migration


def test_0040_comes_and_goes(scratch):  # noqa: F811
    def columns():
        with psycopg.connect(scratch) as conn:
            return {(r[0], r[1]) for r in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'")}
    schema.upgrade(scratch, "0040")
    found = columns()
    assert {("organizations", "credits"), ("organizations", "switched_off"), ("organizations", "member_day"),
            ("organization_members", "day_rule"), ("credit_events", "org_id"), ("credit_events", "charged_at"),
            ("jobs", "org_id"), ("agent_plans", "org_id"), ("agent_turns", "org_id")} <= found
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        ada = conn.execute("INSERT INTO users (email, name, password_hash, created, credits) VALUES ('a@x.test', 'A', 'x', now(), 70) "
                           "RETURNING id").fetchone()[0]
        org = conn.execute("INSERT INTO organizations (ref, name, created, credits) VALUES ('ORGabcdefghijklm', 'N', now(), 10) "
                           "RETURNING id").fetchone()[0]
        conn.execute("INSERT INTO credit_events (user_id, amount, reason, created) VALUES (%s, 70, 'welcome', now())", (ada,))
        conn.execute("INSERT INTO credit_events (user_id, amount, reason, created, org_id, project_id) VALUES (%s, 10, 'admin grant', now(), %s, 999)",
                     (ada, org))
        try:
            conn.execute("UPDATE organizations SET credits = -1")
            raise AssertionError("a balance went below 0")
        except psycopg.errors.CheckViolation:
            pass
    schema.downgrade(scratch, "0039")
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT credits FROM users").fetchone()[0] == 70                # a person's credits unchanged
        assert conn.execute("SELECT COUNT(*) FROM credit_events").fetchone()[0] == 1       # theirs stay
    assert ("organizations", "credits") not in columns()
    schema.upgrade(scratch, "0040")
    assert ("credit_events", "org_id") in columns()


# ---------------------------------------------------------------- review fixes: deadlocks, lock order, old plans, search


def test_twenty_jobs_queued_at_once_never_deadlock_nor_pass_a_limit(client):
    """Jobs.add charges inside the transaction that files the job (whose row names the organization): twenty at once,
    by one person and by several, never deadlock, never pass a limit, never take the balance below 0."""
    north, _, film = team(client)
    grant(client, north, 1500)
    set_limits(client, north, member_day=100, admin_day=100000)
    jobs = client.app.state.jobs
    jobs.pause(True)
    settings = {"values": {"2:value": "She waves."}, "options": {"resolution": "720p"}}
    errors, done = [], []

    def one(who):
        try:
            done.append(jobs.add(who.user_id, "x", "video/@seedance_2_5", dict(settings), "", None, 10, film, 5, payer=who))
        except HTTPException as e:
            errors.append(e.status_code)
        except Exception as e:   # a deadlock or anything else: the test fails on it
            errors.append(repr(e))
    cat = payer(client, north, CAT, film)
    threads = [threading.Thread(target=one, args=(cat,)) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(done) == 10 and set(errors) == {429}, errors
    people = [payer(client, north, p, film) for p in (ADMIN, BOB)]
    done.clear(), errors.clear()
    with as_everyone():
        db_of(client).run("UPDATE organizations SET credits = 150 WHERE ref = ?", (north,))
        db_of(client).run("INSERT INTO credit_events (user_id, amount, reason, note, created, org_id) "
                          "SELECT ?, 150 - SUM(amount), 'admin grant', 'tests', now(), ? FROM credit_events WHERE org_id = ?",
                          (people[0].user_id, people[0].org_id, people[0].org_id))
    threads = [threading.Thread(target=one, args=(people[i % 2],)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(done) == 15 and set(errors) == {402}, errors
    assert org_balance(client, north) == 0
    jobs.pause(False)
    money_check(client)


def test_a_limit_change_and_a_removal_racing_charges_never_deadlock(client):
    north, _, film = team(client)
    grant(client, north, 100000)
    credits = client.app.state.credits
    org = org_row(client, north)
    owner = {"id": user_id(client, ADMIN["email"])}
    cat, bob = payer(client, north, CAT, film), payer(client, north, BOB, film)
    problems = []

    def charging(who):
        for _ in range(15):
            try:
                credits.charge(who, 1, "generation")
            except HTTPException:
                pass
            except Exception as e:
                problems.append(repr(e))

    def changing():
        for n in range(15):
            try:
                orgs_module.set_member_limits(db_of(client), dict(org, role="owner"), owner, cat.user_id,
                                              {"day": {"rule": "own", "limit": 1000 + n}})
                orgs_module.set_role_limits(db_of(client), dict(org, role="owner"), owner, {"member_day": 500 + n})
            except Exception as e:
                problems.append(repr(e))
        try:
            orgs_module.remove(db_of(client), dict(org, role="owner"), owner, bob.user_id)
        except Exception as e:
            problems.append(repr(e))
    threads = [threading.Thread(target=charging, args=(w,)) for w in (cat, bob, cat)] + [threading.Thread(target=changing)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert problems == []
    money_check(client)


def test_a_failed_step_of_a_plan_approved_before_the_change_goes_back_to_the_person(client):
    """A plan reserved from Dan's own credits before Task 5 (no plan_id on its event, agent_plans.org_id empty): its
    failed step's job is refunded to Dan, and closed again once old credits were closed: he stays at 0."""
    team(client)
    db = db_of(client)
    dan = user_id(client, DAN["email"])
    old = older_project(client, DAN["email"])
    now = time.time()
    with as_everyone():
        db.run("UPDATE users SET credits = 0 WHERE id = ?", (dan,))
        db.run("INSERT INTO credit_events (user_id, amount, reason, created) VALUES (?, 100, 'welcome', ?)", (dan, now - 100))
        db.run("INSERT INTO credit_events (user_id, amount, reason, note, created) VALUES (?, -100, 'generation', 'Reserved for plan', ?)",
               (dan, now - 90))
        plan = db.run("INSERT INTO agent_plans (user_id, project_id, steps, progress, state, created, approved, reserved_left) "
                      "VALUES (?, ?, '[]', '[]', 'running', ?, ?, 60)", (dan, old, now - 90, now - 90))
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, cost, credits_required, credits_reserved, "
               "project_id, created, plan_id, plan_step) VALUES ('oldplanjob01', ?, 'Old', 'image/x', 'image', '{}', 'queued', 40, 40, 40, ?, ?, ?, 0)",
               (dan, old, now - 80, plan))
    personal_credits.close(db, apply=True)   # nothing to close yet (his credits are 0); the mark is written
    with as_everyone():
        job = db.one("SELECT * FROM jobs WHERE id = 'oldplanjob01'")
    assert client.app.state.jobs._refund(job) == 40
    with as_everyone():
        rows = db.all("SELECT amount, reason, org_id FROM credit_events WHERE user_id = ? ORDER BY id", (dan,))
        assert db.one("SELECT credits FROM users WHERE id = ?", (dan,))["credits"] == 0
    assert [(r["amount"], r["reason"], r["org_id"]) for r in rows[-2:]] == [(40, "refund", None), (-40, CLOSED, None)]
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM credit_events WHERE org_id IS NOT NULL AND reason = 'refund'")["n"] == 0


def test_library_search_by_meaning_calls_the_paid_api_only_for_a_paying_organization(client, monkeypatch):
    from scene import semantic
    north, _, film = team(client)
    calls = []

    class Paid:
        provider, model = "voyage", "voyage-3.5"
    monkeypatch.setattr(client.app.state, "embedder", Paid(), raising=False)
    monkeypatch.setattr(semantic, "nearest", lambda db, embedder, words, where, params, most=60: calls.append(words) or [])
    search = lambda **params: client.get("/api/library", params=dict({"q": "dog", "meaning": 1}, **params))   # noqa: E731
    assert search(project=film).status_code == 200 and calls == []        # North at 0: the plain word search
    grant(client, north, 100)
    assert search(project=film).status_code == 200 and calls == ["dog"]   # in an organization that pays: by meaning
    assert search().status_code == 200 and calls == ["dog"]               # in no project: never the paid API
    console(client).put("/api/admin/organizations/{}/switch".format(north), json={"off": True})
    assert search(project=film).status_code == 200 and calls == ["dog"]   # switched off: never


def test_side_claude_calls_respect_the_persons_limits(client):
    north, _, film = team(client)
    grant(client, north, 100)
    set_limits(client, north, member_day=0)
    run = lambda who: client.portal.call(lambda: claude.PAYER_CHECK(who))   # noqa: E731
    with pytest.raises(claude.Failed) as stopped:
        run(payer(client, north, CAT, film))                       # a member at 0 today: no review, describe, compact...
    assert "daily limit" in stopped.value.args[0]
    run(payer(client, north, ADMIN, film))                         # the Owner has none
    set_limits(client, north, member_day=50)
    run(payer(client, north, CAT, film))
    cat = payer(client, north, CAT, film)
    client.app.state.credits.charge_up_to(cat, 60, "agent")         # past it: inside a charged job only "over" stops
    with pytest.raises(claude.Failed):
        run(Payer(cat.org_id, cat.user_id, film, prepaid=True))


def test_the_money_check_through_the_real_paths_over_midnight_and_the_first(studio, monkeypatch):
    """Jobs made, failed and cancelled, plans approved, failing, stopped and resumed, with the clock past midnight and
    the 1st in India: after each step every balance is the sum of its events, every organization's use event names
    its module, and the modules' use adds up to the organization's."""
    from test_plans import step, wait_for
    client = studio
    now = {"t": at("2026-12-31 18:00")}   # 23:30 on 31 December in India
    monkeypatch.setattr(credits_module, "clock", lambda: now["t"])
    ref = client.get("/api/orgs").json()["orgs"][0]["ref"]
    grant(client, ref, 100000)
    quick = client.post("/api/orgs/{}/quick".format(ref)).json()["id"]
    module = client.post("/api/projects", json={"name": "Ep 2", "parent_id": quick}).json()["id"]

    def check():
        money_check(client)
        with as_everyone():
            assert db_of(client).one("SELECT COUNT(*) AS n FROM credit_events WHERE org_id IS NOT NULL "
                                     "AND reason IN ('generation', 'agent', 'refund') AND project_id IS NULL")["n"] == 0

    def job(name, project):
        made = client.post("/api/jobs", data={"settings": json.dumps({"workflow": "image/@nano_banana_pro", "name": name,
                                                                       "values": {"2:value": "A lighthouse"}, "project_id": project})})
        assert made.status_code == 200, made.text
        return made.json()["id"]

    def ended(job_id):
        for _ in range(200):
            found = next((j for j in client.get("/api/jobs").json()["jobs"] if j["id"] == job_id), None)
            if found and found["status"] not in ("queued", "running"):
                return found
            time.sleep(0.05)
        raise AssertionError("still running")
    assert ended(job("made", quick))["status"] == "done"
    check()
    client.failing.add("broken")
    first = job("broken", module)
    now["t"] = at("2026-12-31 18:40")   # past midnight and the 1st: the refund counts on 31 December
    assert ended(first)["status"] == "failed"
    check()
    client.app.state.jobs.pause(True)
    waiting = job("waits", module)
    assert client.delete("/api/jobs/" + waiting).status_code == 200
    client.app.state.jobs.pause(False)
    check()
    plan = client.post("/api/agent/plans", json={"steps": [step("one"), step("broken"), step("three")], "project_id": module}).json()
    client.post("/api/agent/plans/{}/approve".format(plan["id"]))
    assert wait_for(client, plan["id"])["state"] == "failed"
    check()
    now["t"] = at("2027-01-31 18:40")   # 1 February in India
    client.failing.discard("broken")
    client.post("/api/agent/plans/{}/resume".format(plan["id"]))
    assert wait_for(client, plan["id"])["state"] == "done"
    check()
    stopped = client.post("/api/agent/plans", json={"steps": [step("a"), step("b")], "project_id": module}).json()
    release = __import__("test_plans").hold(client, "a")
    client.post("/api/agent/plans/{}/approve".format(stopped["id"]))
    client.post("/api/agent/plans/{}/stop".format(stopped["id"]))
    release()
    assert wait_for(client, stopped["id"])["state"] in ("stopped", "done")
    check()
    with as_everyone():   # the module's use is its events', and with the project's own canvas it is the organization's
        uses = {r["project_id"]: -r["n"] for r in db_of(client).all(
            "SELECT project_id, SUM(amount) AS n FROM credit_events WHERE org_id IS NOT NULL AND reason IN ('generation', 'agent', 'refund') "
            "GROUP BY project_id")}
    assert set(uses) <= {quick, module} and uses.get(module, 0) > 0
