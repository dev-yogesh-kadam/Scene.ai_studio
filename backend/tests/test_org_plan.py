"""Task 29 Fix 7 (26-studio-fixes-27-dec.md): which plan an organization has. A Studio admin gives a plan in the console's
Add credits ("From a plan"): the credits and the plan together in one transaction (one failing leaves neither), once
with two clicks at once, audited. A free top-up and taking credits leave the plan; clearing takes it away. The plan is
kept as it was that day: renamed, repriced, switched off or deleted later, it stays. Everyone in the organization sees
its name and credits; only the Owner and Admins its price and date. Migration 0047 up, down and up, old organizations
with no plan."""

import json
import threading

import psycopg
import pytest
from fastapi import HTTPException

from orgs_help import user_id
from scene import org_plan, schema
from scene.db import as_everyone
from test_api import ADMIN, console
from test_org_credits import DAN, grant, org_row, team
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, as_

pytestmark = pytest.mark.unfunded


def add_plan(desk, **plan):
    found = desk.post("/api/admin/pricing/packages", json=plan)
    assert found.status_code == 200, found.text
    return found.json()["id"]


def setup(client):
    """North Films (Ada owns it, Bob its Admin, Cat a Member) and two plans: Team (₹1,999: 2,000 + 100 bonus credits) and
    Starter (₹499, 500 credits). Returns (north, desk, team plan id, starter plan id)."""
    north, _, _ = team(client)
    desk = console(client)
    team_plan = add_plan(desk, name="Team", price_inr=1999, credits=20000, bonus_credits=1000)
    starter = add_plan(desk, name="Starter", price_inr=499, credits=5000)
    return north, desk, team_plan, starter


def give(desk, ref, plan, expect=0, note="Team plan", **extra):
    """The console's "From a plan": what its window showed (the Team plan's 2,100 credits at ₹1,999, unless said)."""
    sent = dict({"plan": plan, "note": note, "expect": expect, "amount": 21000, "price_inr": 1999}, **extra)
    return desk.post("/api/admin/organizations/%s/credits" % ref, json={k: v for k, v in sent.items() if v is not None})


def detail(desk, ref):
    found = desk.get("/api/admin/organizations/%s/usage" % ref)
    assert found.status_code == 200, found.text
    return found.json()["organization"]


def events(client, ref):
    with as_everyone():
        return client.app.state.db.all("SELECT amount, reason, note FROM credit_events WHERE org_id = ? ORDER BY id",
                                       (org_row(client, ref)["id"],))


def test_giving_a_plan_adds_its_credits_and_keeps_the_plan_together(client):
    north, desk, team_plan, _ = setup(client)
    found = give(desk, north, team_plan, amount=21000, price_inr=1999)
    assert found.status_code == 200, found.text
    assert found.json()["made"] == 21000 and found.json()["credits"] == 21000
    org = detail(desk, north)
    assert org["credits"] == 21000 and org["plan_seq"] == 1
    assert {k: org["plan"][k] for k in ("id", "name", "price_inr", "credits", "bonus_credits")} == {
        "id": team_plan, "name": "Team", "price_inr": 1999, "credits": 20000, "bonus_credits": 1000}
    assert org["plan"]["given"] > 0
    assert events(client, north) == [{"amount": 21000, "reason": "admin grant", "note": "Team plan"}]
    row = next(o for o in desk.get("/api/admin/organizations").json()["organizations"] if o["ref"] == north)
    assert row["plan_name"] == "Team" and row["plan_given"] == org["plan"]["given"] and row["plan_id"] == team_plan
    audit = [(e["action"], e["detail"]) for e in desk.get("/api/admin/audit").json()["entries"]]
    assert ("Gave a plan to an organization", "Team · ₹1,999 · +2,100 credits · Team plan") in audit
    # the Owner's page: the plan with its price and date
    as_(client, ADMIN)
    mine = client.get("/api/orgs/%s/credits" % north).json()
    assert mine["balance"] == 21000 and mine["plan"]["name"] == "Team" and mine["plan"]["price_inr"] == 1999


