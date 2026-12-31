"""Organizations (migration 0039, orgs.py, api/orgs.py) and "everyone needs an organization to create"
(8-organization-credits-only.md, section 1): each role on every organization route, two organizations kept apart, the
project roles of 2.3, guests, someone removed losing what they made there by every route, one Owner always, moving an
older project, invites to an organization, public links forbidden, older projects, Quick creations, and the migration."""

import pytest
import asyncio
import json
import threading
import time

import psycopg

from orgs_help import add_guest, older_project, put_in_org, user_id
from scene import orgs, schema, sharing
from scene.db import as_everyone
from test_api import ADMIN, console, post_job, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, PNG, as_, upload

DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}
EVE = {"name": "Eve", "email": "eve@example.com", "password": "correct horse 5"}
NEW = {"name": "Nia", "password": "correct horse 9"}
GONE = "This invite doesn't work any more. Ask for a new one."


def db_of(client):
    return client.app.state.db


def plain(client, who):
    """Make this account an ordinary one (not the Studio admin): for tests of what an organization's own roles allow,
    which a Studio admin passes (Task 32, orgs.studio_admin)."""
    with as_everyone():
        db_of(client).run("UPDATE users SET role = 'user' WHERE email = ?", (who["email"],))


def team(client):
    """Ada (the first account: a Studio admin) owns "North Films" with Bob as a Manager (Task 32: the Admin role is gone;
    he is added to Film, so he manages it) and Cat as a Creator; Dan is in no organization; Eve owns "South Studio".
    Ada owns the project "Film" in North with one upload of hers. Ada is signed in. Returns (north ref, south ref, film
    id)."""
    client.app.state.settings.signups_per_day = 0
    for who in (ADMIN, BOB, CAT, DAN, EVE):
        register(client, **who, org=False)
    as_(client, EVE)
    south = client.post("/api/orgs", json={"name": "South Studio"}).json()["ref"]
    as_(client, ADMIN)
    north = client.post("/api/orgs", json={"name": "North Films"}).json()
    assert north["role"] == "owner" and north["ref"].startswith("ORG")
    put_in_org(client, north["ref"], BOB, role="manager")
    put_in_org(client, north["ref"], CAT, role="member")
    film = client.post("/api/projects", json={"name": "Film", "org": north["ref"]}).json()["id"]
    assert upload(client, film).status_code == 200
    with as_everyone():   # Bob is in Film's people list (a Manager sees only the projects he is added to)
        db_of(client).run("INSERT INTO project_members (project_id, user_id, role, added_by, created) VALUES (?, ?, 'viewer', ?, ?)",
                          (film, user_id(client, BOB["email"]), user_id(client, ADMIN["email"]), time.time()))
    return north["ref"], south, film


def roles_in(client, ref):
    return {p["email"]: p["role"] for p in client.get("/api/orgs/{}/team".format(ref)).json()["people"]}   # Manage team (Task 35)


# ---------------------------------------------------------------- each role on every route


def org_routes(ref, someone):
    """(method, path, body) of every organization route that changes or shows something of it."""
    return [("get", "/api/orgs/" + ref, None), ("put", "/api/orgs/" + ref, {"name": "Renamed"}),
            ("put", "/api/orgs/" + ref, {"public_links": False}), ("delete", "/api/orgs/" + ref, {"name": "wrong"}),
            ("put", "/api/orgs/{}/members/{}".format(ref, someone), {"role": "member"}),
            ("delete", "/api/orgs/{}/members/{}".format(ref, someone), None),
            ("post", "/api/orgs/{}/hand-over".format(ref), {"user_id": someone}),
            ("get", "/api/orgs/{}/projects".format(ref), None),
            ("post", "/api/orgs/{}/invites".format(ref), {"emails": ["x@example.com"], "role": "member"}),
            ("post", "/api/orgs/{}/invites/999/renew".format(ref), None), ("delete", "/api/orgs/{}/invites/999".format(ref), None),
            ("post", "/api/orgs/{}/quick".format(ref), None)]


def call(client, method, path, body):
    if body is None:
        return getattr(client, method)(path) if method != "post" else client.post(path)
    return client.request(method.upper(), path, json=body)


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_outsiders_get_404_on_every_route_and_a_studio_admin_is_there_as_owner(client):
    north, south, _ = team(client)
    dan = user_id(client, DAN["email"])
    for who in (DAN, EVE):   # in no organization, and in another
        as_(client, who)
        assert {call(client, m, p, b).status_code for m, p, b in org_routes(north, dan)} == {404}
    as_(client, ADMIN)   # a Studio admin (Task 32): South's settings open, as its Owner, marked
    seen = client.get("/api/orgs/" + south).json()
    assert seen["as_admin"] is True and seen["role"] == "owner"
    plain(client, ADMIN)   # an ordinary Owner of North: nothing of South
    assert {call(client, m, p, b).status_code for m, p, b in org_routes(south, dan)} == {404}
    client.post("/api/auth/logout")
    assert {call(client, m, p, b).status_code for m, p, b in org_routes(north, dan)} == {401}


def test_a_member_sees_the_settings_and_quick_creations_and_nothing_more(client):
    north, _, _ = team(client)
    bob = user_id(client, BOB["email"])
    as_(client, CAT)
    # Changed on purpose in Task 35 (fix 18): a Creator gets neither Organization settings nor Manage team (403); they
    # still leave, from the switcher
    assert client.get("/api/orgs/" + north).status_code == 403
    assert client.get("/api/orgs/{}/team".format(north)).status_code == 403
    assert client.post("/api/orgs/{}/quick".format(north)).status_code == 200
    for method, path, body in org_routes(north, bob):
        if path.endswith("/quick") or (method == "get" and path == "/api/orgs/" + north):
            continue
        assert call(client, method, path, body).status_code == 403, (method, path, body)


