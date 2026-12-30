"""Projects shared with other people (sharing.py): an owner adds people by email with a role, and each sees and does in
the project what their role allows. Run on PostgreSQL too, where the database itself keeps each user's rows apart."""

from orgs_help import delete_for_good  # Task 55: a deleted project goes to Recently deleted first
from orgs_help import my_org, put_in_org
from test_api import ADMIN, register

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
BOB = {"name": "Bob", "email": "bob@example.com", "password": "correct horse 2"}
CAT = {"name": "Cat", "email": "cat@example.com", "password": "correct horse 3"}


def as_(client, who):
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": who["email"], "password": who["password"]}).status_code == 200


def upload(client, project_id):
    return client.post("/api/library/upload", files={"file": ("shot.png", PNG, "image/png")}, data={"project_id": str(project_id)})


def setup(client, members=True, studio_admin=False):
    """Ada owns "Film" with one item; Bob and Cat have accounts and (`members`) are Members of Ada's organization (since
    0039 a project is an organization's, and someone outside it is a guest: a viewer at most). Ada is signed in."""
    register(client, **BOB)   # the first account: the Studio admin
    register(client, **CAT)
    ada = register(client)
    if not studio_admin:   # Task 32: a Studio admin is the Owner in every organization; these tests are of a project's roles
        from scene.db import as_everyone
        with as_everyone():
            client.app.state.db.run("UPDATE users SET role = 'user' WHERE email = ?", (BOB["email"],))
    if members:
        put_in_org(client, my_org(client)["ref"], BOB, CAT)
    film = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    assert upload(client, film).status_code == 200
    return ada, film


def test_people_are_added_by_email_with_a_role(client):
    _, film = setup(client)
    found = client.post("/api/projects/{}/members".format(film), json={"people": [
        {"email": "BOB@example.com", "role": "creator"}, {"email": "nobody@example.com", "role": "viewer"}]}).json()
    assert [a["email"] for a in found["added"]] == ["bob@example.com"]
    assert found["problems"][0]["email"] == "nobody@example.com" and found["problems"][0]["no_account"]
    assert [(m["email"], m["role"]) for m in found["members"]] == [("ada@example.com", "owner"), ("bob@example.com", "creator")]
    page = client.get("/api/projects/{}".format(film)).json()["project"]
    assert page["role"] == "owner" and len(page["members"]) == 2


def test_a_creator_works_in_the_project_and_sees_everyones_work(client):
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    client.put("/api/boards/canvas", json={"project": film, "data": {"rows": ["by ada"]}})
    as_(client, BOB)
    listed = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    assert listed[film]["role"] == "creator" and listed[film]["owner_name"] == "Ada" and listed[film]["items"] == 1
    assert client.get("/api/projects/{}".format(film)).json()["project"]["role"] == "creator"
    assert upload(client, film).status_code == 200                                            # makes something there
    items = client.get("/api/library?project={}".format(film)).json()["items"]
    assert sorted(i["mine"] for i in items) == [False, True]                                  # Ada's and Bob's
    theirs = next(i for i in items if not i["mine"])
    assert theirs["made_by"] == "Ada" and client.get("/api/library/{}/file".format(theirs["id"])).status_code == 200
    assert client.get("/api/boards/canvas?project={}".format(film)).json()["data"] == {"rows": ["by ada"]}   # the owner's canvas
    client.put("/api/boards/canvas", json={"project": film, "data": {"rows": ["by bob"]}})
    module = client.post("/api/projects", json={"name": "Episode 1", "parent_id": film}).json()["id"]
    assert client.post("/api/kit", json={"project_id": film, "text": "INT. NIGHT", "name": "Script"}).status_code == 200
    assert client.put("/api/projects/{}".format(film), json={"name": "Mine now"}).status_code == 403   # a manager's
    assert client.delete("/api/projects/{}".format(film)).status_code == 403                           # the owner's
    as_(client, ADMIN)
    assert client.get("/api/boards/canvas?project={}".format(film)).json()["data"] == {"rows": ["by bob"]}
    assert len(client.get("/api/library?project={}".format(film)).json()["items"]) == 2
    assert [m["name"] for m in client.get("/api/projects/{}".format(film)).json()["modules"]] == ["Module 1", "Episode 1"]
    assert module in [p["id"] for p in client.get("/api/projects").json()["projects"]]                # the owner's module
    assert [e["name"] for e in client.get("/api/kit?project={}".format(film)).json()["entries"]] == ["Script"]
    assert len(client.get("/api/library").json()["items"]) == 1   # Ada's own library is still hers alone


def test_what_each_role_may_do(client):
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    as_(client, BOB)
    assert client.get("/api/projects/{}".format(film)).status_code == 200
    assert upload(client, film).status_code == 403                                             # a viewer only looks
    assert client.put("/api/boards/canvas", json={"project": film, "data": {}}).status_code == 403
    assert client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"]}]}).status_code == 403
    as_(client, ADMIN)
    client.put("/api/projects/{}/members/{}".format(film, bob_id(client, film)), json={"role": "manager"})
    as_(client, BOB)   # a Creator of the organization given Manager here: manages, but adds nobody (Task 32)
    refused = client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "creator"}]})
    assert refused.status_code == 403
    put_in_org(client, my_org_ref(client, film), BOB, role="manager")   # a Manager of the organization: adds people here
    found = client.post("/api/projects/{}/members".format(film), json={"people": [
        {"email": CAT["email"], "role": "creator"}, {"email": "ada@example.com", "role": "viewer"}]}).json()
    assert [a["email"] for a in found["added"]] == [CAT["email"]] and "owner" in found["problems"][0]["problem"]
    assert client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "manager"}]}).json()["problems"]
    assert client.put("/api/projects/{}".format(film), json={"name": "Film 2"}).status_code == 200   # a manager renames
    assert client.delete("/api/projects/{}".format(film)).status_code == 403                         # but only the owner deletes
    assert client.delete("/api/projects/{}/members/{}".format(film, bob_id(client, film))).status_code == 200   # leaves
    assert client.get("/api/projects/{}".format(film)).status_code == 404
    assert film not in [p["id"] for p in client.get("/api/projects").json()["projects"]]


