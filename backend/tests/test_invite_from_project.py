"""Adding someone who isn't in the organization from one of its projects (Task 33, part 4,
30-home-models-bugs-invites.md): someone in it is added at once; someone outside with an account, or with no account,
is not added silently but told about, with Add to organization / Make invite link (Owner, Manager, Studio admin) or Ask
to invite (Creator); people added from outside before keep their place and are marked; the Studio admin never needs an
invite; every route decides on the server (the share window, CSV, requests for access, invites); migration 0052."""

import psycopg
import pytest

from orgs_help import add_guest, user_id
from scene import invite_asks, schema, sharing
from scene.db import as_everyone
from test_api import ADMIN
from test_org_roles import CLEO, CY, GUS, MAX, NED, OWEN, VI, db_of, org_id, world
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import as_

NOBODY = "nobody@example.com"


def add(client, project_id, *people):
    """POST a project's Add with these (email, role) pairs; the answer's JSON (status checked)."""
    found = client.post("/api/projects/{}/members".format(project_id),
                        json={"people": [{"email": e, "role": r} for e, r in people]})
    assert found.status_code == 200, found.text
    return found.json()


def emails(answer):
    return {m["email"] for m in answer["members"]}


def problem_of(answer, email):
    return next(p for p in answer["problems"] if p["email"] == email)


def heard(monkeypatch, client):
    """What the studio says to each user's open pages during the test: [(user_id, words)]."""
    said = []
    monkeypatch.setattr(client.app.state, "say", lambda person, words: said.append((person, words)))
    return said


def asks_of(client, project_id):
    with as_everyone():
        return db_of(client).all("SELECT * FROM invite_asks WHERE project_id = ? ORDER BY id", (project_id,))


# the projects where each one adds people: the Owner in "Owen's", a Manager in "Shared" (added there), a Creator in
# "Cy's" (made by them)
WHERE = {"Owen": ("owens", OWEN), "Max": ("shared", MAX), "Cy": ("cys", CY)}


@pytest.mark.parametrize("who", ["Owen", "Max", "Cy"])
def test_someone_in_the_organization_is_added_at_once_and_an_outsider_in_the_same_window_holds_no_one_up(client, who):
    w = world(client)
    key, person = WHERE[who]
    as_(client, person)
    found = add(client, w[key], (CLEO["email"], "viewer"), (NED["email"], "creator"), (NOBODY, "viewer"))
    assert [a["email"] for a in found["added"]] == [CLEO["email"]]
    assert CLEO["email"] in emails(found) and NED["email"] not in emails(found)
    ned, nobody = problem_of(found, NED["email"]), problem_of(found, NOBODY)
    assert "name" not in ned   # the email only: nothing said of the account
    assert ned["not_in_org"] and ned["problem"] == ("ned@example.com is not in North Films. Add them to the organization first, then "
                                                     "they can open this project.")
    assert nobody["not_in_org"] and nobody["no_account"] and nobody["problem"].startswith(NOBODY + " is not in North Films.")
    with as_everyone():
        assert db_of(client).one("SELECT 1 FROM project_members WHERE project_id = ? AND user_id = ?",
                                 (w[key], user_id(client, NED["email"]))) is None
    # what the window offers: Add to organization for the Owner and a Manager, Ask to invite for a Creator
    info = client.get("/api/projects/{}/members".format(w[key])).json()
    assert info["may_people"] is True
    assert info["org"]["give"] == {"Owen": ["manager", "member", "viewer"], "Max": ["member", "viewer"], "Cy": []}[who]