def test_a_manager_invites_and_removes_creators_only_and_not_public_links(client):
    north, _, _ = team(client)
    ada, cat = user_id(client, ADMIN["email"]), user_id(client, CAT["email"])
    as_(client, BOB)
    assert client.put("/api/orgs/" + north, json={"name": "Mine"}).status_code == 403             # the Owner's
    assert client.put("/api/orgs/" + north, json={"public_links": False}).status_code == 403      # the Owner's (Task 32)
    assert client.post("/api/orgs/{}/invites".format(north), json={"emails": ["a@x.com"], "role": "manager"}).status_code == 403
    assert client.post("/api/orgs/{}/invites".format(north), json={"emails": ["m@x.com"], "role": "member"}).status_code == 200
    assert client.put("/api/orgs/{}/members/{}".format(north, cat), json={"role": "manager"}).status_code == 403
    assert client.post("/api/orgs/{}/hand-over".format(north), json={"user_id": cat}).status_code == 403
    assert client.delete("/api/orgs/{}/members/{}".format(north, ada)).status_code == 403             # the Owner
    assert client.request("DELETE", "/api/orgs/" + north, json={"name": "North Films"}).status_code == 403
    assert client.get("/api/orgs/{}/projects".format(north)).json()["projects"][0]["name"] == "Film"
    assert client.delete("/api/orgs/{}/members/{}".format(north, cat)).status_code == 200              # a Member
    assert CAT["email"] not in roles_in(client, north)


def test_the_owner_does_everything_but_change_their_own_role_or_leave(client):
    north, _, _ = team(client)
    ada, bob, cat = (user_id(client, w["email"]) for w in (ADMIN, BOB, CAT))
    assert client.put("/api/orgs/{}/members/{}".format(north, ada), json={"role": "member"}).status_code == 403
    assert client.delete("/api/orgs/{}/members/{}".format(north, ada)).status_code == 409   # hand over first
    assert client.put("/api/orgs/{}/members/{}".format(north, cat), json={"role": "owner"}).status_code == 400
    assert client.put("/api/orgs/{}/members/{}".format(north, cat), json={"role": "admin"}).status_code == 400   # gone
    assert client.put("/api/orgs/{}/members/{}".format(north, cat), json={"role": "manager"}).status_code == 200
    assert client.put("/api/orgs/" + north, json={"name": "North Films Ltd"}).json()["name"] == "North Films Ltd"
    assert client.delete("/api/orgs/{}/members/{}".format(north, bob)).status_code == 200   # a Manager too
    as_(client, CAT)   # nobody changes their own role, a Manager neither
    assert client.put("/api/orgs/{}/members/{}".format(north, cat), json={"role": "member"}).status_code == 403
    assert client.delete("/api/orgs/{}/members/{}".format(north, cat)).json() == {"ok": True, "left": True}   # leaves
    assert client.get("/api/orgs").json()["orgs"] == []


def test_the_owner_hands_over_and_two_handovers_at_once_leave_one_owner(client):
    north, _, _ = team(client)
    db = db_of(client)
    plain(client, ADMIN)   # an ordinary Owner: a Studio admin acts as the Owner even after handing over
    ada = {"id": user_id(client, ADMIN["email"])}
    org = orgs.require(db, ada, north, "owner")
    results = []

    def give(to):
        try:
            orgs.hand_over(db, org, ada, user_id(client, to["email"]))
            results.append("ok")
        except Exception as error:   # the second finds Ada no longer the Owner
            results.append(getattr(error, "status_code", error))
    threads = [threading.Thread(target=give, args=(who,)) for who in (BOB, CAT)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(map(str, results)) == ["403", "ok"]
    with as_everyone():
        owners = db.all("SELECT user_id FROM organization_members WHERE org_id = ? AND role = 'owner'", (org["id"],))
    assert len(owners) == 1 and owners[0]["user_id"] != ada["id"]
    assert roles_in(client, north)[ADMIN["email"]] == orgs.AFTER_HANDOVER == "manager"
    with as_everyone():   # the database itself refuses a second Owner
        try:
            db.run("UPDATE organization_members SET role = 'owner' WHERE org_id = ? AND user_id = ?", (org["id"], ada["id"]))
            raise AssertionError("a second owner was allowed")
        except psycopg.errors.UniqueViolation:
            pass


def test_making_an_organization_needs_only_a_name_and_ten_a_day(client):
    register(client, org=False)
    assert client.post("/api/orgs", json={"name": "  "}).status_code == 400
    for n in range(orgs.MADE_PER_DAY):
        assert client.post("/api/orgs", json={"name": "Team {}".format(n)}).status_code == 200
    refused = client.post("/api/orgs", json={"name": "One more"})
    assert refused.status_code == 429 and "10" in refused.json()["detail"]
    assert len(client.get("/api/orgs").json()["orgs"]) == orgs.MADE_PER_DAY
    with as_everyone():
        assert db_of(client).one("SELECT credits FROM users WHERE email = ?", (ADMIN["email"],))   # nothing given to the org


def test_deleting_needs_the_typed_name_waits_for_running_work_and_stops_its_projects(client):
    north, _, film = team(client)
    db = db_of(client)
    assert client.request("DELETE", "/api/orgs/" + north, json={"name": "North"}).status_code == 400
    with as_everyone():
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, project_id) "
               "VALUES ('run1', ?, 'x', 'image/x', 'image', '{}', 'running', ?, ?)", (user_id(client, ADMIN["email"]), time.time(), film))
    assert client.request("DELETE", "/api/orgs/" + north, json={"name": "North Films"}).status_code == 409
    with as_everyone():
        db.run("UPDATE jobs SET status = 'done' WHERE id = 'run1'")
    assert client.request("DELETE", "/api/orgs/" + north, json={"name": "North Films"}).json() == {"ok": True}
    assert client.get("/api/projects/{}".format(film)).status_code == 404   # its projects stop opening
    assert client.get("/api/orgs/" + north).status_code == 404
    with as_everyone():
        assert db.one("SELECT deleted FROM organizations WHERE ref = ?", (north,))["deleted"]   # a soft delete


# ---------------------------------------------------------------- projects: 2.3, two organizations, guests