def my_org_ref(client, project_id):
    from scene.db import as_everyone
    with as_everyone():
        return client.app.state.db.one("SELECT o.ref FROM organizations o JOIN projects p ON p.org_id = o.id WHERE p.id = ?",
                                       (project_id,))["ref"]


def test_someone_not_in_a_project_sees_nothing_of_it(client):
    _, film = setup(client)
    item = client.get("/api/library?project={}".format(film)).json()["items"][0]["id"]
    as_(client, CAT)
    assert client.get("/api/projects/{}".format(film)).status_code == 404
    assert client.get("/api/library?project={}".format(film)).status_code == 404
    assert client.get("/api/library/{}/file".format(item)).status_code == 404
    assert client.get("/api/boards/canvas?project={}".format(film)).status_code == 404
    assert client.get("/api/kit?project={}".format(film)).status_code == 404
    assert upload(client, film).status_code == 404


def test_deleting_a_shared_project_deletes_everyones_work_in_it(client):
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    as_(client, BOB)
    made = upload(client, film).json()
    state = client.app.state
    bobs_file = state.outputs.folder(made["user_id"]) / made["filename"]
    assert bobs_file.is_file()
    as_(client, ADMIN)
    assert delete_for_good(client, film).json()["items_deleted"] == 2
    assert not bobs_file.exists()
    as_(client, BOB)
    assert client.get("/api/projects").json()["projects"] == []


def bob_id(client, film):
    return next(m["user_id"] for m in client.get("/api/projects/{}/members".format(film)).json()["members"] if m["email"] == BOB["email"])


def test_everyone_in_a_project_reads_each_others_agent_conversations_but_writes_only_their_own(client):
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    client.put("/api/boards/agent", json={"project": film, "data": {"tabs": [{"id": "t1", "name": "Trailer", "spent": {"total": 40}}]}})
    client.put("/api/boards/agent-t1", json={"project": film, "data": {"runs": [{"instruction": "ada's shot", "steps": []}]}})
    client.put("/api/boards/agent-t2", json={"project": film, "data": {"direction": "nothing said yet"}})   # no turns: not listed
    client.put("/api/boards/agent-t9", json={"project": 0, "data": {"runs": [{"instruction": "ada's own", "steps": []}]}})
    as_(client, BOB)
    people = client.get("/api/agent/others?project={}".format(film)).json()["people"]
    # Bob is a Studio admin but only a Member of Ada's organization: since 0039 the emails go to its Owner and Admins
    assert [(p["email"], [(t["id"], t["name"], t["turns"], t["spent"]) for t in p["tabs"]]) for p in people] == \
        [("", [("t1", "Trailer", 1, {"total": 40})])]
    ada = people[0]["user_id"]
    seen = client.get("/api/agent/others/{}/t1?project={}".format(ada, film)).json()["data"]
    assert seen["runs"][0]["instruction"] == "ada's shot"
    assert client.get("/api/agent/others/{}/t9?project=0".format(ada)).status_code == 404        # work in no project
    assert client.get("/api/agent/others/{}/t1?project={}".format(ada, film)).status_code == 200
    assert client.get("/api/boards/agent-t1?project={}".format(film)).json()["data"] == {}       # Bob's own tab t1: empty
    as_(client, CAT)                                                                               # not in the project
    assert client.get("/api/agent/others?project={}".format(film)).status_code == 404
    assert client.get("/api/agent/others/{}/t1?project={}".format(ada, film)).status_code == 404


def test_a_creator_forks_someone_elses_conversation_into_a_tab_of_their_own(client):
    from scene import runs
    ada_user, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"},
                                                                         {"email": CAT["email"], "role": "viewer"}]})
    client.put("/api/boards/agent-t1", json={"project": film, "data": {"runs": [
        {"instruction": "ada's shot", "steps": [], "state": "done"},
        {"instruction": "ada's plan", "steps": [], "state": "proposed"}]}})
    db = client.app.state.db
    ada = ada_user["id"]
    runs.write(db, ada, "t1", "/motion/status", "chunked")
    runs.keep_thread(db, ada, "t1", film, {"id": "ada-session", "last": "x", "sent": 2})
    as_(client, BOB)
    answer = client.post("/api/agent/fork", json={"project": film, "from": "t1", "to": "bobfork1", "owner": ada})
    assert answer.status_code == 200 and answer.json()["turns"] == 2
    copy = client.get("/api/boards/agent-bobfork1?project={}".format(film)).json()["data"]
    assert copy["forked_owner"] == ada and all(t["forked"] for t in copy["runs"])
    assert [t["state"] for t in copy["runs"]] == ["done", "dismissed"]
    bob = db.one("SELECT id FROM users WHERE email = ?", (BOB["email"],))["id"]
    assert runs.read(db, bob, "bobfork1", "/motion/status")["value"] == "chunked"
    assert not runs.kept_thread(db, bob, "bobfork1", film)                       # Ada's Claude session stays hers
    as_(client, CAT)                                                               # a viewer makes nothing here
    assert client.post("/api/agent/fork", json={"project": film, "from": "t1", "to": "catfork1", "owner": ada}).status_code in (403, 404)
    assert client.post("/api/agent/fork", json={"project": 0, "from": "t1", "to": "catfork2", "owner": ada}).status_code == 404