@pytest.mark.parametrize("who", ["Owen", "Max"])
def test_add_to_organization_puts_an_outsider_with_an_account_in_the_organization_and_the_project(client, monkeypatch, who):
    w = world(client)
    key, person = WHERE[who]
    as_(client, person)
    said = heard(monkeypatch, client)
    done = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "member"}], "project_id": w[key], "project_role": "creator"})
    assert done.status_code == 200, done.text
    result = done.json()["results"][0]
    assert result["result"] == "added" and result["project"] == {"added": True, "problem": None}
    db, ned = db_of(client), user_id(client, NED["email"])
    assert sharing.role_in(db, ned, w[key])[0] == "creator"
    assert w[key] in sharing.shared_ids(db, ned)
    assert any(p == ned and "org_added" in words for p, words in said)
    # pressed again: they are in it already, still in the project, no second row
    again = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "member"}], "project_id": w[key], "project_role": "creator"}).json()
    assert again["results"][0]["result"] == "already" and again["results"][0]["project"]["added"]
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM organization_members WHERE user_id = ?", (ned,))["n"] == 1


def test_a_manager_may_not_add_an_outsider_as_manager_nor_into_a_project_they_dont_add_people_to(client):
    w = world(client)
    as_(client, MAX)
    over = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "manager"}], "project_id": w["shared"], "project_role": "creator"}).json()
    assert over["results"][0]["result"] == "problem"
    outside = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "member"}], "project_id": w["cys"], "project_role": "creator"})
    assert outside.status_code in (403, 404)   # Cy's project: Max is not in it
    db = db_of(client)
    assert sharing.role_in(db, user_id(client, NED["email"]), w["shared"])[0] is None
    assert orgs_role(client, w["north"], NED) is None


def orgs_role(client, ref, who):
    with as_everyone():
        row = db_of(client).one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?",
                                (org_id(client, ref), user_id(client, who["email"])))
    return row["role"] if row else None


@pytest.mark.parametrize("who", ["Owen", "Max"])
def test_make_invite_link_for_no_account_carries_the_project_and_role(client, who):
    w = world(client)
    key, person = WHERE[who]
    as_(client, person)
    done = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NOBODY, "role": "viewer"}], "project_id": w[key], "project_role": "viewer"}).json()
    result = done["results"][0]
    assert result["result"] == "no_account" and result["token"]
    with as_everyone():
        rows = db_of(client).all("SELECT ip.project_id, ip.role FROM invite_projects ip JOIN invites i ON i.id = ip.invite_id "
                                 "WHERE i.email = ?", (NOBODY,))
    assert [(r["project_id"], r["role"]) for r in rows] == [(w[key], "viewer")]
    client.post("/api/auth/logout")
    db_of(client).set_setting("allow_signup", "1")
    joined = client.post("/api/invites/join", json={"token": result["token"], "name": "Nobody", "password": "correct horse 99"})
    assert joined.status_code == 200, joined.text
    assert sharing.role_in(db_of(client), user_id(client, NOBODY), w[key])[0] == "viewer"


