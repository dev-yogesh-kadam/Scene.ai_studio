"""Task 57A: shot approval, locking and comparing (approval.py). Every cell of the role table straight to the server
(a guest and a person removed from the project too, an older project too); approved means locked for delete, bin,
move, bulk delete and the console's delete, while moderation's removal still works; one approved take per shot, also
when two people approve two takes at once; a new take, a re-render of the final cut; back from the bin as Draft with
its history; the shot rule agrees with the canvas's (shots.fixture.json, read by shots.test.ts too); migration 0057."""

import json
import threading
import time
from pathlib import Path

import psycopg
import pytest

from orgs_help import add_guest, my_org, older_project, put_in_org, user_id
from scene import approval, placement, schema, trash
from scene.db import as_everyone
from test_api import ADMIN, console, register
from test_trash import scratch_db  # noqa: F401 - the fixture of a database of its own

OLGA = {"name": "Olga", "email": "olga@example.com", "password": "correct horse 1"}
MAX = {"name": "Max", "email": "max@example.com", "password": "correct horse 2"}
CAT = {"name": "Cat", "email": "cat@example.com", "password": "correct horse 3"}
VIC = {"name": "Vic", "email": "vic@example.com", "password": "correct horse 4"}
GUS = {"name": "Gus", "email": "gus@example.com", "password": "correct horse 5"}
REX = {"name": "Rex", "email": "rex@example.com", "password": "correct horse 6"}
FIXTURE = Path(__file__).resolve().parents[2] / "apps/web/src/studio/pages/canvas/shots.fixture.json"


def as_(client, who):
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": who["email"], "password": who["password"]}).status_code == 200


def team(client):
    """Ada is the Studio admin, in no organization of Olga's. Olga owns her organization and its project "Film" with a
    module "Ep 1". Max is a Manager of the organization, Cat a Creator, Vic a Viewer, all added to Film; Gus a guest
    (not in the organization); Rex was a Creator there and was taken out of the project. Olga is signed in at the end.
    Returns (film, ep)."""
    client.app.state.settings.signups_per_day = 0   # many accounts from one address
    register(client)                       # Ada: the first account, the Studio admin
    for who in (OLGA, MAX, CAT, VIC, GUS, REX):
        register(client, **who)
    as_(client, OLGA)
    ref = my_org(client)["ref"]
    put_in_org(client, ref, MAX, role="manager")
    put_in_org(client, ref, CAT, REX)
    put_in_org(client, ref, VIC, role="viewer")
    film = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    ep = client.post("/api/projects", json={"name": "Ep 1", "parent_id": film}).json()["id"]
    added = client.post("/api/projects/{}/members".format(film), json={"people": [
        {"email": MAX["email"], "role": "creator"}, {"email": CAT["email"], "role": "creator"},
        {"email": VIC["email"], "role": "viewer"}, {"email": REX["email"], "role": "creator"}]}).json()
    assert len(added["added"]) == 4
    add_guest(client, film, GUS)
    assert client.delete("/api/projects/{}/members/{}".format(film, user_id(client, REX["email"]))).status_code == 200
    return film, ep


def made(client, owner_email, project, name="shot", kind="video", settings=None, workflow="video/x", context=None):
    """An item put straight in the table, with its file and poster. Returns its id."""
    db, state = client.app.state.db, client.app.state
    owner = user_id(client, owner_email)
    folder = state.outputs.folder(owner) / state.outputs.relative(project)
    (folder / ".posters").mkdir(parents=True, exist_ok=True)
    filename = "{}-{}.{}".format(name, time.time_ns(), {"video": "mp4", "image": "png", "audio": "mp3"}.get(kind, "txt"))
    (folder / filename).write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 64)
    (folder / ".posters" / (filename + ".jpg")).write_bytes(b"poster")
    relative = (folder / filename).relative_to(state.outputs.folder(owner)).as_posix()
    with as_everyone():
        return db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, size, created, project_id) "
                      "VALUES (?, ?, ?, ?, ?, '', ?, ?, 80, ?, ?)",
                      (owner, workflow, kind, name.title(), relative, json.dumps(settings or {"prompt": "a fox " + name}),
                       json.dumps(context or {}), time.time(), project))


def state_of(client, item):
    with as_everyone():
        return client.app.state.db.one("SELECT approval, approval_note FROM generations WHERE id = ?", (item,))


