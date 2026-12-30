"""Task 55A: Recently deleted (trash.py). A deleted item leaves the library for the bin and comes back with the same id;
a deleted project or module closes for everyone and comes back whole; only whoever may delete a thing restores or
empties it; the daily pass deletes for good only what is older than trash_days; a Studio admin's removal is final;
credits never change."""

import asyncio
import json
import threading
import time

import psycopg
import pytest

from orgs_help import my_org, org_balance, put_in_org, user_id
from scene import schema, trash
from scene.db import as_everyone
from test_api import ADMIN, console, post_job, register

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
BOB = {"name": "Bob", "email": "bob@example.com", "password": "correct horse 2"}
CAT = {"name": "Cat", "email": "cat@example.com", "password": "correct horse 3"}
DAY = 86400


def as_(client, who):
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": who["email"], "password": who["password"]}).status_code == 200


def team(client):
    """Ada (the Studio admin, signed in) owns "Film" with a module "Ep 1" in her organization; Bob and Cat are Members
    of it and Creators in the project. Returns (ada's id, film, module)."""
    ada = register(client)
    register(client, **BOB)
    register(client, **CAT)
    as_(client, ADMIN)
    put_in_org(client, my_org(client)["ref"], BOB, CAT)
    film = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    ep = client.post("/api/projects", json={"name": "Ep 1", "parent_id": film}).json()["id"]
    added = client.post("/api/projects/{}/members".format(film), json={"people": [
        {"email": BOB["email"], "role": "creator"}, {"email": CAT["email"], "role": "creator"}]}).json()
    assert len(added["added"]) == 2
    return ada["id"], film, ep


def made(client, owner, project, name="shot", kind="video", data=b"\x00\x00\x00\x18ftypmp42" + b"0" * 64):
    """An item put straight in the table, with its file, poster and a keyframe. Returns its id."""
    db, state = client.app.state.db, client.app.state
    folder = state.outputs.folder(owner) / state.outputs.relative(project)
    (folder / ".posters").mkdir(parents=True, exist_ok=True)
    filename = name + (".mp4" if kind == "video" else ".png")
    (folder / filename).write_bytes(data)
    (folder / ".posters" / (filename + ".jpg")).write_bytes(b"poster")
    (folder / ".posters" / (filename + ".15.jpg")).write_bytes(b"keyframe")
    relative = (folder / filename).relative_to(state.outputs.folder(owner)).as_posix()
    with as_everyone():
        return db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, size, created, project_id) "
                      "VALUES (?, 'video/x', ?, ?, ?, '', ?, '{}', ?, ?, ?)",
                      (owner, kind, name.title(), relative, json.dumps({"prompt": "a fox in snow " + name}), len(data), time.time(), project))