def test_a_creator_asks_to_invite_and_the_owner_and_managers_who_add_people_there_are_told(client, monkeypatch):
    w = world(client)
    as_(client, CY)
    assert add(client, w["cys"], (MAX["email"], "viewer"))["added"]
    said = heard(monkeypatch, client)
    # the Organization's Add people is refused to a Creator, sent straight to the server
    refused = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "member"}], "project_id": w["cys"], "project_role": "creator"})
    assert refused.status_code == 403
    assert client.post("/api/orgs/{}/invites".format(w["north"]), json={"emails": [NED["email"]], "role": "viewer"}).status_code == 403
    asked = client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": NED["email"], "role": "creator"})
    assert asked.status_code == 200 and asked.json()["made"] is True, asked.text
    told = {p: words["invite_ask"] for p, words in said if "invite_ask" in words}
    owen, max_ = user_id(client, OWEN["email"]), user_id(client, MAX["email"])
    assert set(told) == {owen, max_}   # never Cleo, Vi, Cy or a Studio admin outside
    assert told[owen]["email"] == NED["email"] and told[owen]["project_id"] == w["cys"] and told[owen]["role"] == "creator"
    assert told[owen]["roles"] == ["manager", "member", "viewer"] and told[max_]["roles"] == ["member", "viewer"]
    # one request for each email and project: asking again finds it, and nobody is told twice
    said.clear()
    again = client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": NED["email"].upper(), "role": "viewer"})
    assert again.status_code == 200 and again.json()["made"] is False
    assert not [s for s in said if "invite_ask" in s[1]] and len(asks_of(client, w["cys"])) == 1
    # the window says "Asked"
    assert add(client, w["cys"], (NED["email"], "creator"))["problems"][0]["asked"] is True
    assert client.get("/api/projects/{}/members".format(w["cys"])).json()["asked"] == [NED["email"]]
    # a request for someone with no account too
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": NOBODY, "role": "viewer"}).json()["made"]
    # the Owner sees both; a Manager not in the project would see none (Cleo's project has none)
    as_(client, OWEN)
    listed = client.get("/api/orgs/{}/invite-asks".format(w["north"])).json()
    assert {a["email"] for a in listed["asks"]} == {NED["email"], NOBODY}
    as_(client, CLEO)
    assert client.get("/api/orgs/{}/invite-asks".format(w["north"])).json()["asks"] == []
    # accepting: the Owner's Add people with the project puts Ned in the organization and the project; the request is done
    as_(client, OWEN)
    said.clear()
    done = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "member"}], "project_id": w["cys"], "project_role": "creator"}).json()
    assert done["results"][0]["project"]["added"]
    assert sharing.role_in(db_of(client), user_id(client, NED["email"]), w["cys"])[0] == "creator"
    statuses = {r["email"]: r["status"] for r in asks_of(client, w["cys"])}
    assert statuses == {NED["email"]: "done", NOBODY: "pending"}
    assert any(p == user_id(client, CY["email"]) and "invite_ask_done" in words for p, words in said)
    # the invite link for the one with no account answers theirs only when they join with it, not when it is made
    link = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NOBODY, "role": "viewer"}], "project_id": w["cys"], "project_role": "viewer"}).json()
    assert {r["email"]: r["status"] for r in asks_of(client, w["cys"])}[NOBODY] == "pending"
    client.post("/api/auth/logout")
    db_of(client).set_setting("allow_signup", "1")
    joined = client.post("/api/invites/join", json={"token": link["results"][0]["token"], "name": "Nobody",
                                                     "password": "correct horse 99"})
    assert joined.status_code == 200, joined.text
    assert {r["email"]: r["status"] for r in asks_of(client, w["cys"])}[NOBODY] == "done"
    # once done, a new request may be made again for the same email and project
    as_(client, CY)
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": "late@example.com"}).json()["made"]


def test_asking_to_invite_is_refused_to_everyone_else_sent_straight_to_the_server(client):
    w = world(client)
    body = {"email": NED["email"], "role": "creator"}
    # an Owner and a Manager add them themselves
    as_(client, OWEN)
    mine = client.post("/api/projects/{}/invite-asks".format(w["owens"]), json=body)
    assert mine.status_code == 409 and mine.json()["detail"] == invite_asks.YOURSELF
    as_(client, MAX)
    assert client.post("/api/projects/{}/invite-asks".format(w["shared"]), json=body).status_code == 409
    # a Creator in a project they did not make (Cy is a manager of "Shared" by its list), a Viewer, someone outside
    as_(client, CY)
    assert client.post("/api/projects/{}/invite-asks".format(w["shared"]), json=body).status_code == 403
    assert client.post("/api/projects/{}/invite-asks".format(w["owens"]), json=body).status_code == 404
    as_(client, VI)
    assert client.post("/api/projects/{}/invite-asks".format(w["vis"]), json=body).status_code == 403
    as_(client, NED)
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json=body).status_code == 404
    as_(client, GUS)   # a guest in "Shared"
    assert client.post("/api/projects/{}/invite-asks".format(w["shared"]), json=body).status_code == 403
    # a Creator: someone in the organization already, a Studio admin, a bad email or role
    as_(client, CY)
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": CLEO["email"]}).status_code == 409
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": "not an email"}).status_code == 400
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": NED["email"], "role": "boss"}).status_code == 400
    assert asks_of(client, w["cys"]) == [] and asks_of(client, w["shared"]) == []


