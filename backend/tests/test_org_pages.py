"""Task 35, release 35B (32-console-and-org-pages.md): Studio's organization pages by role. Every row of fix 18's table
straight to the server (Organization settings, Manage team, Analytics, Plan and credits), Manage team's spend in the
whole organization (fix 5), the Analytics page for the Owner and the Studio admin only (fix 3), who sets module and
project credit limits (fix 4: Manager and above, in projects they may manage), and Studio accounts gone from Studio with
its invite links in the console (fix 17)."""

import pytest
from orgs_help import older_project, user_id
from scene import orgs
from scene.db import as_everyone
from test_api import ADMIN, console
from test_org_roles import CLEO, CY, MAX, OWEN, STAFF, VI, NED, db_of, org_id, world
from test_sharing import as_


def page_codes(client, ref):
    """What each of the organization's routes answers the signed-in person."""
    return {
        "settings": client.get("/api/orgs/" + ref).status_code,
        "team": client.get("/api/orgs/{}/team".format(ref)).status_code,
        "analytics": client.get("/api/orgs/{}/analytics".format(ref)).status_code,
        "plan": client.get("/api/orgs/{}/credits".format(ref)).status_code,   # Plan and credits reads the balance and limits
    }


OK_ALL = {"settings": 200, "team": 200, "analytics": 200, "plan": 200}


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_fix_18_each_role_gets_only_its_pages_from_the_server(client):
    w = world(client)
    north = w["north"]
    expect = {
        "ada": OK_ALL,                                                                     # the Studio admin, not in North
        "owen": OK_ALL,                                                                    # the Owner
        "max": {"settings": 403, "team": 200, "analytics": 403, "plan": 200},              # a Manager
        "cy": {"settings": 403, "team": 403, "analytics": 403, "plan": 200},               # a Creator
        "vi": {"settings": 403, "team": 403, "analytics": 403, "plan": 200},               # a Viewer
        "ned": {"settings": 404, "team": 404, "analytics": 404, "plan": 404},              # not in it
    }
    for name, who in (("ada", ADMIN), ("owen", OWEN), ("max", MAX), ("cy", CY), ("vi", VI), ("ned", NED)):
        as_(client, who)
        assert page_codes(client, north) == expect[name], name
    # the pages each role is told to show (the menus follow the same table)
    as_(client, MAX)
    assert client.get("/api/orgs/{}/team".format(north)).json()["pages"] == {"settings": False, "team": True, "analytics": False, "plan": True}
    as_(client, OWEN)
    assert client.get("/api/orgs/" + north).json()["pages"] == {"settings": True, "team": True, "analytics": True, "plan": True}
    assert orgs.pages("member") == orgs.pages("viewer") == {"settings": False, "team": False, "analytics": False, "plan": True}
    assert orgs.pages("admin") == orgs.pages("manager")   # an old stored 'admin' is a Manager


def test_fix_18_a_creator_or_viewer_changes_nothing_of_the_org_and_still_leaves(client):
    w = world(client)
    north = w["north"]
    for who in (CY, VI):
        as_(client, who)
        assert client.put("/api/orgs/" + north, json={}).status_code == 403          # no settings back for an empty change
        assert client.put("/api/orgs/" + north, json={"name": "Mine"}).status_code == 403
    as_(client, MAX)
    assert client.put("/api/orgs/" + north, json={"public_links": False}).status_code == 403
    # anyone leaves (the switcher's "Leave organization"): the answer carries no settings
    as_(client, CLEO)
    left = client.delete("/api/orgs/{}/members/{}".format(north, user_id(client, CLEO["email"])))
    assert left.status_code == 200 and left.json() == {"ok": True, "left": True}