def spent(client):
    """Every organization's balance and the credit events, to compare before and after."""
    with as_everyone():
        return (client.app.state.db.all("SELECT id, credits FROM organizations ORDER BY id"),
                client.app.state.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total FROM credit_events"))


def in_bin(client, table="deleted_items"):
    with as_everyone():
        return client.app.state.db.all("SELECT * FROM {}".format(table))


# ---------------------------------------------------------------- items

def test_a_deleted_item_leaves_everywhere_and_comes_back_with_its_id(client):
    ada, film, ep = team(client)
    state, db = client.app.state, client.app.state.db
    shot = made(client, ada, ep)
    other = made(client, ada, ep, "other")
    with as_everyone():   # a NeuralCore entry made from it, and a moderation record naming it: linked again after
        db.run("INSERT INTO moderation (kind, generation_id, user_id, verdict, words, prompt, by_name, created) "
               "VALUES ('review', ?, ?, 'fine', '', '', 'x', ?)", (shot, ada, time.time()))
    from scene import core
    pid = core.public_ids(db, "generations", [shot])[shot]
    link = client.post("/api/library/{}/share".format(shot)).json()
    assert client.get(link["path"]).status_code == 200
    file_before = client.get("/api/library/{}/file".format(shot)).content
    before = spent(client)

    assert client.delete("/api/library/{}".format(shot)).json() == {"ok": True}
    names = lambda q="": [i["id"] for i in client.get("/api/library?project={}&modules=1&q={}".format(film, q)).json()["items"]]
    assert shot not in names() and other in names()                                         # the Library and the canvas's list
    assert shot not in [i["id"] for i in client.get("/api/library").json()["items"]]
    assert names("fox") == [other]                                                           # search
    for path in ("/api/library/{}", "/api/library/{}/file", "/api/library/{}/poster", "/api/library/{}/about"):
        assert client.get(path.format(shot)).status_code == 404                              # straight to the server
    assert client.get("/api/m/" + pid).status_code == 404                                    # the studio's own link
    assert client.get(link["path"]).status_code == 404                                       # the public link ended
    agent_sees = json.dumps(core.Core(db, ada, "", ep).catalogue()["records"])                # the agent's catalogue of the module
    assert pid not in agent_sees and core.public_ids(db, "generations", [other])[other] in agent_sees
    kept = in_bin(client)
    assert [k["id"] for k in kept] == [shot] and kept[0]["deleted_by"] == ada
    folder = state.outputs.folder(ada) / state.outputs.relative(ep)
    assert not (folder / "shot.mp4").exists() and not list((folder / ".posters").glob("shot.mp4*"))
    assert (trash.bin_root(state) / kept[0]["bin"] / "file" / "shot.mp4").is_file()
    listed = client.get("/api/trash").json()
    assert [i["id"] for i in listed["items"]] == [shot] and listed["days"] == 30
    row = listed["items"][0]
    assert row["days_left"] == 30 and row["deleted_by"] == "Ada" and row["where"] == "Film › Ep 1" and not row["project_deleted"]
    assert client.get("/api/trash/items/{}/poster".format(shot)).content == b"poster"

    assert client.post("/api/trash/items/{}/restore".format(shot)).json()["id"] == shot   # the same id
    assert shot in names() and client.get("/api/library/{}/file".format(shot)).content == file_before
    assert client.get("/api/library/{}/poster".format(shot)).status_code == 200
    assert (folder / ".posters" / "shot.mp4.15.jpg").is_file()                             # its keyframes too
    assert client.get("/api/m/" + pid).status_code == 200                                    # its public id is kept
    assert client.get(link["path"]).status_code == 404                                       # links stay ended
    with as_everyone():
        assert db.one("SELECT generation_id FROM moderation")["generation_id"] == shot
    assert in_bin(client) == [] and client.get("/api/trash").json()["items"] == []
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 404        # restored twice: once
    assert spent(client) == before                                                            # credits: not a change


def test_delete_and_restore_at_the_same_moment_happen_once(client):
    ada, film, ep = team(client)
    state = client.app.state
    shot = made(client, ada, ep)
    outcomes = []

    def run(fn, *args):
        try:
            fn(state, *args)
            outcomes.append("ok")
        except Exception as error:   # HTTPException: the other one came first
            outcomes.append(getattr(error, "status_code", repr(error)))

    threads = [threading.Thread(target=run, args=(trash.bin_item, shot, ada)) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcomes, key=str) == [404, 404, "ok"]
    outcomes.clear()
    threads = [threading.Thread(target=run, args=(trash.restore_item, shot)) for _ in range(3)] + [
        threading.Thread(target=run, args=(trash.bin_item, shot, ada))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    with as_everyone():   # whatever the order, it is in exactly one of the two places, with its file there
        live = state.db.one("SELECT filename FROM generations WHERE id = ?", (shot,))
        kept = state.db.one("SELECT bin FROM deleted_items WHERE id = ?", (shot,))
    assert bool(live) != bool(kept)
    if live:
        assert (state.outputs.folder(ada) / live["filename"]).is_file()
    else:
        assert (trash.bin_root(state) / kept["bin"] / "file" / "shot.mp4").is_file()


def test_a_file_windows_holds_open_leaves_the_item_as_it_was(client, monkeypatch):
    ada, film, ep = team(client)
    state = client.app.state
    shot = made(client, ada, ep)
    folder = state.outputs.folder(ada) / state.outputs.relative(ep)
    real = trash._move

    def locked(source, target):
        if source.name == "shot.mp4" and source.parent == folder:   # the video itself, held open by a player
            raise PermissionError(32, "The process cannot access the file because it is being used by another process")
        return real(source, target)
    monkeypatch.setattr(trash, "_move", locked)
    answer = client.delete("/api/library/{}".format(shot))
    assert answer.status_code == 409 and "another program has it open" in answer.json()["detail"]
    assert client.get("/api/library/{}/file".format(shot)).status_code == 200               # nothing changed
    assert sorted(p.name for p in (folder / ".posters").iterdir()) == ["shot.mp4.15.jpg", "shot.mp4.jpg"]   # moved back
    assert in_bin(client) == []
    monkeypatch.setattr(trash, "_move", real)
    assert client.delete("/api/library/{}".format(shot)).status_code == 200

    def locked_back(source, target):   # the same on the way back: it stays in the bin, whole
        if target.name == "shot.mp4":
            raise PermissionError(32, "in use")
        return real(source, target)
    monkeypatch.setattr(trash, "_move", locked_back)
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 409
    assert [k["id"] for k in in_bin(client)] == [shot] and client.get("/api/library/{}".format(shot)).status_code == 404
    monkeypatch.setattr(trash, "_move", real)
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 200


def test_an_item_whose_file_is_missing_is_deleted_and_restored_as_it_was(client):
    ada, film, ep = team(client)
    state = client.app.state
    shot = made(client, ada, ep)
    folder = state.outputs.folder(ada) / state.outputs.relative(ep)
    (folder / "shot.mp4").unlink()
    assert client.delete("/api/library/{}".format(shot)).status_code == 200
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 200
    assert client.get("/api/library/{}".format(shot)).status_code == 200
    assert client.get("/api/library/{}/file".format(shot)).status_code == 404   # as before: the file is missing


def test_a_restored_item_goes_into_its_projects_folder_as_it_is_named_now(client):
    ada, film, ep = team(client)
    state = client.app.state
    shot = made(client, ada, ep)
    assert client.delete("/api/library/{}".format(shot)).status_code == 200
    assert client.put("/api/projects/{}".format(ep), json={"name": "Episode One"}).status_code == 200
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 200
    item = client.get("/api/library/{}".format(shot)).json()
    assert "Episode One" in item["filename"] and client.get("/api/library/{}/file".format(shot)).status_code == 200


# ---------------------------------------------------------------- projects and modules

def test_a_deleted_project_closes_for_every_role_and_comes_back_whole(client):
    ada, film, ep = team(client)
    state, db = client.app.state, client.app.state.db
    shot = made(client, ada, ep)
    as_(client, BOB)
    bobs = made(client, user_id(client, BOB["email"]), film, "bobs")
    assert client.put("/api/boards/canvas", json={"project": film, "data": {"rows": ["by bob"]}}).status_code == 200
    as_(client, ADMIN)
    png = PNG
    client.post("/api/kit", files={"file": ("anna.png", png, "image/png")}, data={"name": "Anna", "type": "character", "project_id": str(film)})
    refs = {p["id"]: p["ref"] for p in client.get("/api/projects").json()["projects"]}
    page_before = client.get("/api/projects/{}".format(film)).json()
    kit_before = client.get("/api/kit?project={}".format(film)).json()["entries"]
    canvas_before = client.get("/api/boards/canvas?project={}".format(film)).json()["data"]
    before = spent(client)

    as_(client, BOB)   # a Creator may not delete the project
    assert client.delete("/api/projects/{}".format(film)).status_code == 403
    as_(client, ADMIN)
    assert client.delete("/api/projects/{}".format(film)).status_code == 200
    for who in (ADMIN, BOB, CAT):
        as_(client, who)
        assert film not in [p["id"] for p in client.get("/api/projects").json()["projects"]]   # by the menu
        assert ep not in [p["id"] for p in client.get("/api/projects").json()["projects"]]
        for path in ("/api/projects/{}".format(film), "/api/projects/{}".format(ep), "/api/refs/{}".format(refs[film]),
                     "/api/refs/{}".format(refs[ep]), "/api/kit?project={}".format(film), "/api/library?project={}".format(film),
                     "/api/boards/canvas?project={}".format(film), "/api/projects/{}/analytics".format(film),
                     "/api/projects/{}/members".format(film), "/api/library/{}".format(shot), "/api/library/{}/file".format(bobs)):
            assert client.get(path).status_code == 404, (who["name"], path)                  # by the address
        assert shot not in [i["id"] for i in client.get("/api/library").json()["items"]]
        assert bobs not in [i["id"] for i in client.get("/api/library").json()["items"]]
        assert client.post("/api/projects/{}/duplicate".format(film)).status_code == 404
        assert client.post("/api/projects", json={"name": "Ep 2", "parent_id": film}).status_code == 404
    as_(client, BOB)
    assert client.get("/api/trash").json()["projects"] == []                                  # not Bob's to restore
    assert client.post("/api/trash/projects/{}/restore".format(film)).status_code == 404
    assert client.delete("/api/trash/projects/{}".format(film)).status_code == 404
    assert client.get("/api/trash/projects/{}/cover".format(film)).status_code == 404
    as_(client, ADMIN)
    listed = client.get("/api/trash").json()["projects"]
    assert [(p["id"], p["module"], p["items"], p["deleted_by"]) for p in listed] == [(film, False, 2, "Ada")]
    assert client.post("/api/trash/projects/{}/restore".format(film)).status_code == 200
    assert client.get("/api/projects/{}".format(film)).json()["modules"] == page_before["modules"]
    assert client.get("/api/kit?project={}".format(film)).json()["entries"] == kit_before
    assert client.get("/api/boards/canvas?project={}".format(film)).json()["data"] == canvas_before
    as_(client, BOB)
    assert client.get("/api/library/{}/file".format(bobs)).status_code == 200 and film in [p["id"] for p in client.get("/api/projects").json()["projects"]]
    assert {m["email"] for m in client.get("/api/projects/{}/members".format(film)).json()["members"]} >= {BOB["email"], CAT["email"]}
    assert spent(client) == before


def test_a_job_running_at_deletion_is_cancelled_and_refunded_and_its_result_not_filed(client):
    ada, film, ep = team(client)
    state, db = client.app.state, client.app.state.db
    console(client).put("/api/admin/queue", json={"paused": True})   # the job stays waiting, its credits held
    balance = org_balance(client)
    job = post_job(client, project_id=ep).json()
    assert org_balance(client) < balance
    assert client.delete("/api/projects/{}".format(film)).status_code == 200
    with as_everyone():
        assert db.one("SELECT status FROM jobs WHERE id = ?", (job["id"],))["status"] == "cancelled"
    assert org_balance(client) == balance                                                    # given back, as before
    target = state.outputs.folder(ada) / "late.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(PNG)
    with as_everyone():
        row = db.one("SELECT * FROM jobs WHERE id = ?", (job["id"],))
    state.jobs._record(dict(row, settings=json.loads(row["settings"]), started=time.time()), "image", target, {})
    with as_everyone():
        assert db.one("SELECT 1 FROM generations WHERE job_id = ?", (job["id"],)) is None   # a late result is not filed
    assert not target.exists()
    assert client.post("/api/trash/projects/{}/restore".format(film)).status_code == 200
    assert org_balance(client) == balance                                                    # restoring changes no credits


def test_a_module_whose_project_is_deleted_comes_back_after_its_project(client):
    ada, film, ep = team(client)
    as_(client, BOB)   # a Creator may not delete a module; a Manager may
    assert client.delete("/api/projects/{}".format(ep)).status_code == 403
    as_(client, ADMIN)
    assert client.delete("/api/projects/{}".format(ep)).status_code == 200
    assert [m["name"] for m in client.get("/api/projects/{}".format(film)).json()["modules"]] == ["Module 1"]
    assert client.delete("/api/projects/{}".format(film)).status_code == 200
    rows = {p["id"]: p for p in client.get("/api/trash").json()["projects"]}
    assert rows[ep]["project_deleted"] and rows[ep]["where"] == "Film" and not rows[film]["module"]
    answer = client.post("/api/trash/projects/{}/restore".format(ep))
    assert answer.status_code == 409 and "restore the project first" in answer.json()["detail"]
    assert client.post("/api/trash/projects/{}/restore".format(film)).status_code == 200
    assert [m["name"] for m in client.get("/api/projects/{}".format(film)).json()["modules"]] == ["Module 1"]   # still deleted
    assert client.post("/api/trash/projects/{}/restore".format(ep)).status_code == 200
    assert [m["name"] for m in client.get("/api/projects/{}".format(film)).json()["modules"]] == ["Module 1", "Ep 1"]


def test_an_item_of_a_deleted_project_waits_for_its_project(client):
    ada, film, ep = team(client)
    shot = made(client, ada, ep)
    assert client.delete("/api/library/{}".format(shot)).status_code == 200
    assert client.delete("/api/projects/{}".format(film)).status_code == 200
    assert client.get("/api/trash").json()["items"][0]["project_deleted"] is True
    answer = client.post("/api/trash/items/{}/restore".format(shot))
    assert answer.status_code == 409 and "restore the project first" in answer.json()["detail"]
    assert client.post("/api/trash/projects/{}/restore".format(film)).status_code == 200
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 200


def test_a_quick_creations_project_lets_go_of_its_place_while_deleted(client):
    from orgs_help import quick_id
    register(client)
    quick = quick_id(client)
    assert client.delete("/api/projects/{}".format(quick)).status_code == 200
    again = quick_id(client)
    assert again != quick                                                                     # a new one can be made
    assert client.post("/api/trash/projects/{}/restore".format(quick)).status_code == 200    # comes back as a project
    rows = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    assert rows[again]["quick"] and not rows[quick]["quick"]


# ---------------------------------------------------------------- whose

def test_nobody_sees_restores_or_empties_someone_elses_deleted_work(client):
    ada, film, ep = team(client)
    as_(client, CAT)
    cats = made(client, user_id(client, CAT["email"]), ep, "cats")
    assert client.delete("/api/library/{}".format(cats)).status_code == 200
    assert [i["id"] for i in client.get("/api/trash").json()["items"]] == [cats]
    for who in (ADMIN, BOB):   # Ada owns the project and the organization: still not hers from the Studio
        as_(client, who)
        assert client.get("/api/trash").json()["items"] == []
        assert client.post("/api/trash/items/{}/restore".format(cats)).status_code == 404
        assert client.delete("/api/trash/items/{}".format(cats)).status_code == 404
        assert client.get("/api/trash/items/{}/poster".format(cats)).status_code == 404
    as_(client, ADMIN)   # Cat loses her place in the organization: she can't restore into it
    org = my_org(client)["ref"]
    assert client.delete("/api/orgs/{}/members/{}".format(org, user_id(client, CAT["email"]))).status_code == 200
    as_(client, CAT)
    assert client.get("/api/trash").json()["items"] == []
    assert client.post("/api/trash/items/{}/restore".format(cats)).status_code == 404
    desk = console(client)   # a Studio admin restores anything, from the console
    assert cats in [i["id"] for i in desk.get("/api/admin/trash").json()["items"]]
    assert desk.post("/api/admin/trash/items/{}/restore".format(cats)).status_code == 200
    with as_everyone():
        assert client.app.state.db.one("SELECT 1 FROM generations WHERE id = ?", (cats,))


def test_delete_now_removes_for_good(client):
    ada, film, ep = team(client)
    state = client.app.state
    shot = made(client, ada, ep)
    assert client.delete("/api/library/{}".format(shot)).status_code == 200
    place = trash.bin_root(state) / in_bin(client)[0]["bin"]
    assert client.delete("/api/trash/items/{}".format(shot)).status_code == 200
    assert in_bin(client) == [] and not place.exists()
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 404
    assert client.delete("/api/projects/{}".format(film)).status_code == 200
    assert client.delete("/api/trash/projects/{}".format(film)).json()["items_deleted"] == 0
    with as_everyone():
        assert state.db.one("SELECT 1 FROM projects WHERE id IN (?, ?)", (film, ep)) is None


# ---------------------------------------------------------------- the daily pass

def test_the_daily_pass_deletes_only_what_is_older_than_30_days(client):
    ada, film, ep = team(client)
    state, db = client.app.state, client.app.state.db
    old_item, young_item, live = made(client, ada, film, "old"), made(client, ada, film, "young"), made(client, ada, film, "live")
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    in_other = made(client, ada, other, "inother")
    for item in (old_item, young_item):
        assert client.delete("/api/library/{}".format(item)).status_code == 200
    assert client.delete("/api/projects/{}".format(other)).status_code == 200
    before = spent(client)

    def aged(days_ago, *, item=None, project=None):
        with as_everyone():
            if item:
                db.run("UPDATE deleted_items SET deleted = ? WHERE id = ?", (time.time() - days_ago * DAY, item))
            if project:
                db.run("UPDATE projects SET deleted = ? WHERE id = ?", (time.time() - days_ago * DAY, project))
    aged(29, item=old_item, project=other)
    aged(1, item=young_item)
    assert asyncio.run(trash.sweep(state)) == {"items": [], "projects": [], "folders": 0}                # at 29 days: nothing
    aged(31, item=old_item, project=other)
    places = {k["id"]: trash.bin_root(state) / k["bin"] for k in in_bin(client)}
    assert asyncio.run(trash.sweep(state)) == {"items": [old_item], "projects": [other], "folders": 0}   # at 31 days: gone for good
    assert [k["id"] for k in in_bin(client)] == [young_item] and not places[old_item].exists() and places[young_item].exists()
    with as_everyone():
        assert db.one("SELECT 1 FROM projects WHERE id = ?", (other,)) is None
        assert db.one("SELECT 1 FROM generations WHERE id = ?", (in_other,)) is None
        assert db.one("SELECT 1 FROM generations WHERE id = ?", (live,))                     # never what is not in the bin
        assert db.one("SELECT 1 FROM projects WHERE id = ?", (film,))
    assert client.get("/api/library/{}/file".format(live)).status_code == 200
    assert spent(client) == before                                                            # emptying changes no credits


# ---------------------------------------------------------------- what never goes in the bin

def test_a_studio_admins_removal_is_final_and_never_in_the_bin(client):
    ada, film, ep = team(client)
    bad, worse = made(client, ada, ep, "bad"), made(client, ada, ep, "worse")
    desk = console(client)
    assert desk.post("/api/admin/moderation/{}".format(bad), json={"verdict": "removed"}).status_code == 200
    assert desk.delete("/api/admin/library/{}".format(worse)).status_code == 200
    assert in_bin(client) == [] and client.get("/api/trash").json()["items"] == []
    assert client.get("/api/library/{}".format(bad)).status_code == 404 and client.get("/api/library/{}".format(worse)).status_code == 404


# ---------------------------------------------------------------- the migration

@pytest.fixture
def scratch_db():
    import secrets
    from urllib.parse import urlsplit, urlunsplit
    from conftest import POSTGRES
    from test_schema import drop
    name = "scene_tmp_" + secrets.token_hex(6)
    parts = urlsplit(POSTGRES)
    with psycopg.connect(POSTGRES, autocommit=True) as conn:
        conn.execute('CREATE DATABASE "{}"'.format(name))
    yield urlunsplit((parts.scheme, parts.netloc, "/" + name, parts.query, ""))
    drop(name)


def test_0057_goes_up_down_and_up_and_never_down_over_a_full_bin(scratch_db):
    schema.upgrade(scratch_db, "0057")
    schema.downgrade(scratch_db, "0056")
    with psycopg.connect(scratch_db) as conn:
        assert schema.version_of(conn) == "0056"
        assert not conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'projects' AND column_name = 'deleted'").fetchone()
    schema.upgrade(scratch_db, "0057")
    with psycopg.connect(scratch_db, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO users (email, name, password_hash, created) VALUES ('a@b.c', 'A', 'x', now())")
        conn.execute("INSERT INTO projects (user_id, name, created, ref, deleted) SELECT id, 'P', now(), 'PRJtest', now() FROM users")
    with pytest.raises(Exception, match="in the bin"):
        schema.downgrade(scratch_db, "0056")
    with psycopg.connect(scratch_db) as conn:
        assert schema.version_of(conn) == "0057"


# ---------------------------------------------------------------- review fixes (29 Dec)

def test_a_module_deleted_alone_leaves_its_projects_lists_and_comes_back(client):
    ada, film, ep = team(client)
    from scene.api import director
    db = client.app.state.db
    in_ep, in_film = made(client, ada, ep, "fox"), made(client, ada, film, "owl")
    assert set(director.children(db, ada, film)) == {ep}
    assert client.delete("/api/projects/{}".format(ep)).status_code == 200
    view = lambda q="": [i["id"] for i in client.get("/api/library?project={}&modules=1&q={}".format(film, q)).json()["items"]]
    assert view() == [in_film] and view("snow") == [in_film]                                     # the project's view and search
    assert ep not in [p["id"] for p in client.get("/api/projects").json()["projects"]]       # the menu
    assert [m["name"] for m in client.get("/api/projects/{}".format(film)).json()["modules"]] == ["Module 1"]
    listed = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    assert listed[film]["items"] == 1 and listed[film]["modules"] == 0                         # its counts
    assert director.children(db, ada, film) == {}                                             # the Director's
    assert client.get("/api/projects/{}".format(film)).status_code == 200                     # the project stays open
    assert client.post("/api/trash/projects/{}/restore".format(ep)).status_code == 200
    assert sorted(view()) == sorted([in_ep, in_film]) and set(director.children(db, ada, film)) == {ep}
    assert [m["name"] for m in client.get("/api/projects/{}".format(film)).json()["modules"]] == ["Module 1", "Ep 1"]


def test_a_commit_that_fails_moves_the_files_back(client, monkeypatch):
    import contextlib
    ada, film, ep = team(client)
    state, db = client.app.state, client.app.state.db
    shot = made(client, ada, ep)
    folder = state.outputs.folder(ada) / state.outputs.relative(ep)
    real = db.transaction

    @contextlib.contextmanager
    def failing_commit():
        with real():
            yield
            raise psycopg.OperationalError("the commit failed")   # after the block: everything in it is rolled back
    monkeypatch.setattr(db, "transaction", failing_commit)
    with pytest.raises(psycopg.OperationalError):
        trash.bin_item(state, shot, ada)
    monkeypatch.setattr(db, "transaction", real)
    assert (folder / "shot.mp4").is_file() and (folder / ".posters" / "shot.mp4.jpg").is_file()   # back where they were
    assert in_bin(client) == [] and client.get("/api/library/{}/file".format(shot)).status_code == 200
    assert client.delete("/api/library/{}".format(shot)).status_code == 200
    place = trash.bin_root(state) / in_bin(client)[0]["bin"]
    monkeypatch.setattr(db, "transaction", failing_commit)
    with pytest.raises(psycopg.OperationalError):
        trash.restore_item(state, shot)
    monkeypatch.setattr(db, "transaction", real)
    assert (place / "file" / "shot.mp4").is_file() and not (folder / "shot.mp4").exists()     # still whole in the bin
    assert [k["id"] for k in in_bin(client)] == [shot] and client.get("/api/library/{}".format(shot)).status_code == 404
    assert client.post("/api/trash/items/{}/restore".format(shot)).status_code == 200


def test_the_daily_pass_removes_bin_folders_no_row_names_and_nothing_else(client, tmp_path):
    import os
    ada, film, ep = team(client)
    state = client.app.state
    kept = made(client, ada, ep, "kept")
    assert client.delete("/api/library/{}".format(kept)).status_code == 200
    root = trash.bin_root(state)
    named = root / in_bin(client)[0]["bin"]
    orphan, fresh, lone = root / str(ada) / "999-1", root / str(ada) / "998-2", root / "77" / "1-1"
    outside = tmp_path / "outside" / "keep.txt"
    for place in (orphan, fresh, lone):
        place.mkdir(parents=True)
        (place / "file.mp4").write_bytes(b"x")
    outside.parent.mkdir()
    outside.write_text("not the bin's")
    old = time.time() - 3 * DAY
    for place in (orphan, lone, named):
        os.utime(place, (old, old))
    assert trash.tidy(state, time.time() - trash.ORPHAN_AFTER) == 2
    assert not orphan.exists() and not lone.exists() and not (root / "77").exists()          # and the emptied person folder
    assert fresh.exists() and named.exists() and outside.exists()                             # a delete under way, a named one
    assert client.post("/api/trash/items/{}/restore".format(kept)).status_code == 200


def test_a_job_running_at_deletion_is_stopped_refunded_and_not_filed(client, monkeypatch):
    from scene import motion
    ada, film, ep = team(client)
    state, db = client.app.state, client.app.state.db

    async def slow(template_id, values, target, *args, **kwargs):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"half a video")
        await asyncio.sleep(60)
    monkeypatch.setattr(motion, "render", slow)
    balance = org_balance(client)
    job = client.post("/api/motion/render", json={"template": "title_card", "values": {"title": "Chapter one", "seconds": 8},
                                                  "project_id": ep}).json()["job"]
    for _ in range(200):
        with as_everyone():
            if db.one("SELECT status FROM jobs WHERE id = ?", (job,))["status"] == "running":
                break
        time.sleep(0.05)
    with as_everyone():
        assert db.one("SELECT status FROM jobs WHERE id = ?", (job,))["status"] == "running"   # truly running, not waiting
    assert org_balance(client) < balance
    assert client.delete("/api/projects/{}".format(film)).json()["jobs_cancelled"] == 1
    for _ in range(200):
        with as_everyone():
            row = db.one("SELECT status FROM jobs WHERE id = ?", (job,))
        if row["status"] == "cancelled" and org_balance(client) == balance:
            break
        time.sleep(0.05)
    assert row["status"] == "cancelled" and org_balance(client) == balance                   # stopped, credits back
    with as_everyone():
        assert db.one("SELECT 1 FROM generations WHERE job_id = ?", (job,)) is None          # nothing filed
    assert client.post("/api/trash/projects/{}/restore".format(film)).status_code == 200
    assert org_balance(client) == balance


def test_the_consoles_trash_is_never_at_the_studios_address(client):
    ada, film, ep = team(client)
    shot = made(client, ada, ep)
    assert client.delete("/api/library/{}".format(shot)).status_code == 200
    assert client.get("/api/admin/trash").status_code == 404                                  # Ada is the Studio admin
    assert client.post("/api/admin/trash/items/{}/restore".format(shot)).status_code == 404
    assert client.post("/api/admin/trash/projects/{}/restore".format(film)).status_code == 404
    assert [k["id"] for k in in_bin(client)] == [shot]
    assert console(client).get("/api/admin/trash").status_code == 200