def put(client, item, state, note=None, replace=None):
    body = {"state": state}
    if note is not None:
        body["note"] = note
    if replace is not None:
        body["replace"] = replace
    return client.put("/api/library/{}/state".format(item), json=body)


def force(client, item, state):
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET approval = ? WHERE id = ?", (state, item))


# ---------------------------------------------------------------- who may do what

@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_every_cell_of_the_role_table_straight_to_the_server(client):
    film, ep = team(client)
    expected = {   # (person, the role it gives): what each target state answers, from Draft
        "olga": ("owner", {"draft": 200, "review": 200, "changes": 200, "approved": 200}),
        "ada": ("owner", {"draft": 200, "review": 200, "changes": 200, "approved": 200}),   # Studio admin
        "max": ("manager", {"draft": 200, "review": 200, "changes": 200, "approved": 200}),
        "cat": ("creator", {"draft": 200, "review": 200, "changes": 403, "approved": 403}),
        "vic": ("viewer", {"draft": 403, "review": 403, "changes": 403, "approved": 403}),
        "gus": ("viewer", {"draft": 403, "review": 403, "changes": 403, "approved": 403}),   # a guest
        "rex": (None, {"draft": 404, "review": 404, "changes": 404, "approved": 404}),       # taken out of the project
    }
    people = {"olga": OLGA, "ada": ADMIN, "max": MAX, "cat": CAT, "vic": VIC, "gus": GUS, "rex": REX}
    for who, (role, answers) in expected.items():
        as_(client, people[who])
        for target, code in answers.items():
            item = made(client, CAT["email"], ep, "t-{}-{}".format(who, target))
            seen = client.get("/api/library/{}/state".format(item))
            if role is None:
                assert seen.status_code == 404
            else:   # everyone in the project sees the state and the notes, and what they may set
                assert seen.status_code == 200 and seen.json()["role"] == role
                assert set(seen.json()["may"]) == {t for t, c in answers.items() if c == 200 and t != "draft"}
            answer = put(client, item, target, note="Brighter sky" if target == "changes" else None)
            assert answer.status_code == code, (who, target, answer.text)
            assert state_of(client, item)["approval"] == (target if code == 200 else "draft")
        # from Approved: only a Manager or above unlocks (sets another state)
        for target in ("draft", "review", "changes"):
            item = made(client, CAT["email"], ep, "u-{}-{}".format(who, target))
            force(client, item, "approved")
            answer = put(client, item, target, note="Again" if target == "changes" else None)
            want = 404 if role is None else 200 if role in ("owner", "manager") else 403
            assert answer.status_code == want, (who, target, answer.text)
            assert state_of(client, item)["approval"] == (target if want == 200 else "approved")


def test_an_older_project_follows_the_same_table(client):
    client.app.state.settings.signups_per_day = 0
    register(client)
    for who in (OLGA, CAT, VIC):
        register(client, **who)
    old = older_project(client, OLGA["email"])
    add_guest(client, old, CAT, "creator")
    add_guest(client, old, VIC, "viewer")
    item = made(client, CAT["email"], old, "old")
    as_(client, CAT)
    assert put(client, item, "review").status_code == 200
    assert put(client, item, "approved").status_code == 403
    as_(client, VIC)
    assert client.get("/api/library/{}/state".format(item)).json()["label"] == "Ready for review"
    assert put(client, item, "draft").status_code == 403
    as_(client, OLGA)   # who made the project owns it: approves the work there, their own too
    assert put(client, item, "approved").status_code == 200
    mine = made(client, OLGA["email"], old, "mine")
    assert put(client, mine, "approved").status_code == 200


def test_what_has_no_state_and_what_a_change_needs(client):
    film, ep = team(client)
    text = made(client, OLGA["email"], ep, "words", kind="text")
    assert put(client, text, "review").status_code == 400                                     # only pictures, videos, sounds
    item = made(client, OLGA["email"], ep, "x")
    assert put(client, item, "changes").status_code == 400                                    # Changes requested needs a note
    assert put(client, item, "changes", note="   ").status_code == 400
    assert put(client, item, "final").status_code == 400
    assert put(client, item, "approved", replace=True).status_code == 400
    loose = made(client, OLGA["email"], None, "loose")
    assert put(client, loose, "review").status_code == 400                                    # in no project
    assert client.put("/api/library/999999/state", json={"state": "review"}).status_code == 404
    assert put(client, item, "changes", note="Warmer light " * 80).status_code == 200      # cut to 500
    assert len(state_of(client, item)["approval_note"]) == 500
    history = client.get("/api/library/{}/state".format(item)).json()["history"]
    assert history[0]["label"] == "Changes requested" and history[0]["by"] == "Olga" and history[0]["note"].startswith("Warmer")