def test_the_project_roles_of_an_organization(client):
    north, _, film = team(client)
    db = db_of(client)
    ada, bob, cat, dan = (user_id(client, w["email"]) for w in (ADMIN, BOB, CAT, DAN))
    role = lambda who: sharing.role_in(db, who, film)[0]   # noqa: E731
    assert (role(ada), role(bob), role(cat), role(dan)) == ("owner", "manager", None, None)   # Bob: added, a Manager
    # Cat makes a project: she owns it while she is in the organization; the Owner owns it too; a Manager not added to
    # it can't tell it exists (Task 32)
    as_(client, CAT)
    hers = client.post("/api/projects", json={"name": "Cat's", "org": north}).json()["id"]
    assert [sharing.role_in(db, who, hers)[0] for who in (cat, ada, bob)] == ["owner", "owner", None]
    as_(client, ADMIN)
    # a member: their role in the project, or the role it is opened to the organization with, the higher counts
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "viewer"}]})
    assert role(cat) == "viewer"
    assert client.put("/api/projects/{}/org-open".format(film), json={"role": "creator"}).json()["org_open"] == "creator"
    assert role(cat) == "creator"
    client.put("/api/projects/{}/members/{}".format(film, cat), json={"role": "manager"})
    assert role(cat) == "manager"
    # a guest (in the project, not in the organization: added before Task 33, which adds only the organization's
    # people): a viewer at most, whatever role is stored, and the open role gives them nothing
    add_guest(client, film, DAN, "creator")
    found = client.get("/api/projects/{}/members".format(film)).json()
    assert role(dan) == "viewer" and {m["email"]: m.get("guest") for m in found["members"]}[DAN["email"]] is True
    # the maker who leaves is no longer its owner, nor in it
    as_(client, CAT)
    client.delete("/api/orgs/{}/members/{}".format(north, cat))
    assert sharing.role_in(db, cat, hers)[0] is None and role(cat) is None
    assert [p["id"] for p in client.get("/api/projects").json()["projects"]] == []


def test_a_guest_cannot_generate_or_message_the_agent(client):
    north, _, film = team(client)
    add_guest(client, film, DAN, "manager")   # a guest, added before Task 33 (part 4): a project's Add takes only its organization's people now
    as_(client, DAN)
    assert client.get("/api/projects/{}".format(film)).json()["project"]["role"] == "viewer"
    assert post_job(client, project_id=film).status_code == 403
    assert client.post("/api/agent/plan", json={"instruction": "a fox", "project_id": film}).status_code == 403
    assert upload(client, film).status_code == 403


def test_two_organizations_see_nothing_of_each_other(client):
    north, south, film = team(client)
    plain(client, ADMIN)
    as_(client, EVE)
    theirs = client.post("/api/projects", json={"name": "South film"}).json()["id"]   # her only organization
    upload(client, theirs)
    put_in_org(client, south, CAT)   # Cat is in both, a Member of each
    as_(client, CAT)
    assert {p["name"] for p in client.get("/api/projects").json()["projects"]} == set()   # in neither project
    as_(client, EVE)
    listed = client.get("/api/projects").json()["projects"]
    assert [p["name"] for p in listed] == ["South film"] and listed[0]["org"]["ref"] == south
    assert client.get("/api/projects/{}".format(film)).status_code == 404
    assert client.get("/api/library?project={}".format(film)).status_code == 404
    as_(client, ADMIN)
    assert client.get("/api/projects/{}".format(theirs)).status_code == 404
    assert client.get("/api/library?org=" + south).status_code == 404
    assert [p["name"] for p in client.get("/api/projects").json()["projects"]] == ["Film"]
    mine = client.get("/api/library?org=" + north).json()["items"]
    assert len(mine) == 1 and client.get("/api/library?org=older").json()["items"] == []
    # a new project names an organization the person is in; with two, one must be named
    assert client.post("/api/projects", json={"name": "X", "org": south}).status_code == 404
    put_in_org(client, south, ADMIN)
    assert client.post("/api/projects", json={"name": "X"}).status_code == 400


# ---------------------------------------------------------------- someone removed loses what they made there