def test_only_those_who_add_people_to_its_project_decline_a_request(client):
    w = world(client)
    body = {"email": NED["email"], "role": "creator"}
    as_(client, CY)
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json=body).status_code == 200
    ask_id = asks_of(client, w["cys"])[0]["id"]
    for who in (CY, CLEO, VI):
        as_(client, who)
        assert client.post("/api/orgs/{}/invite-asks/{}/decline".format(w["north"], ask_id)).status_code in (403, 404)
    as_(client, MAX)   # not in Cy's project
    assert client.post("/api/orgs/{}/invite-asks/{}/decline".format(w["north"], ask_id)).status_code == 403
    as_(client, OWEN)
    assert client.post("/api/orgs/{}/invite-asks/{}/decline".format(w["north"], ask_id)).status_code == 200
    assert asks_of(client, w["cys"])[0]["status"] == "declined"
    assert client.post("/api/orgs/{}/invite-asks/{}/decline".format(w["north"], ask_id)).status_code == 404


@pytest.mark.parametrize("who", ["Owen", "Max", "Cy"])
def test_someone_already_added_from_outside_keeps_their_place_and_is_marked(client, who):
    w = world(client)
    key, person = WHERE[who]
    add_guest(client, w[key], NED, "creator")
    as_(client, person)
    info = client.get("/api/projects/{}/members".format(w[key])).json()
    ned = next(m for m in info["members"] if m["email"] == NED["email"])
    assert ned["guest"] is True and ned["role"] == "viewer" and ned["stored"] == "creator"
    # adding them again changes nothing: told they are not in the organization, the stored role stays
    again = add(client, w[key], (NED["email"], "viewer"))
    assert problem_of(again, NED["email"])["not_in_org"] and not again["added"]
    with as_everyone():
        assert db_of(client).one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?",
                                 (w[key], user_id(client, NED["email"])))["role"] == "creator"
    db, ned_id = db_of(client), user_id(client, NED["email"])
    if who == "Cy":   # the same button for a Creator: Ask to invite
        assert client.post("/api/projects/{}/invite-asks".format(w[key]), json={"email": NED["email"], "role": "creator"}).json()["made"]
        as_(client, OWEN)
    # Add to organization: once in it their stored role starts to work, up to what the organization role allows
    done = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "viewer"}], "project_id": w[key], "project_role": "creator"}).json()
    assert done["results"][0]["result"] == "added"
    assert sharing.role_in(db, ned_id, w[key])[0] == "viewer"   # a Viewer in the organization only looks
    as_(client, OWEN)
    assert client.put("/api/orgs/{}/members/{}".format(w["north"], ned_id), json={"role": "member"}).status_code == 200
    assert sharing.role_in(db, ned_id, w[key])[0] == "creator"
    if who == "Cy":
        assert asks_of(client, w[key])[0]["status"] == "done"


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_the_studio_admin_is_never_invited_and_never_added_as_a_guest(client):
    w = world(client)
    as_(client, OWEN)
    found = add(client, w["owens"], (ADMIN["email"], "creator"))
    p = problem_of(found, ADMIN["email"])   # the same answer as anyone outside: nothing says the account is staff
    assert p == {"email": ADMIN["email"], "role": "creator", "not_in_org": True, "org": "North Films",
                 "problem": sharing.not_in_org_words(ADMIN["email"], "North Films")} and not found["added"]
    with as_everyone():
        assert db_of(client).one("SELECT 1 FROM project_members WHERE project_id = ? AND user_id = ?",
                                 (w["owens"], user_id(client, ADMIN["email"]))) is None
        assert db_of(client).one("SELECT 1 FROM invites WHERE email = ?", (ADMIN["email"],)) is None
    assert sharing.role_in(db_of(client), user_id(client, ADMIN["email"]), w["owens"])[0] == "owner"


