"""Roles in an organization (Task 32, 29-organization-roles.md): Studio admin, Owner, Manager, Creator (stored 'member'),
Viewer. Every line of the table in A, allowed and refused, sent straight to the server; role_in and shared_ids agreeing
for every role and kind of project; a Viewer making and spending nothing by any route; Managers and Creators seeing only
the projects they made or were added to; the Studio admin's one exception; adding people by email; migration 0051."""

import time

import psycopg
import pytest

from orgs_help import add_guest, older_project, put_in_org, user_id
from scene import credits as credits_mod, orgs, payer, schema, sharing
from scene.db import as_everyone
from test_api import ADMIN, post_job, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import as_, upload

OWEN = {"name": "Owen", "email": "owen@example.com", "password": "correct horse 11"}     # the Owner of North
MAX = {"name": "Max", "email": "max@example.com", "password": "correct horse 12"}        # a Manager
CY = {"name": "Cy", "email": "cy@example.com", "password": "correct horse 13"}           # a Creator
CLEO = {"name": "Cleo", "email": "cleo@example.com", "password": "correct horse 14"}     # another Creator
VI = {"name": "Vi", "email": "vi@example.com", "password": "correct horse 15"}           # a Viewer
GUS = {"name": "Gus", "email": "gus@example.com", "password": "correct horse 16"}        # a guest (owns South)
NED = {"name": "Ned", "email": "ned@example.com", "password": "correct horse 17"}        # in no organization
STAFF = {"name": "Stu", "email": "stu@example.com", "password": "correct horse 18"}      # a console staff role


def db_of(client):
    return client.app.state.db


def org_id(client, ref):
    with as_everyone():
        return db_of(client).one("SELECT id FROM organizations WHERE ref = ?", (ref,))["id"]


def set_role(client, ref, who, role):
    with as_everyone():
        db_of(client).run("UPDATE organization_members SET role = ? WHERE org_id = ? AND user_id = ?",
                          (role, org_id(client, ref), user_id(client, who["email"])))


def grant(client, ref, amount):
    return client.app.state.credits.grant(org_id(client, ref), amount, user_id(client, ADMIN["email"]), "tests")


def balance(client, ref):
    with as_everyone():
        return db_of(client).one("SELECT credits FROM organizations WHERE ref = ?", (ref,))["credits"]


def project(client, who, ref, name):
    as_(client, who)
    made = client.post("/api/projects", json={"name": name, "org": ref})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def world(client):
    """Ada is the Studio admin (the first account) and in no organization. North Films: Owen its Owner, Max a Manager,
    Cy and Cleo Creators, Vi a Viewer. South Studio: Gus's. Ned in none; Stu a console staff role (not admin).
    Projects of North: "Owen's" (Owen's, nobody added), "Cy's" (Cy's), "Cleo's" (Cleo's), "Shared" (Owen's, with Max
    as viewer, Cy as manager, Vi as creator and Gus as creator: a guest), "Open" (Owen's, opened to North as creator),
    and "Vi's" (made by Vi while a Creator; Vi is a Viewer now). Returns a dict of refs and ids."""
    client.app.state.settings.signups_per_day = 0
    for who in (ADMIN, OWEN, MAX, CY, CLEO, VI, GUS, NED, STAFF):
        register(client, **who, org=False)
    with as_everyone():
        db_of(client).run("UPDATE users SET role = 'support' WHERE email = ?", (STAFF["email"],))
    as_(client, GUS)
    south = client.post("/api/orgs", json={"name": "South Studio"}).json()["ref"]
    as_(client, OWEN)
    north = client.post("/api/orgs", json={"name": "North Films"}).json()["ref"]
    put_in_org(client, north, MAX, role="manager")
    put_in_org(client, north, CY, CLEO, VI, role="member")
    found = {"north": north, "south": south}
    found["owens"] = project(client, OWEN, north, "Owen's")
    found["shared"] = project(client, OWEN, north, "Shared")
    found["open"] = project(client, OWEN, north, "Open")
    assert client.put("/api/projects/{}/org-open".format(found["open"]), json={"role": "creator"}).status_code == 200
    found["cys"] = project(client, CY, north, "Cy's")
    found["cleos"] = project(client, CLEO, north, "Cleo's")
    found["vis"] = project(client, VI, north, "Vi's")
    found["souths"] = project(client, GUS, south, "South film")
    as_(client, OWEN)
    added = client.post("/api/projects/{}/members".format(found["shared"]), json={"people": [
        {"email": MAX["email"], "role": "viewer"}, {"email": CY["email"], "role": "manager"},
        {"email": VI["email"], "role": "creator"}]})
    assert added.status_code == 200 and len(added.json()["added"]) == 3, added.text
    add_guest(client, found["shared"], GUS, "creator")   # added from outside before Task 33: keeps the place
    set_role(client, north, VI, "viewer")
    grant(client, north, 100000)
    return found


def listed(client):
    return {p["id"]: p["role"] for p in client.get("/api/projects").json()["projects"]}


# ---------------------------------------------------------------- who sees what


