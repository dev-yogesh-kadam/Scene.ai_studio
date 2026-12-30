"""Staff roles in the admin console (staff.py): support, finance and moderators each see part of it and may change less
than they see; only an admin does everything, and only an admin changes roles or an admin's account."""

from scene import staff
from test_api import ADMIN, console, register

BOB = {"email": "bob@example.com", "password": "another one"}
CAROL = {"email": "carol@example.com", "password": "third one!"}


def staff_member(client, role):
    """Bob, a user, and Carol, given `role` by the admin. Returns (Carol's console, Bob's id, Carol's id)."""
    register(client)
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json=BOB).json()
    client.post("/api/auth/logout")
    carol = client.post("/api/auth/register", json=CAROL).json()
    assert console(client).put("/api/admin/users/{}".format(carol["id"]), json={"role": role}).status_code == 200
    from fastapi.testclient import TestClient
    desk = TestClient(client.app.state.console)   # Carol's own console, beside the admin's
    assert desk.post("/api/console/login", json=CAROL).status_code == 200
    return desk, bob["id"], carol["id"]


def test_the_table_of_who_may_do_what():
    assert staff.may("admin", "/api/admin/settings", "PUT")
    assert staff.may("support", "/api/admin/jobs/abc/retry", "POST") and not staff.may("support", "/api/admin/pricing", "PUT")
    assert staff.may("finance", "/api/admin/pricing", "PUT") and not staff.may("finance", "/api/admin/library", "GET")
    assert staff.may("moderator", "/api/admin/library/3", "DELETE") and not staff.may("moderator", "/api/admin/credits/everyone", "POST")
    assert staff.may("moderator", "/api/admin/users/3/sign-out", "POST") and not staff.may("finance", "/api/admin/users/3/sign-out", "POST")
    assert not staff.may("user", "/api/admin/overview", "GET")
    # Task 35A: Credits is the Organizations section's Credit log tab; Projects left the menu (test_console_35a.py)
    assert staff.sections("finance") == ["overview", "jobs", "users", "organizations", "pricing", "economics"]
    assert "settings" not in staff.sections("support") and staff.sections("admin")[-1] == "settings"


def test_support_helps_people_but_does_not_run_the_studio(client):
    desk, bob, carol = staff_member(client, "support")
    me = desk.get("/api/console/me").json()
    assert me["role"] == "support" and me["role_label"] == "Support" and "users" in me["sections"] and "settings" not in me["sections"]
    # Task 29 Fix 8: Studio links only admins to the console; Support still signs in there at its own address (above)
    assert "console" not in client.get("/api/auth/me").json()
    assert desk.get("/api/admin/users").status_code == 200 and desk.get("/api/admin/jobs").status_code == 200
    for path in ("/api/admin/settings", "/api/admin/pricing", "/api/admin/economics", "/api/admin/admins"):
        refused = desk.get(path)
        assert refused.status_code == 403 and "Support" in refused.json()["detail"], path
    assert desk.put("/api/admin/maintenance", json={"on": True}).status_code == 403
    # Task 5: nobody gives credits to a person any more (credits belong to organizations): refused for everyone
    assert desk.put("/api/admin/users/{}".format(bob), json={"add_credits": 50, "note": "sorry"}).status_code == 400
    assert desk.put("/api/admin/users/{}".format(bob), json={"role": "admin"}).status_code == 403          # no roles
    admin_id = client.app.state.db.one("SELECT id FROM users WHERE email = ?", (ADMIN["email"],))["id"]
    assert desk.put("/api/admin/users/{}".format(admin_id), json={"note": "x"}).status_code == 403   # nor an admin
    assert desk.post("/api/admin/users/{}/sign-out".format(admin_id), json={}).status_code == 403
    assert desk.post("/api/admin/users/{}/sign-out".format(bob), json={}).status_code == 200


def test_finance_and_moderators_see_their_parts(client):
    desk, bob, carol = staff_member(client, "finance")
    assert desk.get("/api/admin/economics").status_code == 200 and desk.get("/api/admin/pricing").status_code == 200
    assert desk.get("/api/admin/library").status_code == 403
    assert desk.put("/api/admin/users/{}".format(bob), json={"daily_cap": 300}).status_code == 400   # Task 5: no personal limit
    refused = desk.put("/api/admin/users/{}".format(bob), json={"disabled": True})
    assert refused.status_code == 403 and "disabled" in refused.json()["detail"]
    console(client).put("/api/admin/users/{}".format(carol), json={"role": "moderator"})
    assert desk.get("/api/admin/pricing").status_code == 403                    # the role in force at once
    assert desk.get("/api/admin/library").status_code == 200
    assert desk.put("/api/admin/users/{}".format(bob), json={"disabled": True}).status_code == 200
    assert desk.put("/api/admin/users/{}".format(bob), json={"add_credits": 10}).status_code == 400   # Task 5: for nobody
    console(client).put("/api/admin/users/{}".format(carol), json={"role": "user"})
    assert desk.get("/api/admin/overview").status_code == 403                   # no longer staff: no console
    assert console(client).put("/api/admin/users/{}".format(carol), json={"role": "boss"}).status_code == 400
    staffers = console(client).get("/api/admin/users?show=admins").json()["users"]
    assert [u["email"] for u in staffers] == [ADMIN["email"]]