def test_someone_removed_loses_each_item_they_made_there_by_every_route_and_their_work_stays(client):
    north, _, film = team(client)
    db = db_of(client)
    from scene import core
    as_(client, BOB)   # the Manager makes things in Ada's project
    made = upload(client, film).json()["id"]
    kept = client.post("/api/kit", json={"project_id": film, "text": "INT. NIGHT", "name": "Script"})
    assert kept.status_code == 200
    pid = core.public_ids(db, "generations", [made])[made]
    with as_everyone():   # a video of Ada's given to Bob alone, a waiting and a running plan, a running turn of his
        ada_item = db.one("SELECT id FROM generations WHERE user_id = ?", (user_id(client, ADMIN["email"]),))["id"]
        bob = user_id(client, BOB["email"])
        db.run("INSERT INTO item_access (item_id, user_id, created) VALUES (?, ?, ?)", (ada_item, bob, time.time()))
        waiting = db.run("INSERT INTO agent_plans (user_id, project_id, tab, name, steps, progress, state, created) "
                         "VALUES (?, ?, 't', 'p', '[]', '[]', 'waiting', ?)", (bob, film, time.time()))
        running = db.run("INSERT INTO agent_plans (user_id, project_id, tab, name, steps, progress, state, created) "
                         "VALUES (?, ?, 't2', 'p', '[]', '[]', 'running', ?)", (bob, film, time.time()))
        db.run("INSERT INTO agent_turns (id, user_id, project_id, tab, state, started) VALUES ('turn0001', ?, ?, 'main', 'running', now())",
               (bob, film))
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, project_id) "
               "VALUES ('bobjob', ?, 'x', 'image/x', 'image', '{}', 'failed', ?, ?)", (bob, time.time(), film))
    before = {
        "item": client.get("/api/library/{}".format(made)).status_code, "file": client.get("/api/library/{}/file".format(made)).status_code,
        "m": client.get("/api/m/" + pid).status_code, "v": client.get("/api/v/" + pid).status_code,
        "share": client.get("/api/library/{}/share".format(made)).status_code}
    assert set(before.values()) == {200}, before
    as_(client, ADMIN)
    assert client.delete("/api/orgs/{}/members/{}".format(north, bob)).status_code == 200
    as_(client, BOB)
    for path in ("/api/library/{}".format(made), "/api/library/{}/file".format(made), "/api/library/{}/poster".format(made),
                 "/api/library/{}/about".format(made), "/api/m/" + pid, "/api/v/" + pid, "/api/v/{}/file".format(pid),
                 "/api/library/{}/share".format(made), "/api/projects/{}".format(film), "/api/kit?project={}".format(film),
                 "/api/projects/{}/members".format(film), "/api/library?project={}".format(film),
                 "/api/v/" + core.public_ids(db, "generations", [ada_item])[ada_item]):
        assert client.get(path).status_code == 404, path
    assert client.put("/api/library/{}".format(made), json={"name": "Mine"}).status_code == 404
    assert client.delete("/api/library/{}".format(made)).status_code == 404
    assert client.post("/api/library/{}/reference".format(made)).status_code == 404
    assert client.post("/api/jobs/bobjob/retry").status_code == 404
    assert client.delete("/api/jobs/bobjob").status_code == 404
    assert made not in [i["id"] for i in client.get("/api/library").json()["items"]]
    assert client.get("/api/projects").json()["projects"] == []
    assert "bobjob" not in [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert client.get("/api/agent/turns/turn0001").status_code == 404
    with as_everyone():
        assert db.one("SELECT state FROM agent_plans WHERE id = ?", (waiting,))["state"] == "stopped"
        assert db.one("SELECT state FROM agent_plans WHERE id = ?", (running,))["state"] == "stopping"
        assert db.one("SELECT state FROM agent_turns WHERE id = 'turn0001'")["state"] == "stopped"
        assert db.one("SELECT COUNT(*) AS n FROM item_access")["n"] == 0
        assert db.one("SELECT id FROM generations WHERE id = ?", (made,)) is not None   # their work stays
    as_(client, ADMIN)
    assert made in [i["id"] for i in client.get("/api/library?project={}".format(film)).json()["items"]]
    assert [e["name"] for e in client.get("/api/kit?project={}".format(film)).json()["entries"]] == ["Script"]


def test_kit_is_kept_under_the_maker_and_an_owner_who_did_not_make_the_project_reads_it(client):
    north, _, _ = team(client)
    as_(client, CAT)
    hers = client.post("/api/projects", json={"name": "Cat's", "org": north}).json()["id"]
    assert client.post("/api/kit", json={"project_id": hers, "text": "INT. DAY", "name": "Scene"}).status_code == 200
    as_(client, ADMIN)   # the Owner, who didn't make it, reads and adds to the same NeuralCore
    from scene import kit
    assert kit.keeper_of(db_of(client), user_id(client, ADMIN["email"]), hers) == user_id(client, CAT["email"])
    assert [e["name"] for e in client.get("/api/kit?project={}".format(hers)).json()["entries"]] == ["Scene"]


# ---------------------------------------------------------------- moving an older project


def test_moving_an_older_project_lists_who_loses_rights_waits_for_running_work_and_is_audited(client):
    north, south, _ = team(client)
    db = db_of(client)
    plain(client, ADMIN)   # an ordinary owner: South is not hers
    old = older_project(client, ADMIN["email"])
    client.post("/api/projects/{}/members".format(old), json={"people": [{"email": DAN["email"], "role": "creator"},
                                                                         {"email": CAT["email"], "role": "creator"}]})
    assert client.get("/api/projects/{}/move?org={}".format(old, south)).status_code == 404   # not hers
    seen = client.get("/api/projects/{}/move?org={}".format(old, north)).json()
    assert [p["email"] for p in seen["losing"]] == [DAN["email"]] and seen["running"] == ""
    with as_everyone():
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, project_id) "
               "VALUES ('oldjob', ?, 'x', 'image/x', 'image', '{}', 'queued', ?, ?)", (user_id(client, ADMIN["email"]), time.time(), old))
    assert client.post("/api/projects/{}/move".format(old), json={"org": north}).status_code == 409
    with as_everyone():
        db.run("UPDATE jobs SET status = 'done' WHERE id = 'oldjob'")
    as_(client, CAT)   # only its owner moves it
    assert client.post("/api/projects/{}/move".format(old), json={"org": north}).status_code == 403
    as_(client, ADMIN)
    moved = client.post("/api/projects/{}/move".format(old), json={"org": north}).json()
    assert moved["ok"] and moved["organization"]["ref"] == north
    assert sharing.role_in(db, user_id(client, DAN["email"]), old)[0] == "viewer"
    assert sharing.role_in(db, user_id(client, BOB["email"]), old)[0] is None   # a Manager not added: not his (Task 32)
    assert client.post("/api/projects/{}/move".format(old), json={"org": north}).status_code == 400   # once only
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'Moved a project to an organization'")["n"] == 1


# ---------------------------------------------------------------- older projects and no organization


def test_an_older_project_opens_and_shares_but_starts_no_paid_work(client):
    team(client)
    old = older_project(client, ADMIN["email"])
    assert upload(client, old).status_code == 200                                     # organize: bring files in
    assert client.get("/api/projects/{}".format(old)).json()["project"]["older"] is True
    assert client.post("/api/projects/{}/members".format(old), json={"people": [{"email": DAN["email"], "role": "viewer"}]}).status_code == 200
    item = client.get("/api/library?project={}".format(old)).json()["items"][0]["id"]
    assert client.get("/api/library/{}/file".format(item)).status_code == 200
    assert client.get("/api/library/{}/share".format(item)).status_code == 200
    for refused in (post_job(client, project_id=old),
                    client.post("/api/agent/plan", json={"instruction": "a fox", "project_id": old}),
                    client.post("/api/agent/storyboard", json={"project_id": old}),
                    client.post("/api/projects/{}/duplicate".format(old))):
        assert refused.status_code == 409 and refused.json()["detail"] == sharing.OLDER, refused.text
    assert "older" in client.get("/api/orgs").json() and client.get("/api/orgs").json()["older"] is True


def test_with_no_organization_nothing_is_made_but_shared_things_still_open(client):
    north, _, film = team(client)
    add_guest(client, film, DAN, "viewer")   # a guest, added before Task 33 (part 4): a project's Add takes only its organization's people now
    as_(client, DAN)
    assert client.get("/api/orgs").json() == {"orgs": [], "older": False, "roles": client.get("/api/orgs").json()["roles"],
                                              "studio_admin": False}
    refused = client.post("/api/projects", json={"name": "Mine"})
    assert refused.status_code == 409 and "organization" in refused.json()["detail"]
    assert post_job(client).status_code == 409                                         # Home's quick bar, Create
    assert client.get("/api/projects/{}".format(film)).status_code == 200              # shared with him: opens
    assert client.get("/api/auth/me").status_code == 200