def test_fix_2_settings_say_the_models_read_only_and_a_manager_gets_team_data(client):
    w = world(client)
    north = w["north"]
    as_(client, OWEN)
    for source, words in (("comfyui", "ComfyUI models only"), ("both", "Both"), ("paid", "Paid API models only")):
        with as_everyone():
            db_of(client).run("UPDATE organizations SET model_source = ? WHERE ref = ?", (source, north))
        assert client.get("/api/orgs/" + north).json()["models"] == words
    as_(client, MAX)
    team = client.get("/api/orgs/{}/team".format(north)).json()
    assert {p["email"] for p in team["people"]} >= {OWEN["email"], MAX["email"], CY["email"], VI["email"]}
    assert team["may"]["add_people"] and not team["may"]["limits"]
    # only the people, roles, limits, spend and invites: never the organization's own settings (review of 35B)
    assert not {"public_links", "models", "created"} & set(team)
    assert not {"rename", "delete", "hand_over", "public_links"} & set(team["may"])
    assert set(team["credits"]) <= {"limits", "lasts_days", "people"}
    # a Manager's change of a role answers with the same team data
    changed = client.put("/api/orgs/{}/members/{}".format(north, user_id(client, CY["email"])), json={"role": "viewer"})
    assert changed.status_code == 200 and "used_today" in changed.json()["people"][0]
    assert "public_links" not in changed.json() and "models" not in changed.json()


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_fix_5_manage_team_shows_each_persons_spend_in_the_whole_organization(client):
    w = world(client)
    north = w["north"]
    db, credits = db_of(client), client.app.state.credits
    day, _, month, _ = credits.periods()
    cy, north_id = user_id(client, CY["email"]), org_id(client, north)
    with as_everyone():   # Cy spent in two projects of North and one of South: North's total, never per project
        for amount, project, at in ((-300, w["cys"], day + 1), (-200, w["open"], day + 1), (50, w["cys"], day + 2),
                                    (-1000, w["cys"], month - 86400 * 40)):
            db.run("INSERT INTO credit_events (user_id, amount, reason, created, org_id, project_id, top_id) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)", (cy, amount, "refund" if amount > 0 else "generation", at, north_id, project, project))
        db.run("INSERT INTO credit_events (user_id, amount, reason, created, org_id) VALUES (?, -700, 'generation', ?, ?)",
               (cy, day + 1, org_id(client, w["south"])))
    for who in (OWEN, MAX, ADMIN):
        as_(client, who)
        people = {p["email"]: p for p in client.get("/api/orgs/{}/team".format(north)).json()["people"]}
        assert (people[CY["email"]]["used_today"], people[CY["email"]]["used_month"]) == (450, 450), who["email"]
        assert people[VI["email"]]["used_today"] == 0


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_fix_3_analytics_is_the_whole_organization_and_by_project_for_the_owner_and_admin(client):
    w = world(client)
    north = w["north"]
    db, credits = db_of(client), client.app.state.credits
    day, _, _, _ = credits.periods()
    north_id = org_id(client, north)
    with as_everyone():
        for who, amount, project in ((CY, -300, w["cys"]), (CLEO, -120, w["cleos"]), (OWEN, -80, w["open"])):
            db.run("INSERT INTO credit_events (user_id, amount, reason, created, org_id, project_id, top_id) VALUES (?, ?, 'generation', ?, ?, ?, ?)",
                   (user_id(client, who["email"]), amount, day + 1, north_id, project, project))
    for who in (OWEN, ADMIN):
        as_(client, who)
        seen = client.get("/api/orgs/{}/analytics".format(north)).json()
        assert seen["totals"]["today"] == 500 and set(seen) == {"ref", "name", "from", "to", "totals", "projects"}
        assert {p["name"]: p["today"] for p in seen["projects"]} == {"Cy's": 300, "Cleo's": 120, "Open": 80}
    for who in (MAX, CY, VI):   # refused for a Manager, and below
        as_(client, who)
        refused = client.get("/api/orgs/{}/analytics?from=2026-12-01&to=2026-12-31".format(north))
        assert refused.status_code == 403 and refused.json()["detail"] == orgs.PAGE_REFUSED


def limits(client, project_id, **body):
    return client.put("/api/projects/{}/credit-limits".format(project_id), json=body)


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_fix_4_module_limits_set_by_manager_owner_and_admin_refused_below_and_outside(client):
    w = world(client)
    # Max is in "Shared"'s people list; "Open" is only opened to all of North; he is in neither "Owen's" nor "Cy's"
    for who, project in ((OWEN, w["cys"]), (ADMIN, w["owens"]), (MAX, w["shared"]), (OWEN, w["open"])):
        as_(client, who)
        answer = limits(client, project, modules="all", limit=500)
        assert answer.status_code == 200 and answer.json()["may_set"] is True, (who["email"], answer.text)
        assert limits(client, project, project=900, new_modules=100).status_code == 200
    as_(client, MAX)
    for project in (w["owens"], w["cys"]):   # a Manager in a project they aren't in: it isn't theirs to see
        assert limits(client, project, project=1).status_code == 404
    # opened to the whole organization only (review of 35B): he manages it, but its budget isn't his
    seen = client.get("/api/projects/{}/credit-limits".format(w["open"])).json()
    assert seen["may_set"] is False and limits(client, w["open"], project=1).status_code == 403
    made = client.post("/api/projects", json={"name": "Max's own", "org": w["north"]}).json()["id"]   # made: his
    assert limits(client, made, project=300).status_code == 200
    # Cy is a Creator, though the manager of "Shared" and the owner of "Cy's": he sees the limits and can't change them
    as_(client, CY)
    for project in (w["shared"], w["cys"]):
        seen = client.get("/api/projects/{}/credit-limits".format(project))
        assert seen.status_code == 200 and seen.json()["may_set"] is False and seen.json()["project"]["limit"] == 900
        assert limits(client, project, project=10**6).status_code == 403
    # Vi is a Viewer: she sees the limits too (Task 35), never changes them
    as_(client, VI)
    seen = client.get("/api/projects/{}/credit-limits".format(w["shared"]))
    assert seen.status_code == 200 and seen.json()["may_set"] is False
    refused = limits(client, w["shared"], modules="all", limit=None)
    assert refused.status_code == 403
    with as_everyone():
        row = db_of(client).one("SELECT project_limit, credit_limit FROM projects WHERE id = ?", (w["shared"],))
    assert (row["project_limit"], row["credit_limit"]) == (900, 500)   # nothing changed by the refused ones
    # Max made a Creator: the same project refuses him at once (checked again inside the change)
    with as_everyone():
        db_of(client).run("UPDATE organization_members SET role = 'member' WHERE org_id = ? AND user_id = ?",
                          (org_id(client, w["north"]), user_id(client, MAX["email"])))
    as_(client, MAX)
    assert limits(client, w["shared"], project=1).status_code == 403