def test_an_admin_views_the_studio_as_a_user_read_only(client):
    from fastapi.testclient import TestClient
    me = register(client)
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json=BOB).json()
    client.post("/api/orgs", json={"name": "Bob's team"})   # since 0039 a project is made in an organization
    project = client.post("/api/projects", json={"name": "Bob's film"}).json()["id"]
    desk = console(client)
    assert desk.post("/api/admin/users/{}/view".format(me["id"])).status_code == 400          # not an admin's account
    view = desk.post("/api/admin/users/{}/view".format(bob["id"])).json()
    assert view["path"].startswith("/api/auth/view/") and view["port"] == 8080
    browser = TestClient(client.app)                                   # the admin's browser, opening the link
    landed = browser.get(view["path"], follow_redirects=False)
    assert landed.status_code == 303 and landed.headers["location"] == "/projects"
    seen = browser.get("/api/auth/me").json()
    assert seen["email"] == BOB["email"] and seen["viewing"] == {"by": "Ada"}
    assert [p["id"] for p in browser.get("/api/projects").json()["projects"]] == [project]      # what Bob sees
    refused = browser.post("/api/projects", json={"name": "Not allowed"})
    assert refused.status_code == 403 and "read-only" in refused.json()["detail"]
    assert browser.put("/api/auth/password", json={"current": "x", "new": "yyyyyyyyyy"}).status_code == 403
    again = TestClient(client.app).get(view["path"], follow_redirects=False)
    assert again.headers["location"] == "/signin"                       # the code works once
    sessions = desk.get("/api/admin/users/{}".format(bob["id"])).json()["sessions"]
    assert len(sessions) == 2                                           # Bob's own, and the view
    actions = [a["action"] for a in desk.get("/api/admin/audit").json()["entries"]]
    assert "Viewed the studio as a user" in actions
    assert browser.post("/api/auth/logout").status_code == 200 and browser.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me").json()["email"] == BOB["email"] and "viewing" not in client.get("/api/auth/me").json()


def test_only_a_studio_admin_is_linked_to_the_admin_console(client):
    """Task 29 Fix 8: "Admin console" (user.console) is for role admin only: never for Support, Finance, Moderator,
    Insider or a role made in the console, nor for a plain user, an organization's Owner or Admin, or anyone in an
    admin's read-only view. What staff may do in the console itself does not change."""
    from fastapi.testclient import TestClient
    admin = register(client)
    assert client.get("/api/auth/me").json()["console"] == {"url": "", "port": 8090}
    desk = console(client)
    made = desk.put("/api/admin/roles/new", json={"label": "Editor", "about": "Edits.", "read": ["users"], "write": []})
    assert made.status_code == 200, made.text
    roles = ["support", "finance", "moderator", "insider", made.json()["id"]]   # the built-in roles and one made here
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json=BOB).json()
    assert "console" not in client.get("/api/auth/me").json()                      # a plain user
    org = client.post("/api/orgs", json={"name": "Bob's team"}).json()             # Bob owns an organization
    assert org.get("ref") and "console" not in client.get("/api/auth/me").json()
    assert client.get("/api/team").status_code == 404 and TestClient(client.app).get("/api/admin/overview").status_code in (401, 404)
    for role in roles:
        assert desk.put("/api/admin/users/{}".format(bob["id"]), json={"role": role}).status_code == 200, role
        me = client.get("/api/auth/me").json()
        assert me["role"] == role and "console" not in me, role
        assert client.get("/api/team").status_code == 404, role                   # Studio accounts stays admins'
        staffer = TestClient(client.app.state.console)
        assert staffer.post("/api/console/login", json=BOB).status_code == 200, role   # the console's own sign-in works
        assert staffer.get("/api/console/me").json()["role"] == role
    # an admin's read-only view of someone's studio never links to the console
    view = desk.post("/api/admin/users/{}/view".format(bob["id"]))
    assert view.status_code == 200, view.text                      # the view-as worked: this part never skips
    browser = TestClient(client.app)
    assert browser.get(view.json()["path"], follow_redirects=False).status_code == 303
    seen = browser.get("/api/auth/me").json()
    assert seen["email"] == BOB["email"] and seen.get("viewing") and "console" not in seen
    desk.put("/api/admin/users/{}".format(bob["id"]), json={"role": "admin"})
    assert client.get("/api/auth/me").json()["console"]["port"] == 8090           # at the next load, after a change
    assert admin["id"] != bob["id"]