def test_work_outside_a_project_goes_into_quick_creations_made_once(client):
    north, _, _ = team(client)
    db = db_of(client)
    ada = {"id": user_id(client, ADMIN["email"])}
    org = orgs.require(db, ada, north)
    found = []
    threads = [threading.Thread(target=lambda: found.append(orgs.quick_project(db, ada, org)["id"])) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(found)) == 1
    queued = post_job(client, org=north)
    assert queued.status_code == 200, queued.text
    with as_everyone():
        job = db.one("SELECT project_id FROM jobs WHERE id = ?", (queued.json()["id"],))
        quick = db.all("SELECT id, name FROM projects WHERE quick_of = ?", (ada["id"],))
    assert len(quick) == 1 and quick[0]["name"] == orgs.QUICK and job["project_id"] == quick[0]["id"]
    as_(client, DAN)   # an organization he is not in is refused
    assert post_job(client, org=north).status_code == 404
    listed = client.post("/api/orgs/{}/quick".format(north))
    assert listed.status_code == 404


# ---------------------------------------------------------------- invites to an organization


def org_invite(client, ref, email, role="member", **extra):
    made = client.post("/api/orgs/{}/invites".format(ref), json={"emails": [email], "role": role, **extra})
    assert made.status_code == 200, made.text
    return made.json()["invites"][0]


def test_an_invite_joins_only_while_sign_up_is_open_gives_no_credits_and_is_not_counted(client):
    north, _, film = team(client)
    db = db_of(client)
    made = org_invite(client, north, "nia@example.com", project_id=film, project_role="creator")
    assert "credits" not in client.get("/api/orgs/" + north).json()["invites"][0]
    client.post("/api/auth/logout")
    seen = client.post("/api/invites/look", json={"token": made["token"]}).json()
    assert seen["organization"] == {"name": "North Films", "role": "member"} and seen["invited_by"] == "Ada"
    db.set_setting("allow_signup", "0")
    closed = client.post("/api/invites/join", json={"token": made["token"], **NEW})
    assert closed.status_code == 403
    db.set_setting("allow_signup", "1")
    client.app.state.settings.signups_per_day = 1   # five accounts came from this address already: not counted
    joined = client.post("/api/invites/join", json={"token": made["token"], **NEW, "credits": 900})
    assert joined.status_code == 200, joined.text
    body = joined.json()
    assert body["credits"] == 0 and body["organization"]["ref"] == north
    with as_everyone():
        nia = db.one("SELECT id, daily_cap FROM users WHERE email = 'nia@example.com'")
        assert db.one("SELECT COUNT(*) AS n FROM credit_events WHERE user_id = ?", (nia["id"],))["n"] == 0
    assert nia["daily_cap"] is None
    assert client.get("/api/orgs").json()["orgs"][0]["role"] == "member"
    assert sharing.role_in(db, nia["id"], film)[0] == "creator"


def test_an_existing_account_accepts_and_an_inviter_who_lost_the_role_is_refused(client):
    north, _, _ = team(client)
    as_(client, BOB)   # the Admin invites Dan and Eve as Members
    to_dan = org_invite(client, north, DAN["email"])
    to_eve = org_invite(client, north, EVE["email"])
    as_(client, DAN)
    accepted = client.post("/api/invites/accept", json={"token": to_dan["token"]})
    assert accepted.status_code == 200 and accepted.json()["organization"]["ref"] == north
    assert client.get("/api/orgs").json()["orgs"][0]["ref"] == north
    as_(client, ADMIN)   # Bob is made a Member: he may no longer invite
    client.put("/api/orgs/{}/members/{}".format(north, user_id(client, BOB["email"])), json={"role": "member"})
    as_(client, EVE)
    assert client.post("/api/invites/accept", json={"token": to_eve["token"]}).json() == {"detail": GONE}
    assert client.get("/api/orgs").json()["orgs"][0]["ref"] != north


def test_one_open_invite_per_email_and_organization_and_fifty_a_day(client):
    north, south, _ = team(client)
    first = org_invite(client, north, "zed@example.com")
    again = org_invite(client, north, "zed@example.com", role="manager")
    assert again["renewed"] and again["id"] == first["id"]
    as_(client, EVE)
    assert not org_invite(client, south, "zed@example.com")["renewed"]   # another organization: its own
    as_(client, ADMIN)
    with as_everyone():
        db_of(client).run("UPDATE invites SET created = now() WHERE org_id IS NOT NULL")
        org = db_of(client).one("SELECT id FROM organizations WHERE ref = ?", (north,))["id"]
        for n in range(orgs.INVITES_PER_DAY - 1):
            db_of(client).run("INSERT INTO invites (email, token_hash, created, expires, org_id, org_role) "
                              "VALUES (?, ?, now(), now() + interval '7 days', ?, 'member')", ("p{}@x.com".format(n), "h{}".format(n), org))
    refused = client.post("/api/orgs/{}/invites".format(north), json={"emails": ["late@example.com"], "role": "member"})
    assert refused.status_code == 429


# ---------------------------------------------------------------- public links


def test_public_links_forbidden_by_the_organization_stop_the_ones_there_too(client):
    north, _, film = team(client)
    item = client.get("/api/library?project={}".format(film)).json()["items"][0]["id"]
    link = client.post("/api/library/{}/share".format(item), json={}).json()["path"]
    client.post("/api/auth/logout")
    assert client.get(link).status_code == 200
    as_(client, BOB)   # a Manager can't (Task 32): the Owner forbids them
    assert client.put("/api/orgs/" + north, json={"public_links": False}).status_code == 403
    as_(client, ADMIN)
    assert client.put("/api/orgs/" + north, json={"public_links": False}).json()["public_links"] is False
    client.post("/api/auth/logout")
    assert client.get(link).status_code == 404
    as_(client, ADMIN)
    refused = client.post("/api/library/{}/share".format(item), json={})
    assert refused.status_code == 403
    assert client.get("/api/library/{}/share".format(item)).json()["org_forbids"] is True
    client.put("/api/orgs/" + north, json={"public_links": True})
    assert client.post("/api/library/{}/share".format(item), json={}).status_code == 200


