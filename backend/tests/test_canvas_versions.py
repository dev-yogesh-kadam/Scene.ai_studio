"""Earlier versions of a canvas (Task 40, Release B: 37-canvas-and-typed-text-safe.md, board_versions.py): the copy a
save replaces is kept when the newest kept one is older than 10 minutes; the last day stays at that spacing, then one a
day for 14 days, the rest goes; a restore (Owner, Manager, Creator; never a Viewer) keeps today's canvas first, puts
the old one back as a new version that everyone with the canvas open is told of, and never brings back or deletes a
video or picture; the history goes with the project."""

from datetime import datetime, timedelta, timezone

from scene import board_versions
from scene.db import as_everyone
from test_sharing import BOB, CAT, PNG, as_, setup

IST = timezone(timedelta(hours=5, minutes=30))
NOON = datetime(2026, 12, 20, 12, 0, tzinfo=IST).timestamp()   # the studio's noon: days are plain to count


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


def put(client, project, data, rev, kind="canvas"):
    return client.put("/api/boards/" + kind, json={"project": project, "data": data, "rev": rev})


def items_of(client, project):
    return [i["id"] for i in client.get("/api/library?project=%d" % project).json()["items"]]


def layout(*rows, count=None):
    return {"rows": [{"id": n + 1, "name": "Shot %d" % (n + 1), "keys": list(keys)} for n, keys in enumerate(rows)],
            "count": count if count is not None else len(rows), "picks": {}}


def marks(text, free=()):
    return {"free": {str(k): {"x": 10, "y": 20, "z": 1, "at": 1766650000} for k in free},
            "items": {"t1": {"type": "text", "x": 0, "y": 0, "w": 200, "text": text, "size": 24, "font": "archivo",
                             "color": "#112233", "z": 1, "at": 1766650000}}}


def picture(client, project, tag):
    found = client.post("/api/library/upload", files={"file": (tag + ".png", PNG + tag.encode(), "image/png")},
                        data={"project_id": str(project)})
    assert found.status_code == 200, found.text
    return found.json()["id"]


def listed(client, film):
    return client.get("/api/canvas/versions?project=%d" % film)


def kept_count(client, film):
    with as_everyone():
        return client.app.state.db.one("SELECT count(*) AS n FROM board_versions WHERE project_id = ?", (film,))["n"]


def test_the_replaced_copy_is_kept_ten_minutes_apart_with_who_saved_it(client, monkeypatch):
    _, film = setup(client)
    clock = Clock(NOON)
    monkeypatch.setattr(board_versions, "clock", clock)
    item = items_of(client, film)[0]
    assert put(client, film, layout([item]), 0).json()["rev"] == 1   # the first save: nothing replaced
    assert listed(client, film).json() == {"versions": []}
    clock.at += 1
    assert put(client, film, layout([item], count=2), 1).json()["rev"] == 2   # rev 1 is kept
    clock.at += 60
    assert put(client, film, layout([item], count=3), 2).json()["rev"] == 3   # a minute later: not kept
    assert put(client, film, layout([item], count=4), 1).status_code == 409    # a refused save keeps nothing either
    clock.at += 541   # 10 minutes and a second after the last one kept
    assert put(client, film, layout([item], count=5), 3).json()["rev"] == 4   # rev 3 is kept
    found = listed(client, film).json()["versions"]
    assert [(v["kind"], v["by"]) for v in found] == [("canvas", "Ada"), ("canvas", "Ada")]
    assert [round(v["at"]) for v in found] == [round(NOON + 61), round(NOON)]   # when those copies were saved
    with as_everyone():
        revs = [r["rev"] for r in client.app.state.db.all("SELECT rev FROM board_versions WHERE project_id = ? ORDER BY id", (film,))]
    assert revs == [1, 3]
    # the marks keep their own history, at their own spacing
    assert put(client, film, marks("a"), 0, "canvas-marks").json()["rev"] == 1
    assert put(client, film, marks("b"), 1, "canvas-marks").json()["rev"] == 2
    assert [v["kind"] for v in listed(client, film).json()["versions"]].count("canvas-marks") == 1
    # the canvas of work in no project has no history
    assert put(client, 0, layout([item]), 0).status_code == 200 and put(client, 0, layout([item]), 1).status_code == 200
    assert listed(client, 0).status_code == 404


