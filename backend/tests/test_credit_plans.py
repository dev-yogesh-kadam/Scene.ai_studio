"""Task 15 (12-plan-and-credits-page.md): the Plan and credits page's plans. Only active plans, only what a card shows,
for signed-in people; the console's routes stay for Studio admins; one Popular at most; credits stored as units and
shown as credits; the suggested plans made once, also with two clicks at once; a plan never changes a balance; and
migration 0044 up, down and up."""

import threading
import time

import psycopg
import pytest

from orgs_help import org_balance
from scene import credit_plans, schema, units
from scene.db import as_everyone
from test_api import console, register
from test_org_credits import grant, team
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import CAT, as_

CARD_KEYS = {"id", "name", "price_inr", "credits", "bonus_credits", "description", "popular"}


def add(desk, **plan):
    found = desk.post("/api/admin/pricing/packages", json=plan)
    assert found.status_code == 200, found.text
    return found.json()["id"]


def plans(client):
    found = client.get("/api/credit-plans")
    assert found.status_code == 200, found.text
    return found.json()["plans"]


def test_only_active_plans_lowest_price_first_and_only_what_a_card_shows(client):
    register(client)
    desk = console(client)
    assert plans(client) == []                                              # none: the page says "coming soon"
    big = add(desk, name="Studio", price_inr=4999, credits=50000, bonus_credits=5000, description="For bigger projects")
    small = add(desk, name="Starter", price_inr=499, credits=5000)
    hidden = add(desk, name="Old", price_inr=99, credits=1000, active=False)
    shown = plans(client)
    assert [p["id"] for p in shown] == [small, big] and hidden not in [p["id"] for p in shown]
    assert all(set(p) == CARD_KEYS for p in shown)                          # no "active", no "created"
    assert shown[1] == {"id": big, "name": "Studio", "price_inr": 4999, "credits": 50000, "bonus_credits": 5000,
                        "description": "For bigger projects", "popular": False}
    desk.put("/api/admin/pricing/packages/%d" % big, json={"active": False})   # switched off: gone from the page
    assert [p["id"] for p in plans(client)] == [small]


def test_signed_out_gets_nothing_and_a_normal_person_cannot_change_a_plan(client):
    team(client)                       # Ada is the Studio admin; Cat is a Member of North Films
    desk = console(client)
    plan = add(desk, name="Starter", price_inr=499, credits=5000)
    as_(client, CAT)
    assert len(plans(client)) == 1                                          # signed in: the plans
    # the console's routes are the Studio admin's: the studio's sign-in doesn't open them, nor a console sign-in of a
    # person who is no admin
    assert client.post("/api/admin/pricing/packages", json={"name": "Mine", "price_inr": 1, "credits": 10}).status_code in (401, 403, 404)
    assert client.put("/api/admin/pricing/packages/%d" % plan, json={"price_inr": 1}).status_code in (401, 403, 404)
    assert client.post("/api/admin/pricing/packages/suggested").status_code in (401, 403, 404)
    other = client.console
    other.post("/api/console/logout")
    other.post("/api/console/login", json={"email": CAT["email"], "password": CAT["password"]})
    assert other.put("/api/admin/pricing/packages/%d" % plan, json={"price_inr": 1}).status_code in (401, 403)
    assert other.post("/api/admin/pricing/packages/suggested").status_code in (401, 403)
    client.post("/api/auth/logout")
    assert client.get("/api/credit-plans").status_code == 401
    with as_everyone():
        assert client.app.state.db.one("SELECT price_inr FROM credit_packages WHERE id = ?", (plan,))["price_inr"] == 499


def test_one_popular_plan_at_most(client):
    register(client)
    desk = console(client)
    first = add(desk, name="Team", price_inr=1999, credits=20000, popular=True)
    second = add(desk, name="Studio", price_inr=4999, credits=50000, popular=True)   # takes the mark
    assert [(p["id"], p["popular"]) for p in plans(client)] == [(first, False), (second, True)]
    desk.put("/api/admin/pricing/packages/%d" % first, json={"popular": True})
    assert [(p["id"], p["popular"]) for p in plans(client)] == [(first, True), (second, False)]
    desk.put("/api/admin/pricing/packages/%d" % first, json={"popular": False})
    assert not any(p["popular"] for p in plans(client))
    with pytest.raises(Exception), as_everyone():   # the database itself refuses a second mark
        client.app.state.db.run("UPDATE credit_packages SET popular = 1")