def test_each_role_sees_only_its_projects_in_the_list_and_by_address(client):
    w = world(client)
    north_projects = {w[k] for k in ("owens", "shared", "open", "cys", "cleos", "vis")}
    expect = {
        "owen": {w["owens"]: "owner", w["shared"]: "owner", w["open"]: "owner", w["cys"]: "owner", w["cleos"]: "owner", w["vis"]: "owner"},
        "max": {w["shared"]: "manager", w["open"]: "manager"},                     # added, or opened to everyone: manages
        "cy": {w["shared"]: "manager", w["open"]: "creator", w["cys"]: "owner"},
        "cleo": {w["open"]: "creator", w["cleos"]: "owner"},                        # never Cy's
        "vi": {w["shared"]: "viewer", w["open"]: "viewer", w["vis"]: "viewer"},     # only looking, also in what she made
        "gus": {w["shared"]: "viewer", w["souths"]: "owner"},                       # a guest: looks
    }
    for who, name in ((OWEN, "owen"), (MAX, "max"), (CY, "cy"), (CLEO, "cleo"), (VI, "vi"), (GUS, "gus")):
        as_(client, who)
        mine = {k: v for k, v in listed(client).items() if k in north_projects or k == w["souths"]}
        assert mine == expect[name], (name, mine)
        for project_id in north_projects:
            status = client.get("/api/projects/{}".format(project_id)).status_code
            assert status == (200 if project_id in expect[name] else 404), (name, project_id)
            library = client.get("/api/library?project={}".format(project_id)).status_code
            assert library == (200 if project_id in expect[name] else 404), (name, project_id)


def test_two_creators_never_see_each_others_project_until_one_adds_the_other(client):
    w = world(client)
    as_(client, CY)
    assert upload(client, w["cys"]).status_code == 200
    as_(client, CLEO)
    assert w["cys"] not in listed(client)
    assert client.get("/api/projects/{}".format(w["cys"])).status_code == 404
    with as_everyone():
        ref = db_of(client).one("SELECT ref FROM projects WHERE id = ?", (w["cys"],))["ref"]
    assert client.get("/api/refs/{}".format(ref)).status_code == 404
    assert client.get("/api/library?project={}".format(w["cys"])).status_code == 404
    assert all(i["project_id"] != w["cys"] for i in client.get("/api/library?q=shot").json()["items"])
    assert client.get("/api/projects/{}/members".format(w["cys"])).status_code == 404
    cleo = user_id(client, CLEO["email"])
    assert cleo not in sharing.people_of(db_of(client), w["cys"])   # never told of it (live presence, notifications)
    as_(client, CY)
    assert client.post("/api/projects/{}/members".format(w["cys"]), json={"people": [{"email": CLEO["email"], "role": "creator"}]}).status_code == 200
    as_(client, CLEO)
    assert listed(client).get(w["cys"]) == "creator"
    assert w["owens"] not in listed(client)   # only that project opened
    assert cleo in sharing.people_of(db_of(client), w["cys"])


def test_a_manager_added_to_one_of_three_projects_manages_it_and_cant_see_the_others(client):
    w = world(client)
    as_(client, OWEN)
    one = client.post("/api/projects", json={"name": "One", "org": w["north"]}).json()["id"]
    two = client.post("/api/projects", json={"name": "Two", "org": w["north"]}).json()["id"]
    three = client.post("/api/projects", json={"name": "Three", "org": w["north"]}).json()["id"]
    client.post("/api/projects/{}/members".format(one), json={"people": [{"email": MAX["email"], "role": "viewer"}]})
    as_(client, MAX)
    seen = listed(client)
    assert seen.get(one) == "manager" and two not in seen and three not in seen
    assert client.put("/api/projects/{}".format(one), json={"name": "One renamed"}).status_code == 200
    assert client.post("/api/projects/{}/members".format(one), json={"people": [{"email": CLEO["email"], "role": "creator"}]}).status_code == 200
    for other in (two, three):
        assert client.get("/api/projects/{}".format(other)).status_code == 404
        assert client.put("/api/projects/{}".format(other), json={"name": "x"}).status_code == 404
        assert client.post("/api/projects/{}/members".format(other), json={"people": [{"email": CLEO["email"], "role": "viewer"}]}).status_code == 404
    max_id = user_id(client, MAX["email"])
    assert max_id in sharing.people_of(db_of(client), one)
    assert max_id not in sharing.people_of(db_of(client), two) and max_id not in sharing.people_of(db_of(client), three)
    # the organization's project list for invites: only the one they may add people to
    names = {p["name"] for p in client.get("/api/orgs/{}/projects".format(w["north"])).json()["projects"]}
    assert "Two" not in names and "Three" not in names and "One renamed" in names


# ---------------------------------------------------------------- role_in and shared_ids agree


