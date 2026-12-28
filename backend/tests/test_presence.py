"""Who's here (Part 5 of the sharing work): the people with a project's canvas open, counted only after the server found
them in the project, told to each other, and gone at once when they leave, are taken out or their page goes quiet."""

import json
import time

from scene.api.studio import _place_of
from test_api import ADMIN
from test_sharing import BOB, CAT, as_, setup


def refs(client, film):
    return {p["id"]: p for p in client.get("/api/projects").json()["projects"]}[film]["ref"]


def wait(check, seconds=3):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.05)
    return check()


def login(client, who):
    """Sign this client in as someone else, without signing the last one out: a connection opened before keeps its own."""
    assert client.post("/api/auth/login", json={"email": who["email"], "password": who["password"]}).status_code == 200
    return client


def presence_from(ws, project):
    for _ in range(20):
        said = json.loads(ws.receive_text())
        if said.get("presence", {}).get("project") == project:
            return said["presence"]["people"]
    raise AssertionError("no presence message")


def test_join_two_tabs_leave_and_the_others_are_told(client):
    _, film = setup(client)
    ref = refs(client, film)
    module = client.post("/api/projects", json={"name": "Ep 2", "parent_id": film}).json()
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    hub = client.app.state.hub
    bob = client
    with client.websocket_connect("/api/events") as ada_ws, client.websocket_connect("/api/events") as ada_tab:
        ada_ws.receive_text()
        ada_tab.receive_text()
        ada_ws.send_text(json.dumps({"page": "/canvas/" + ref}))
        ada_tab.send_text(json.dumps({"page": "/canvas/{}/module/{}".format(ref, module["ref"])}))
        assert wait(lambda: len(hub.present(film)) == 1)                    # one person with two tabs counts once
        login(client, BOB)
        with bob.websocket_connect("/api/events") as bob_ws:
            bob_ws.receive_text()
            bob_ws.send_text(json.dumps({"page": "/canvas/" + ref}))
            people = presence_from(bob_ws, film)
            assert sorted((p["name"], p["role"]) for p in people) == [("Ada", "owner"), ("Bob", "creator")]
            assert {p["module_name"] for p in people} <= {"Module 1", "Ep 2"}
            assert wait(lambda: set(hub.present(film)) == {p["user_id"] for p in people})
        assert wait(lambda: len(hub.present(film)) == 1), hub.present(film)   # Bob closed his tab: gone at once
        ada_ws.send_text(json.dumps({"page": "/projects"}))                 # off the canvas in one tab, still in the other
        assert wait(lambda: len(hub.present(film)) == 1)
    assert wait(lambda: hub.present(film) == {})


def test_someone_outside_sending_a_project_is_not_counted_nor_told(client):
    _, film = setup(client)
    ref = refs(client, film)
    hub = client.app.state.hub
    cat = login(client, CAT)
    with cat.websocket_connect("/api/events") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"page": "/canvas/" + ref}))
        ws.send_text(json.dumps({"page": "/canvas/{}/module/MOD0000000000000".format(ref)}))
        time.sleep(0.3)
        assert hub.present(film) == {}


def test_someone_taken_out_disappears_at_once(client):
    _, film = setup(client)
    ref = refs(client, film)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    hub = client.app.state.hub
    bob_id = login(client, BOB).get("/api/auth/me").json()["id"]
    with client.websocket_connect("/api/events") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"page": "/canvas/" + ref}))
        assert wait(lambda: bob_id in hub.present(film))
        login(client, ADMIN)
        assert client.delete("/api/projects/{}/members/{}".format(film, bob_id)).status_code == 200
        assert wait(lambda: bob_id not in hub.present(film))


def test_an_admins_read_only_view_never_counts_as_that_user(client):
    _, film = setup(client)
    ref = refs(client, film)
    as_(client, ADMIN)
    ada = client.get("/api/auth/me").json()
    assert _place_of(client.app.state.db, ada, "/canvas/" + ref) == {"project": film, "module": film}
    assert _place_of(client.app.state.db, dict(ada, viewing={"by": "Bob"}), "/canvas/" + ref) is None
    assert _place_of(client.app.state.db, ada, "/canvas/" + ref + "/module/" + ref) is None   # a project where a module goes
