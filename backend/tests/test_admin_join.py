"""The console's Join (admin_join.py): only the admin emails of org_join_emails join any organization and its projects,
as a listed member, and leave again; never as a second Owner; every join and leave is in the audit log."""

import pytest

from scene.db import as_everyone
from test_api import ADMIN, console
from test_org_credits import DAN, EVE, team
from test_sharing import as_
from test_schema import scratch  # noqa: F401 (a fixture)
from test_plans import studio  # noqa: F401 (a fixture)

pytestmark = pytest.mark.unfunded


@pytest.fixture
def south(client):
    """Ada (a Studio admin, in org_join_emails) and Eve's South Studio, which Ada is not in, with Eve's project "Ad"."""
    north, south_ref, _ = team(client)
    client.north = north
    client.app.state.settings.org_join_emails = ADMIN["email"].upper()   # any case
    as_(client, EVE)
    ad = client.post("/api/projects", json={"name": "Ad", "org": south_ref}).json()["id"]
    return south_ref, ad


def audit_actions(client):
    with as_everyone():
        return [r["action"] for r in client.app.state.db.all("SELECT action FROM audit_log ORDER BY id")]


def test_join_the_organization_and_a_project_and_leave_again(client, south):
    ref, ad = south
    desk = console(client)
    seen = desk.get("/api/admin/organizations/{}/join".format(ref)).json()
    assert seen == {"allowed": True, "role": None, "projects": [{"id": ad, "name": "Ad", "role": None}]}
    # a project only after the organization
    assert desk.post("/api/admin/organizations/{}/projects/{}/join".format(ref, ad), json={"role": "creator"}).status_code == 409
    joined = desk.post("/api/admin/organizations/{}/join".format(ref), json={"role": "manager"}).json()
    assert joined["role"] == "manager"
    # listed: Eve sees Ada in her team, and South is in Ada's own Studio list
    as_(client, EVE)
    team_rows = client.get("/api/orgs/{}/team".format(ref)).json()
    assert ADMIN["email"] in str(team_rows)
    as_(client, ADMIN)
    assert ref in [o["ref"] for o in client.get("/api/orgs").json()["orgs"]]
    in_project = desk.post("/api/admin/organizations/{}/projects/{}/join".format(ref, ad), json={"role": "creator"}).json()
    assert in_project["projects"][0]["role"] == "creator"
    assert desk.post("/api/admin/organizations/{}/join".format(ref), json={"role": "viewer"}).json()["role"] == "viewer"
    left = desk.post("/api/admin/organizations/{}/leave".format(ref)).json()
    assert left["role"] is None and left["projects"][0]["role"] is None   # out of its projects too
    assert ref not in [o["ref"] for o in client.get("/api/orgs").json()["orgs"]]
    actions = audit_actions(client)
    for action in ("Joined an organization", "Joined a project", "Changed own role in an organization", "Left an organization"):
        assert action in actions


def test_never_a_second_owner_nor_a_role_that_does_not_exist(client, south):
    ref, _ = south
    desk = console(client)
    for role in ("owner", "admin", ""):
        assert desk.post("/api/admin/organizations/{}/join".format(ref), json={"role": role}).status_code == 400
    north = client.north   # Ada owns North Films
    assert desk.post("/api/admin/organizations/{}/join".format(north), json={"role": "viewer"}).status_code == 409
    assert desk.post("/api/admin/organizations/{}/leave".format(north)).status_code == 409


def test_nobody_else_may_join(client, south):
    ref, ad = south
    with as_everyone():   # Dan is a Studio admin too, but not in org_join_emails
        client.app.state.db.run("UPDATE users SET role = 'admin' WHERE email = ?", (DAN["email"],))
    desk = console(client, DAN)
    assert desk.get("/api/admin/organizations/{}/join".format(ref)).json() == {"allowed": False}
    for path, body in (("join", {"role": "manager"}), ("leave", None), ("projects/{}/join".format(ad), {"role": "creator"}),
                       ("projects/{}/leave".format(ad), None)):
        assert desk.post("/api/admin/organizations/{}/{}".format(ref, path), json=body or {}).status_code == 404
    client.app.state.settings.org_join_emails = ""   # nobody at all when empty, Ada neither
    assert console(client).get("/api/admin/organizations/{}/join".format(ref)).json() == {"allowed": False}


def test_an_admin_is_in_no_organization_by_default_only_after_join(client, south):
    ref, ad = south
    as_(client, ADMIN)
    mine = client.get("/api/orgs").json()
    assert mine["studio_admin"] is False and ref not in [o["ref"] for o in mine["orgs"]]   # no "All organizations"
    assert client.get("/api/orgs/all").status_code == 404
    assert client.get("/api/orgs/{}".format(ref)).status_code == 404
    listed = client.get("/api/projects", params={"org": ref}).json()
    assert ad not in [p["id"] for p in (listed.get("projects") if isinstance(listed, dict) else listed) or []]
    assert client.get("/api/projects/{}".format(ad)).status_code in (403, 404)
    # Join from the console: the organization and, once joined to it, the project open
    desk = console(client)
    desk.post("/api/admin/organizations/{}/join".format(ref), json={"role": "member"})
    desk.post("/api/admin/organizations/{}/projects/{}/join".format(ref, ad), json={"role": "creator"})
    as_(client, ADMIN)
    assert ref in [o["ref"] for o in client.get("/api/orgs").json()["orgs"]]
    assert client.get("/api/projects/{}".format(ad)).status_code == 200
    assert client.get("/api/orgs/{}".format(ref)).status_code == 403   # a Creator: not the Owner's settings