def test_one_failing_leaves_neither_the_credits_nor_the_plan(client, monkeypatch):
    north, desk, team_plan, _ = setup(client)
    grant(client, north, 1000)

    def broken(*args, **kwargs):
        raise RuntimeError("the credit log could not be written")

    monkeypatch.setattr(client.app.state.credits, "_log", broken)
    with pytest.raises(RuntimeError):
        org_plan.give(client.app.state.db, client.app.state.credits, org_row(client, north)["id"], team_plan,
                      user_id(client, ADMIN["email"]), "Team plan", 0, 21000, 1999)
    monkeypatch.undo()
    org = org_row(client, north)
    assert org["credits"] == 1000 and org["plan_name"] is None and org["plan_id"] is None and org["plan_seq"] == 0
    assert len(events(client, north)) == 1                                   # only the first grant
    # and a plan that can't be kept (its saved name refused by the database) adds no credits either
    with as_everyone():
        client.app.state.db.run("UPDATE credit_packages SET name = '' WHERE id = ?", (team_plan,))
    with pytest.raises(Exception):
        org_plan.give(client.app.state.db, client.app.state.credits, org_row(client, north)["id"], team_plan,
                      user_id(client, ADMIN["email"]), "Team plan", 0, 21000, 1999)
    org = org_row(client, north)
    assert org["credits"] == 1000 and org["plan_name"] is None and len(events(client, north)) == 1