def test_moving_the_popular_mark_names_both_plans_in_the_audit_log(client):
    register(client)
    desk = console(client)
    add(desk, name="Starter", price_inr=499, credits=5000, popular=True)
    team_plan = add(desk, name="Team", price_inr=1999, credits=20000)
    desk.put("/api/admin/pricing/packages/%d" % team_plan, json={"popular": True})
    lines = [(e["action"], e["target"], e["detail"]) for e in desk.get("/api/admin/audit").json()["entries"]]
    assert ("Changed a credit package", "Team", "Marked Popular; taken from Starter") in lines
    desk.put("/api/admin/pricing/packages/%d" % team_plan, json={"description": "Weekly"})   # no mark moved: no words
    lines = [(e["action"], e["target"], e["detail"]) for e in desk.get("/api/admin/audit").json()["entries"]]
    assert ("Changed a credit package", "Team", "") in lines


def test_a_switched_off_plan_loses_its_popular_mark(client):
    register(client)
    desk = console(client)
    shown = add(desk, name="Starter", price_inr=499, credits=5000)
    team_plan = add(desk, name="Team", price_inr=1999, credits=20000, popular=True)
    desk.put("/api/admin/pricing/packages/%d" % team_plan, json={"active": False})
    with as_everyone():
        assert client.app.state.db.one("SELECT popular FROM credit_packages WHERE id = ?", (team_plan,))["popular"] == 0
    assert [(p["id"], p["popular"]) for p in plans(client)] == [(shown, False)]
    # switched on again, it stays unmarked until an admin marks it; marking a plan that is off gives it no mark and
    # takes none from another
    desk.put("/api/admin/pricing/packages/%d" % shown, json={"popular": True})
    desk.put("/api/admin/pricing/packages/%d" % team_plan, json={"popular": True})            # still off
    with as_everyone():
        marks = {r["id"]: r["popular"] for r in client.app.state.db.all("SELECT id, popular FROM credit_packages")}
    assert marks == {shown: 1, team_plan: 0}
    hidden = add(desk, name="Old", price_inr=99, credits=1000, active=False, popular=True)      # made off and marked
    with as_everyone():
        assert client.app.state.db.one("SELECT popular FROM credit_packages WHERE id = ?", (hidden,))["popular"] == 0
    assert [p["name"] for p in plans(client) if p["popular"]] == ["Starter"]