# ---------------------------------------------------------------- the migration


def test_0039_comes_and_goes(scratch):  # noqa: F811
    def shape():
        with psycopg.connect(scratch) as conn:
            tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
            columns = {(r[0], r[1]) for r in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'")}
            index = conn.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'invites_one_open'").fetchone()[0]
        return tables, columns, index
    schema.upgrade(scratch, "0039")
    tables, columns, index = shape()
    assert {"organizations", "organization_members"} <= tables and "org_id" in index
    assert {("projects", "org_id"), ("projects", "org_open"), ("projects", "quick_of"), ("invites", "org_id"),
            ("invites", "org_role")} <= columns
    with psycopg.connect(scratch, autocommit=True) as conn:   # rows of every kind 0039 knows, there when it goes down
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        ada = conn.execute("INSERT INTO users (email, name, password_hash, created) VALUES ('a@x.test', 'A', 'x', now()) "
                           "RETURNING id").fetchone()[0]
        org = conn.execute("INSERT INTO organizations (ref, name, created) VALUES ('ORGabcdefghijklm', 'N', now()) RETURNING id").fetchone()[0]
        conn.execute("INSERT INTO organization_members (org_id, user_id, role, joined) VALUES (%s, %s, 'owner', now())", (org, ada))
        conn.execute("INSERT INTO projects (user_id, name, created, org_id, quick_of) VALUES (%s, 'Q', now(), %s, %s)", (ada, org, ada))
        conn.execute("INSERT INTO projects (user_id, name, created) VALUES (%s, 'Old', now())", (ada,))
        for org_id in (None, org):   # the same email, invited to the studio and to the organization
            conn.execute("INSERT INTO invites (email, token_hash, created, expires, org_id, org_role) VALUES ('b@x.test', %s, now(), "
                         "now(), %s, %s)", ("t{}".format(org_id), org_id, "member" if org_id else None))
        try:
            conn.execute("INSERT INTO invites (email, token_hash, credits, created, expires, org_id, org_role) VALUES "
                         "('c@x.test', 'tc', 5, now(), now(), %s, 'member')", (org,))
            raise AssertionError("an organization's invite carried credits")
        except psycopg.errors.CheckViolation:
            pass
    schema.downgrade(scratch, "0038")
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 2   # projects stay
        assert conn.execute("SELECT COUNT(*) FROM invites").fetchone()[0] == 1    # the Studio's
    tables, columns, index = shape()
    assert "organizations" not in tables and ("projects", "org_id") not in columns and "org_id" not in index
    schema.upgrade(scratch, "0039")
    assert "organizations" in shape()[0]


# ---------------------------------------------------------------- review fixes (B1, B2, S2-S4, S7, M1, M2)


def test_a_manager_can_not_renew_revoke_or_overwrite_the_owners_manager_invite(client):
    north, _, _ = team(client)
    db = db_of(client)
    to_admin = org_invite(client, north, "zoe@example.com", role="manager")   # the Owner's
    as_(client, BOB)   # a Manager
    assert client.post("/api/orgs/{}/invites/{}/renew".format(north, to_admin["id"])).status_code == 403
    assert client.delete("/api/orgs/{}/invites/{}".format(north, to_admin["id"])).status_code == 403
    again = client.post("/api/orgs/{}/invites".format(north), json={"emails": ["zoe@example.com"], "role": "member"})
    assert again.status_code == 403
    with as_everyone():
        row = db.one("SELECT org_role, revoked_at, invited_by FROM invites WHERE id = ?", (to_admin["id"],))
    assert row["org_role"] == "manager" and row["revoked_at"] is None and row["invited_by"] == user_id(client, ADMIN["email"])
    # a Creator's invite: the Manager renews it and becomes its inviter (the one checked again at joining)
    as_(client, ADMIN)
    to_member = org_invite(client, north, "max@example.com")
    as_(client, BOB)
    assert client.post("/api/orgs/{}/invites/{}/renew".format(north, to_member["id"])).status_code == 200
    with as_everyone():
        assert db.one("SELECT invited_by FROM invites WHERE id = ?", (to_member["id"],))["invited_by"] == user_id(client, BOB["email"])
    seen = {i["email"]: i["changeable"] for i in client.get("/api/orgs/{}/team".format(north)).json()["invites"]}
    assert seen == {"zoe@example.com": False, "max@example.com": True}
    assert client.delete("/api/orgs/{}/invites/{}".format(north, to_member["id"])).status_code == 200


def test_no_project_means_no_paid_work_on_any_route(client, monkeypatch):
    team(client)
    db = db_of(client)
    ada = user_id(client, ADMIN["email"])
    image = {"workflow": "image/@nano_banana_pro", "name": "one", "values": {"2:value": "A lighthouse"}}
    shot = {"id": "s1", "prompt": "a fox in snow", "orientation": "landscape"}
    with as_everyone():   # an item of Ada's in no project (from before organizations) and a plan of hers in none
        loose = db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
                       "VALUES (?, 'image/@nano_banana_pro', 'image', 'Old', 'old.png', ?, '{}', ?)",
                       (ada, json.dumps({"values": {"2:value": "a fox"}, "prompt": "a fox"}), time.time()))
        old_plan = db.run("INSERT INTO agent_plans (user_id, tab, name, steps, progress, state, created) "
                          "VALUES (?, 't', 'p', '[]', '[]', 'waiting', ?)", (ada, time.time()))
    calls = []
    monkeypatch.setattr(client.app.state.agent, "chat", lambda *a, **k: calls.append(a) or asyncio.sleep(0, {}))
    for path, body in (("/api/agent/plan", {"instruction": "a fox", "project_id": 0}),
                       ("/api/agent/plans", {"steps": [{"name": "one", "kind": "image", "settings": image}], "project_id": 0}),
                       ("/api/motion/render", {"template": "title_card", "values": {"title": "Hi", "seconds": 3}, "project_id": 0}),
                       ("/api/motion/scenes", {"about": "a fox", "project_id": 0}),
                       ("/api/agent/compact", {"history": [], "direction": "notes", "project_id": 0}),
                       ("/api/agent/session/compact", {"run": "tab1", "project_id": 0}),
                       ("/api/agent/storyboard", {"shots": [shot], "project_id": 0}),
                       ("/api/agent/animate", {"shots": [shot], "project_id": 0}),
                       ("/api/agent/step", {"step": {"settings": dict(image, project_id=0)}, "change": {"prompt": "b"}}),
                       ("/api/agent/review", {"item": loose}),
                       ("/api/agent/reroll", {"item": loose}),
                       ("/api/agent/plans/{}/approve".format(old_plan), {})):
        refused = client.post(path, json=body)
        assert refused.status_code == 409 and refused.json()["detail"] == sharing.NO_PROJECT, (path, refused.text)
    # a client the tests' Quick creations default never touched, sending no project at all, as an old page would
    from fastapi.testclient import TestClient
    bare = TestClient(client.app)
    bare.cookies.update(client.cookies)
    refused = bare.post("/api/agent/plan", json={"instruction": "a fox"})
    assert refused.status_code == 409 and refused.json()["detail"] == sharing.NO_PROJECT
    assert calls == []   # no model was asked for any of them