def test_the_last_day_stays_then_one_a_day_for_fourteen_days(client):
    ada, film = setup(client)
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    db = client.app.state.db
    owner = ada["id"]
    hours = {"h1": 1, "h5": 5, "h23": 23, "d1a": 26, "d1b": 26.5, "d2": 50, "d2b": 52, "d2c": 57, "d14": 14 * 24 + 2, "d16": 16 * 24}
    with as_everyone():
        for name, age in hours.items():
            for project in (film, other):
                db.run("INSERT INTO board_versions (user_id, project_id, kind, rev, data, saved_at, kept_at) "
                       "VALUES (?, ?, 'canvas', 1, ?, ?, ?)", (owner, project, '{"name": "%s"}' % name,
                                                                 NOON - age * 3600, NOON - age * 3600))
        db.run("INSERT INTO board_versions (user_id, project_id, kind, rev, data, saved_at, kept_at) "
               "VALUES (?, ?, 'canvas-marks', 1, '{}', ?, ?)", (owner, film, NOON - 26.2 * 3600, NOON - 26.2 * 3600))
        with db.transaction():
            board_versions.tidy(db, owner, film, "canvas", NOON)

        def names(project, kind="canvas"):
            return sorted(r["name"] for r in db.all(
                "SELECT data->>'name' AS name FROM board_versions WHERE project_id = ? AND kind = ?", (project, kind)))
        # the last day: all; the day before: its newest only; 14 days ago: still one; 16 days ago: gone. Days are the
        # studio's (Asia/Kolkata): d2c (03:00 there, 21:30 UTC the day before) is d2's day and goes
        assert names(film) == sorted(["h1", "h5", "h23", "d1a", "d2", "d14"])
        assert len(names(other)) == len(hours)   # another project's history is its own
        assert db.one("SELECT count(*) AS n FROM board_versions WHERE project_id = ? AND kind = 'canvas-marks'", (film,))["n"] == 1


def test_a_restore_by_role_owner_manager_creator_but_never_a_viewer(client, monkeypatch):
    _, film = setup(client)
    clock = Clock(NOON)
    monkeypatch.setattr(board_versions, "clock", clock)
    item = items_of(client, film)[0]
    put(client, film, layout([item]), 0)
    clock.at += 1
    put(client, film, layout([item], count=7), 1)
    version = listed(client, film).json()["versions"][0]["id"]
    client.post("/api/projects/{}/members".format(film), json={"people": [
        {"email": BOB["email"], "role": "manager"}, {"email": CAT["email"], "role": "viewer"}]})
    as_(client, CAT)   # a viewer: neither the list nor a restore
    assert listed(client, film).status_code == 403
    assert client.post("/api/canvas/versions/%d/restore" % version, json={"project": film}).status_code == 403
    for who, role in ((BOB, "manager"), (BOB, "creator")):
        as_(client, {"email": "ada@example.com", "password": setup_password()})
        client.put("/api/projects/{}/members/{}".format(film, user_id(client, who["email"])), json={"role": role})
        as_(client, who)
        clock.at += 1
        done = client.post("/api/canvas/versions/%d/restore" % version, json={"project": film})
        assert done.status_code == 200, (role, done.text)
    as_(client, {"email": "ada@example.com", "password": setup_password()})   # the owner
    assert client.post("/api/canvas/versions/%d/restore" % version, json={"project": film}).status_code == 200
    assert client.post("/api/canvas/versions/999999/restore", json={"project": film}).status_code == 404
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]   # a version of another canvas: not here
    assert client.post("/api/canvas/versions/%d/restore" % version, json={"project": other}).status_code == 404


def setup_password():
    from test_api import ADMIN
    return ADMIN["password"]


def user_id(client, email):
    with as_everyone():
        return client.app.state.db.one("SELECT id FROM users WHERE email = ?", (email,))["id"]


