"""Every project and module has an id of its own for its links (refs.py): PRJ... for a project, MOD... for a module.
A link with one opens that place for anyone in the project, and for no one else."""

from scene import refs
from conftest import POSTGRES
from scene.db import Database
from test_api import ADMIN
from test_sharing import BOB, as_, setup


def test_projects_and_modules_get_ids_that_their_links_find(client):
    _, film = setup(client)
    made = client.post("/api/projects", json={"name": "Episode 1", "parent_id": film}).json()
    rows = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    top, module = rows[film], rows[made["id"]]
    assert refs.looks_like(top["ref"], refs.PROJECT) and refs.looks_like(module["ref"], refs.MODULE)
    assert made["ref"] == module["ref"] and module["parent_ref"] == top["ref"] and top["parent_ref"] is None
    page = client.get("/api/projects/{}".format(film)).json()
    assert page["project"]["ref"] == top["ref"] and [m["ref"] for m in page["modules"]] == [top["ref"], module["ref"]]
    assert client.get("/api/projects/{}/analytics".format(film)).json()["project"]["ref"] == top["ref"]

    org = client.get("/api/orgs").json()["orgs"][0]   # since 0039 the answer also names the project's organization
    assert client.get("/api/refs/" + module["ref"]).json() == {"id": made["id"], "ref": module["ref"], "parent_id": film,
                                                               "parent_ref": top["ref"], "org": {"ref": org["ref"], "name": org["name"]}}
    assert client.get("/api/refs/" + top["ref"]).json()["parent_id"] is None
    assert client.get("/api/refs/PRJ0000000000000").status_code == 404
    assert client.get("/api/refs/nonsense").status_code == 404

    copy = client.post("/api/projects/{}/duplicate".format(film)).json()
    assert refs.looks_like(copy["ref"], refs.PROJECT) and copy["ref"] != top["ref"]
    assert all(refs.looks_like(p["ref"]) for p in client.get("/api/projects").json()["projects"])


def test_a_link_opens_only_for_people_in_the_project(client):
    _, film = setup(client)
    ref = client.get("/api/projects").json()["projects"][0]["ref"]
    as_(client, BOB)
    assert client.get("/api/refs/" + ref).status_code == 404               # not in it: no such project
    as_(client, ADMIN)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    as_(client, BOB)
    assert client.get("/api/refs/" + ref).json()["id"] == film


def test_pages_answer_at_addresses_with_ids(client):
    for path in ("/project/PRJabcdefghijklm", "/canvas/PRJabcdefghijklm", "/canvas/PRJabcdefghijklm/module/MODabcdefghijklm",
                 "/analytics/PRJabcdefghijklm", "/settings/team", "/settings/plan", "/join"):
        answer = client.get(path)
        assert answer.status_code == 200 and "<html" in answer.text.lower()


def test_projects_from_before_ids_are_given_theirs(database):
    db = database
    user = db.run("INSERT INTO users (name, email, password_hash, created) VALUES ('A', 'a@example.com', 'x', 0)")
    top = db.run("INSERT INTO projects (user_id, name, created) VALUES (?, 'Old', 0)", (user,))
    module = db.run("INSERT INTO projects (user_id, name, created, parent_id) VALUES (?, 'Old module', 0, ?)", (user, top))
    db = Database(POSTGRES)   # the app starting again
    found = {r["id"]: r["ref"] for r in db.all("SELECT id, ref FROM projects")}
    assert refs.looks_like(found[top], refs.PROJECT) and refs.looks_like(found[module], refs.MODULE)
    db.close()


def test_a_link_never_tells_which_links_are_real(client):
    """A made-up link, a deleted project and a project the user isn't in answer alike: same status, same body."""
    _, film = setup(client)
    gone = client.post("/api/projects", json={"name": "Gone"}).json()
    rows = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    assert client.delete("/api/projects/%d" % gone["id"]).status_code == 200
    as_(client, BOB)
    answers = [client.get("/api/refs/" + ref) for ref in
               ("PRJ0000000000000", "nonsense", gone["ref"], rows[film]["ref"])]
    assert {a.status_code for a in answers} == {404}
    assert len({a.content for a in answers}) == 1


def test_a_module_must_be_in_the_project_its_link_names(client):
    _, film = setup(client)
    other = client.post("/api/projects", json={"name": "Other"}).json()
    module = client.post("/api/projects", json={"name": "Episode 1", "parent_id": film}).json()
    rows = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    film_ref, other_ref = rows[film]["ref"], rows[other["id"]]["ref"]
    assert client.get("/api/refs/{}?project={}".format(module["ref"], film_ref)).json()["id"] == module["id"]
    wrong = client.get("/api/refs/{}?project={}".format(module["ref"], other_ref))
    made_up = client.get("/api/refs/MOD0000000000000?project=" + film_ref)
    assert wrong.status_code == made_up.status_code == 404 and wrong.content == made_up.content
    assert client.get("/api/refs/{}?project={}".format(film_ref, film_ref)).json()["id"] == film


def test_the_page_gets_the_public_address_for_its_links(client):
    _, _ = setup(client)
    assert client.get("/api/auth/me").json()["public_url"] == ""
    client.app.state.settings.public_url = "https://studio.example.com/"
    assert client.get("/api/auth/me").json()["public_url"] == "https://studio.example.com"
