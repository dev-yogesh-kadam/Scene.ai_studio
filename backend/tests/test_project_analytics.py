"""A project's analytics (what it spent and made, by day, kind and module) and duplicating a project."""

from orgs_help import delete_for_good  # Task 55: a deleted project goes to Recently deleted first
from orgs_help import add_guest, my_org, older_project, org_balance, org_id, put_in_org, user_id  # Task 5: credits are an organization's
import time

from scene.db import as_everyone
from test_api import ADMIN, console, post_job, register


def test_a_projects_spend_by_kind_and_module(client):
    me = register(client)
    console(client).put("/api/admin/queue", json={"paused": True})   # jobs stay charged while they wait
    film = client.post("/api/projects", json={"name": "Pocket"}).json()["id"]
    one = client.post("/api/projects", json={"name": "Episode 1", "parent_id": film}).json()["id"]
    assert post_job(client, project_id=one).status_code == 200
    assert post_job(client, project_id=film).status_code == 200
    credits = client.app.state.credits   # a message to the agent, paid by the project's organization (Task 5)
    credits.charge(credits.payer_for(me, one), 3, "agent", note="local:9b")
    client.app.state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
                            "VALUES (?, 'video/@seedance_2_5', 'video', 'Shot', 'shot.mp4', '{}', '{}', ?, ?)", (me["id"], time.time(), one))
    found = client.get("/api/projects/{}/analytics?period=today".format(one)).json()   # a module's address shows its project
    assert found["project"] == {"id": film, "ref": found["project"]["ref"], "name": "Pocket"} and found["period"] == "today"
    assert found["project"]["ref"].startswith("PRJ")
    assert found["spend"] == 203 and found["generations"] == 1 and found["contributors"] == 1 and found["change"] is None
    kinds = {t["id"]: (t["credits"], t["generations"]) for t in found["types"]}
    assert kinds["video"] == (200, 1) and kinds["llm"] == (3, 0)
    assert len(found["days"]) == 1 and found["daily"][0]["video"] == 200
    rows = {r["name"]: r for r in found["modules"]}
    assert rows["Episode 1"]["credits"] == 103 and rows["Episode 1"]["asset_types"] == 2 and rows["Episode 1"]["first"]
    assert rows["Module 1"]["credits"] == 100 and found["modules"][0]["name"] == "Episode 1"   # the most spent first
    assert len(client.get("/api/projects/{}/analytics?period=30".format(film)).json()["days"]) == 30
    csv = client.get("/api/projects/{}/analytics.csv?period=today".format(film))
    assert csv.headers["content-type"].startswith("text/csv") and "Episode 1" in csv.text
    client.post("/api/auth/logout")
    client.post("/api/auth/register", json={"email": "bob@example.com", "password": "another one"})
    assert client.get("/api/projects/{}/analytics".format(film)).status_code == 404               # not another's


def test_contributors_are_everyone_who_spent_or_made_something(client):
    # Task 29, Fix 13: the agent's use counts as well as generations (it said 0 people while 53.5 credits were spent);
    # the email under it is the project's owner's
    me = register(client)
    db, credits = client.app.state.db, client.app.state.credits
    film = client.post("/api/projects", json={"name": "Pocket"}).json()["id"]
    one = client.post("/api/projects", json={"name": "Episode 1", "parent_id": film}).json()["id"]
    quiet = client.post("/api/projects", json={"name": "Stills"}).json()["id"]

    def seen(project):
        found = client.get("/api/projects/{}/analytics?period=today".format(project)).json()
        return found["contributors"], found["owner"]

    def made(user, project):
        with as_everyone():
            db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
                   "VALUES (?, 'image/x', 'image', 'Still', 'still.png', '{}', '{}', ?, ?)", (user, time.time(), project))

    assert seen(film) == (0, ADMIN["email"])                                   # nobody yet
    credits.charge(credits.payer_for(me, one), 35, "agent", note="local:9b")   # only the agent
    assert seen(film) == (1, ADMIN["email"])
    made(me["id"], quiet)                                                       # only generations
    assert seen(quiet) == (1, ADMIN["email"])
    made(me["id"], one)                                                         # both: still one person
    assert seen(film) == (1, ADMIN["email"])
    # a second person who made something in the project: two people; the owner stays the project's
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json={"email": "bob@example.com", "password": "another one", "name": "Bob"}).json()
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}).status_code == 200
    made(user_id(client, "bob@example.com"), one)
    assert bob and seen(film) == (2, ADMIN["email"])
    # what was spent or made before the period does not count
    with as_everyone():
        db.run("UPDATE generations SET created = ? WHERE project_id = ?", (time.time() - 40 * 86400, quiet))
    assert seen(quiet) == (0, ADMIN["email"])