def test_role_in_and_shared_ids_agree_for_every_role_and_kind_of_project(client):
    w = world(client)
    db = db_of(client)
    as_(client, CY)
    module = client.post("/api/projects", json={"name": "Ep 1", "parent_id": w["cys"]}).json()["id"]
    quick = client.post("/api/orgs/{}/quick".format(w["north"])).json()["id"]
    old = older_project(client, OWEN["email"], "Owen's old")
    as_(client, OWEN)
    client.post("/api/projects/{}/members".format(old), json={"people": [{"email": CY["email"], "role": "creator"}]})
    as_(client, GUS)
    gone_org = client.post("/api/orgs", json={"name": "Gone"}).json()["ref"]
    put_in_org(client, gone_org, CY, role="member")
    gone = project(client, GUS, gone_org, "Gone film")
    with as_everyone():
        db.run("UPDATE organizations SET deleted = ? WHERE ref = ?", (time.time(), gone_org))
        every = [r["id"] for r in db.all("SELECT id FROM projects")]
    assert module in every and quick in every and old in every and gone in every
    for who in (ADMIN, OWEN, MAX, CY, CLEO, VI, GUS, NED, STAFF):
        uid = user_id(client, who["email"])
        for role in (None, "manager", "member", "viewer"):   # each person in North with each role too
            if who in (OWEN, GUS, NED, ADMIN, STAFF) and role is not None:
                continue
            if role:
                set_role(client, w["north"], who, role)
            shared = set(sharing.shared_ids(db, uid))
            for project_id in every:
                found, _, top = sharing.role_in(db, uid, project_id)
                own_older = top is not None and not top.get("org_id") and top["user_id"] == uid   # listed as theirs
                admin_elsewhere = who is ADMIN and top is not None and top.get("org_id")
                if admin_elsewhere:   # the Studio admin: every project of an organization once opened
                    in_list = project_id in sharing.shared_ids(db, uid, top["org_id"])
                else:
                    in_list = project_id in shared or own_older
                assert (found is not None) == in_list, (who["name"], role, project_id, found)
    set_role(client, w["north"], VI, "viewer")


# ---------------------------------------------------------------- a Viewer makes and spends nothing


def test_a_viewer_only_looks_everywhere_and_nothing_is_charged(client, monkeypatch):
    w = world(client)
    db = db_of(client)
    before = balance(client, w["north"])
    calls = []
    monkeypatch.setattr(client.app.state.agent, "chat", lambda *a, **k: calls.append(a))
    as_(client, VI)
    image = {"workflow": "image/@nano_banana_pro", "name": "one", "values": {"2:value": "A lighthouse"}}
    for place in (w["shared"], w["open"], w["vis"]):   # a creator place, opened to everyone as creator, made by her
        assert client.get("/api/projects/{}".format(place)).json()["project"]["role"] == "viewer"
        for refused in (post_job(client, project_id=place),
                        client.post("/api/estimate", json={"workflow": "video/@seedance_2_5", "project_id": place}),
                        client.post("/api/agent/plan", json={"instruction": "a fox", "project_id": place}),
                        client.post("/api/agent/plans", json={"steps": [{"name": "one", "kind": "image", "settings": image}], "project_id": place}),
                        upload(client, place),
                        client.put("/api/boards/canvas", json={"project": place, "data": {"rows": ["vi"]}}),
                        client.post("/api/projects", json={"name": "Ep", "parent_id": place}),
                        client.put("/api/projects/{}".format(place), json={"name": "x"}),
                        client.post("/api/projects/{}/members".format(place), json={"people": [{"email": NED["email"], "role": "viewer"}]})):
            assert refused.status_code in (403, 404), refused.text
    estimate = client.post("/api/estimate", json={"workflow": "video/@seedance_2_5", "project_id": w["shared"]}).json()
    assert estimate.get("payer") in (None,) or "detail" in estimate
    for refused in (client.post("/api/projects", json={"name": "New", "org": w["north"]}),
                    client.post("/api/orgs/{}/quick".format(w["north"])),
                    post_job(client, org=w["north"]),
                    client.post("/api/orgs/{}/requests".format(w["north"]), json={"period": "day", "amount": 10})):
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"] == orgs.VIEW_ONLY.format("North Films")
    # the money's own locks, for any route that might reach them
    vi = user_id(client, VI["email"])
    with pytest.raises(Exception):
        client.app.state.credits.payer_for({"id": vi}, w["shared"])
    lock = credits_mod.Payer(org_id(client, w["north"]), vi, w["shared"], "North Films")
    with pytest.raises(Exception):
        client.app.state.credits.charge(lock, 10, "generation")
    assert payer.problem(db, org_id(client, w["north"]), vi) == orgs.VIEW_ONLY.format("North Films")
    assert payer.problem(db, org_id(client, w["north"]), vi, need_balance=False, making=False) is None   # a job sent finishes
    assert balance(client, w["north"]) == before and calls == []
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM credit_events WHERE user_id = ?", (vi,))["n"] == 0
    # she looks, plays and downloads
    as_(client, OWEN)
    assert upload(client, w["shared"]).status_code == 200
    as_(client, VI)
    item = client.get("/api/library?project={}".format(w["shared"])).json()["items"][0]
    assert client.get("/api/library/{}/file".format(item["id"])).status_code == 200