def test_a_plan_refused_for_where_it_is_asks_no_model(client, monkeypatch):
    north, _, film = team(client)
    from scene import content_check
    checked = []

    async def check(*args, **kwargs):
        checked.append(args)
        return {}
    monkeypatch.setattr(content_check, "check", check)
    steps = [{"name": "one", "kind": "image", "settings": {"workflow": "image/@nano_banana_pro", "name": "one",
                                                            "values": {"2:value": "A lighthouse"}}}]
    old = older_project(client, ADMIN["email"])
    assert client.post("/api/agent/plans", json={"steps": steps, "project_id": 0}).status_code == 409
    assert client.post("/api/agent/plans", json={"steps": steps, "project_id": old}).status_code == 409
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "viewer"}]})
    as_(client, CAT)   # a viewer there
    assert client.post("/api/agent/plans", json={"steps": steps, "project_id": film}).status_code == 403
    assert checked == []


def test_a_failed_job_in_no_project_is_not_run_again(client):
    team(client)
    db = db_of(client)
    with as_everyone():
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) "
               "VALUES ('oldone', ?, 'x', 'image/x', 'image', '{}', 'failed', ?)", (user_id(client, ADMIN["email"]), time.time()))
    refused = client.post("/api/jobs/oldone/retry")
    assert refused.status_code == 409 and refused.json()["detail"] == sharing.NO_PROJECT


def test_an_org_invite_asks_for_the_studios_sign_up_code_and_new_accounts_are_capped(client):
    north, _, _ = team(client)
    made = org_invite(client, north, "kim@example.com")
    client.app.state.settings.signup_invite = "open sesame"
    db_of(client).set_setting("allow_signup", "1")
    client.post("/api/auth/logout")
    assert client.post("/api/invites/join", json={"token": made["token"], **NEW}).status_code == 403
    joined = client.post("/api/invites/join", json={"token": made["token"], **NEW, "invite": "open sesame"})
    assert joined.status_code == 200, joined.text
    from scene import invites
    as_(client, ADMIN)
    late = org_invite(client, north, "late@example.com")
    with as_everyone():   # the organization's invites made the day's new accounts already
        db_of(client).run("UPDATE invites SET used_at = now(), used_by = (SELECT id FROM users WHERE email = 'kim@example.com'), "
                          "created = now() - interval '1 hour' WHERE email = 'kim@example.com'")
    invites.NEW_ACCOUNTS_PER_DAY, was = 1, invites.NEW_ACCOUNTS_PER_DAY
    try:
        client.post("/api/auth/logout")
        capped = client.post("/api/invites/join", json={"token": late["token"], **NEW, "invite": "open sesame"})
        assert capped.status_code == 429
    finally:
        invites.NEW_ACCOUNTS_PER_DAY = was


def test_a_take_of_a_plan_must_be_an_item_of_its_project(client):
    north, _, film = team(client)
    plan = client.post("/api/agent/plans", json={"steps": [{"name": "one", "kind": "image", "settings": {
        "workflow": "image/@nano_banana_pro", "name": "one", "values": {"2:value": "A lighthouse"}}}], "project_id": film})
    assert plan.status_code == 200, plan.text
    plan_id = plan.json()["id"]
    other = client.post("/api/projects", json={"name": "Other", "org": north}).json()["id"]
    elsewhere = upload(client, other).json()["id"]
    here = client.get("/api/library?project={}".format(film)).json()["items"][0]["id"]
    assert client.post("/api/agent/plans/{}/choose".format(plan_id), json={"step": 0, "item": elsewhere}).status_code == 400
    assert client.post("/api/agent/plans/{}/choose".format(plan_id), json={"step": 0, "item": here}).status_code == 200


def test_the_director_is_for_the_owner_as_role_in_says(client):
    north, _, _ = team(client)
    from scene.api import director
    as_(client, CAT)
    hers = client.post("/api/projects", json={"name": "Cat's", "org": north}).json()["id"]
    db = db_of(client)
    ada, bob, cat = (user_id(client, w["email"]) for w in (ADMIN, BOB, CAT))
    director.owner(db, cat, hers)       # its maker
    director.owner(db, ada, hers)       # the organization's Owner, who didn't make it
    try:
        director.owner(db, bob, hers)   # an Admin manages it, but doesn't own it
        raise AssertionError("an Admin ran the Director")
    except Exception as error:
        assert getattr(error, "status_code", 0) == 403
    assert director.keeper(db, hers) == cat


def test_a_studio_admin_restores_a_deleted_organization_in_the_console(client):
    north, _, film = team(client)
    from test_api import console
    assert client.request("DELETE", "/api/orgs/" + north, json={"name": "North Films"}).status_code == 200
    desk = console(client)
    listed = desk.get("/api/admin/organizations/deleted").json()["organizations"]
    assert [o["ref"] for o in listed] == [north]
    assert desk.post("/api/admin/organizations/{}/restore".format(north)).json() == {"ok": True}
    assert client.get("/api/projects/{}".format(film)).status_code == 200
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'Restored an organization'")["n"] == 1


