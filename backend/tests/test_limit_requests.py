"""Asking for more, and usage (Task 6: 2-video-links-and-organizations.md Part 4): a person stopped by a limit asks for
more; the Owner (Task 32: the Owner only) allows it until the day or month ends, change the limit for good, or
decline. Approving raises only a limit. The usage page counts as the limits do. Migration 0041."""

import threading

import psycopg
import pytest
from fastapi import HTTPException

from orgs_help import org_balance, put_in_org, user_id
from scene import credits as credits_module, limit_requests, org_usage, schema
from scene.credits import OverCap
from scene.db import as_everyone
from test_api import ADMIN, register
from test_org_credits import DAN, EVE, at, db_of, grant, money_check, org_row, payer, set_limits, team
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, as_ as sign_in


pytestmark = pytest.mark.unfunded

FRED = {"name": "Fred", "email": "fred@example.com", "password": "correct horse 6"}


def as_(client, who):
    """Sign in as `who`. These tests change people often: the sign-in limit per address (20 in 5 minutes, against
    password guessing) is forgotten first, as a new test client would."""
    hits = getattr(client.app.state.limits, "hits", None)
    if hits is not None:
        for key in [k for k in hits if k.startswith("login|")]:
            del hits[key]
    sign_in(client, who)


def ask(client, ref, who, period="day", amount=100, note=""):
    as_(client, who)
    return client.post("/api/orgs/{}/requests".format(ref), json={"period": period, "amount": amount, "note": note})


def requests_of(client, ref, who):
    as_(client, who)
    return client.get("/api/orgs/{}/requests".format(ref))


def decide(client, ref, who, request_id, choice="allow", amount=None):
    as_(client, who)
    body = {"choice": choice} if amount is None else {"choice": choice, "amount": amount}
    return client.post("/api/orgs/{}/requests/{}".format(ref, request_id), json=body)


def count(client, ref, who):
    as_(client, who)
    return next(o for o in client.get("/api/orgs").json()["orgs"] if o["ref"] == ref)["requests"]


def member_row(client, ref, who):
    with as_everyone():
        return db_of(client).one("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ?",
                                 (org_row(client, ref)["id"], user_id(client, who["email"])))


# ---------------------------------------------------------------- who may ask, see and decide


def test_who_may_see_and_decide_each_request(client):
    north, south, film = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100, admin_day=200)
    register(client, **FRED, org=False)
    as_(client, ADMIN)
    put_in_org(client, north, FRED, role="manager")   # a second Manager (Bob is one too)

    made = ask(client, north, CAT, note="The trailer needs two more shots.")
    assert made.status_code == 200, made.text
    cat_request = made.json()["mine"]
    assert (cat_request["state"], cat_request["amount"], cat_request["period"]) == ("waiting", 100, "day")
    # a Creator's request goes to the Owner only (Task 32: Managers decide no requests)
    found = requests_of(client, north, ADMIN).json()["waiting"]
    assert [r["id"] for r in found] == [cat_request["id"]]
    assert found[0]["note"] == "The trailer needs two more shots." and found[0]["name"] == "Cat"
    assert count(client, north, ADMIN) == 1
    for manager in (BOB, FRED):
        assert requests_of(client, north, manager).json()["waiting"] == [] and count(client, north, manager) == 0
    assert requests_of(client, north, CAT).json() == {"waiting": [], "mine": cat_request, "mine_places": []}   # her own only, never to decide (Task 14: module requests apart)
    assert count(client, north, CAT) == 0
    for outsider in (EVE, DAN):   # another organization's people, and someone in none, see nothing
        assert requests_of(client, north, outsider).status_code == 404
        assert ask(client, north, outsider).status_code == 404
        assert decide(client, north, outsider, cat_request["id"]).status_code == 404
    # a Manager's request goes to the Owner only
    bob_request = ask(client, north, BOB).json()["mine"]
    assert [r["id"] for r in requests_of(client, north, ADMIN).json()["waiting"]] == [cat_request["id"], bob_request["id"]]
    assert count(client, north, ADMIN) == 2
    assert decide(client, north, FRED, bob_request["id"]).status_code == 403          # a Manager decides nothing
    assert decide(client, north, FRED, cat_request["id"]).status_code == 403
    assert decide(client, north, CAT, cat_request["id"]).status_code == 403           # a Creator decides nothing
    assert decide(client, north, BOB, bob_request["id"]).status_code == 403           # nobody their own
    assert decide(client, south, EVE, cat_request["id"]).status_code == 404           # not South's request
    assert decide(client, north, ADMIN, cat_request["id"]).status_code == 200
    assert decide(client, north, ADMIN, bob_request["id"], "decline").status_code == 200
    assert count(client, north, ADMIN) == 0
    with as_everyone():
        actions = [r["action"] for r in db_of(client).all("SELECT action FROM audit_log ORDER BY id")]
    assert actions.count("Asked for a higher limit") == 2 and actions.count("Decided a request for a higher limit") == 2