def test_a_creator_made_viewer_while_a_plan_waits_and_an_agent_answers(client):
    w = world(client)
    db = db_of(client)
    cy = user_id(client, CY["email"])
    with as_everyone():
        waiting = db.run("INSERT INTO agent_plans (user_id, tab, name, steps, progress, state, created, project_id) "
                         "VALUES (?, 't', 'p', '[]', '[]', 'waiting', ?, ?)", (cy, time.time(), w["cys"]))
        running = db.run("INSERT INTO agent_plans (user_id, tab, name, steps, progress, state, created, project_id) "
                         "VALUES (?, 't2', 'p', '[]', '[]', 'running', ?, ?)", (cy, time.time(), w["cys"]))
    as_(client, MAX)
    changed = client.put("/api/orgs/{}/members/{}".format(w["north"], cy), json={"role": "viewer"})
    assert changed.status_code == 200, changed.text
    with as_everyone():
        states = {r["id"]: r["state"] for r in db.all("SELECT id, state FROM agent_plans WHERE user_id = ?", (cy,))}
    assert states[waiting] == "stopped" and states[running] in ("stopping", "stopped")
    as_(client, CY)
    assert listed(client).get(w["cys"]) == "viewer"   # still in the organization and in their projects
    assert sharing.may_make(db, cy, w["cys"]) is False
    assert post_job(client, project_id=w["cys"]).status_code == 403


# ---------------------------------------------------------------- adding and removing people, changing roles


def test_people_rules_for_each_role_sent_straight_to_the_server(client):
    w = world(client)
    ref = w["north"]
    ids = {who["name"]: user_id(client, who["email"]) for who in (OWEN, MAX, CY, CLEO, VI)}
    # a Manager: Creators and Viewers only, never another Manager or the Owner
    as_(client, MAX)
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Cleo"]), json={"role": "viewer"}).status_code == 200
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Cleo"]), json={"role": "member"}).status_code == 200
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Cleo"]), json={"role": "manager"}).status_code == 403
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Owen"]), json={"role": "member"}).status_code == 403
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Max"]), json={"role": "member"}).status_code == 403   # own
    for refused in (client.put("/api/orgs/" + ref, json={"name": "x"}), client.put("/api/orgs/" + ref, json={"public_links": False}),
                    client.put("/api/orgs/{}/limits".format(ref), json={"member_day": 5}),
                    client.post("/api/orgs/{}/hand-over".format(ref), json={"user_id": ids["Cy"]}),
                    client.request("DELETE", "/api/orgs/" + ref, json={"name": "North Films"}),
                    client.delete("/api/orgs/{}/members/{}".format(ref, ids["Owen"]))):
        assert refused.status_code == 403, refused.text
    may = client.get("/api/orgs/{}/team".format(ref)).json()["may"]   # Manage team (Task 35): its `may` has no rename at all
    assert may["add_people"] and may["invite_roles"] == ["member", "viewer"] and not may["limits"] and not may.get("rename")
    made = client.post("/api/orgs/{}/invites".format(ref), json={"emails": ["new@example.com"], "role": "manager"})
    assert made.status_code == 403
    assert client.post("/api/orgs/{}/invites".format(ref), json={"emails": ["new@example.com"], "role": "viewer"}).status_code == 200
    assert client.delete("/api/orgs/{}/members/{}".format(ref, ids["Vi"])).status_code == 200
    # the Owner: any of the three, and Managers
    as_(client, OWEN)
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Cy"]), json={"role": "manager"}).status_code == 200
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Cy"]), json={"role": "member"}).status_code == 200
    assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Max"]), json={"role": "admin"}).status_code == 400   # gone
    assert client.put("/api/orgs/{}/limits".format(ref), json={"admin_day": 50, "member_day": 20}).status_code == 200
    # a Creator and a Viewer: no people, no roles
    put_in_org(client, ref, VI, role="viewer")
    for who in (CY, VI):
        as_(client, who)
        assert client.put("/api/orgs/{}/members/{}".format(ref, ids["Cleo"]), json={"role": "viewer"}).status_code == 403
        assert client.delete("/api/orgs/{}/members/{}".format(ref, ids["Cleo"])).status_code == 403
        assert client.post("/api/orgs/{}/invites".format(ref), json={"emails": ["x@example.com"], "role": "viewer"}).status_code == 403
        assert client.post("/api/orgs/{}/people".format(ref), json={"people": [{"email": NED["email"], "role": "viewer"}]}).status_code == 403
        # Task 35 (fix 18): neither page nor its data for a Creator or a Viewer
        assert client.get("/api/orgs/" + ref).status_code == 403
        assert client.get("/api/orgs/{}/team".format(ref)).status_code == 403
    # nobody their own; the Owner only by handing over, and becomes a Manager
    as_(client, OWEN)
    assert client.post("/api/orgs/{}/hand-over".format(ref), json={"user_id": ids["Cleo"]}).status_code == 200
    roles = {p["email"]: p["role"] for p in client.get("/api/orgs/{}/team".format(ref)).json()["people"]}
    assert roles[OWEN["email"]] == orgs.AFTER_HANDOVER == "manager" and roles[CLEO["email"]] == "owner"