def _person(client, email, name):
    """A new account with no organization of its own; the admin (Ada) is signed in again after."""
    client.post("/api/auth/logout")
    made = client.post("/api/auth/register", json={"email": email, "password": "another one", "name": name}).json()
    _sign_in(client, ADMIN["email"], ADMIN["password"])
    return made


def _sign_in(client, email, password="another one"):
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": email, "password": password}).status_code == 200


def _shown(client, project):
    found = client.get("/api/projects/{}/analytics?period=today".format(project))
    assert found.status_code == 200, found.text
    found = found.json()
    return found["owner"], found["organization"]


def test_the_owner_shown_is_the_makers_not_the_viewers(client):
    # Task 29, Fix 13 review: another member opening the analytics sees the maker's email, not their own
    register(client)
    team = my_org(client)["ref"]
    film = client.post("/api/projects", json={"name": "Pocket"}).json()["id"]
    _person(client, "bob@example.com", "Bob")
    put_in_org(client, team, "bob@example.com")
    added = client.post("/api/projects/{}/members".format(film), json={"people": [{"email": "bob@example.com", "role": "creator"}]})
    assert added.status_code == 200 and not added.json()["problems"], added.text
    _sign_in(client, "bob@example.com")
    assert client.get("/api/projects/{}/analytics?period=today".format(film)).json()["owner"] == ADMIN["email"]
    assert _shown(client, film) == (ADMIN["email"], "")


def test_the_makers_email_only_while_the_members_list_shows_them(client):
    # A guest sees the maker's email while the maker is in the organization (the members list shows them); once the
    # maker has left, the organization's name instead, never the email
    register(client)
    team = my_org(client)["ref"]
    _person(client, "bob@example.com", "Bob")
    _person(client, "carl@example.com", "Carl")
    put_in_org(client, team, "bob@example.com")
    _sign_in(client, "bob@example.com")
    film = client.post("/api/projects", json={"name": "Bob's film", "org": team}).json()["id"]
    add_guest(client, film, "carl@example.com", "viewer")   # a guest, added before Task 33 (part 4): a project's Add takes only its organization's people now
    _sign_in(client, "carl@example.com")                                   # a guest: not in the organization
    assert _shown(client, film) == ("bob@example.com", "")
    with as_everyone():                                                     # Bob leaves the organization
        client.app.state.db.run("DELETE FROM organization_members WHERE org_id = ? AND user_id = ?",
                                (org_id(client, team), user_id(client, "bob@example.com")))
    assert _shown(client, film) == ("", "Ada's team")
    _sign_in(client, ADMIN["email"], ADMIN["password"])                     # the organization's Owner: the same
    assert _shown(client, film) == ("", "Ada's team")
    old = older_project(client, ADMIN["email"])                             # no organization: its maker, always listed
    assert _shown(client, old) == (ADMIN["email"], "")


def test_a_job_that_spent_nothing_does_not_make_a_contributor(client):
    # Only people who spent more than 0 or made a generation in the period count: a failed and refunded job, or a
    # cancelled one that cost nothing, alone does not
    me = register(client)
    db = client.app.state.db
    film = client.post("/api/projects", json={"name": "Pocket"}).json()["id"]
    now = time.time()

    def job(name, status, cost, refunded):
        with as_everyone():
            db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, cost, credits_refunded, created, project_id) "
                   "VALUES (?, ?, 'x', 'video/@seedance_2_5', 'video', '{}', ?, ?, ?, ?, ?)", (name, me["id"], status, cost, refunded, now - 60, film))

    contributors = lambda: client.get("/api/projects/{}/analytics?period=today".format(film)).json()["contributors"]
    job("failed-1", "failed", 100, 100)
    job("cancelled-1", "cancelled", 0, 0)
    assert contributors() == 0
    job("done-1", "done", 100, 0)
    assert contributors() == 1