def test_a_restore_never_brings_back_or_deletes_a_video_or_picture(client, monkeypatch):
    _, film = setup(client)
    clock = Clock(NOON)
    monkeypatch.setattr(board_versions, "clock", clock)
    first = items_of(client, film)[0]
    gone = picture(client, film, "gone")
    first_layout = layout([first, gone], ["job:77"])
    first_layout["picks"] = {"shot:1": {"key": gone, "count": 2}, "board:Outputs:1": {"key": first, "count": 2}}
    put(client, film, first_layout, 0)
    put(client, film, marks("before", free=[gone]), 0, "canvas-marks")
    clock.at += 700   # later: a new picture, moved shots, other words; one picture deleted
    later = picture(client, film, "later")
    today = layout([later], [first], count=5)
    today["rows"][0]["name"] = "Renamed"
    put(client, film, today, 1)
    put(client, film, marks("after", free=[later]), 1, "canvas-marks")
    assert client.delete("/api/library/%d" % gone).status_code == 200
    version = next(v for v in listed(client, film).json()["versions"] if v["kind"] == "canvas")
    clock.at += 5
    done = client.post("/api/canvas/versions/%d/restore" % version["id"], json={"project": film}).json()
    assert done == {"ok": True, "revs": {"canvas": 3}}   # the chosen board only
    board = client.get("/api/boards/canvas?project=%d" % film).json()
    # the old places and names; the deleted picture is not brought back, nor put on top; the picture made later is
    # not in the old copy (the page places it as anything new) and the shot numbers go on from today's
    assert board["rev"] == 3 and board["data"]["rows"] == [{"id": 1, "name": "Shot 1", "keys": [first]},
                                                          {"id": 2, "name": "Shot 2", "keys": ["job:77"]}]
    assert board["data"]["count"] == 5
    assert board["data"]["picks"] == {"board:Outputs:1": {"key": first, "count": 2}}
    # the other board is not touched: today's texts and places stay
    assert client.get("/api/boards/canvas-marks?project=%d" % film).json() == {"data": marks("after", free=[later]), "rev": 2}
    assert sorted(items_of(client, film)) == sorted([first, later])   # the library as it was: nothing deleted
    # the marks have their own versions, put back on their own
    old_marks = next(v for v in listed(client, film).json()["versions"] if v["kind"] == "canvas-marks")
    clock.at += 5
    done = client.post("/api/canvas/versions/%d/restore" % old_marks["id"], json={"project": film}).json()
    assert done == {"ok": True, "revs": {"canvas-marks": 3}}
    kept_marks = client.get("/api/boards/canvas-marks?project=%d" % film).json()
    assert kept_marks["data"]["items"]["t1"]["text"] == "before" and kept_marks["data"]["free"] == {}
    assert client.get("/api/boards/canvas?project=%d" % film).json()["rev"] == 3   # the layout stays as restored
    # today's copies were kept first: they can be put back in turn
    found = listed(client, film).json()["versions"]
    newest = [v for v in found if round(v["at"]) == round(NOON + 700)]
    assert sorted(v["kind"] for v in newest) == ["canvas", "canvas-marks"]
    again = next(v for v in newest if v["kind"] == "canvas")
    client.post("/api/canvas/versions/%d/restore" % again["id"], json={"project": film})
    assert client.get("/api/boards/canvas?project=%d" % film).json()["data"]["rows"][0]["name"] == "Renamed"


def test_a_canvas_nobody_edits_still_loses_what_is_too_old_when_listed(client, monkeypatch):
    ada, film = setup(client)
    monkeypatch.setattr(board_versions, "clock", Clock(NOON))
    db = client.app.state.db
    with as_everyone():
        for age in (2, 16 * 24):
            db.run("INSERT INTO board_versions (user_id, project_id, kind, rev, data, saved_at, kept_at) "
                   "VALUES (?, ?, 'canvas-marks', 1, '{}', ?, ?)", (ada["id"], film, NOON - age * 3600, NOON - age * 3600))
    found = listed(client, film).json()["versions"]
    assert [round(v["at"]) for v in found] == [round(NOON - 2 * 3600)]
    assert found[0]["by"] == ""   # who saved it is not known (the page says "Unknown")
    assert kept_count(client, film) == 1


def test_two_people_with_the_canvas_open_both_get_the_restored_one(client, monkeypatch):
    ada, film = setup(client)
    clock = Clock(NOON)
    monkeypatch.setattr(board_versions, "clock", clock)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    item = items_of(client, film)[0]
    put(client, film, layout([item]), 0)
    clock.at += 1
    put(client, film, layout([], [item], count=2), 1)
    version = listed(client, film).json()["versions"][0]["id"]
    told = []
    monkeypatch.setattr(client.app.state, "say", lambda user, words: told.append((user, words)))
    as_(client, BOB)
    clock.at += 1
    assert client.post("/api/canvas/versions/%d/restore" % version, json={"project": film}).json()["revs"] == {"canvas": 3}
    bob = user_id(client, BOB["email"])
    assert sorted(u for u, w in told if w.get("canvas_changed") == film and w["rev"] == 3) == sorted([ada["id"], bob])
    # Ada's page still had rev 2: its next save is refused, it loads the restored one and puts its change on top
    as_(client, {"email": "ada@example.com", "password": setup_password()})
    assert put(client, film, layout([], [item], count=9), 2).status_code == 409
    assert client.get("/api/boards/canvas?project=%d" % film).json() == {"data": layout([item], count=2), "rev": 3}
    clock.at += 601   # past the spacing from the copy kept at the restore
    assert put(client, film, layout([item], count=9), 3).json()["rev"] == 4
    who = [v["by"] for v in listed(client, film).json()["versions"]]
    assert "Bob" in who   # the restored copy Bob saved is kept in turn, under his name


def test_the_history_goes_when_the_project_is_deleted_for_good(client, monkeypatch):
    _, film = setup(client)
    clock = Clock(NOON)
    monkeypatch.setattr(board_versions, "clock", clock)
    item = items_of(client, film)[0]
    put(client, film, layout([item]), 0)
    put(client, film, layout([item], count=2), 1)
    assert kept_count(client, film) == 1
    assert client.delete("/api/projects/%d" % film).status_code == 200
    assert kept_count(client, film) == 1   # in the bin (Task 55A): a project put back keeps its history
    assert client.delete("/api/trash/projects/%d" % film).status_code == 200
    assert kept_count(client, film) == 0   # deleted for good: its history with it