def test_a_creator_adds_people_only_in_projects_they_made_even_when_given_manager(client):
    w = world(client)
    as_(client, CY)
    assert client.post("/api/projects/{}/members".format(w["cys"]), json={"people": [{"email": CLEO["email"], "role": "viewer"}]}).status_code == 200
    # Cy is a manager of "Shared" by its people list: may rename it, but not add or remove people there
    assert client.put("/api/projects/{}".format(w["shared"]), json={"name": "Shared 2"}).status_code == 200
    refused = client.post("/api/projects/{}/members".format(w["shared"]), json={"people": [{"email": CLEO["email"], "role": "viewer"}]})
    assert refused.status_code == 403 and refused.json()["detail"] == sharing.PEOPLE_REFUSED
    vi = user_id(client, VI["email"])
    assert client.delete("/api/projects/{}/members/{}".format(w["shared"], vi)).status_code == 403
    assert client.get("/api/projects/{}/members".format(w["shared"])).json()["may_people"] is False
    assert client.get("/api/projects/{}/members".format(w["cys"])).json()["may_people"] is True
    # someone from outside whom Cy adds is not added (Task 33, part 4): the answer says so
    added = client.post("/api/projects/{}/members".format(w["cys"]), json={"people": [{"email": NED["email"], "role": "creator"}]}).json()
    assert NED["email"] not in {m["email"] for m in added["members"]}
    assert added["problems"][0]["not_in_org"] is True


def test_adding_a_viewer_as_creator_says_they_only_look_and_a_manager_can_add_to_the_organization_from_a_project(client):
    w = world(client)
    as_(client, OWEN)
    found = client.post("/api/projects/{}/members".format(w["owens"]), json={"people": [{"email": VI["email"], "role": "creator"}]}).json()
    assert found["viewers"] == [{"email": VI["email"], "note": "They are a Viewer in North Films, so they can only look here."}]
    # Task 33 (part 4) replaced "org_role" on a project's Add with the organization's Add people for that project
    as_(client, MAX)
    client.post("/api/orgs/{}/people".format(w["north"]), json={"people": [{"email": NED["email"], "role": "member"}],
                                                               "project_id": w["shared"], "project_role": "creator"})
    roles = {p["email"]: p["role"] for p in client.get("/api/orgs/{}/team".format(w["north"])).json()["people"]}
    assert roles[NED["email"]] == "member"
    refused = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": STAFF["email"], "role": "manager"}], "project_id": w["shared"], "project_role": "creator"}).json()
    assert refused["results"][0]["result"] == "problem"   # above what a Manager gives
    assert STAFF["email"] not in {p["email"] for p in client.get("/api/orgs/{}/team".format(w["north"])).json()["people"]}
    # "org_role" sent on a project's Add the old way adds no one to the organization
    old_way = client.post("/api/projects/{}/members".format(w["shared"]), json={"people": [
        {"email": STAFF["email"], "role": "creator", "org_role": "member"}]}).json()
    assert old_way["problems"][0]["not_in_org"] is True
    assert STAFF["email"] not in {p["email"] for p in client.get("/api/orgs/{}/team".format(w["north"])).json()["people"]}


def test_adding_people_by_email(client):
    w = world(client)
    db = db_of(client)
    ref = w["north"]
    as_(client, OWEN)
    with as_everyone():
        db.run("UPDATE users SET disabled = 1 WHERE email = ?", (STAFF["email"],))
    invited = client.post("/api/orgs/{}/invites".format(ref), json={"emails": [NED["email"]], "role": "viewer"}).json()["invites"][0]
    body = {"people": [{"email": NED["email"], "role": "member"}, {"email": "nobody@example.com", "role": "viewer"},
                       {"email": CY["email"], "role": "viewer"}, {"email": STAFF["email"], "role": "member"},
                       {"email": "not an email", "role": "member"}],
            "project_id": w["owens"], "project_role": "creator"}
    found = client.post("/api/orgs/{}/people".format(ref), json=body)
    assert found.status_code == 200, found.text
    results = {r["email"]: r for r in found.json()["results"]}
    assert results[NED["email"]]["result"] == "added" and results[NED["email"]]["name"] == "Ned"
    assert results[NED["email"]]["invite_closed"] is True and results[NED["email"]]["project"]["added"]
    assert results["nobody@example.com"]["result"] == "no_account" and results["nobody@example.com"]["token"]
    assert results[CY["email"]]["result"] == "already" and results[CY["email"]]["role"] == "member"   # unchanged
    assert results[STAFF["email"]]["result"] == "problem"
    assert results["not an email"]["result"] == "problem"
    with as_everyone():
        assert db.one("SELECT revoked_at FROM invites WHERE id = ?", (invited["id"],))["revoked_at"] is not None
        assert db.one("SELECT COUNT(*) AS n FROM organization_members WHERE org_id = ? AND user_id = ?",
                      (org_id(client, ref), user_id(client, NED["email"])))["n"] == 1
        assert db.one("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'Added someone to an organization'")["n"] == 1
    # pressed twice: no second row
    again = client.post("/api/orgs/{}/people".format(ref), json={"people": [{"email": NED["email"], "role": "member"}]}).json()
    assert again["results"][0]["result"] == "already"
    as_(client, NED)
    assert listed(client).get(w["owens"]) == "creator"
    # Undo: the person just added is removed again
    as_(client, OWEN)
    assert client.delete("/api/orgs/{}/members/{}".format(ref, user_id(client, NED["email"]))).status_code == 200
    # a Manager: a role above their own is refused, Creators and Viewers added
    as_(client, MAX)
    found = client.post("/api/orgs/{}/people".format(ref), json={"people": [
        {"email": NED["email"], "role": "manager"}, {"email": GUS["email"], "role": "viewer"}]}).json()
    results = {r["email"]: r["result"] for r in found["results"]}
    assert results == {NED["email"]: "problem", GUS["email"]: "added"}
    # no credits nor limits ever given
    with as_everyone():
        row = db.one("SELECT day_rule, month_rule FROM organization_members WHERE user_id = ? AND org_id = ?",
                     (user_id(client, GUS["email"]), org_id(client, ref)))
    assert (row["day_rule"], row["month_rule"]) == ("role", "role")


