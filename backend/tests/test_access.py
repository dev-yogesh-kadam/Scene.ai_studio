"""Asking for access to a project from a link, and its owner or a manager deciding (access.py, api/access.py).
The answer to someone asking never tells whether the link is real."""

from orgs_help import delete_for_good  # Task 55: a deleted project goes to Recently deleted first
import threading
import time

from scene import access
from scene.security import hash_password
from scene.db import as_everyone
from test_api import ADMIN
from orgs_help import add_guest, my_org, put_in_org
from test_sharing import BOB, CAT, as_, setup

DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}


def refs_of(client, film):
    rows = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    return rows[film]["ref"]


def ask(client, ref, note="", project=""):
    return client.post("/api/access-requests", json={"ref": ref, "note": note, "project": project})


def pending(db):
    with as_everyone():
        return db.all("SELECT * FROM access_requests WHERE status = 'pending' ORDER BY id")


def test_the_answer_is_the_same_for_real_made_up_member_and_repeated_links(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "viewer"}]})
    as_(client, BOB)
    answers = [ask(client, ref, "Hi, it's Bob"), ask(client, "PRJ0000000000000"), ask(client, "nonsense"), ask(client, ref, "again")]
    as_(client, CAT)
    answers.append(ask(client, ref))   # already in it: nothing stored
    assert {a.status_code for a in answers} == {200}
    assert len({a.content for a in answers}) == 1
    rows = pending(client.app.state.db)
    assert len(rows) == 1 and rows[0]["note"] == "again"   # asking again changes the note, no second request


def test_the_note_is_cut_and_a_wrong_module_pair_is_not_kept(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    module = client.post("/api/projects", json={"name": "Ep", "parent_id": film}).json()
    other = client.post("/api/projects", json={"name": "Other"}).json()
    as_(client, BOB)
    assert ask(client, module["ref"], "x" * 500, project=other["ref"]).status_code == 200
    assert pending(client.app.state.db) == []
    ask(client, module["ref"], "x" * 500, project=ref)
    row = pending(client.app.state.db)[0]
    assert len(row["note"]) == 200 and row["module_id"] == module["id"] and row["project_id"] == film


def test_two_requests_at_the_same_moment_make_one(client):
    _, film = setup(client)
    db = client.app.state.db
    ref = refs_of(client, film)
    with as_everyone():
        bob = db.one("SELECT * FROM users WHERE email = ?", (BOB["email"],))
    errors = []

    def go(note):
        try:
            access.ask(db, bob, ref, "", note)
        except Exception as error:   # noqa: BLE001 - any failure fails the test below
            errors.append(error)
    threads = [threading.Thread(target=go, args=("n{}".format(i),)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(pending(db)) == 1


def test_asking_is_limited_and_made_up_links_count(client):
    setup(client)
    as_(client, BOB)
    answers = [ask(client, "PRJ%013d" % i).status_code for i in range(21)]
    assert answers[:20] == [200] * 20 and answers[20] == 429


def test_owner_and_managers_see_requests_others_dont(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    register_dan(client)
    as_(client, ADMIN)
    put_in_org(client, my_org(client)["ref"], CAT, role="manager")   # Task 32: a Manager of the organization decides
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "manager"}]})
    add_guest(client, film, DAN, "creator")   # a guest, added before Task 33 (part 4): a project's Add takes only its organization's people now
    as_(client, BOB)
    ask(client, ref, "please")
    assert client.get("/api/projects/{}/access-requests".format(film)).status_code == 404   # not in it
    as_(client, DAN)
    assert client.get("/api/projects/{}/access-requests".format(film)).status_code == 403   # a creator
    assert "requests" not in client.get("/api/projects/{}/members".format(film)).json()
    as_(client, CAT)
    found = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"]
    assert [(r["email"], r["note"]) for r in found] == [(BOB["email"], "please")] and found[0]["account_created"]
    assert client.get("/api/projects/{}/members".format(film)).json()["requests"] == 1
    assert client.get("/api/projects/{}".format(film)).json()["project"]["requests"] == 1
    as_(client, ADMIN)
    assert client.get("/api/projects/{}/access-requests".format(film)).status_code == 200


