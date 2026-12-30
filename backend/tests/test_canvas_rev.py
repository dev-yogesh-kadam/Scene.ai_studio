"""Two people on one canvas (Part 3 of the sharing work): the layout is saved with the version it started from, and an
older copy is refused (409) without changing anything; a viewer can't save it; someone outside can't touch it."""

from test_api import ADMIN
from orgs_help import add_guest
from test_sharing import BOB, CAT, as_, setup

LAYOUT = {"rows": [{"id": 1, "name": "Shot 1", "keys": [1, 2]}], "count": 1, "picks": {}}


def put(client, project, data, rev):
    return client.put("/api/boards/canvas", json={"project": project, "data": data, "rev": rev})


def test_two_saves_from_the_same_rev_one_is_refused_and_nothing_is_lost(client):
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    assert client.get("/api/boards/canvas?project=%d" % film).json() == {"data": {}, "rev": 0}
    first = put(client, film, LAYOUT, 0)
    assert first.json() == {"ok": True, "rev": 1}
    as_(client, BOB)
    moved = dict(LAYOUT, rows=[{"id": 1, "name": "Shot 1", "keys": [2, 1]}])
    stale = put(client, film, moved, 0)   # Bob started from rev 0 too
    assert stale.status_code == 409 and stale.json()["rev"] == 1
    kept = client.get("/api/boards/canvas?project=%d" % film).json()
    assert kept == {"data": LAYOUT, "rev": 1}   # Ada's save stands, nothing changed
    assert put(client, film, moved, 1).json() == {"ok": True, "rev": 2}
    assert client.get("/api/boards/canvas?project=%d" % film).json() == {"data": moved, "rev": 2}


def test_a_viewer_cant_save_and_someone_outside_cant_read_or_save(client):
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    put(client, film, LAYOUT, 0)
    as_(client, BOB)
    assert client.get("/api/boards/canvas?project=%d" % film).json()["rev"] == 1   # a viewer reads it
    assert put(client, film, {"rows": [], "count": 0, "picks": {}}, 1).status_code == 403
    as_(client, CAT)
    assert client.get("/api/boards/canvas?project=%d" % film).status_code == 404
    assert put(client, film, LAYOUT, 1).status_code == 404
    as_(client, ADMIN)
    assert client.get("/api/boards/canvas?project=%d" % film).json() == {"data": LAYOUT, "rev": 1}


def test_a_save_without_rev_and_other_boards_still_work(client):
    _, film = setup(client)
    assert client.put("/api/boards/canvas", json={"project": film, "data": LAYOUT}).json() == {"ok": True}
    assert client.get("/api/boards/canvas?project=%d" % film).json()["rev"] == 1   # counted all the same
    assert client.put("/api/boards/canvas", json={"project": 0, "data": LAYOUT, "rev": 0}).json()["rev"] == 1   # all work
    assert client.put("/api/boards/agent", json={"project": film, "data": {"tabs": []}}).json() == {"ok": True}
    assert client.put("/api/boards/canvas", json={"project": film, "data": LAYOUT, "rev": "x"}).status_code == 400


def test_a_save_tells_the_project_and_a_wrong_rev_tells_no_one(client, monkeypatch):
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    told = []
    monkeypatch.setattr(client.app.state, "say", lambda user, words: told.append((user, words)))
    put(client, film, LAYOUT, 0)
    assert sorted(w["rev"] for _, w in told) == [1, 1] and {w["canvas_changed"] for _, w in told} == {film}
    told.clear()
    put(client, film, LAYOUT, 0)
    assert told == []


def test_suggestions_are_only_people_already_worked_with_and_everyone_for_an_admin(client):
    # Bob, made first, is the admin; Ada (signed in) and Cat have accounts. Bob and Cat are not put in Ada's
    # organization here: its people are suggested too (test_orgs.py), which is not what this test is about
    _, film = setup(client, members=False, studio_admin=True)
    def names(q):
        return [p["name"] for p in client.get("/api/people", params={"q": q}).json()["people"]]
    assert names("example") == []                 # Ada shares nothing yet: no list of users for a member
    assert names("") == []
    add_guest(client, film, CAT, "viewer")   # a guest, added before Task 33 (part 4): a project's Add takes only its organization's people now
    assert names("cat") == ["Cat"] and names("example") == ["Cat"]
    assert names("%") == [] and names("_") == []  # wildcards are letters here
    as_(client, CAT)
    assert names("ada") == ["Ada"]                # the project's owner, from Cat's side
    as_(client, BOB)
    assert sorted(names("example")) == ["Ada", "Cat"]   # an admin: every account that is on
    from scene.db import as_everyone
    with as_everyone():
        client.app.state.db.run("UPDATE users SET disabled = 1 WHERE email = ?", (CAT["email"],))
    assert names("example") == ["Ada"]