def test_one_count_a_day_for_invites_and_people_added(client, monkeypatch):
    w = world(client)
    monkeypatch.setattr(orgs, "INVITES_PER_DAY", 1)
    as_(client, OWEN)
    assert client.post("/api/orgs/{}/people".format(w["north"]), json={"people": [{"email": NED["email"], "role": "viewer"}]}).json()["results"][0]["result"] == "added"
    refused = client.post("/api/orgs/{}/invites".format(w["north"]), json={"emails": ["late@example.com"], "role": "viewer"})
    assert refused.status_code == 429


# ---------------------------------------------------------------- the Studio admin


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_the_studio_admin_sees_manages_and_generates_in_an_organization_they_are_not_in(client):
    w = world(client)
    db = db_of(client)
    ref = w["north"]
    as_(client, ADMIN)
    assert all(o["ref"] != ref for o in client.get("/api/orgs").json()["orgs"])       # not a member
    assert ref in {o["ref"] for o in client.get("/api/orgs/all?q=north").json()["orgs"]}
    assert w["cys"] not in listed(client)                                               # not in the general list
    opened = {p["id"]: p["role"] for p in client.get("/api/projects?org=" + ref).json()["projects"]}
    assert all(opened.get(w[k]) == "owner" for k in ("owens", "shared", "open", "cys", "cleos", "vis"))
    page = client.get("/api/orgs/" + ref).json()
    assert page["as_admin"] is True and page["role"] == "owner" and page["may"]["limits"]
    assert ADMIN["email"] not in {p["email"] for p in page["people"]}
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'Opened an organization as Studio admin'")["n"] == 1
    assert client.put("/api/orgs/{}/members/{}".format(ref, user_id(client, MAX["email"])), json={"role": "member"}).status_code == 200
    assert client.post("/api/projects/{}/members".format(w["cys"]), json={"people": [{"email": CLEO["email"], "role": "viewer"}]}).status_code == 200
    # every limit passes; charged once to North; refused at an empty balance
    with as_everyone():
        db.run("UPDATE organizations SET member_day = 0, admin_day = 0 WHERE ref = ?", (ref,))
        db.run("UPDATE projects SET project_limit = 0, credit_limit = 0 WHERE id = ?", (w["cys"],))
    before = balance(client, ref)
    queued = post_job(client, project_id=w["cys"])
    assert queued.status_code == 200, queued.text
    cost = queued.json()["credits"]
    assert balance(client, ref) == before - cost
    with as_everyone():
        event = db.one("SELECT user_id, org_id FROM credit_events WHERE reason = 'generation' ORDER BY id DESC LIMIT 1")
    assert event["user_id"] == user_id(client, ADMIN["email"]) and event["org_id"] == org_id(client, ref)
    with as_everyone():
        db.run("UPDATE organizations SET credits = 0 WHERE ref = ?", (ref,))
    assert post_job(client, project_id=w["cys"]).status_code == 402
    with as_everyone():
        db.run("UPDATE organizations SET credits = 1000, switched_off = ? WHERE ref = ?", (time.time(), ref))
    assert post_job(client, project_id=w["cys"]).status_code == 403
    # a console staff role, and the admin's rights while someone views as them: nothing extra
    as_(client, STAFF)
    assert client.get("/api/projects/{}".format(w["cys"])).status_code == 404
    assert client.get("/api/orgs/" + ref).status_code == 404
    assert client.get("/api/orgs/all").status_code == 404
    admin = user_id(client, ADMIN["email"])
    token = orgs.VIEWING.set(admin)
    try:
        assert sharing.role_in(db, admin, w["cys"])[0] is None and not orgs.studio_admin(db, admin)
    finally:
        orgs.VIEWING.reset(token)
    assert sharing.role_in(db, admin, w["cys"])[0] == "owner"


