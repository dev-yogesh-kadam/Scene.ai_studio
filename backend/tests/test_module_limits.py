"""A credit limit for each module (Task 14: 11-module-credit-limits.md; migration 0042): a module, a project's own
canvas and a whole project may each have a limit over all time, for everybody together. It holds beside a person's
day and month and the organization's balance, stops the Owner and Studio admins too, and only the organization's Owner
and Admins set it. Charges and refunds count in the module they were made in, even after a move, a delete or the
person leaving."""

import json
import threading
import time

import psycopg
import pytest
from fastapi import HTTPException

from orgs_help import org_balance, put_in_org, user_id
from scene import module_limits, refs, schema
from scene.credits import OverCap
from scene.db import as_everyone
from test_api import ADMIN, after, post_job, register
from test_org_credits import db_of, grant, money_check, org_row, payer, set_limits, team
from test_plans import studio, step, wait_for, hold  # noqa: F401 (a fixture)
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, as_ as sign_in

pytestmark = pytest.mark.unfunded

DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}


def as_(client, who):
    """Sign in as `who`, the sign-in limit per address forgotten first (these tests change people often)."""
    hits = getattr(client.app.state.limits, "hits", None)
    if hits is not None:
        for key in [k for k in hits if k.startswith("login|")]:
            del hits[key]
    sign_in(client, who)


def module(client, film, name):
    as_(client, ADMIN)
    made = client.post("/api/projects", json={"name": name, "parent_id": film})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def limit(client, project_id, **body):
    """Set limits straight in the table: credit_limit (a module, or a project's own canvas), project_limit."""
    with as_everyone():
        for k, v in body.items():
            db_of(client).run("UPDATE projects SET {} = ? WHERE id = ?".format(k), (v, project_id))


def used(client, ref, module_id=None, top_id=None):
    db, org = db_of(client), org_row(client, ref)["id"]
    with as_everyone():
        return module_limits.module_used(db, org, module_id) if module_id else module_limits.project_used(db, org, top_id)


def put_limits(client, who, project_id, **body):
    as_(client, who)
    return client.put("/api/projects/{}/credit-limits".format(project_id), json=body)


# ---------------------------------------------------------------- the edges


def test_a_modules_limit_stops_at_its_exact_edge_and_0_and_no_limit(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 5000)
    ep = module(client, film, "Episode 202")
    cat = payer(client, north, CAT, ep)
    limit(client, ep, credit_limit=500)
    assert credits.charge(cat, 200, "generation")
    with pytest.raises(OverCap) as over:
        credits.charge(cat, 500, "generation")
    assert over.value.detail == "Episode 202 has 30 credits left. This needs 50."   # Task 8: the words say credits (10 stored units each)
    assert over.value.limit["period"] == "module" and over.value.limit["project_id"] == ep and over.value.limit["left"] == 300
    assert credits.charge(cat, 300, "generation")                          # the whole of it: allowed
    with pytest.raises(OverCap) as reached:
        credits.charge(cat, 1, "generation")                               # one more: not
    assert reached.value.detail == "Episode 202 has reached its credit limit."
    limit(client, ep, credit_limit=0)                                      # 0: nothing more can be made here
    with pytest.raises(OverCap):
        credits.charge(cat, 1, "generation")
    limit(client, ep, credit_limit=None)                                   # no limit: only the balance holds
    assert credits.charge(cat, 1000, "generation")
    assert used(client, north, ep) == 1500
    assert credits.charge(payer(client, north, CAT, film), 1, "generation")   # another module: not this one's limit
    money_check(client)


def test_a_projects_limit_counts_its_own_canvas_and_every_module(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 5000)
    one, two = module(client, film, "One"), module(client, film, "Two")
    limit(client, film, project_limit=300)
    assert credits.charge(payer(client, north, CAT, one), 100, "generation")
    assert credits.charge(payer(client, north, BOB, two), 100, "generation")
    assert credits.charge(payer(client, north, ADMIN, film), 100, "generation")   # the project's own canvas
    with pytest.raises(OverCap) as over:
        credits.charge(payer(client, north, CAT, two), 1, "generation")
    assert over.value.detail == "This project has reached its credit limit." and over.value.limit["period"] == "project"
    assert used(client, north, top_id=film) == 300
    limit(client, film, project_limit=400)
    with pytest.raises(OverCap) as left:
        credits.charge(payer(client, north, CAT, one), 150, "generation")
    assert left.value.detail == "This project has 10 credits left. This needs 15."   # Task 8: the words say credits (10 stored units each)
    # the project's own canvas has a limit of its own too, like a module
    limit(client, film, project_limit=None, credit_limit=150)
    assert credits.charge(payer(client, north, ADMIN, film), 50, "generation")
    with pytest.raises(OverCap) as canvas:
        credits.charge(payer(client, north, ADMIN, film), 1, "generation")
    assert canvas.value.detail == "Module 1 has reached its credit limit."   # the project's own canvas, by its name
    assert credits.charge(payer(client, north, CAT, one), 1, "generation")   # its modules are not held by it
    money_check(client)