def test_fix_4_a_managers_project_analytics_says_they_may_set_limits(client):
    w = world(client)
    as_(client, MAX)
    page = client.get("/api/projects/{}/analytics?period=7".format(w["shared"])).json()
    assert page["limits"]["may_set"] is True
    as_(client, CY)
    assert client.get("/api/projects/{}/analytics?period=7".format(w["shared"])).json()["limits"]["may_set"] is False


# ---------------------------------------------------------------- fix 17: Studio accounts gone, its invites in the console


def test_fix_17_studio_accounts_routes_are_gone_from_studio(client):
    world(client)
    as_(client, ADMIN)
    with as_everyone():
        db_of(client).run("UPDATE users SET mfa_enabled = 1 WHERE email = ?", (ADMIN["email"],))
    for method, path in (("get", "/api/team"), ("get", "/api/team/projects"), ("post", "/api/team/invites"),
                         ("delete", "/api/team/invites/1"), ("put", "/api/team/members/1/disabled"),
                         ("get", "/api/admin/team/invites")):
        answer = getattr(client, method)(path, **({"json": {"emails": ["x@example.com"]}} if method == "post" else {}))
        assert answer.status_code in (404, 405), path


def test_fix_17_studio_invite_links_in_the_console_for_the_admin_only(client):
    world(client)
    film = older_project(client, ADMIN["email"], "Ada's old film")
    desk = console(client)   # Ada, the Studio admin, signed in to the console before turning two-step on
    assert desk.get("/api/admin/team/invites").json()["may_change"] is False
    refused = desk.post("/api/admin/team/invites", json={"emails": ["nia@example.com"]})
    assert refused.status_code == 403 and "two-step" in refused.json()["detail"]
    with as_everyone():
        db_of(client).run("UPDATE users SET mfa_enabled = 1 WHERE email = ?", (ADMIN["email"],))
    assert [p["id"] for p in desk.get("/api/admin/team/projects").json()["projects"]] == [film]
    made = desk.post("/api/admin/team/invites", json={"emails": ["nia@example.com"], "project_id": film, "role": "creator"})
    assert made.status_code == 200, made.text
    invite = made.json()["invites"][0]
    listed = desk.get("/api/admin/team/invites").json()
    assert listed["may_change"] is True and [i["email"] for i in listed["invites"]] == ["nia@example.com"]
    assert "token" not in listed["invites"][0]
    fresh = desk.post("/api/admin/team/invites/{}/renew".format(invite["id"])).json()
    assert fresh["token"] != invite["token"]
    assert client.post("/api/invites/look", json={"token": invite["token"]}).status_code == 404   # the old link ended
    assert client.post("/api/invites/look", json={"token": fresh["token"]}).status_code == 200
    assert desk.delete("/api/admin/team/invites/{}".format(invite["id"])).status_code == 200
    assert desk.get("/api/admin/team/invites").json()["invites"] == []
    # the Users list carries two-step and the last sign-in to Studio (never the console's own, as the old page)
    rows = {u["email"]: u for u in desk.get("/api/admin/users").json()["users"]}
    assert rows[ADMIN["email"]]["mfa_enabled"] and rows[ADMIN["email"]]["last_sign_in"]
    with as_everyone():
        db_of(client).run("DELETE FROM sessions WHERE user_id = ? AND console = 0", (user_id(client, ADMIN["email"]),))
    rows = {u["email"]: u for u in desk.get("/api/admin/users").json()["users"]}
    assert rows[ADMIN["email"]]["last_sign_in"] is None   # only the console session is left
    # a console staff role (support) never gets it, as it never had Studio accounts
    with as_everyone():
        db_of(client).run("UPDATE users SET mfa_enabled = 0 WHERE email = ?", (STAFF["email"],))
    staff_desk = console(client, STAFF)
    for method, path in (("get", "/api/admin/team/invites"), ("get", "/api/admin/team/projects"),
                         ("post", "/api/admin/team/invites"), ("delete", "/api/admin/team/invites/1")):
        answer = getattr(staff_desk, method)(path, **({"json": {"emails": ["x@example.com"]}} if method == "post" else {}))
        assert answer.status_code == 403, path


def test_the_new_page_addresses_answer_with_the_page(client):
    for path in ("/settings/analytics", "/settings/team", "/settings/organization"):
        answer = client.get(path)
        assert answer.status_code == 200 and "<html" in answer.text.lower(), path