def test_a_person_in_two_organizations_with_different_roles(client):
    w = world(client)
    put_in_org(client, w["south"], VI, role="manager")
    as_(client, VI)
    roles = {o["ref"]: o["role"] for o in client.get("/api/orgs").json()["orgs"]}
    assert roles == {w["north"]: "viewer", w["south"]: "manager"}
    assert client.post("/api/projects", json={"name": "Mine", "org": w["south"]}).status_code == 200
    assert client.post("/api/projects", json={"name": "Mine", "org": w["north"]}).status_code == 403


def test_todays_members_keep_their_limits_and_requests(client):
    w = world(client)
    with as_everyone():
        db_of(client).run("UPDATE organizations SET member_day = 30, admin_day = 70 WHERE ref = ?", (w["north"],))
    as_(client, CY)
    standing = client.get("/api/orgs/{}/credits".format(w["north"])).json()
    assert standing["day_limit"] == 30 and standing["role"] == "member"
    asked = client.post("/api/orgs/{}/requests".format(w["north"]), json={"period": "day", "amount": 10})
    assert asked.status_code == 200, asked.text
    as_(client, MAX)
    assert client.get("/api/orgs/{}/credits".format(w["north"])).json()["day_limit"] == 70   # the Managers' limit
    assert client.get("/api/orgs/{}/requests".format(w["north"])).json()["waiting"] == []     # the Owner decides
    as_(client, OWEN)
    waiting = client.get("/api/orgs/{}/requests".format(w["north"])).json()["waiting"]
    assert len(waiting) == 1
    assert client.post("/api/orgs/{}/requests/{}".format(w["north"], waiting[0]["id"]), json={"choice": "allow"}).status_code == 200


def test_a_stored_admin_works_as_a_manager(client):
    w = world(client)
    set_role(client, w["north"], MAX, "admin")
    as_(client, MAX)
    assert listed(client).get(w["cys"]) is None and listed(client).get(w["shared"]) == "manager"
    assert {o["ref"]: o["role"] for o in client.get("/api/orgs").json()["orgs"]}[w["north"]] == "manager"


# ---------------------------------------------------------------- migration 0051


def test_0051_up_down_up(scratch):  # noqa: F811
    schema.upgrade(scratch, "0050")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO users (email, name, password_hash, role, created) VALUES ('a@x.com', 'A', 'x', 'user', now())")
        uid = conn.execute("SELECT id FROM users").fetchone()[0]
        conn.execute("INSERT INTO organizations (ref, name, created_by, created) VALUES ('ORGabcdefghijklm', 'O', %s, now())", (uid,))
        org = conn.execute("SELECT id FROM organizations").fetchone()[0]
        conn.execute("INSERT INTO organization_members (org_id, user_id, role, joined) VALUES (%s, %s, 'owner', now())", (org, uid))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE organization_members SET role = 'viewer'")
    schema.upgrade(scratch, "0051")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO users (email, name, password_hash, role, created) VALUES ('b@x.com', 'B', 'x', 'user', now())")
        other = conn.execute("SELECT id FROM users WHERE email = 'b@x.com'").fetchone()[0]
        conn.execute("INSERT INTO organization_members (org_id, user_id, role, joined) VALUES (%s, %s, 'viewer', now())", (org, other))
        conn.execute("INSERT INTO invites (email, token_hash, created, expires, org_id, org_role) "
                     "VALUES ('c@x.com', 'h', now(), now(), %s, 'manager')", (org,))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE organization_members SET role = 'boss' WHERE user_id = %s", (other,))
    with pytest.raises(Exception) as refused:
        schema.downgrade(scratch, "0050")
    assert "Managers or Viewers" in str(refused.value)
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("UPDATE organization_members SET role = 'member' WHERE role = 'viewer'")
        conn.execute("DELETE FROM invites")
        assert conn.execute("SELECT COUNT(*) FROM organization_members").fetchone()[0] == 2   # no row changed by the migration
    schema.downgrade(scratch, "0050")
    schema.upgrade(scratch, "0051")


# ---------------------------------------------------------------- review fixes (Task 32)


def test_only_the_projects_owner_opens_it_to_the_organization(client):
    w = world(client)
    as_(client, MAX)   # a Manager in "Shared" (added as viewer): manages it, but doesn't open it to everyone
    refused = client.put("/api/projects/{}/org-open".format(w["shared"]), json={"role": "creator"})
    assert refused.status_code == 403
    as_(client, OWEN)
    assert client.put("/api/projects/{}/org-open".format(w["shared"]), json={"role": "viewer"}).status_code == 200
    as_(client, CY)   # Cy owns what she made
    assert client.put("/api/projects/{}/org-open".format(w["cys"]), json={"role": "viewer"}).status_code == 200


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_a_studio_admin_in_the_organization_is_not_stopped_by_a_used_limit_on_claude_calls(client):
    w = world(client)
    put_in_org(client, w["north"], ADMIN, role="member")
    with as_everyone():
        db_of(client).run("UPDATE organizations SET member_day = 0 WHERE ref = ?", (w["north"],))
    credits = client.app.state.credits
    admin = user_id(client, ADMIN["email"])
    assert payer.limit_problem(credits, org_id(client, w["north"]), admin) is None
    assert credits.standing(org_id(client, w["north"]), admin)["day_limit"] is None
    cy = user_id(client, CY["email"])
    assert payer.limit_problem(credits, org_id(client, w["north"]), cy) == payer.DAY_SPENT   # an ordinary Creator is