def test_two_clicks_at_once_give_the_plan_once(client):
    north, desk, team_plan, _ = setup(client)
    db, credits = client.app.state.db, client.app.state.credits
    org_id, admin = org_row(client, north)["id"], user_id(client, ADMIN["email"])
    start, results = threading.Barrier(2), []

    def click():
        start.wait()
        try:
            results.append(org_plan.give(db, credits, org_id, team_plan, admin, "Team plan", 0, 21000, 1999)[0])
        except HTTPException as refused:
            results.append(refused.status_code)

    threads = [threading.Thread(target=click) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [409, 21000]
    assert org_row(client, north)["credits"] == 21000
    assert len(events(client, north)) == 1 and org_row(client, north)["plan_seq"] == 1
    # the same through the console: a second click with what the window saw is refused, and says why
    again = give(desk, north, team_plan, expect=0)
    assert again.status_code == 409 and again.json()["detail"] == org_plan.CHANGED
    assert org_row(client, north)["credits"] == 21000
    # after a reload (the new number) the plan can be given again: a second purchase
    assert give(desk, north, team_plan, expect=1).status_code == 200
    assert org_row(client, north)["credits"] == 42000 and org_row(client, north)["plan_seq"] == 2


def test_the_console_must_say_what_it_saw(client):
    north, desk, team_plan, _ = setup(client)
    missing = desk.post("/api/admin/organizations/%s/credits" % north, json={"plan": team_plan, "note": "x"})
    assert missing.status_code == 400
    assert give(desk, north, team_plan, note="").status_code == 400          # a note, as for any change
    # the plan changed in Pricing while the window was open: refused, nothing given
    assert give(desk, north, team_plan, amount=20000).status_code == 409
    assert give(desk, north, team_plan, price_inr=999).status_code == 409
    # both are always asked for, as finite numbers; a plan id is a number, never true or false
    assert give(desk, north, team_plan, amount=None).status_code == 400
    assert give(desk, north, team_plan, price_inr=None).status_code == 400
    assert give(desk, north, True).status_code == 400
    assert give(desk, north, team_plan, amount=True).status_code == 400
    assert give(desk, north, team_plan, expect=False).status_code == 400
    for bad in ('"NaN"', "NaN", "Infinity", "-Infinity", '"1e400"'):
        for field in ("amount", "price_inr"):
            body = '{"plan": %d, "note": "x", "expect": 0, "amount": 21000, "price_inr": 1999}' % team_plan
            body = body.replace('"%s": %s' % (field, "21000" if field == "amount" else "1999"), '"%s": %s' % (field, bad))
            sent = desk.post("/api/admin/organizations/%s/credits" % north, content=body, headers={"content-type": "application/json"})
            assert sent.status_code == 400, (field, bad, sent.text)
    assert org_row(client, north)["credits"] == 0 and org_row(client, north)["plan_name"] is None


def test_a_plan_has_its_own_cap_apart_from_a_free_amount(client):
    north, desk, _, _ = setup(client)
    # 20,000,000 credits: more than a free amount may be (people.MOST_CREDITS), within what Pricing allows a plan
    big = add_plan(desk, name="Network", price_inr=9999999, credits=200_000_000)
    assert desk.post("/api/admin/organizations/%s/credits" % north, json={"amount": 200_000_000, "note": "x"}).status_code == 400
    given = give(desk, north, big, note="Network plan", amount=200_000_000, price_inr=9999999)
    assert given.status_code == 200, given.text
    assert org_row(client, north)["credits"] == 200_000_000
    # a plan over the most a plan may give (only possible written straight into the table) is refused, saying why
    with as_everyone():
        client.app.state.db.run("UPDATE credit_packages SET credits = 1500000000, bonus_credits = 1000000000 WHERE id = ?", (big,))
    over = give(desk, north, big, expect=1, amount=2_500_000_000, price_inr=9999999)
    assert over.status_code == 400 and "at most 200,000,000 credits" in over.json()["detail"]
    assert "250,000,000 credits" in over.json()["detail"]
    assert org_row(client, north)["credits"] == 200_000_000 and org_row(client, north)["plan_seq"] == 1
    # the same cap when org_plan.give is called without the console's window
    with pytest.raises(HTTPException) as refused:
        org_plan.give(client.app.state.db, client.app.state.credits, org_row(client, north)["id"], big,
                      user_id(client, ADMIN["email"]), "x", 1, 2_500_000_000, 9999999)
    assert refused.value.status_code == 400


def test_a_plan_name_longer_than_300_characters_is_refused_and_pricing_keeps_300(client):
    north, desk, team_plan, _ = setup(client)
    kept = add_plan(desk, name="N" * 400, price_inr=1, credits=10)
    with as_everyone():
        assert len(client.app.state.db.one("SELECT name FROM credit_packages WHERE id = ?", (kept,))["name"]) == 300
        client.app.state.db.run("UPDATE credit_packages SET name = ? WHERE id = ?", ("L" * 301, team_plan))
    long = give(desk, north, team_plan)
    assert long.status_code == 400 and "300 characters" in long.json()["detail"]
    assert org_row(client, north)["credits"] == 0 and org_row(client, north)["plan_name"] is None
    assert give(desk, north, kept, note="x", amount=10, price_inr=1).status_code == 200   # 300 exactly: given
    assert org_row(client, north)["plan_name"] == "N" * 300


def test_the_date_given_is_said_in_the_studios_time_zone(client):
    north, desk, team_plan, _ = setup(client)
    db = client.app.state.db
    # 31 December 2026, 20:00 UTC: already 1 January 2027 in the studio's zone (Asia/Kolkata)
    org_plan.give(db, client.app.state.credits, org_row(client, north)["id"], team_plan, user_id(client, ADMIN["email"]),
                  "x", 0, 21000, 1999, now=1798747200)
    assert db.time_zone == "Asia/Kolkata"
    assert detail(desk, north)["plan"]["given_words"] == "1 January 2027"
    row = next(o for o in desk.get("/api/admin/organizations").json()["organizations"] if o["ref"] == north)
    assert row["plan_given_words"] == "1 January 2027"
    as_(client, ADMIN)
    assert client.get("/api/orgs/%s/credits" % north).json()["plan"]["given_words"] == "1 January 2027"
    as_(client, CAT)
    assert "given_words" not in client.get("/api/orgs/%s/credits" % north).json()["plan"]


def test_a_deleted_organizations_plan_is_not_given_or_cleared(client):
    north, desk, team_plan, _ = setup(client)
    assert give(desk, north, team_plan).status_code == 200
    with as_everyone():
        client.app.state.db.run("UPDATE organizations SET deleted = now() WHERE ref = ?", (north,))
    org_id = org_row(client, north)["id"]
    for call in (lambda: org_plan.clear(client.app.state.db, client.app.state.credits, org_id, 1),
                 lambda: org_plan.give(client.app.state.db, client.app.state.credits, org_id, team_plan,
                                       user_id(client, ADMIN["email"]), "x", 1, 21000, 1999)):
        with pytest.raises(HTTPException) as refused:
            call()
        assert refused.value.status_code == 404
    assert org_row(client, north)["plan_name"] == "Team" and org_row(client, north)["credits"] == 21000


def test_a_free_top_up_and_taking_credits_leave_the_plan(client):
    north, desk, team_plan, _ = setup(client)
    assert give(desk, north, team_plan).status_code == 200
    before = detail(desk, north)
    added = desk.post("/api/admin/organizations/%s/credits" % north, json={"amount": 500, "note": "top-up"})
    assert added.status_code == 200 and added.json()["credits"] == 21500 and "plan" not in added.json()
    taken = desk.post("/api/admin/organizations/%s/credits" % north, json={"amount": -30000, "note": "back"})
    assert taken.status_code == 200 and taken.json()["credits"] == 0
    after = detail(desk, north)
    assert after["plan"] == before["plan"] and after["plan_seq"] == before["plan_seq"] == 1


def test_clearing_takes_the_plan_away_and_keeps_the_balance(client):
    north, desk, team_plan, _ = setup(client)
    assert give(desk, north, team_plan).status_code == 200
    stale = desk.post("/api/admin/organizations/%s/plan/clear" % north, json={"expect": 0})
    assert stale.status_code == 409
    cleared = desk.post("/api/admin/organizations/%s/plan/clear" % north, json={"expect": 1})
    assert cleared.status_code == 200 and cleared.json() == {"cleared": True}
    org = detail(desk, north)
    assert org["plan"] is None and org["credits"] == 21000 and org["plan_seq"] == 2
    assert len(events(client, north)) == 1                                   # no credit event for clearing
    audit = [(e["action"], e["detail"]) for e in desk.get("/api/admin/audit").json()["entries"]]
    assert ("Cleared an organization's plan", "Team") in audit
    # clearing none: nothing changes, nothing is written
    assert desk.post("/api/admin/organizations/%s/plan/clear" % north, json={"expect": 2}).json() == {"cleared": False}
    assert detail(desk, north)["plan_seq"] == 2
    as_(client, CAT)
    assert client.get("/api/orgs/%s/credits" % north).json()["plan"] is None


def test_a_plan_renamed_repriced_switched_off_or_deleted_later_stays_as_it_was_given(client):
    north, desk, team_plan, starter = setup(client)
    assert give(desk, north, team_plan).status_code == 200
    kept = detail(desk, north)["plan"]
    desk.put("/api/admin/pricing/packages/%d" % team_plan, json={"name": "Team Plus", "price_inr": 2999, "credits": 30000,
                                                                   "bonus_credits": 0})
    assert detail(desk, north)["plan"] == kept
    desk.put("/api/admin/pricing/packages/%d" % team_plan, json={"active": False})
    assert detail(desk, north)["plan"] == kept
    # switched off: no longer offered, so it can't be given again; the cards no longer show it, Current plan still does
    assert give(desk, north, team_plan, expect=1).json()["detail"] == org_plan.NOT_OFFERED
    as_(client, CAT)
    assert [p["id"] for p in client.get("/api/credit-plans").json()["plans"]] == [starter]
    assert client.get("/api/orgs/%s/credits" % north).json()["plan"]["name"] == "Team"
    desk.delete("/api/admin/pricing/packages/%d" % team_plan)
    after = detail(desk, north)["plan"]
    assert after == dict(kept, id=None) and org_row(client, north)["credits"] == 21000


def test_everyone_sees_the_name_and_credits_only_the_owner_the_price_and_date(client):
    north, desk, team_plan, _ = setup(client)
    assert give(desk, north, team_plan).status_code == 200
    as_(client, ADMIN)
    plan = client.get("/api/orgs/%s/credits" % north).json()["plan"]
    assert set(plan) == {"id", "name", "credits", "bonus_credits", "price_inr", "given", "given_words"}
    as_(client, BOB)   # a Manager (stored 'admin'), Task 32: as a Creator sees it
    assert set(client.get("/api/orgs/%s/credits" % north).json()["plan"]) == {"id", "name", "credits", "bonus_credits"}
    as_(client, CAT)
    answer = client.get("/api/orgs/%s/credits" % north)
    plan = answer.json()["plan"]
    assert plan == {"id": team_plan, "name": "Team", "credits": 20000, "bonus_credits": 1000}
    assert "price_inr" not in answer.text and "given" not in answer.text and "1999" not in answer.text
    # the live message carries each person's own standing: a Member's has no price or date either
    standings = client.app.state.credits.standings(user_id(client, CAT["email"]))
    assert set(standings[north]["plan"]) == {"id", "name", "credits", "bonus_credits"}
    assert "1999" not in json.dumps(standings)
    # the list prices on the cards stay for every signed-in person
    assert [p["price_inr"] for p in client.get("/api/credit-plans").json()["plans"]] == [499, 1999]
    # someone in no organization sees no organization's plan
    as_(client, DAN)
    assert client.get("/api/orgs/%s/credits" % north).status_code == 404
    client.post("/api/auth/logout")
    assert client.get("/api/orgs/%s/credits" % north).status_code == 401


def test_only_a_studio_admin_gives_or_clears_a_plan(client):
    north, desk, team_plan, _ = setup(client)
    for who in (BOB, CAT):   # not even the organization's Admin, from the studio or with a console sign-in
        as_(client, who)
        assert client.post("/api/admin/organizations/%s/credits" % north,
                           json={"plan": team_plan, "note": "x", "expect": 0}).status_code in (401, 403, 404)
        assert client.post("/api/admin/organizations/%s/plan/clear" % north, json={"expect": 0}).status_code in (401, 403, 404)
        assert client.get("/api/admin/pricing/packages/active").status_code in (401, 403, 404)
    assert org_row(client, north)["credits"] == 0 and org_row(client, north)["plan_name"] is None


def test_no_plans(client):
    north, _, _ = team(client)
    desk = console(client)
    assert desk.get("/api/admin/pricing/packages/active").json() == {"plans": []}
    assert give(desk, north, 999999).json()["detail"] == org_plan.NOT_OFFERED
    assert give(desk, north, "x").status_code == 400
    as_(client, ADMIN)
    assert client.get("/api/orgs/%s/credits" % north).json()["plan"] is None
    assert detail(desk, north)["plan"] is None and detail(desk, north)["plan_seq"] == 0


def test_the_console_lists_only_the_plans_on_offer(client):
    north, desk, team_plan, starter = setup(client)
    add_plan(desk, name="Old", price_inr=99, credits=1000, active=False)
    assert [p["id"] for p in desk.get("/api/admin/pricing/packages/active").json()["plans"]] == [starter, team_plan]


def test_the_plan_stays_behind_the_organizations_row_level_security(client):
    north, desk, team_plan, _ = setup(client)
    assert give(desk, north, team_plan).status_code == 200
    db = client.app.state.db
    with psycopg.connect(db.url) as conn:   # a request acting for Cat, not widened by the server
        conn.execute("SELECT set_config('app.user_id', %s, false)", (str(user_id(client, CAT["email"])),))
        assert conn.execute("SELECT plan_name, plan_price_inr FROM organizations").fetchall() == []
        forced = conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'organizations'").fetchone()
    assert forced == (True, True)


def test_0047_up_down_up_with_old_organizations(scratch):  # noqa: F811
    def columns():
        with psycopg.connect(scratch) as conn:
            return {r[0] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'organizations' AND column_name LIKE 'plan%'")}

    schema.upgrade(scratch, "0046")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO organizations (ref, name, created, credits) VALUES ('ORGaaaaaaaaaaaaa', 'Old one', now(), 21000)")
        conn.execute("INSERT INTO credit_packages (name, price_inr, credits, bonus_credits, created) VALUES ('Team', 1999, 20000, 1000, now())")
    schema.upgrade(scratch, "0047")
    want = {"plan_id", "plan_name", "plan_price_inr", "plan_credits", "plan_bonus", "plan_given", "plan_given_by", "plan_seq"}
    assert columns() == want
    named = {"organizations_plan_id_fkey", "organizations_plan_name_length", "organizations_plan_price_inr_check",
             "organizations_plan_credits_check", "organizations_plan_bonus_check", "organizations_plan_given_by_fkey",
             "organizations_plan_seq_check", "organizations_plan_whole"}

    def constraints():
        with psycopg.connect(scratch) as conn:
            return {r[0] for r in conn.execute("SELECT conname FROM pg_constraint WHERE conrelid = 'organizations'::regclass "
                                                "AND contype IN ('c', 'f') AND conname LIKE 'organizations_plan%'")}

    assert constraints() == named
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        # an old organization has no plan (none is guessed), and its balance is as it was
        assert conn.execute("SELECT credits, plan_id, plan_name, plan_given, plan_seq FROM organizations").fetchall() == [
            (21000, None, None, None, 0)]
        # all of a plan or none of it
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE organizations SET plan_name = 'Team'")
        plan = conn.execute("SELECT id FROM credit_packages").fetchone()[0]
        conn.execute("UPDATE organizations SET plan_id = %s, plan_name = 'Team', plan_price_inr = 1999, plan_credits = 20000, "
                     "plan_bonus = 1000, plan_given = now(), plan_seq = 1", (plan,))
        conn.execute("DELETE FROM credit_packages")                          # the plan deleted: what was given stays
        assert conn.execute("SELECT plan_id, plan_name FROM organizations").fetchone() == (None, "Team")
        forced = conn.execute("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'organizations'").fetchone()[0]
    assert forced is True
    schema.downgrade(scratch, "0046")
    assert columns() == set() and constraints() == set()
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT name, credits FROM organizations").fetchall() == [("Old one", 21000)]
    schema.upgrade(scratch, "0047")
    assert columns() == want and constraints() == named