def test_a_project_before_organizations_adds_anyone_with_an_account_as_before(client):
    from orgs_help import older_project
    world(client)
    old = older_project(client, OWEN["email"])
    as_(client, OWEN)
    found = add(client, old, (NED["email"], "creator"), (NOBODY, "viewer"))
    assert [a["email"] for a in found["added"]] == [NED["email"]]
    assert problem_of(found, NOBODY) == {"email": NOBODY, "problem": "No one has an account with this email yet.", "no_account": True}


def test_approving_a_request_for_access_from_outside_says_to_add_them_to_the_organization(client):
    w = world(client)
    with as_everyone():
        ref = db_of(client).one("SELECT ref FROM projects WHERE id = ?", (w["owens"],))["ref"]
    as_(client, NED)
    assert client.post("/api/access-requests", json={"ref": ref, "note": "hi"}).status_code == 200
    as_(client, OWEN)
    waiting = client.get("/api/projects/{}/access-requests".format(w["owens"])).json()["requests"]
    refused = client.post("/api/projects/{}/access-requests/{}".format(w["owens"], waiting[0]["id"]),
                          json={"decision": "approve", "role": "viewer"})
    assert refused.status_code == 400 and "is not in North Films" in refused.json()["detail"]
    assert sharing.role_in(db_of(client), user_id(client, NED["email"]), w["owens"])[0] is None
    # once in the organization, the same request is approved
    client.post("/api/orgs/{}/people".format(w["north"]), json={"people": [{"email": NED["email"], "role": "member"}]})
    ok = client.post("/api/projects/{}/access-requests/{}".format(w["owens"], waiting[0]["id"]),
                     json={"decision": "approve", "role": "viewer"})
    assert ok.status_code == 200, ok.text
    assert sharing.role_in(db_of(client), user_id(client, NED["email"]), w["owens"])[0] == "viewer"


def test_add_to_organization_with_the_project_approves_a_waiting_request_for_access(client):
    w = world(client)
    with as_everyone():
        ref = db_of(client).one("SELECT ref FROM projects WHERE id = ?", (w["owens"],))["ref"]
    as_(client, NED)
    client.post("/api/access-requests", json={"ref": ref})
    as_(client, OWEN)
    waiting = client.get("/api/projects/{}/access-requests".format(w["owens"])).json()["requests"]
    assert [r["not_in_org"] for r in waiting] == [True]
    done = client.post("/api/orgs/{}/people".format(w["north"]), json={
        "people": [{"email": NED["email"], "role": "viewer"}], "project_id": w["owens"], "project_role": "viewer"}).json()
    assert done["results"][0]["project"]["added"]
    assert client.get("/api/projects/{}/access-requests".format(w["owens"])).json()["requests"] == []
    with as_everyone():
        assert db_of(client).one("SELECT status FROM access_requests WHERE id = ?", (waiting[0]["id"],))["status"] == "approved"


def test_an_organization_invite_accepted_by_an_existing_account_puts_them_in_the_project(client):
    w = world(client)
    as_(client, OWEN)
    made = client.post("/api/orgs/{}/invites".format(w["north"]), json={
        "emails": [NED["email"]], "role": "member", "project_id": w["owens"], "project_role": "creator"}).json()["invites"][0]
    as_(client, NED)
    accepted = client.post("/api/invites/accept", json={"token": made["token"]})
    assert accepted.status_code == 200 and accepted.json()["added"], accepted.text
    assert sharing.role_in(db_of(client), user_id(client, NED["email"]), w["owens"])[0] == "creator"