def test_a_change_is_told_to_everyone_in_the_project_at_once(client, monkeypatch):
    film, ep = team(client)
    told = []
    # Task 47: told as an `items` change of that item (each page fetches it alone), not "the library changed"
    monkeypatch.setattr(client.app.state, "notify", lambda person, library_changed=False, **why: told.append((person, why.get("items"))))
    item = made(client, CAT["email"], ep, "x")
    assert put(client, item, "review").status_code == 200
    ids = {user_id(client, w["email"]) for w in (OLGA, MAX, CAT, VIC, GUS)}
    assert ids <= {p for p, items in told if items and items[0]["what"] == "changed" and item in items[0]["ids"]}
    assert user_id(client, REX["email"]) not in {p for p, _ in told}
    with as_everyone():   # the state is the item's, never the canvas layout's
        assert not client.app.state.db.all("SELECT 1 FROM boards WHERE data::text LIKE '%approv%'")


# ---------------------------------------------------------------- approved means locked

def test_an_approved_item_is_locked_wherever_it_is_asked_from(client):
    film, ep = team(client)
    as_(client, CAT)   # Cat made them: she may delete and move her own work, until one is approved
    a, b, c = (made(client, CAT["email"], ep, n) for n in ("a", "b", "c"))
    as_(client, MAX)
    assert put(client, b, "approved").status_code == 200
    as_(client, CAT)
    assert client.delete("/api/library/{}".format(b)).status_code == 409                     # delete (= bin)
    assert "locked" in client.delete("/api/library/{}".format(b)).json()["detail"]
    other = client.post("/api/projects", json={"name": "Ep 2", "parent_id": film}).json()["id"]
    assert client.put("/api/library/{}".format(b), json={"project_id": other}).status_code == 409   # move
    assert client.put("/api/library/{}".format(b), json={"project_id": None}).status_code == 409
    assert client.put("/api/library/{}".format(b), json={"name": "Renamed"}).status_code == 200    # rename stays open
    with pytest.raises(Exception, match="locked"):
        trash.bin_item(client.app.state, b, user_id(client, CAT["email"]))                   # the bin, straight
    # a bulk delete (the canvas deletes each selected item): the others go, the approved one stays
    answers = [client.delete("/api/library/{}".format(i)).status_code for i in (a, b, c)]
    assert answers == [200, 409, 200]
    assert [i["id"] for i in client.get("/api/library?project={}".format(ep)).json()["items"]] == [b]
    # playing, downloading, sharing and using it as a reference stay open
    assert client.get("/api/library/{}/file".format(b)).status_code == 200
    assert client.get("/api/library/{}/file?download=true".format(b)).status_code == 200
    assert client.post("/api/library/{}/share".format(b)).status_code == 200
    assert client.post("/api/library/{}/reference?kind=video".format(b)).status_code == 200
    # the console's delete is refused too
    desk = console(client)
    assert desk.delete("/api/admin/library/{}".format(b)).status_code == 409
    assert state_of(client, b)["approval"] == "approved"
    # a Creator can't unlock it; a Manager can, and then it can be deleted
    assert put(client, b, "draft").status_code == 403
    as_(client, MAX)
    assert put(client, b, "review").status_code == 200
    as_(client, CAT)
    assert client.delete("/api/library/{}".format(b)).status_code == 200


def test_a_studio_admins_removal_for_broken_rules_still_works(client):
    film, ep = team(client)
    item = made(client, CAT["email"], ep, "bad")
    as_(client, MAX)
    assert put(client, item, "approved").status_code == 200
    desk = console(client)
    assert desk.post("/api/admin/moderation/{}".format(item), json={"verdict": "removed"}).status_code == 200
    with as_everyone():
        assert client.app.state.db.one("SELECT 1 FROM generations WHERE id = ?", (item,)) is None
        assert client.app.state.db.one("SELECT 1 FROM item_states WHERE item_id = ?", (item,)) is None