def test_older_projects_show_only_for_work_from_before_organizations(client):
    team(client)
    as_(client, DAN)
    upload(client, 0)   # an upload in no project, made after organizations existed
    assert client.get("/api/orgs").json()["older"] is False


def test_a_studio_invite_offers_no_project_of_an_organization(client):
    north, _, film = team(client)   # Ada is the Studio admin and the Owner of North
    desk = console(client)   # Studio invites are made in the console's Users since Task 35 (fix 17)
    with as_everyone():
        db_of(client).run("UPDATE users SET mfa_enabled = 1 WHERE email = ?", (ADMIN["email"],))
    old = older_project(client, ADMIN["email"])
    assert [p["id"] for p in desk.get("/api/admin/team/projects").json()["projects"]] == [old]
    refused = desk.post("/api/admin/team/invites", json={"emails": ["sue@example.com"], "project_id": film, "role": "creator"})
    assert refused.status_code == 400 and "organization's settings" in refused.json()["detail"]
    assert desk.post("/api/admin/team/invites", json={"emails": ["sue@example.com"], "project_id": old, "role": "creator"}).status_code == 200


def test_a_job_is_not_filed_in_a_deleted_organizations_project(client):
    north, _, film = team(client)
    with as_everyone():
        db_of(client).run("UPDATE organizations SET deleted = now() WHERE ref = ?", (north,))
    from fastapi import HTTPException
    try:
        client.app.state.jobs.add(user_id(client, ADMIN["email"]), "x", "image/@nano_banana_pro", {}, "", None, 0, film)
        raise AssertionError("a job was filed in a deleted organization's project")
    except HTTPException as error:
        assert error.status_code == 409
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0


def test_a_fork_of_a_colleagues_chat_carries_no_private_skill(client):
    north, _, film = team(client)
    from scene import runs
    db = db_of(client)
    ada, bob = user_id(client, ADMIN["email"]), user_id(client, BOB["email"])
    runs.keep_skill(db, ada, "t1", film, "my-cafe-reel")             # Ada's private skill
    runs.write(db, ada, "t1", "/studio/p{}/added_skills".format(film), {"my-cafe-reel": {"rev": 1, "title": "x"}}, "studio", trusted=True)
    runs.keep_skill(db, ada, "t2", film, "story-to-screen")          # a studio skill
    runs.copy(db, bob, "t1", "bobfork1", owner=ada)
    runs.copy(db, bob, "t2", "bobfork2", owner=ada)
    assert runs.kept_skill(db, bob, "bobfork1", film) is None
    assert runs.read(db, bob, "bobfork1", "/studio/p{}/added_skills".format(film)).get("missing")
    assert runs.kept_skill(db, bob, "bobfork2", film) == "story-to-screen"


def test_a_step_from_a_colleagues_video_is_priced_by_that_videos_length(client):
    north, _, film = team(client)
    from scene.api import studio as studio_api
    db = db_of(client)
    with as_everyone():   # Ada's 9 s video in the project; Bob (an Admin there) prices a step made from it
        clip = db.run("INSERT INTO generations (user_id, project_id, workflow, kind, name, filename, settings, context, created) "
                      "VALUES (?, ?, 'video/x', 'video', 'Clip', 'clip.mp4', '{}', ?, ?)",
                      (user_id(client, ADMIN["email"]), film, json.dumps({"duration": 9}), time.time()))
    wf, schema = {"id": "upscaler/x", "profile": {}}, {"options": [], "controls": [], "refs": [], "size": None}   # billed by its source
    seconds = client.portal.call(studio_api.billed_seconds, client.app.state, wf, schema, {"parent": clip}, user_id(client, BOB["email"]))
    assert seconds == 9.0
    with as_everyone():   # a video of a project Bob can't open is not read
        db.run("UPDATE generations SET project_id = NULL WHERE id = ?", (clip,))
    assert client.portal.call(studio_api.billed_seconds, client.app.state, wf, schema, {"parent": clip}, user_id(client, BOB["email"])) is None


def test_the_emails_of_others_chats_go_to_the_organizations_owner_and_admins(client):
    north, _, film = team(client)   # Ada: Owner (and the Studio admin); Bob: Admin; Cat: Member
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "creator"}]})
    as_(client, CAT)
    client.put("/api/boards/agent-t1", json={"project": film, "data": {"runs": [{"instruction": "cat's shot", "steps": []}]}})
    emails = lambda: [p["email"] for p in client.get("/api/agent/others?project={}".format(film)).json()["people"]]  # noqa: E731
    as_(client, ADMIN)
    client.put("/api/boards/agent-t2", json={"project": film, "data": {"runs": [{"instruction": "ada's shot", "steps": []}]}})
    assert emails() == [CAT["email"]]                      # the Owner
    as_(client, BOB)
    assert sorted(emails()) == sorted([ADMIN["email"], CAT["email"]])   # an Admin
    as_(client, CAT)
    assert emails() == [""]                                # a Member reads the name only


def test_a_premiere_export_is_not_served_after_its_maker_leaves_the_organization(client):
    north, _, film = team(client)
    from test_api import after
    from test_film_api import item
    as_(client, BOB)   # an Admin of North exports a video he made in its project
    bob = client.get("/api/auth/me").json()
    clip = item(client, bob, "Clip", "video", "one.mp4", ["-f", "lavfi", "-i", "color=c=blue:s=96x64:r=24:d=3", "-pix_fmt", "yuv420p"])
    with as_everyone():
        db_of(client).run("UPDATE generations SET project_id = ? WHERE id = ?", (film, clip))
    started = client.post("/api/library/{}/premiere".format(clip), json={"mode": "quick"})
    assert started.status_code == 200, started.text
    job = after(client, started.json()["job"])
    ready = client.get("/api/premiere/job/" + job["id"]).json()
    assert ready["status"] == "done" and ready["url"]
    as_(client, ADMIN)
    assert client.delete("/api/orgs/{}/members/{}".format(north, bob["id"])).status_code == 200
    as_(client, BOB)
    assert client.get(ready["url"]).status_code == 409                       # refused, and the export is gone
    assert client.get("/api/premiere/job/" + job["id"]).json().get("url") is None
    assert not client.app.state.jobs.premiere