def test_duplicating_a_project_copies_its_modules_and_kit(client):
    register(client)
    film = client.post("/api/projects", json={"name": "Pocket"}).json()["id"]
    client.post("/api/projects", json={"name": "Episode 1", "parent_id": film})
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    client.post("/api/kit", files={"file": ("anna.png", png, "image/png")}, data={"name": "Anna", "type": "character", "project_id": str(film)})
    copy = client.post("/api/projects/{}/duplicate".format(film)).json()
    assert copy["name"] == "Pocket copy"
    page = client.get("/api/projects/{}".format(copy["id"])).json()
    assert [m["name"] for m in page["modules"] if not m.get("main")] == ["Episode 1"]
    entries = client.get("/api/kit?project={}".format(copy["id"])).json()["entries"]
    assert [e["name"] for e in entries] == ["Anna"] and client.get("/api/kit/{}/file".format(entries[0]["id"])).content == png


def test_deleting_a_module_or_project_deletes_everything_in_it(client):
    from test_api import console
    me = register(client)
    db, state = client.app.state.db, client.app.state
    console(client).put("/api/admin/queue", json={"paused": True})
    folder = state.outputs.folder(me["id"])
    (folder / ".posters").mkdir(parents=True, exist_ok=True)
    film = client.post("/api/projects", json={"name": "Pocket"}).json()["id"]
    one = client.post("/api/projects", json={"name": "Episode 1", "parent_id": film}).json()["id"]
    other = client.post("/api/projects", json={"name": "Another"}).json()["id"]

    def item(name, project):
        (folder / name).write_bytes(b"x" * 100)
        (folder / ".posters" / (name + ".jpg")).write_bytes(b"p")
        (folder / ".posters" / (name + ".15.jpg")).write_bytes(b"f")   # a keyframe of a video
        return db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
                      "VALUES (?, 'video/x', 'video', ?, ?, '{}', '{}', 1, ?)", (me["id"], name, name, project))
    in_module, in_project, elsewhere = item("a.mp4", one), item("b.mp4", film), item("c.mp4", other)
    for project in (film, one):
        db.run("INSERT INTO boards (user_id, project_id, kind, data, updated) VALUES (?, ?, 'canvas', '{}', 1)", (me["id"], project))
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    client.post("/api/kit", files={"file": ("anna.png", png, "image/png")}, data={"name": "Anna", "type": "character", "project_id": str(film)})
    before = org_balance(client)
    waiting = post_job(client, project_id=one).json()

    gone = delete_for_good(client, one).json()                          # a module
    assert gone["items_deleted"] == 1 and not (folder / "a.mp4").exists()
    assert not list((folder / ".posters").glob("a.mp4*"))                                  # its poster and keyframes too
    assert db.one("SELECT 1 FROM generations WHERE id = ?", (in_module,)) is None
    assert db.one("SELECT status FROM jobs WHERE id = ?", (waiting["id"],))["status"] == "cancelled"
    assert org_balance(client) == before                          # its credits came back
    assert client.get("/api/kit?project={}".format(film)).json()["entries"]               # the project's NeuralCore stays

    assert delete_for_good(client, film).json()["items_deleted"] == 1    # the project
    assert not (folder / "b.mp4").exists() and db.one("SELECT 1 FROM generations WHERE id = ?", (in_project,)) is None
    assert db.all("SELECT 1 FROM assets WHERE user_id = ?", (me["id"],)) == []             # its NeuralCore went with it
    assert db.all("SELECT 1 FROM boards WHERE user_id = ?", (me["id"],)) == []
    assert (folder / "c.mp4").exists() and db.one("SELECT 1 FROM generations WHERE id = ?", (elsewhere,))   # not another's


def test_a_render_that_finishes_after_its_project_was_deleted_is_not_kept(client, tmp_path):
    me = register(client)
    manager = client.app.state.jobs
    target = tmp_path / "late.png"
    target.write_bytes(b"x")
    manager._record({"id": "j1", "user_id": me["id"], "project_id": 999, "workflow": "image/x", "name": "Late", "summary": "",
                     "settings": {}, "started": 1}, "image", target, {})
    assert not target.exists() and client.app.state.db.one("SELECT 1 FROM generations WHERE job_id = 'j1'") is None