def test_deleting_a_project_with_approved_work_stays_possible_and_says_how_many(client):
    film, ep = team(client)
    a = made(client, CAT["email"], ep, "a")
    b = made(client, CAT["email"], film, "b")
    made(client, CAT["email"], ep, "c")
    assert put(client, a, "approved").status_code == 200 and put(client, b, "approved").status_code == 200
    page = client.get("/api/projects/{}".format(film)).json()
    assert page["project"]["approved"] == 2 and {m["name"]: m["approved"] for m in page["modules"]} == {"Module 1": 1, "Ep 1": 1}
    listed = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    assert listed[film]["approved"] == 2 and listed[ep]["approved"] == 1
    assert client.delete("/api/projects/{}".format(ep)).status_code == 200                   # a module, by its manager+
    assert client.delete("/api/projects/{}".format(film)).status_code == 200                 # the project, by its owner
    assert client.delete("/api/trash/projects/{}".format(film)).status_code == 200            # and for good
    with as_everyone():
        assert not client.app.state.db.all("SELECT 1 FROM item_states WHERE item_id = ANY(?)", ([a, b],))


def test_an_approved_item_racing_a_delete_is_never_half_done(client):
    film, ep = team(client)
    item = made(client, CAT["email"], ep, "race")
    db, state = client.app.state.db, client.app.state
    cat, mx = user_id(client, CAT["email"]), user_id(client, MAX["email"])
    results = {}
    go = threading.Barrier(2)

    def approve():
        go.wait()
        try:
            approval.set_state(db, {"id": mx}, item, "approved")
            results["approve"] = "ok"
        except Exception as error:   # noqa: BLE001 - the loser's answer is what is checked
            results["approve"] = getattr(error, "status_code", error)

    def delete():
        go.wait()
        try:
            trash.bin_item(state, item, cat)
            results["delete"] = "ok"
        except Exception as error:   # noqa: BLE001
            results["delete"] = getattr(error, "status_code", error)

    threads = [threading.Thread(target=approve), threading.Thread(target=delete)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    with as_everyone():
        row = db.one("SELECT approval FROM generations WHERE id = ?", (item,))
        binned = db.one("SELECT 1 FROM deleted_items WHERE id = ?", (item,))
    if row is not None:   # approved first: the delete was refused and it is whole
        assert results == {"approve": "ok", "delete": 409} and row["approval"] == "approved" and binned is None
    else:                 # deleted first: approving found nothing
        assert results["delete"] == "ok" and results["approve"] in (404, 409) and binned is not None


# ---------------------------------------------------------------- one approved take per shot

def shot_takes(client, ep, n=3):
    return [made(client, CAT["email"], ep, "take{}".format(i), settings={"shot_number": 4, "prompt": "p"}) for i in range(n)]


def test_approving_another_take_asks_first_then_moves_the_approval(client):
    film, ep = team(client)
    one, two, three = shot_takes(client, ep)
    loner = made(client, CAT["email"], ep, "loner")
    assert put(client, one, "approved").status_code == 200
    assert put(client, loner, "approved").status_code == 200                                    # another shot: no question
    seen = client.get("/api/library/{}/state".format(two)).json()
    assert seen["approved_take"] == {"id": one, "name": "Take0"}
    refused = put(client, two, "approved")                                                     # not asked first: refused
    assert refused.status_code == 409 and "Another take of this shot is approved by Olga" in refused.json()["detail"]
    assert put(client, two, "approved", replace=three).status_code == 409                      # saw the wrong one
    moved = put(client, two, "approved", replace=one)
    assert moved.status_code == 200 and moved.json()["moved"] == one
    assert state_of(client, one)["approval"] == "draft" and state_of(client, two)["approval"] == "approved"
    assert state_of(client, loner)["approval"] == "approved"
    why = client.get("/api/library/{}/state".format(one)).json()["history"][0]
    assert why["label"] == "Draft" and why["why"] == 'Approval moved to "Take1"'


def test_two_people_approving_two_takes_of_one_shot_at_once_one_wins_and_the_other_is_told(client):
    film, ep = team(client)
    db = client.app.state.db
    for round_ in range(3):
        a, b = shot_takes(client, ep, 2)
        with as_everyone():
            db.run("UPDATE generations SET approval = 'draft' WHERE project_id = ?", (ep,))
        people = [user_id(client, OLGA["email"]), user_id(client, MAX["email"])]
        answers = {}
        go = threading.Barrier(2)

        def approve(person, item):
            go.wait()
            try:
                approval.set_state(db, {"id": person}, item, "approved")
                answers[item] = 200
            except Exception as error:   # noqa: BLE001
                answers[item] = (getattr(error, "status_code", None), getattr(error, "detail", str(error)))

        threads = [threading.Thread(target=approve, args=(people[0], a)), threading.Thread(target=approve, args=(people[1], b))]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        won = [i for i, v in answers.items() if v == 200]
        lost = [v for v in answers.values() if v != 200]
        assert len(won) == 1 and len(lost) == 1, answers
        assert lost[0][0] == 409 and "Another take of this shot is approved" in lost[0][1]
        with as_everyone():
            assert [r["id"] for r in db.all("SELECT id FROM generations WHERE project_id = ? AND approval = 'approved'", (ep,))] == won


def test_a_new_take_and_a_new_final_cut_leave_the_approved_one_approved(client):
    film, ep = team(client)
    db = client.app.state.db
    olga = user_id(client, OLGA["email"])
    first = made(client, OLGA["email"], ep, "s1", settings={"board": "Outputs", "shot_number": 2})
    placement.place(db, {"user_id": olga, "project_id": ep, "workflow": "video/x", "settings": {"board": "Outputs", "shot_number": 2}}, first)
    assert put(client, first, "approved").status_code == 200
    newer = made(client, OLGA["email"], ep, "s2", settings={"board": "Outputs", "shot_number": 2})
    placement.place(db, {"user_id": olga, "project_id": ep, "workflow": "video/x", "settings": {"board": "Outputs", "shot_number": 2}}, newer)
    assert state_of(client, first)["approval"] == "approved" and state_of(client, newer)["approval"] == "draft"
    assert client.get("/api/library/{}/state".format(newer)).json()["approved_take"]["id"] == first
    # the final cut made again: the same stack on Final video
    cut = made(client, OLGA["email"], ep, "cut1", workflow="edit/film", settings={})
    placement.place(db, {"user_id": olga, "project_id": ep, "workflow": "edit/film", "settings": {}}, cut)
    assert put(client, cut, "approved").status_code == 200
    again = made(client, OLGA["email"], ep, "cut2", workflow="edit/film", settings={})
    placement.place(db, {"user_id": olga, "project_id": ep, "workflow": "edit/film", "settings": {}}, again)
    assert state_of(client, cut)["approval"] == "approved"
    assert client.get("/api/library/{}/state".format(again)).json()["approved_take"]["id"] == cut
    assert put(client, again, "approved").status_code == 409
    # a canvas whose frames were moved freely keeps its shots: the free places are the canvas marks, never the shot
    marks = client.get("/api/library/placement?project={}".format(ep))
    assert marks.status_code == 200
    assert approval.shot_of(db, dict(db.one("SELECT * FROM generations WHERE id = ?", (again,)))) == "board:Final video:final"


def test_the_shot_rule_is_the_canvas_rule():
    """shots.fixture.json: the stacks arrange.ts draws (shots.test.ts checks the page against the same file)."""
    found = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rows = {i["id"]: dict(i, settings=json.dumps(i["settings"])) for i in found["items"]}
    keys = {}
    for item in rows.values():
        keys.setdefault(approval.shot_key(item, found["boards"], set(found["entries"]), rows), []).append(item["id"])
    groups = sorted(sorted(g) for g in keys.values() if len(g) > 1)
    assert groups == sorted(sorted(g) for g in found["groups"])


def test_two_approved_takes_in_one_shot_the_latest_counts_and_approving_moves_both(client):
    """A shot's stack can change after its approvals (a take added to or taken off NeuralCore, a final cut on Outputs):
    two approved takes in one shot. The latest approved counts on the server as on the page (shots.fixture.json); the
    viewer says another is approved too; approving a third moves both; approving one again changes nothing."""
    film, ep = team(client)
    db = client.app.state.db
    a, b, c = shot_takes(client, ep)
    with as_everyone():
        db.run("UPDATE generations SET approval = 'approved', approval_at = to_timestamp(200) WHERE id = ?", (a,))
        db.run("UPDATE generations SET approval = 'approved', approval_at = to_timestamp(100) WHERE id = ?", (b,))
    assert client.get("/api/library/{}/state".format(c)).json()["approved_take"]["id"] == a
    assert client.get("/api/library/{}/state".format(b)).json()["approved_take"]["id"] == a
    assert client.get("/api/library/{}/state".format(b)).json()["also_approved"] is True
    assert put(client, a, "approved").status_code == 200                                      # again: nothing changes
    assert state_of(client, b)["approval"] == "approved"
    assert client.get("/api/library/{}/state".format(a)).json()["history"] == []
    assert put(client, c, "approved", replace=b).status_code == 409                           # b is not the one that counts
    assert put(client, c, "approved", replace=a).status_code == 200
    assert [state_of(client, i)["approval"] for i in (a, b, c)] == ["draft", "draft", "approved"]
    assert client.get("/api/library/{}/state".format(b)).json()["history"][0]["why"] == 'Approval moved to "Take2"'


def test_the_latest_approved_counts_by_the_fixture():
    found = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rows = {i["id"]: dict(i, settings=json.dumps(i["settings"])) for i in found["items"]}
    for case in found["winners"]:
        approved = [rows[i] for i in case["shot"] if rows[i].get("approval") == "approved"]
        assert approval.winner_first(approved)[0]["id"] == case["winner"]


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_a_studio_admin_sets_every_state_in_an_older_project_too(client):
    client.app.state.settings.signups_per_day = 0
    register(client)
    register(client, **OLGA)
    old = older_project(client, OLGA["email"])
    item = made(client, OLGA["email"], old, "old")
    as_(client, ADMIN)   # not in it: a Studio admin still sets every state, and unlocks
    for target in ("review", "changes", "approved", "draft"):
        assert put(client, item, target, note="Again" if target == "changes" else None).status_code == 200, target
    assert client.get("/api/library/{}/state".format(item)).json()["role"] == "owner"


def test_the_consoles_delete_tells_gone_from_locked(client):
    film, ep = team(client)
    item = made(client, CAT["email"], ep, "x")
    desk = console(client)
    assert desk.delete("/api/admin/library/{}".format(item)).status_code == 200
    assert desk.delete("/api/admin/library/{}".format(item)).status_code == 404


# ---------------------------------------------------------------- the bin

def test_restoring_from_the_bin_comes_back_as_draft_with_its_history(client):
    film, ep = team(client)
    as_(client, CAT)
    item = made(client, CAT["email"], ep, "back")
    assert put(client, item, "review").status_code == 200
    assert client.delete("/api/library/{}".format(item)).status_code == 200
    assert client.post("/api/trash/items/{}/restore".format(item)).status_code == 200
    seen = client.get("/api/library/{}/state".format(item)).json()
    assert seen["state"] == "draft" and seen["note"] == ""
    assert [h["label"] for h in seen["history"]] == ["Draft", "Ready for review"]
    assert seen["history"][0]["why"] == "Back from Recently deleted"
    # Changes requested, binned and restored by the console: Draft too
    as_(client, MAX)
    assert put(client, item, "changes", note="Less fog").status_code == 200
    as_(client, CAT)
    assert client.delete("/api/library/{}".format(item)).status_code == 200
    assert console(client).post("/api/admin/trash/items/{}/restore".format(item)).status_code == 200
    as_(client, OLGA)
    seen = client.get("/api/library/{}/state".format(item)).json()
    assert seen["state"] == "draft" and len(seen["history"]) == 4
    # deleted for good: its history goes
    as_(client, CAT)
    assert client.delete("/api/library/{}".format(item)).status_code == 200
    assert client.delete("/api/trash/items/{}".format(item)).status_code == 200
    with as_everyone():
        assert client.app.state.db.one("SELECT 1 FROM item_states WHERE item_id = ?", (item,)) is None


# ---------------------------------------------------------------- the migration

def test_0059_goes_up_down_and_up_and_never_down_over_a_state(scratch_db):
    schema.upgrade(scratch_db, "0059")
    schema.downgrade(scratch_db, "0058")
    with psycopg.connect(scratch_db) as conn:
        assert schema.version_of(conn) == "0058"
        assert not conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'generations' AND column_name = 'approval'").fetchone()
        assert not conn.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'item_states'").fetchone()
    schema.upgrade(scratch_db, "0059")
    with psycopg.connect(scratch_db, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO users (email, name, password_hash, created) VALUES ('a@b.c', 'A', 'x', now())")
        conn.execute("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, approval) "
                     "SELECT id, 'v', 'video', 'n', 'f', '{}', '{}', now(), 'approved' FROM users")
    with pytest.raises(Exception, match="other than Draft"):
        schema.downgrade(scratch_db, "0058")
    with psycopg.connect(scratch_db) as conn:
        assert schema.version_of(conn) == "0059"