def test_two_admins_marking_two_plans_popular_at_once_the_second_gets_a_409(client):
    register(client)
    desk = console(client)
    first = add(desk, name="Starter", price_inr=499, credits=5000)
    second = add(desk, name="Team", price_inr=1999, credits=20000)
    db = client.app.state.db
    # the first admin's change, not yet committed, on a connection of its own
    other = psycopg.connect(db.url)
    other.execute("SELECT set_config('app.user_id', 'all', false)")
    other.execute("UPDATE credit_packages SET popular = 0 WHERE popular = 1 AND id <> %s", (first,))
    other.execute("UPDATE credit_packages SET popular = 1 WHERE id = %s", (first,))
    answers = []
    second_admin = threading.Thread(target=lambda: answers.append(
        desk.put("/api/admin/pricing/packages/%d" % second, json={"popular": True})))
    second_admin.start()
    try:
        # the second admin's write waits on the first's at the index; only then does the first commit
        with psycopg.connect(db.url, autocommit=True) as watch:
            for _ in range(200):
                waiting = watch.execute("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                                        "AND query ILIKE '%%credit_packages%%'").fetchone()[0]
                if waiting:
                    break
                time.sleep(0.05)
            assert waiting, "the second write never waited on the first"
        other.commit()
    finally:
        second_admin.join(30)
        other.close()
    assert answers[0].status_code == 409
    assert answers[0].json()["detail"] == "Another plan was just marked Popular: reload."
    assert [(p["id"], p["popular"]) for p in plans(client)] == [(first, True), (second, False)]


def test_a_description_is_one_short_line(client):
    register(client)
    desk = console(client)
    too_long = desk.post("/api/admin/pricing/packages", json={"name": "Long", "price_inr": 1, "credits": 10, "description": "x" * 121})
    assert too_long.status_code == 400 and "120" in too_long.json()["detail"]
    plan = add(desk, name="Short", price_inr=1, credits=10, description="  Two   words  ")
    assert plans(client)[0]["description"] == "Two words" and plans(client)[0]["id"] == plan


def test_credits_are_stored_as_units_and_shown_as_credits(client):
    register(client)
    desk = console(client)
    add(desk, name="Starter", price_inr=499, credits=5000)                 # the console types "500": 5,000 units
    card = plans(client)[0]
    assert card["credits"] == 5000 and units.shown(card["credits"]) == "500"
    assert units.shown(20000 + 1000) == "2,100" and units.shown(50000 + 5000) == "5,500"


def test_the_suggested_plans_preview_makes_nothing_and_confirming_makes_them_once(client):
    register(client)
    desk = console(client)
    preview = desk.get("/api/admin/pricing/packages/suggested").json()
    assert preview["exists"] is False and plans(client) == []               # a preview creates nothing
    assert [(p["name"], p["price_inr"], units.shown(p["credits"] + p["bonus_credits"]), p["popular"]) for p in preview["plans"]] == [
        ("Starter", 499, "500", False), ("Team", 1999, "2,100", True), ("Studio", 4999, "5,500", False)]
    made = desk.post("/api/admin/pricing/packages/suggested").json()["made"]
    assert len(made) == 3
    assert desk.post("/api/admin/pricing/packages/suggested").json()["made"] == []   # a second click: nothing more
    assert desk.get("/api/admin/pricing/packages/suggested").json()["exists"] is True
    shown = plans(client)
    assert [(p["name"], p["price_inr"], units.shown(p["credits"] + p["bonus_credits"])) for p in shown] == [
        ("Starter", 499, "500"), ("Team", 1999, "2,100"), ("Studio", 4999, "5,500")]
    assert [p["name"] for p in shown if p["popular"]] == ["Team"]
    assert all(p["description"] and len(p["description"]) <= 120 for p in shown)
    audit = [e["action"] for e in desk.get("/api/admin/audit").json()["entries"]]
    assert audit.count("Added the suggested credit plans") == 1


def test_the_suggested_plans_are_made_once_with_two_clicks_at_once(client):
    register(client)
    db = client.app.state.db
    results, start = [], threading.Barrier(2)

    def click():
        start.wait()
        results.append(credit_plans.add_suggested(db))

    threads = [threading.Thread(target=click) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(len(r) for r in results) == [0, 3]
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM credit_packages")["n"] == 3


def test_the_suggested_plans_are_not_made_when_a_plan_exists(client):
    register(client)
    desk = console(client)
    add(desk, name="Mine", price_inr=100, credits=1000, active=False)       # even one switched off
    assert desk.get("/api/admin/pricing/packages/suggested").json()["exists"] is True
    assert desk.post("/api/admin/pricing/packages/suggested").json()["made"] == []
    assert plans(client) == []


def test_changing_or_switching_off_a_plan_changes_no_balance(client):
    north, _, _ = team(client)
    grant(client, north, 5000)
    before = org_balance(client, north)
    with as_everyone():
        events = client.app.state.db.one("SELECT COUNT(*) AS n FROM credit_events")["n"]
    desk = console(client)
    desk.post("/api/admin/pricing/packages/suggested")
    for plan in plans(client):
        desk.put("/api/admin/pricing/packages/%d" % plan["id"], json={"price_inr": 1, "credits": 10, "active": False})
    desk.delete("/api/admin/pricing/packages/%d" % plan["id"])
    assert org_balance(client, north) == before
    with as_everyone():
        assert client.app.state.db.one("SELECT COUNT(*) AS n FROM credit_events")["n"] == events


def test_a_members_page_data_holds_nobody_elses_use(client):
    north, _, _ = team(client)
    grant(client, north, 5000)
    as_(client, CAT)
    mine = client.get("/api/orgs/%s/credits" % north).json()          # the page's "Your credits"
    # the balance and Cat's own use and limits; no list of people, no organization total
    assert {"people", "totals", "everyone", "org_used"}.isdisjoint(mine)
    assert mine["role"] == "member" and mine["used_today"] == 0
    assert all(set(p) == CARD_KEYS for p in plans(client))


def test_0044_up_down_up(scratch):  # noqa: F811
    def columns():
        with psycopg.connect(scratch) as conn:
            return {r[0] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'credit_packages'").fetchall()}

    schema.upgrade(scratch, "0044")
    assert {"description", "popular"} <= columns()
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO credit_packages (name, price_inr, credits, created, popular) VALUES ('A', 1, 10, now(), 1)")
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute("INSERT INTO credit_packages (name, price_inr, credits, created, popular) VALUES ('B', 2, 20, now(), 1)")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO credit_packages (name, price_inr, credits, created, description) VALUES ('C', 3, 30, now(), %s)",
                         ("x" * 121,))
    schema.downgrade(scratch, "0043")
    assert not {"description", "popular"} & columns()
    with psycopg.connect(scratch) as conn:   # the plan itself stays
        assert conn.execute("SELECT name FROM credit_packages").fetchall() == [("A",)]
    schema.upgrade(scratch, "0044")
    assert {"description", "popular"} <= columns()