def test_twenty_charges_at_once_in_one_module_and_in_two_modules_never_pass_a_limit(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 100000)
    one, two = module(client, film, "One"), module(client, film, "Two")
    limit(client, one, credit_limit=100)
    done, refused = [], []

    def charge(who):
        try:
            credits.charge(who, 10, "generation")
            done.append(who.project_id)
        except HTTPException as e:
            refused.append(e.status_code)
    people = [payer(client, north, p, one) for p in (ADMIN, BOB, CAT)]
    threads = [threading.Thread(target=charge, args=(people[i % 3],)) for i in range(20)]   # several people, one module
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(done) == 10 and set(refused) == {429} and used(client, north, one) == 100
    limit(client, one, credit_limit=None)
    limit(client, film, project_limit=250)   # 100 used: 150 left for two modules together
    done.clear(), refused.clear()
    places = [payer(client, north, p, m) for p in (ADMIN, BOB, CAT) for m in (one, two)]
    threads = [threading.Thread(target=charge, args=(places[i % 6],)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(done) == 15 and set(refused) == {429} and used(client, north, top_id=film) == 250
    money_check(client)


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_the_owner_is_stopped_by_a_module_and_a_studio_admin_is_not(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    ep = module(client, film, "Episode 1")
    limit(client, ep, credit_limit=50)
    ada = payer(client, north, ADMIN, ep)   # the Owner
    with pytest.raises(OverCap):
        credits.charge(ada, 100, "generation")
    with pytest.raises(OverCap):   # what the console decides (run again) skips a person's limits, not this
        credits.charge(ada, 100, "generation", cap=False)
    as_(client, ADMIN)
    refused = post_job(client, project_id=ep)
    assert refused.status_code == 429 and refused.json()["detail"] == "Episode 1 has 5 credits left. This needs 10."   # Task 8: the words say credits (10 stored units each)
    assert refused.json()["limit"]["period"] == "module"
    assert org_balance(client, north) == 1000
    # a Studio admin (Task 32): no limit of a person, project or module stops them; the balance still does
    with as_everyone():
        db_of(client).run("UPDATE users SET role = 'admin' WHERE email = ?", (ADMIN["email"],))
    assert credits.charge(ada, 100, "generation") and org_balance(client, north) == 900


def test_a_persons_day_and_a_modules_limit_each_stop_alone(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    ep = module(client, film, "Ep")
    cat = payer(client, north, CAT, ep)
    set_limits(client, north, member_day=500)
    limit(client, ep, credit_limit=100)
    with pytest.raises(OverCap) as by_module:        # credits left today, stopped by the module
        credits.charge(cat, 200, "generation")
    assert by_module.value.limit["period"] == "module"
    limit(client, ep, credit_limit=1000)
    set_limits(client, north, member_day=50)
    with pytest.raises(OverCap) as by_day:           # room in the module, stopped by the day
        credits.charge(cat, 200, "generation")
    assert by_day.value.limit["period"] == "day"


def test_a_refund_goes_back_to_its_module_after_a_move_a_delete_and_the_person_leaving(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 1000)
    one, two, three = module(client, film, "One"), module(client, film, "Two"), module(client, film, "Three")
    jobs = client.app.state.jobs
    jobs.pause(True)
    as_(client, CAT)
    moved = post_job(client, project_id=one).json()["id"]
    left = post_job(client, project_id=three).json()["id"]
    as_(client, ADMIN)
    deleted = post_job(client, project_id=two).json()["id"]
    assert used(client, north, one) == used(client, north, two) == used(client, north, three) == 100
    with as_everyone():   # the item was moved to another module since
        db_of(client).run("UPDATE jobs SET project_id = ? WHERE id = ?", (three, moved))
        job = db_of(client).one("SELECT * FROM jobs WHERE id = ?", (moved,))
    assert jobs._refund(job) == 100
    assert used(client, north, one) == 0 and used(client, north, three) == 100   # back to the module it was charged in
    assert client.delete("/api/projects/{}".format(two)).status_code == 200     # its waiting job is cancelled, refunded
    with as_everyone():
        refund = db_of(client).one("SELECT project_id, top_id FROM credit_events WHERE job_id = ? AND reason = 'refund'", (deleted,))
    assert refund["project_id"] == two and refund["top_id"] == film
    cat = user_id(client, CAT["email"])
    assert client.delete("/api/orgs/{}/members/{}".format(north, cat)).status_code == 200   # Cat leaves
    with as_everyone():
        job = db_of(client).one("SELECT * FROM jobs WHERE id = ?", (left,))
    assert jobs._refund(job) == 100
    assert used(client, north, three) == 0 and used(client, north, top_id=film) == 0
    jobs.pause(False)
    money_check(client)


def test_a_deleted_modules_use_stays_in_its_projects_total_and_a_copy_starts_at_0(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    ep = module(client, film, "Ep")
    limit(client, ep, credit_limit=400)
    assert credits.charge(payer(client, north, CAT, ep), 120, "generation")
    as_(client, ADMIN)
    copy = client.post("/api/projects/{}/duplicate".format(film)).json()["id"]
    with as_everyone():
        copied = db_of(client).one("SELECT id, credit_limit FROM projects WHERE parent_id = ?", (copy,))
    assert copied["credit_limit"] == 400 and used(client, north, copied["id"]) == 0   # the limit copied, its use at 0
    assert client.delete("/api/projects/{}".format(ep)).status_code == 200
    assert used(client, north, top_id=film) == 120
    money_check(client)


# ---------------------------------------------------------------- plans and agent messages


def test_a_plan_approved_stopped_halfway_and_refunded_counts_in_its_module(studio):
    client = studio
    with as_everyone():   # an ordinary Owner: a Studio admin passes a module's limit (Task 32)
        db_of(client).run("UPDATE users SET role = 'user'")
    ref = client.get("/api/orgs").json()["orgs"][0]["ref"]
    grant(client, ref, 100000)
    quick = client.post("/api/orgs/{}/quick".format(ref)).json()["id"]
    ep = client.post("/api/projects", json={"name": "Ep 9", "parent_id": quick}).json()["id"]
    release = hold(client, "one")
    later = step("three", after={"step": 0, "slot": "first_frame"})
    plan = client.post("/api/agent/plans", json={"steps": [step("one"), step("two"), later], "project_id": ep}).json()
    limit(client, ep, credit_limit=plan["total"] - 1)
    refused = client.post("/api/agent/plans/{}/approve".format(plan["id"]))   # its full price counts at approval
    assert refused.status_code == 429 and refused.json()["limit"]["period"] == "module"
    limit(client, ep, credit_limit=plan["total"])
    assert client.post("/api/agent/plans/{}/approve".format(plan["id"])).status_code == 200
    assert used(client, ref, ep) == plan["total"]
    limit(client, ep, credit_limit=0)   # its steps are not checked against the limits again
    until = time.time() + 10
    while not client.get("/api/agent/plans/{}".format(plan["id"])).json()["steps"][2]["waiting"]:
        assert time.time() < until
        time.sleep(0.05)
    client.post("/api/agent/plans/{}/stop".format(plan["id"]))
    release()
    done = wait_for(client, plan["id"])
    assert done["state"] == "stopped" and [bool(s["job"]) for s in done["steps"]] == [True, True, False]
    assert used(client, ref, ep) == 2 * (plan["total"] // 3)   # the unused part came back to the module
    money_check(client)


def test_an_agent_message_counts_in_its_module(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 1000)
    ep = module(client, film, "Ep")
    limit(client, ep, credit_limit=10)
    cat = payer(client, north, CAT, ep)
    credits.check(cat, 1)                                                    # something is left before the message
    assert credits.charge_up_to(cat, 25, "agent", note="claude/opus") == 25   # the real price after, past the limit
    assert used(client, north, ep) == 25
    with pytest.raises(OverCap) as stopped:
        credits.check(cat, 1)                                                # the next message is stopped before
    assert stopped.value.detail == "Ep has reached its credit limit."
    money_check(client)


def test_every_way_to_start_paid_work_stops_at_a_module(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 5000)
    ep = module(client, film, "Episode 202")
    as_(client, ADMIN)
    done = post_job(client, project_id=ep).json()["id"]
    assert after(client, done)["status"] == "done"
    with as_everyone():   # it failed (kept charged, for the test): "Run again" may charge it again
        db_of(client).run("UPDATE jobs SET status = 'failed' WHERE id = ?", (done,))
    limit(client, ep, credit_limit=100)
    as_(client, CAT)
    stops = {
        "create": post_job(client, project_id=ep),
        "motion": client.post("/api/motion/render", json={"template": "title_card", "values": {"title": "Hi"}, "project_id": ep}),
        "plan": client.post("/api/agent/plans/{}/approve".format(client.post("/api/agent/plans", json={
            "project_id": ep, "name": "Rain", "tab": "t1", "steps": [{"name": "Rain", "kind": "video", "settings": {
                "workflow": "video/@seedance_2_5", "values": {"2:value": "Rain."}, "options": {"resolution": "720p"}}}]}).json()["id"])),
    }
    as_(client, ADMIN)
    stops["run again"] = client.post("/api/jobs/{}/retry".format(done))
    for way, answer in stops.items():
        assert answer.status_code == 429, (way, answer.text)
        assert answer.json()["detail"].startswith("Episode 202 has "), (way, answer.json())
        assert answer.json()["limit"]["period"] == "module", way
    # the agent's own check before a message (api/workspace.py: credits.check with the turn's payer)
    with pytest.raises(OverCap):
        client.app.state.credits.check(payer(client, north, CAT, ep), 1)
    # the price shown before generating says what is left of the module
    as_(client, CAT)
    quote = client.post("/api/estimate", json={"workflow": "video/@seedance_2_5", "values": {"2:value": "x"},
                                               "options": {"resolution": "720p"}, "project_id": ep}).json()
    assert quote["module_limit"]["left"] == 0 and quote["module_limit"]["name"] == "Episode 202"
    assert used(client, north, ep) == 100


# ---------------------------------------------------------------- who sets and sees them


def test_only_the_owner_and_admins_set_limits_and_a_guest_sees_none(client):
    north, _, film = team(client, admin=False)
    register(client, **DAN, org=False)
    as_(client, CAT)   # Cat, only a Member, makes a project of her own: she is its owner
    hers = client.post("/api/projects", json={"name": "Cat's film", "org": north}).json()["id"]
    refused = put_limits(client, CAT, hers, modules=[hers], limit=100000)
    assert refused.status_code == 403 and refused.json()["detail"] == module_limits.ONLY_ADMINS
    with as_everyone():
        assert db_of(client).one("SELECT credit_limit FROM projects WHERE id = ?", (hers,))["credit_limit"] is None
    assert put_limits(client, BOB, hers, modules=[hers], limit=500).status_code in (403, 404)   # a Manager may not (Task 32)
    assert put_limits(client, ADMIN, hers, modules=[hers], limit=500).status_code == 200   # the Owner may
    assert put_limits(client, ADMIN, hers, project=2000, new_modules=50).status_code == 200
    as_(client, CAT)   # she sees them, and what is left
    seen = client.get("/api/projects/{}/credit-limits".format(hers)).json()
    assert seen["may_set"] is False and seen["modules"][str(hers)]["limit"] == 500 and seen["project"]["limit"] == 2000
    assert client.get("/api/projects/{}".format(hers)).json()["limits"]["modules"][str(hers)]["left"] == 500
    # a guest (in the project, not in the organization) sees neither
    as_(client, ADMIN)
    with as_everyone():
        db_of(client).run("INSERT INTO project_members (project_id, user_id, role, created) VALUES (?, ?, 'viewer', ?)",
                          (hers, user_id(client, DAN["email"]), time.time()))
    as_(client, DAN)
    assert client.get("/api/projects/{}/credit-limits".format(hers)).status_code == 403
    assert client.get("/api/projects/{}".format(hers)).json()["limits"] is None
    analytics = client.get("/api/projects/{}/analytics".format(hers)).json()
    assert analytics["limits"] is None and all(m["limit"] is None for m in analytics["modules"])
    assert put_limits(client, DAN, hers, modules=[hers], limit=None).status_code in (403, 404)


def test_setting_many_at_once_is_all_or_nothing_and_audited(client):
    north, _, film = team(client, admin=False)
    ids = [module(client, film, "Ep {}".format(i)) for i in range(3)]
    _, _, other = team_project(client, north)
    bad = put_limits(client, ADMIN, film, modules=ids + [other], limit=300)   # one is another project's: nothing changes
    assert bad.status_code == 400
    with as_everyone():
        assert {r["credit_limit"] for r in db_of(client).all("SELECT credit_limit FROM projects WHERE parent_id = ?", (film,))} == {None}
    assert put_limits(client, ADMIN, film, modules=[ids[0]], limit="x").status_code == 400
    done = put_limits(client, ADMIN, film, modules="all", limit=300)
    assert done.status_code == 200
    assert all(v["limit"] == 300 for v in done.json()["modules"].values()) and len(done.json()["modules"]) == 4
    with as_everyone():
        logged = db_of(client).all("SELECT action, detail FROM audit_log WHERE action = 'Set a module''s credit limit' ORDER BY id")
    assert len(logged) == 4 and logged[0]["detail"].endswith("no limit → 30 credits")   # Task 8: the words say credits (10 stored units each)
    # lowering one below what it used: allowed; new work stops there
    grant(client, north, 500)
    assert client.app.state.credits.charge(payer(client, north, CAT, ids[0]), 200, "generation")
    assert put_limits(client, ADMIN, film, modules=[ids[0]], limit=100).status_code == 200
    with pytest.raises(OverCap) as stopped:
        client.app.state.credits.charge(payer(client, north, CAT, ids[0]), 1, "generation")
    assert stopped.value.detail == "Ep 0 has reached its credit limit."


def team_project(client, north):
    as_(client, ADMIN)
    return None, None, client.post("/api/projects", json={"name": "Other", "org": north}).json()["id"]


def test_new_modules_start_with_the_projects_limit_for_new_modules(client):
    north, _, film = team(client, admin=False)
    assert put_limits(client, ADMIN, film, new_modules=750).status_code == 200
    ep = module(client, film, "Ep")
    with as_everyone():
        assert db_of(client).one("SELECT credit_limit FROM projects WHERE id = ?", (ep,))["credit_limit"] == 750
    assert put_limits(client, ADMIN, film, new_modules=None).status_code == 200
    with as_everyone():
        assert db_of(client).one("SELECT credit_limit FROM projects WHERE id = ?", (module(client, film, "Ep2"),))["credit_limit"] is None


def test_older_projects_have_no_limits(client):
    from orgs_help import older_project
    team(client, admin=False)
    old = older_project(client, ADMIN["email"])
    assert put_limits(client, ADMIN, old, modules=[old], limit=5).status_code == 409


# ---------------------------------------------------------------- asking for more


def test_a_member_asks_for_more_of_a_module_and_the_owner_sets_a_new_limit(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 5000)
    ep = module(client, film, "Episode 202")
    limit(client, ep, credit_limit=300)
    set_limits(client, north, member_day=350)
    assert client.app.state.credits.charge(payer(client, north, CAT, ep), 50, "generation")
    as_(client, CAT)
    asked = client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": ep, "amount": 200, "note": "the finale"})
    assert asked.status_code == 200, asked.text
    assert asked.json()["mine"]["scope"]["name"] == "Episode 202"
    as_(client, BOB)   # a Manager decides no request (Task 32)
    assert client.get("/api/orgs/{}/requests".format(north)).json()["waiting"] == []
    as_(client, ADMIN)   # the Owner sees it, with what would still stop her
    waiting = client.get("/api/orgs/{}/requests".format(north)).json()["waiting"]
    assert len(waiting) == 1 and waiting[0]["period"] == "module" and waiting[0]["scope"]["limit"] == 300
    assert waiting[0]["scope"]["used"] == 50 and waiting[0]["scope"]["left"] == 250   # everybody's use, read by the Owner
    assert waiting[0]["still_stops"] == []   # 300 left today, the balance enough for 200
    set_limits(client, north, member_day=150)
    waiting = client.get("/api/orgs/{}/requests".format(north)).json()["waiting"]
    assert waiting[0]["still_stops"] == ["Their daily limit would still stop them: 10 credits left today."]   # Task 8: the words say credits (10 stored units each)
    assert next(o for o in client.get("/api/orgs").json()["orgs"] if o["ref"] == north)["requests"] == 1
    request_id = waiting[0]["id"]
    allow = client.post("/api/orgs/{}/requests/{}".format(north, request_id), json={"choice": "allow"})
    assert allow.status_code == 400   # "for today" isn't offered: this limit has no day
    done = client.post("/api/orgs/{}/requests/{}".format(north, request_id), json={"choice": "for_good", "limit": 450})
    assert done.status_code == 200, done.text
    with as_everyone():
        assert db_of(client).one("SELECT credit_limit FROM projects WHERE id = ?", (ep,))["credit_limit"] == 450
        logged = db_of(client).one("SELECT detail FROM audit_log WHERE action = 'Set a module''s credit limit' ORDER BY id DESC LIMIT 1")
    assert logged["detail"] == "Episode 202: 30 credits → 45 credits"   # Task 8: in credits
    assert org_balance(client, north) == 4950   # only a limit changed: no credit moved
    again = client.post("/api/orgs/{}/requests/{}".format(north, request_id), json={"choice": "decline"})
    assert again.status_code == 409


def test_the_owner_sets_it_herself_and_a_module_with_no_limit_has_nothing_to_ask(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 5000)
    ep = module(client, film, "Ep")
    as_(client, CAT)
    assert client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": ep, "amount": 5}).status_code == 409
    limit(client, ep, credit_limit=0)
    as_(client, ADMIN)
    assert client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": ep, "amount": 5}).status_code == 409
    as_(client, CAT)   # a project of another organization's id: no such project
    assert client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": 999999, "amount": 5}).status_code == 404
    project = client.post("/api/orgs/{}/requests".format(north), json={"period": "project", "project_id": ep, "amount": 5})
    assert project.status_code == 409   # the project has no limit


def test_a_waiting_request_goes_with_its_deleted_module(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 5000)
    ep = module(client, film, "Ep")
    limit(client, ep, credit_limit=0)
    as_(client, CAT)
    assert client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": ep, "amount": 5}).status_code == 200
    as_(client, ADMIN)
    assert client.delete("/api/projects/{}".format(ep)).status_code == 200
    assert client.get("/api/orgs/{}/requests".format(north)).json()["waiting"] == []


# ---------------------------------------------------------------- analytics


def test_analytics_shows_everybodys_use_to_the_owner_and_a_members_own_rows(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 5000)
    ep = module(client, film, "Episode 202")
    limit(client, ep, credit_limit=125)
    limit(client, film, project_limit=1000)
    as_(client, CAT)
    assert post_job(client, project_id=ep).status_code == 200   # 100 by Cat
    as_(client, ADMIN)
    assert client.app.state.credits.charge(payer(client, north, BOB, film), 40, "generation")
    found = client.get("/api/projects/{}/analytics?period=today".format(film)).json()   # the Owner (Task 32: not a Manager)
    row = next(m for m in found["modules"] if m["id"] == ep)
    assert row["limit"] == {"limit": 125, "used": 100, "left": 25, "state": "almost"}
    assert found["limits"]["project"]["used"] == 140 and found["limits"]["project"]["limit"] == 1000 and found["limits"]["may_set"]
    assert [p["name"] for p in row["people"]] == ["Cat"] and row["people"][0]["credits"] == 100
    as_(client, CAT)   # a Member: the module's total, only her own rows in its breakdown
    mine = client.get("/api/projects/{}/analytics?period=today".format(film)).json()
    assert next(m for m in mine["modules"] if m["id"] == ep)["credits"] == 100 and mine["limits"]["may_set"] is False
    canvas = next(m for m in mine["modules"] if m["main"])
    assert canvas["people"] == [] and canvas["limit"]["used"] == 40   # Bob's use counts in the total, his rows are not hers
    csv_text = client.get("/api/projects/{}/analytics.csv?period=7".format(film)).text
    header, *lines = csv_text.strip().splitlines()
    assert header.endswith("credit limit (1 = INR 1),used all time (1 = INR 1)")   # Task 8: shown credits
    assert any(line.startswith("Episode 202,") and line.endswith(",12.5,10") for line in lines)


def test_150_modules_open_with_one_query_for_each_table(client):
    north, _, film = team(client, admin=False)
    db = db_of(client)
    with as_everyone():
        for i in range(150):
            db.run("INSERT INTO projects (user_id, name, created, parent_id, ref, credit_limit) VALUES (?, ?, ?, ?, ?, ?)",
                   (user_id(client, ADMIN["email"]), "Ep {}".format(i), time.time(), film, refs.of_project(film), 100 + i))
    as_(client, BOB)
    calls = {"n": 0}
    real_one, real_all = db.one, db.all

    def counted(real):
        def call(*args, **kwargs):
            calls["n"] += 1
            return real(*args, **kwargs)
        return call
    db.one, db.all = counted(real_one), counted(real_all)
    try:
        started = time.time()
        found = client.get("/api/projects/{}/analytics".format(film))
        took = time.time() - started
    finally:
        db.one, db.all = real_one, real_all
    assert found.status_code == 200 and len(found.json()["modules"]) == 151
    assert calls["n"] < 40, calls   # not one for each module
    assert took < 5
    as_(client, ADMIN)   # the Owner sets limits (Task 32: not a Manager)
    page = client.put("/api/projects/{}/credit-limits".format(film), json={"modules": "all", "limit": 10})
    assert page.status_code == 200 and len(page.json()["modules"]) == 151


# ---------------------------------------------------------------- the money check, and the migration


def test_the_money_check_adds_up_modules_and_the_projects_own_canvas(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 5000)
    ids = [film] + [module(client, film, "M{}".format(i)) for i in range(3)]
    for i, place in enumerate(ids * 3):
        credits.charge(payer(client, north, (ADMIN, BOB, CAT)[i % 3], place), 10 + i, "generation")
    credits.charge_up_to(payer(client, north, CAT, ids[2]), 7, "agent")
    credits.refund(org_row(client, north)["id"], user_id(client, CAT["email"]), 10, time.time(), project_id=ids[1])
    total = sum(used(client, north, m) for m in ids)
    assert total == used(client, north, top_id=film) > 0
    money_check(client)


def test_0042_comes_and_goes(scratch):  # noqa: F811
    def columns():
        with psycopg.connect(scratch) as conn:
            return {(r[0], r[1]) for r in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'")}
    schema.upgrade(scratch, "0041")
    with psycopg.connect(scratch, autocommit=True) as conn:   # an event of a module made before: its project filled in
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        ada = conn.execute("INSERT INTO users (email, name, password_hash, created, credits) VALUES ('a@x.test', 'A', 'x', now(), 0) "
                           "RETURNING id").fetchone()[0]
        org = conn.execute("INSERT INTO organizations (ref, name, created, credits) VALUES ('ORGabcdefghijklm', 'N', now(), 10) "
                           "RETURNING id").fetchone()[0]
        top = conn.execute("INSERT INTO projects (user_id, name, created, ref, org_id) VALUES (%s, 'P', now(), 'PRJabcdefghijklm', %s) "
                           "RETURNING id", (ada, org)).fetchone()[0]
        mod = conn.execute("INSERT INTO projects (user_id, name, created, ref, parent_id) VALUES (%s, 'M', now(), 'MODabcdefghijklm', %s) "
                           "RETURNING id", (ada, top)).fetchone()[0]
        conn.execute("INSERT INTO credit_events (user_id, amount, reason, created, project_id, org_id) VALUES (%s, -5, 'generation', now(), %s, %s)",
                     (ada, mod, org))
    schema.upgrade(scratch, "0042")
    assert {("projects", "credit_limit"), ("projects", "project_limit"), ("projects", "new_module_limit"),
            ("credit_events", "top_id")} <= columns()
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT top_id FROM credit_events").fetchone()[0] == top
        conn.execute("INSERT INTO limit_requests (org_id, user_id, project_id, period, amount, created, updated) "
                     "VALUES (%s, %s, %s, 'module', 5, now(), now())", (org, ada, mod))
        try:   # a module's request names its module; a person's names none
            conn.execute("INSERT INTO limit_requests (org_id, user_id, period, amount, created, updated) VALUES (%s, %s, 'module', 5, now(), now())",
                         (org, ada))
            raise AssertionError("a module request with no module was kept")
        except psycopg.errors.CheckViolation:
            pass
        conn.execute("DELETE FROM projects WHERE id = %s", (mod,))   # its waiting request goes with it
        assert conn.execute("SELECT COUNT(*) FROM limit_requests").fetchone()[0] == 0
        conn.execute("UPDATE projects SET credit_limit = 5, project_limit = 0 WHERE id = %s", (top,))
    schema.downgrade(scratch, "0041")
    assert ("projects", "credit_limit") not in columns() and ("credit_events", "top_id") not in columns()
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT credits FROM organizations").fetchone()[0] == 10
        assert conn.execute("SELECT SUM(amount) FROM credit_events").fetchone()[0] == -5
    schema.upgrade(scratch, "0042")
    assert ("projects", "new_module_limit") in columns()


# ---------------------------------------------------------------- review fixes


def test_the_projects_limit_holds_for_work_charged_after_its_module_was_deleted(client):
    north, _, film = team(client, admin=False)
    credits = client.app.state.credits
    grant(client, north, 5000)
    ep = module(client, film, "Ep")
    cat = credits.payer_for({"id": user_id(client, CAT["email"])}, ep)   # saved at the work's start: knows its project
    assert credits.charge(cat, 100, "generation")
    limit(client, film, project_limit=150)
    assert client.delete("/api/projects/{}".format(ep)).status_code == 200
    with pytest.raises(OverCap) as stopped:   # an agent turn's check after its module went: the project still holds
        credits.check(cat, 60)
    assert stopped.value.limit["period"] == "project"
    saved = credits.saved_payer(cat.org_id, cat.user_id, ep)   # a payer read back from a job or turn: found by its events
    assert saved.top_id == film
    with pytest.raises(OverCap):
        credits.charge(saved, 60, "generation")
    assert credits.charge_up_to(saved, 70, "agent") == 70   # the real price after: taken, filed in the project
    assert used(client, north, top_id=film) == 170
    money_check(client)


def test_my_own_limit_request_and_my_module_requests_are_kept_apart(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 5000)
    set_limits(client, north, member_day=10)
    ep = module(client, film, "Ep")
    limit(client, ep, credit_limit=0)
    as_(client, CAT)
    assert client.post("/api/orgs/{}/requests".format(north), json={"period": "day", "amount": 40}).status_code == 200
    module_ask = client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": ep, "amount": 5})
    assert module_ask.status_code == 200 and module_ask.json()["mine"]["period"] == "module"
    found = client.get("/api/orgs/{}/requests".format(north)).json()
    assert found["mine"]["period"] == "day" and found["mine"]["state"] == "waiting"   # not hidden by the newer module one
    assert [(m["period"], m["scope"]["id"]) for m in found["mine_places"]] == [("module", ep)]


def test_a_module_and_a_project_request_on_the_main_canvas_are_two(client):
    north, _, film = team(client, admin=False)
    grant(client, north, 5000)
    limit(client, film, credit_limit=0, project_limit=0)
    as_(client, CAT)
    one = client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": film, "amount": 5, "note": "canvas"})
    two = client.post("/api/orgs/{}/requests".format(north), json={"period": "project", "project_id": film, "amount": 9, "note": "all"})
    assert one.status_code == 200 and two.status_code == 200, two.text
    assert one.json()["mine"]["id"] != two.json()["mine"]["id"]
    with as_everyone():
        rows = db_of(client).all("SELECT period, amount, note FROM limit_requests WHERE state = 'waiting' ORDER BY id")
    assert [(r["period"], r["amount"], r["note"]) for r in rows] == [("module", 5, "canvas"), ("project", 9, "all")]
    again = client.post("/api/orgs/{}/requests".format(north), json={"period": "module", "project_id": film, "amount": 7})
    assert again.json()["mine"]["id"] == one.json()["mine"]["id"] and again.json()["mine"]["amount"] == 7   # updated, not a third


def test_limits_changed_is_told_only_to_people_who_see_the_project(client):
    north, _, film = team(client, admin=False)
    as_(client, ADMIN)
    private = client.post("/api/projects", json={"name": "Private", "org": north}).json()["id"]   # not open to Members
    told = set(module_limits.told(db_of(client), private, org_row(client, north)["id"]))
    assert user_id(client, CAT["email"]) not in told
    assert user_id(client, ADMIN["email"]) in told and user_id(client, BOB["email"]) not in told   # a Manager not added
    assert user_id(client, CAT["email"]) in set(module_limits.told(db_of(client), film, org_row(client, north)["id"]))