def test_asking_again_updates_the_one_waiting_request_and_what_can_not_be_asked(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    first = ask(client, north, CAT, amount=50).json()["mine"]
    again = ask(client, north, CAT, amount=80, note="Two shots").json()["mine"]
    assert again["id"] == first["id"] and (again["amount"], again["note"], again["asks"]) == (80, "Two shots", 2)
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM limit_requests")["n"] == 1
    assert ask(client, north, CAT, note="x" * 201).status_code == 400                 # a note is at most 200 characters
    assert ask(client, north, CAT, amount=0).status_code == 400
    assert ask(client, north, CAT, period="year").status_code == 400
    no_month = ask(client, north, CAT, period="month")                                 # she has no monthly limit
    assert no_month.status_code == 409 and "no monthly limit" in no_month.json()["detail"]
    assert ask(client, north, ADMIN).status_code == 403                                # the Owner has no limit
    # the balance is what stops her: a higher limit won't help
    with as_everyone():
        db_of(client).run("UPDATE organizations SET credits = 60 WHERE ref = ?", (north,))
    client.app.state.limits.hits.clear()   # seven asks so far: past how often one may ask (its own test below)
    refused = ask(client, north, CAT)
    assert refused.status_code == 409 and refused.json()["detail"] == "A higher limit won't help: North Films has 6 credits left. Ask its owner."   # Task 8: the words say credits (10 stored units each)


def test_asking_is_limited_in_how_often(client):
    north, _, _ = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    as_(client, CAT)
    answers = [client.post("/api/orgs/{}/requests".format(north), json={"period": "day", "amount": 10 + n}).status_code
               for n in range(8)]
    assert answers[:6] == [200] * 6 and answers[6:] == [429, 429]


# ---------------------------------------------------------------- deciding: only a limit changes, and it ends by itself


def test_allowing_for_today_raises_only_the_limit_and_ends_at_midnight(client, monkeypatch):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-30 12:00"))   # 17:30 on 30 December in India
    cat = payer(client, north, CAT, film)
    credits.charge(cat, 100, "generation")
    with pytest.raises(OverCap) as stopped:
        credits.charge(cat, 60, "generation")
    assert stopped.value.limit == {"period": "day", "org": north, "need": 60, "left": 0}
    request = ask(client, north, CAT, amount=60).json()["mine"]
    before = org_balance(client, north)
    done = decide(client, north, ADMIN, request["id"], "allow", amount=80)   # the amount changed before approving
    assert done.status_code == 200, done.text
    assert done.json()["request"]["state"] == "allowed" and done.json()["request"]["granted"] == 80
    assert org_balance(client, north) == before == 900                       # no credit moved
    standing = credits.standing(cat.org_id, cat.user_id)
    assert (standing["day_limit"], standing["left_today"], standing["day_raise"]) == (180, 80, 80)
    assert credits.charge(cat, 60, "generation")                              # she goes on
    assert member_row(client, north, CAT)["day_rule"] == "role"              # her limit as set is unchanged
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-30 18:30"))   # midnight in India
    standing = credits.standing(cat.org_id, cat.user_id)
    assert (standing["day_limit"], standing["left_today"], standing["day_raise"]) == (100, 100, 0)   # the old limit is back
    assert credits.charge(cat, 100, "generation")
    with pytest.raises(OverCap):
        credits.charge(cat, 1, "generation")
    money_check(client)


def test_allowing_for_this_month_ends_on_the_first(client, monkeypatch):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    set_limits(client, north, member_month=100)
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-31 18:00"))   # 23:30 on 31 December in India
    cat = payer(client, north, CAT, film)
    credits.charge(cat, 100, "generation")
    request = ask(client, north, CAT, period="month", amount=50).json()["mine"]
    assert decide(client, north, ADMIN, request["id"], "allow").status_code == 200
    assert credits.standing(cat.org_id, cat.user_id)["month_limit"] == 150
    assert credits.charge(cat, 50, "generation")
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-31 18:30"))   # 1 January in India
    standing = credits.standing(cat.org_id, cat.user_id)
    assert (standing["month_limit"], standing["left_month"]) == (100, 100)
    assert org_balance(client, north) == 850
    money_check(client)


def test_changing_the_limit_for_good_and_declining(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    request = ask(client, north, CAT, amount=40).json()["mine"]
    done = decide(client, north, ADMIN, request["id"], "for_good")
    assert done.status_code == 200 and done.json()["request"]["decision"] == "for_good"
    row = member_row(client, north, CAT)
    assert (row["day_rule"], row["day_limit"], row["day_raise"]) == ("own", 140, None)
    assert decide(client, north, ADMIN, request["id"], "decline").status_code == 409   # decided already
    second = ask(client, north, CAT, amount=10).json()["mine"]
    assert second["id"] != request["id"]
    assert decide(client, north, ADMIN, second["id"], "decline").status_code == 200
    assert member_row(client, north, CAT)["day_limit"] == 140
    mine = requests_of(client, north, CAT).json()["mine"]
    assert (mine["state"], mine["decision"], mine["decided_by_name"]) == ("declined", "decline", "Ada")
    assert org_balance(client, north) == 1000


def test_a_daily_raise_is_still_stopped_by_the_monthly_limit(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    set_limits(client, north, member_day=100, member_month=120)
    cat = payer(client, north, CAT, film)
    credits.charge(cat, 100, "generation")
    request = ask(client, north, CAT, amount=100).json()["mine"]
    shown = requests_of(client, north, ADMIN).json()["waiting"][0]
    assert shown["still_stops"] == ["Their monthly limit would still stop them: 2 credits left this month."]   # Task 8: the words say credits (10 stored units each)
    assert shown["standing"]["left_month"] == 20
    assert decide(client, north, ADMIN, request["id"]).status_code == 200
    assert credits.standing(cat.org_id, cat.user_id)["month_limit"] == 120   # the monthly limit is not raised
    with pytest.raises(OverCap) as month:
        credits.charge(cat, 50, "generation")
    assert month.value.limit["period"] == "month"
    assert credits.charge(cat, 20, "generation")


def test_two_decisions_at_once_decide_it_once(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    request = ask(client, north, CAT, amount=50).json()["mine"]
    state = client.app.state
    org = {"id": org_row(client, north)["id"], "role": "owner", "name": "North Films"}
    deciders = [{"id": user_id(client, ADMIN["email"])}] * 8
    done, refused = [], []

    def one(who):
        try:
            done.append(limit_requests.decide(state.db, state.credits, org, who, request["id"], "allow"))
        except HTTPException as e:
            refused.append(e.status_code)

    threads = [threading.Thread(target=one, args=(who,)) for who in deciders]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(done) == 1 and refused == [409] * 7
    assert member_row(client, north, CAT)["day_raise"] == 50                # raised once, not eight times


def test_a_role_lost_since_and_a_person_who_left(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    request = ask(client, north, CAT).json()["mine"]
    put_in_org(client, north, BOB, role="member")                            # a Creator decides nothing
    assert decide(client, north, BOB, request["id"]).status_code == 403
    put_in_org(client, north, CAT, role="manager")                           # nor a Manager (Task 32): only the Owner
    put_in_org(client, north, BOB, role="manager")
    assert decide(client, north, BOB, request["id"]).status_code == 403
    as_(client, ADMIN)
    assert client.delete("/api/orgs/{}/members/{}".format(north, user_id(client, CAT["email"]))).status_code == 200
    with as_everyone():
        assert db_of(client).one("SELECT state FROM limit_requests WHERE id = ?", (request["id"],))["state"] == "withdrawn"
    assert decide(client, north, ADMIN, request["id"]).status_code == 409
    assert count(client, north, ADMIN) == 0


def test_handing_over_ends_the_new_owners_waiting_request(client):
    north, _, _ = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, admin_day=100)
    request = ask(client, north, BOB).json()["mine"]
    as_(client, ADMIN)
    assert client.post("/api/orgs/{}/hand-over".format(north), json={"user_id": user_id(client, BOB["email"])}).status_code == 200
    with as_everyone():
        assert db_of(client).one("SELECT state FROM limit_requests WHERE id = ?", (request["id"],))["state"] == "withdrawn"


def test_no_asking_in_an_organization_switched_off(client):
    north, _, _ = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    with as_everyone():
        db_of(client).run("UPDATE organizations SET switched_off = now() WHERE ref = ?", (north,))
    refused = ask(client, north, CAT)
    assert refused.status_code == 403 and refused.json()["detail"] == "North Films is switched off for now. Ask the Studio admin."


def test_a_request_gone_while_deciding_is_404_not_a_crash(client, monkeypatch):
    north, _, _ = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=100)
    request = ask(client, north, CAT).json()["mine"]
    state = client.app.state
    real = state.db.one

    def gone(sql, *args, **kwargs):   # the request's row vanishes between the first read and the lock
        if "FROM limit_requests WHERE id = ? FOR UPDATE" in sql:
            return None
        return real(sql, *args, **kwargs)
    monkeypatch.setattr(state.db, "one", gone)
    org = {"id": org_row(client, north)["id"], "role": "owner", "name": "North Films"}
    with pytest.raises(HTTPException) as found:
        limit_requests.decide(state.db, state.credits, org, {"id": user_id(client, ADMIN["email"])}, request["id"], "allow")
    assert found.value.status_code == 404


def test_an_agent_turn_stopped_by_a_limit_says_which(client):
    from scene import turns
    line = turns.error_line(OverCap("You have 0 credits left today in North Films. This needs 5.",
                                    {"period": "day", "org": "ORGx", "need": 5, "left": 0}))
    assert line["limit"] == {"period": "day", "org": "ORGx", "need": 5, "left": 0}
    assert "limit" not in turns.error_line(HTTPException(402, "North Films has 0 credits left."))


def test_a_plan_approval_stopped_by_a_limit_says_which(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=0)
    as_(client, CAT)
    made = client.post("/api/agent/plans", json={"project_id": film, "name": "Rain", "tab": "t1", "steps": [
        {"name": "Rain", "kind": "video", "settings": {"workflow": "video/@seedance_2_5", "values": {"2:value": "Rain."},
                                                     "options": {"resolution": "720p"}}}]})
    assert made.status_code == 200, made.text
    refused = client.post("/api/agent/plans/{}/approve".format(made.json()["id"]))
    assert refused.status_code == 429, refused.text
    assert refused.json()["limit"]["period"] == "day" and refused.json()["limit"]["org"] == north


def test_a_limit_stop_says_which_limit_for_ask_for_more(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 1000)
    set_limits(client, north, member_day=0)
    as_(client, CAT)
    stopped = client.post("/api/motion/render", json={"template": "title_card", "values": {"title": "Hi"}, "project_id": film})
    assert stopped.status_code == 429, stopped.text
    body = stopped.json()
    assert body["detail"].startswith("You have 0 credits left today in North Films. This needs ")
    assert body["limit"]["period"] == "day" and body["limit"]["org"] == north and body["limit"]["left"] == 0
    set_limits(client, north, member_day=None)
    with as_everyone():
        db_of(client).run("UPDATE organizations SET credits = 1 WHERE ref = ?", (north,))
    empty = client.post("/api/motion/render", json={"template": "title_card", "values": {"title": "Hi"}, "project_id": film})
    assert empty.status_code == 402 and "limit" not in empty.json()   # the balance: no limit to ask about


# ---------------------------------------------------------------- the usage page


def test_usage_equals_the_limit_counters_with_refunds(client, monkeypatch):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 5000)
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-20 06:00"))
    cat, bob = payer(client, north, CAT, film), payer(client, north, BOB, film)
    early = at("2026-12-20 06:00")
    credits.charge(cat, 300, "generation")
    credits.charge(bob, 120, "agent", model="claude-sonnet-5")
    monkeypatch.setattr(credits_module, "clock", lambda: at("2026-12-22 06:00"))   # a later day, the same month
    credits.charge(cat, 70, "generation")
    credits.refund(cat.org_id, cat.user_id, 300, early, project_id=film)            # gives back the 20th's charge
    credits.charge_up_to(bob, 15, "agent", model="claude-sonnet-5")
    as_(client, ADMIN)
    page = client.get("/api/orgs/{}/usage".format(north)).json()
    assert page["everyone"] is True
    by = {p["name"]: p for p in page["people"]}
    for who, row in (("Cat", cat), ("Bob", bob)):
        today, month = credits.used(row.org_id, row.user_id)
        assert (by[who]["today"], by[who]["month"], by[who]["chosen"]) == (today, month, month), who
    assert (by["Cat"]["today"], by["Cat"]["month"]) == (70, 70)
    assert page["totals"] == {"today": 85, "month": 205, "chosen": 205}
    assert sum(p["month"] for p in page["projects"]) == 205 and page["projects"][0]["name"] == "Film"
    assert sum(m["month"] for m in page["models"]) == 205
    assert {m["name"] for m in page["models"]} >= {"claude-sonnet-5"}
    # the chosen dates: the 20th alone (Cat's charge was given back: it lowers that day)
    one_day = client.get("/api/orgs/{}/usage?from=2026-12-20&to=2026-12-20".format(north)).json()
    assert {p["name"]: p["chosen"] for p in one_day["people"]} == {"Cat": 0, "Bob": 120}
    assert client.get("/api/orgs/{}/usage?from=2026-12-20&to=2026-12-01".format(north)).status_code == 400
    assert client.get("/api/orgs/{}/usage?from=20-12-2026".format(north)).status_code == 400
    # a Member sees only her own
    as_(client, CAT)
    hers = client.get("/api/orgs/{}/usage".format(north)).json()
    assert hers["everyone"] is False and [p["name"] for p in hers["people"]] == ["Cat"]
    assert hers["totals"]["month"] == 70 and sum(m["month"] for m in hers["models"]) == 70
    as_(client, EVE)
    assert client.get("/api/orgs/{}/usage".format(north)).status_code == 404


def test_usage_names_models_never_workflows(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 2000)
    as_(client, CAT)
    made = client.post("/api/motion/render", json={"template": "title_card", "values": {"title": "Hi"}, "project_id": film})
    assert made.status_code == 200, made.text
    as_(client, ADMIN)
    names = [m["name"] for m in client.get("/api/orgs/{}/usage".format(north)).json()["models"]]
    assert names == ["Motion graphics"]
    assert not any("/" in n for n in names)


def test_the_low_balance_warning_follows_the_last_top_up(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    cat = payer(client, north, CAT, film)
    credits.charge(cat, 790, "generation")
    db = db_of(client)
    assert org_usage.low_balance(db, cat.org_id) is None                   # 210 of 1,000: not under 20%
    credits.charge(cat, 20, "generation")
    low = org_usage.low_balance(db, cat.org_id)
    assert low is not None and (low["after"], low["balance"]) == (1000, 190)
    as_(client, ADMIN)
    assert client.get("/api/orgs/{}/credits".format(north)).json()["low"]["topup"] == low["topup"]
    assert client.get("/api/orgs/{}".format(north)).json()["credits"]["low"]["topup"] == low["topup"]
    as_(client, CAT)
    assert "low" not in client.get("/api/orgs/{}/credits".format(north)).json()   # a Member is not warned
    grant(client, north, 100)                                                   # a new top-up: 290 after it
    assert org_usage.low_balance(db, cat.org_id) is None


# ---------------------------------------------------------------- the migration


def test_0041_comes_and_goes(scratch):  # noqa: F811
    def columns():
        with psycopg.connect(scratch) as conn:
            return {(r[0], r[1]) for r in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'")}
    schema.upgrade(scratch, "0041")
    found = columns()
    assert {("limit_requests", "period"), ("limit_requests", "project_id"), ("organization_members", "day_raise"),
            ("organization_members", "month_raise_until")} <= found
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        ada = conn.execute("INSERT INTO users (email, name, password_hash, created, credits) VALUES ('a@x.test', 'A', 'x', now(), 0) "
                           "RETURNING id").fetchone()[0]
        org = conn.execute("INSERT INTO organizations (ref, name, created, credits) VALUES ('ORGabcdefghijklm', 'N', now(), 10) "
                           "RETURNING id").fetchone()[0]
        conn.execute("INSERT INTO limit_requests (org_id, user_id, period, amount, created, updated) VALUES (%s, %s, 'day', 5, now(), now())",
                     (org, ada))
        try:   # one waiting request per person and organization
            conn.execute("INSERT INTO limit_requests (org_id, user_id, period, amount, created, updated) VALUES (%s, %s, 'month', 5, now(), now())",
                         (org, ada))
            raise AssertionError("a second waiting request was kept")
        except psycopg.errors.UniqueViolation:
            pass
    schema.downgrade(scratch, "0040")
    assert ("limit_requests", "period") not in columns() and ("organization_members", "day_raise") not in columns()
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT credits FROM organizations").fetchone()[0] == 10
    schema.upgrade(scratch, "0041")
    assert ("limit_requests", "amount") in columns()