def test_only_the_projects_owner_lowers_a_stored_manager_by_adding_them_again(client):
    w = world(client)
    as_(client, MAX)   # may add people to "Shared", but Cy is a stored manager there
    found = client.post("/api/projects/{}/members".format(w["shared"]), json={"people": [{"email": CY["email"], "role": "viewer"}]}).json()
    assert found["added"] == [] and "Only the project's owner" in found["problems"][0]["problem"]
    with as_everyone():
        stored = db_of(client).one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?",
                                   (w["shared"], user_id(client, CY["email"])))["role"]
    assert stored == "manager"


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_a_studio_admin_not_in_the_organization_is_not_in_whos_here(client):
    import json as json_
    from test_presence import presence_from, refs, wait
    w = world(client)
    as_(client, OWEN)
    ref = refs(client, w["owens"])
    hub = client.app.state.hub
    with client.websocket_connect("/api/events") as owen_ws:
        owen_ws.receive_text()
        owen_ws.send_text(json_.dumps({"page": "/canvas/" + ref}))
        assert wait(lambda: len(hub.present(w["owens"])) == 1)
        assert [p["name"] for p in presence_from(owen_ws, w["owens"])] == ["Owen"]   # his own arrival
        assert client.post("/api/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}).status_code == 200
        with client.websocket_connect("/api/events") as admin_ws:
            admin_ws.receive_text()
            admin_ws.send_text(json_.dumps({"page": "/canvas/" + ref}))
            assert wait(lambda: len(hub.present(w["owens"])) == 2)
            client.app.state.presence_changed(w["owens"])
            people = presence_from(owen_ws, w["owens"])
            assert [p["name"] for p in people] == ["Owen"]


def test_made_a_viewer_their_director_productions_pause(client):
    w = world(client)
    db = db_of(client)
    cy = user_id(client, CY["email"])
    with as_everyone():
        db.run("INSERT INTO director_runs (id, user_id, project_id, created, status, data) VALUES ('run-cy', ?, ?, ?, 'running', ?)",
               (cy, w["cys"], time.time(), '{"status": "running", "modules": []}'))
    as_(client, OWEN)
    assert client.put("/api/orgs/{}/members/{}".format(w["north"], cy), json={"role": "viewer"}).status_code == 200
    with as_everyone():
        row = db.one("SELECT status, data FROM director_runs WHERE id = 'run-cy'")
    assert row["status"] == "paused" and '"paused"' in row["data"]


def test_adding_and_removing_again_still_counts_each_add(client, monkeypatch):
    w = world(client)
    monkeypatch.setattr(orgs, "INVITES_PER_DAY", 2)
    as_(client, OWEN)
    ned = user_id(client, NED["email"])
    results = []
    for _ in range(3):
        found = client.post("/api/orgs/{}/people".format(w["north"]), json={"people": [{"email": NED["email"], "role": "viewer"}]}).json()
        results.append(found["results"][0]["result"])
        client.delete("/api/orgs/{}/members/{}".format(w["north"], ned))
    assert results == ["added", "added", "problem"]


def test_a_viewer_gets_no_price_outside_a_project_either(client):
    w = world(client)
    as_(client, VI)
    refused = client.post("/api/estimate", json={"workflow": "video/@seedance_2_5", "org": w["north"]})
    assert refused.status_code == 403 and refused.json()["detail"] == orgs.VIEW_ONLY.format("North Films")
    as_(client, CY)
    assert client.post("/api/estimate", json={"workflow": "video/@seedance_2_5", "org": w["north"]}).status_code == 200


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_opening_an_organization_is_audited_once_an_hour(client):
    w = world(client)
    as_(client, ADMIN)
    for _ in range(3):
        assert client.get("/api/orgs/" + w["north"]).status_code == 200
        client.get("/api/projects?org=" + w["north"])
    with as_everyone():
        rows = db_of(client).all("SELECT action FROM audit_log WHERE action LIKE 'Opened an organization%'")
    assert sorted(r["action"] for r in rows) == ["Opened an organization as Studio admin",
                                                 "Opened an organization's projects as Studio admin"]


def test_a_viewer_moves_no_older_project_into_the_organization(client):
    w = world(client)
    old = older_project(client, VI["email"], "Vi's old")
    as_(client, VI)
    refused = client.post("/api/projects/{}/move".format(old), json={"org": w["north"]})
    assert refused.status_code == 403


def test_requests_for_access_go_only_to_those_who_decide_them(client):
    w = world(client)
    deciders = set(sharing.managers_of(db_of(client), w["shared"]))
    assert user_id(client, OWEN["email"]) in deciders and user_id(client, MAX["email"]) in deciders
    assert user_id(client, CY["email"]) not in deciders   # a Creator given Manager there: decides nothing
    as_(client, CY)
    assert "requests" not in client.get("/api/projects/{}/members".format(w["shared"])).json()