def test_0052_up_down_up(scratch):  # noqa: F811
    schema.upgrade(scratch, "0052")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO users (email, name, password_hash, role, created) VALUES ('a@x.com', 'A', 'x', 'user', now())")
        uid = conn.execute("SELECT id FROM users").fetchone()[0]
        conn.execute("INSERT INTO organizations (ref, name, created_by, created) VALUES ('ORGabcdefghijklm', 'O', %s, now())", (uid,))
        org = conn.execute("SELECT id FROM organizations").fetchone()[0]
        conn.execute("INSERT INTO projects (user_id, name, created, canvas_name, ref, org_id) VALUES (%s, 'P', now(), 'M', 'PRJabcdefghijklm', %s)",
                     (uid, org))
        project = conn.execute("SELECT id FROM projects").fetchone()[0]
        conn.execute("INSERT INTO invite_asks (org_id, project_id, asked_by, email, role, created) VALUES (%s, %s, %s, 'n@x.com', 'creator', now())",
                     (org, project, uid))
        with pytest.raises(psycopg.errors.UniqueViolation):   # one pending request per email and project
            conn.execute("INSERT INTO invite_asks (org_id, project_id, asked_by, email, role, created) VALUES (%s, %s, %s, 'n@x.com', 'viewer', now())",
                         (org, project, uid))
    with psycopg.connect(scratch, autocommit=True) as conn:   # nobody reads them but the server, widened
        conn.execute("SELECT set_config('app.user_id', %s, false)", (str(uid),))
        assert conn.execute("SELECT COUNT(*) FROM invite_asks").fetchone()[0] == 0
    schema.downgrade(scratch, "0051")
    schema.upgrade(scratch, "0052")


def test_asks_to_invite_are_capped_per_asker_and_per_organization(client, monkeypatch):
    w = world(client)
    monkeypatch.setattr(invite_asks, "PER_ASKER_PER_DAY", 2)
    as_(client, CY)
    for n in range(2):
        assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": "a{}@example.com".format(n)}).status_code == 200
    capped = client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": "a9@example.com"})
    assert capped.status_code == 429 and capped.json()["detail"] == invite_asks.TOO_MANY
    # the same one again is not a new request: it is found, not counted
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": "a0@example.com"}).json()["made"] is False
    monkeypatch.setattr(invite_asks, "PER_ASKER_PER_DAY", 100)
    monkeypatch.setattr(invite_asks, "PER_ORG_PER_DAY", 2)
    as_(client, CLEO)
    assert client.post("/api/projects/{}/invite-asks".format(w["cleos"]), json={"email": "b@example.com"}).status_code == 429


def test_a_guest_from_outside_is_not_given_a_higher_role_until_they_join(client):
    w = world(client)
    gus = user_id(client, GUS["email"])
    as_(client, OWEN)
    add_guest(client, w["owens"], GUS, "viewer")
    refused = client.put("/api/projects/{}/members/{}".format(w["owens"], gus), json={"role": "creator"})
    assert refused.status_code == 403
    with as_everyone():
        assert db_of(client).one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", (w["owens"], gus))["role"] == "viewer"
    # lowering and removing still work
    add_guest(client, w["owens"], GUS, "creator")
    assert client.put("/api/projects/{}/members/{}".format(w["owens"], gus), json={"role": "viewer"}).status_code == 200
    assert client.delete("/api/projects/{}/members/{}".format(w["owens"], gus)).status_code == 200


@pytest.mark.parametrize("how", ["leaves", "made a viewer"])
def test_an_askers_pending_requests_go_when_they_no_longer_may_ask(client, how):
    w = world(client)
    as_(client, CY)
    assert client.post("/api/projects/{}/invite-asks".format(w["cys"]), json={"email": NED["email"]}).status_code == 200
    cy = user_id(client, CY["email"])
    if how == "leaves":
        assert client.delete("/api/orgs/{}/members/{}".format(w["north"], cy)).status_code == 200
    else:
        as_(client, OWEN)
        assert client.put("/api/orgs/{}/members/{}".format(w["north"], cy), json={"role": "viewer"}).status_code == 200
    assert asks_of(client, w["cys"]) == []
    as_(client, OWEN)
    assert client.get("/api/orgs/{}/invite-asks".format(w["north"])).json()["asks"] == []