def register_dan(client):
    """Dan's account, made straight in the database: a fourth sign-up from one address is over the day's limit."""
    with as_everyone():
        client.app.state.db.run("INSERT INTO users (name, email, password_hash, created) VALUES (?, ?, ?, ?)",
                                (DAN["name"], DAN["email"], hash_password(DAN["password"]), time.time()))


def test_approve_adds_the_person_once_with_the_role(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    as_(client, BOB)
    ask(client, ref)
    as_(client, ADMIN)
    rid = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"][0]["id"]
    done = client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "approve"}).json()
    assert done["added"] and done["requests"] == []
    assert (BOB["email"], "viewer") in [(m["email"], m["role"]) for m in done["members"]]   # Viewer by default
    again = client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "approve"})
    assert again.status_code == 404
    as_(client, BOB)
    assert client.get("/api/refs/" + ref).status_code == 200
    with as_everyone():
        logged = client.app.state.db.all("SELECT action FROM audit_log WHERE action LIKE '%access request%'")
    assert [r["action"] for r in logged] == ["Approved an access request"]


def test_a_manager_cannot_give_manager_and_the_owner_can(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "manager"}]})
    put_in_org(client, my_org(client)["ref"], CAT, role="manager")   # Task 32: a Manager of the organization decides
    as_(client, BOB)
    ask(client, ref)
    as_(client, CAT)
    rid = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"][0]["id"]
    refused = client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "approve", "role": "manager"})
    assert refused.status_code == 403 and len(pending(client.app.state.db)) == 1
    assert client.post("/api/projects/{}/access-requests/{}".format(film, rid),
                       json={"decision": "approve", "role": "creator"}).json()["added"]
    as_(client, ADMIN)
    as_(client, BOB)
    assert client.get("/api/projects/{}/members".format(film)).json()["role"] == "creator"


def test_someone_added_another_way_keeps_their_role(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    as_(client, BOB)
    ask(client, ref)
    as_(client, ADMIN)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    rid = pending(client.app.state.db)[0]["id"]
    done = client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "approve", "role": "viewer"}).json()
    assert not done["added"] and (BOB["email"], "creator") in [(m["email"], m["role"]) for m in done["members"]]


def test_a_turned_off_account_is_not_added(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    as_(client, BOB)
    ask(client, ref)
    as_(client, ADMIN)
    db = client.app.state.db
    with as_everyone():
        db.run("UPDATE users SET disabled = 1 WHERE email = ?", (BOB["email"],))
    rid = pending(db)[0]["id"]
    assert client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "approve"}).status_code == 409
    assert client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "decline"}).status_code == 200


def test_after_a_decline_new_requests_are_quiet_for_seven_days(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    db = client.app.state.db
    as_(client, BOB)
    ask(client, ref)
    as_(client, ADMIN)
    rid = pending(db)[0]["id"]
    client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "decline"})
    as_(client, BOB)
    assert ask(client, ref, "again").json() == {"sent": True}
    assert pending(db) == []
    with as_everyone():
        db.run("UPDATE access_requests SET decided = ? WHERE id = ?", (time.time() - 8 * 86400, rid))
    ask(client, ref, "a week later")
    assert [r["note"] for r in pending(db)] == ["a week later"]


def test_deleting_the_project_or_the_user_takes_their_requests(client):
    _, film = setup(client)
    ref = refs_of(client, film)
    db = client.app.state.db
    as_(client, BOB)
    ask(client, ref)
    as_(client, ADMIN)
    assert delete_for_good(client, film).status_code == 200
    with as_everyone():
        assert db.all("SELECT * FROM access_requests") == []
    second = client.post("/api/projects", json={"name": "Second"}).json()
    as_(client, CAT)
    ask(client, second["ref"])
    with as_everyone():
        db.run("DELETE FROM users WHERE email = ?", (CAT["email"],))
        assert db.all("SELECT * FROM access_requests") == []
