"""The frames moved freely on a canvas (board kind "canvas-marks", Task 12 Part 2): kept beside the layout with a
version of its own, saved like the canvas (409 on an older copy, a live message of its own, creators and above only),
and checked before it is kept: a wrong shape is refused, a place that doesn't fit is dropped, and so is the place of
anything that is not in the project."""

from orgs_help import delete_for_good  # Task 55: a deleted project goes to Recently deleted first
from test_api import ADMIN
from test_sharing import BOB, CAT, PNG, as_, setup, upload


def put(client, project, data, rev=None, kind="canvas-marks"):
    body = {"project": project, "data": data}
    if rev is not None:
        body["rev"] = rev
    return client.put("/api/boards/" + kind, json=body)


def get(client, project, kind="canvas-marks"):
    return client.get("/api/boards/%s?project=%d" % (kind, project))


def items_of(client, project):
    return [i["id"] for i in client.get("/api/library?project=%d" % project).json()["items"]]


def file_entry(client, project, name="Ada"):
    return client.post("/api/kit", files={"file": (name.lower() + ".png", PNG + name.encode(), "image/png")},
                       data={"name": name, "type": "character", "project_id": str(project)}).json()["id"]


def film_with_marks(client):
    _, film = setup(client)
    item = items_of(client, film)[0]
    marks = {"free": {str(item): {"x": 40, "y": -80.5, "z": 1, "at": 1766650000.5, "after": item}}, "items": {}}
    return film, item, marks


def test_free_places_are_kept_for_everyone_in_the_project_with_their_own_rev(client):
    film, item, marks = film_with_marks(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    assert get(client, film).json() == {"data": {}, "rev": 0}   # an old canvas: no marks yet
    assert put(client, film, marks, 0).json() == {"ok": True, "rev": 1}
    assert get(client, film).json() == {"data": marks, "rev": 1}
    # the layout's version is not the marks' version
    assert get(client, film, "canvas").json() == {"data": {}, "rev": 0}
    as_(client, BOB)   # another member sees the same places, and may move them
    assert get(client, film).json() == {"data": marks, "rev": 1}
    moved = {"free": {str(item): {"x": 48, "y": 0, "z": 2, "at": 1766650001}}, "items": {}}
    stale = put(client, film, moved, 0)
    assert stale.status_code == 409 and stale.json()["rev"] == 1
    assert get(client, film).json()["data"] == marks   # nothing changed
    assert put(client, film, moved, 1).json() == {"ok": True, "rev": 2}
    assert get(client, film).json() == {"data": moved, "rev": 2}


def test_a_viewer_sees_them_but_cant_save_and_someone_outside_cant_touch_them(client):
    film, _, marks = film_with_marks(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    put(client, film, marks, 0)
    as_(client, BOB)
    assert get(client, film).json() == {"data": marks, "rev": 1}
    assert put(client, film, {"free": {}}, 1).status_code == 403
    assert put(client, film, {"free": {}}).status_code == 403   # without a rev too
    assert put(client, film, [1, 2], 1).status_code == 403      # the right is checked before the shape
    as_(client, CAT)
    assert get(client, film).status_code == 404
    assert put(client, film, marks, 1).status_code == 404
    assert put(client, film, "nonsense", 1).status_code == 404
    as_(client, ADMIN)
    assert get(client, film).json() == {"data": marks, "rev": 1}


def test_a_save_tells_the_project_under_a_name_of_its_own(client, monkeypatch):
    film, _, marks = film_with_marks(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    told = []
    monkeypatch.setattr(client.app.state, "say", lambda user, words: told.append(words))
    put(client, film, marks, 0)
    # a page from before free frames reads only canvas_changed: the marks never look like a new layout to it
    assert told and all(w == {"canvas_marks_changed": film, "rev": 1} for w in told)
    told.clear()
    put(client, film, {"rows": [], "count": 0, "picks": {}}, 0, kind="canvas")
    assert told and all(w == {"canvas_changed": film, "rev": 1} for w in told)
    told.clear()
    put(client, film, marks, 0)   # an older copy: refused, no one told
    assert told == []


def test_a_wrong_shape_is_refused_and_a_place_that_does_not_fit_is_dropped(client):
    film, item, _ = film_with_marks(client)
    ada = file_entry(client, film)
    good = {"x": 1, "y": 2, "z": 0, "at": 0}
    stack = "stack:board:Characters:" + "a" * 900
    sent = {"free": {
        str(item): dict(good, colour="red"),                    # an unknown field: dropped, the place kept
        "kit:%d" % ada: {"x": 0, "y": 0},                       # z and at default to 0
        stack: {"x": -5, "y": 9, "z": 4, "at": 1},
        "seven": good,                                          # not a key of the canvas
        "job:4": good,                                          # work in progress is never moved freely
        "kit:x": good,
        str(item) + "0000": good,                               # an item that is not in the project
        "kit:%d" % (ada + 1000): good,                          # a file that is not in it
    }, "items": {"t1": {"type": "text", "text": "<script>"}}, "secret": "x"}
    assert put(client, film, sent, 0).json() == {"ok": True, "rev": 1}
    assert get(client, film).json()["data"] == {"free": {
        str(item): good,
        "kit:%d" % ada: {"x": 0, "y": 0, "z": 0, "at": 0},
        stack: {"x": -5, "y": 9, "z": 4, "at": 1},
    }, "items": {}}
    for spot in ([1, 2], {"x": "1", "y": 2}, {"x": True, "y": 2}, {"x": 1}, {"x": 1e12, "y": 2},
                 {"x": 1, "y": 2, "z": -1}, {"x": 1, "y": 2, "after": 1.5}):
        body = {"free": {str(item): spot, "kit:%d" % ada: good}}
        assert put(client, film, body, get(client, film).json()["rev"]).status_code == 200, spot
        assert get(client, film).json()["data"]["free"] == {"kit:%d" % ada: good}, spot   # only the bad one dropped
    for wrong in ([1, 2], {"free": []}, {"free": "x"}):
        assert put(client, film, wrong, get(client, film).json()["rev"]).status_code == 400, wrong


def test_too_many_is_refused_and_what_is_kept_stays(client):
    film, _, marks = film_with_marks(client)
    put(client, film, marks, 0)
    many = {"free": {"stack:s%d" % i: {"x": i, "y": 0} for i in range(1, 2002)}}
    refused = put(client, film, many, 1)
    assert refused.status_code == 413 and "2,000" in refused.json()["detail"]
    assert get(client, film).json() == {"data": marks, "rev": 1}
    enough = {"free": {"stack:s%d" % i: {"x": i, "y": 0, "z": 0, "at": 0} for i in range(1, 2001)}, "items": {}}
    assert put(client, film, enough, 1).json() == {"ok": True, "rev": 2}


def test_a_deleted_item_loses_its_place_at_the_next_save(client):
    film, item, marks = film_with_marks(client)
    assert upload(client, film).status_code == 200
    other = [i for i in items_of(client, film) if i != item][0]
    both = {"free": {str(item): marks["free"][str(item)], str(other): {"x": 0, "y": 0, "z": 2, "at": 1}}, "items": {}}
    put(client, film, both, 0)
    assert client.delete("/api/library/%d" % other).status_code == 200   # deleted while no canvas was open
    put(client, film, both, 1)   # a page that still had it saves
    assert list(get(client, film).json()["data"]["free"]) == [str(item)]


def test_project_delete_takes_the_marks_and_a_copy_starts_without_them(client):
    film, _, marks = film_with_marks(client)
    put(client, film, marks, 0)
    copy = client.post("/api/projects/%d/duplicate" % film).json()["id"]
    assert get(client, copy).json() == {"data": {}, "rev": 0}
    from scene.db import as_everyone
    assert delete_for_good(client, film).status_code == 200
    with as_everyone():
        left = client.app.state.db.all("SELECT kind FROM boards WHERE project_id = ?", (film,))
    assert left == []


TEXT = {"type": "text", "x": 10, "y": -20.5, "w": 0, "text": "नमस्ते ₹500 <script>alert(1)</script>", "size": 40,
        "font": "devanagari", "color": "#ffffff", "z": 1, "at": 1}
STROKE = {"type": "stroke", "points": [0, 0, 10.5, 4, 20, 8], "color": "#ff453a", "width": 10, "z": 2, "at": 2}


def test_texts_and_strokes_are_kept_as_they_were_written(client):
    film, _, _ = film_with_marks(client)
    styled = dict(TEXT, w=320, bold=True, italic=True, underline=True, align="center", font="poppins")
    sent = {"free": {}, "items": {"t1": dict(TEXT, html="<b>x</b>"), "t2": styled, "s1": STROKE}}
    assert put(client, film, sent, 0).json() == {"ok": True, "rev": 1}
    assert get(client, film).json()["data"] == {"free": {}, "items": {"t1": TEXT, "t2": styled, "s1": STROKE}}


def test_a_text_or_stroke_that_does_not_fit_is_dropped(client):
    film, _, _ = film_with_marks(client)
    wrong = {
        "bad id!": TEXT,
        "a": dict(TEXT, size=7), "b": dict(TEXT, size=501), "c": dict(TEXT, font="Comic Sans"),
        "d": dict(TEXT, color="red"), "e": dict(TEXT, color="#FFFFFF"), "f": dict(TEXT, text="a" * 5001),
        "g": dict(TEXT, x="1"), "h": dict(TEXT, text=7), "i": dict(STROKE, points=[0, 0, 1]),
        "j": dict(STROKE, points=[0, "x"]), "k": dict(STROKE, width=0), "l": dict(STROKE, points=[0, 0] * 2001),
        "m": {"type": "sticker", "z": 0, "at": 0, "color": "#000000"}, "n": [1],
    }
    right = {"edge8": dict(TEXT, size=8), "edge500": dict(TEXT, size=500), "long": dict(TEXT, text="a" * 5000)}
    assert put(client, film, {"items": {**wrong, **right}}, 0).status_code == 200
    assert get(client, film).json()["data"]["items"] == right
    assert put(client, film, {"items": [1]}, 1).status_code == 400


def test_places_texts_and_strokes_together_at_most_two_thousand(client):
    film, item, marks = film_with_marks(client)
    items = {"s%d" % i: STROKE for i in range(2000)}
    refused = put(client, film, {"free": marks["free"], "items": items}, 0)
    assert refused.status_code == 413
    items.pop("s0")
    assert put(client, film, {"free": marks["free"], "items": items}, 0).json()["rev"] == 1


def test_a_viewer_cant_write_or_draw(client):
    film, _, _ = film_with_marks(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    put(client, film, {"items": {"t1": TEXT}}, 0)
    as_(client, BOB)
    assert get(client, film).json()["data"]["items"] == {"t1": TEXT}
    assert put(client, film, {"items": {"t1": TEXT, "s1": STROKE}}, 1).status_code == 403


def test_the_size_is_counted_as_the_page_counts_it_utf8_bytes_of_compact_json(client):
    film, _, _ = film_with_marks(client)
    hindi = "नमस्ते" * 833   # 4,998 letters of 3 bytes each: about 15 KB a text, 30 KB escaped as \u0928
    text = lambda: dict(TEXT, text=hindi)   # noqa: E731
    near = {"items": {"t%d" % i: text() for i in range(130)}}   # about 1.95 MB as UTF-8 (3.9 MB escaped)
    import json
    size = len(json.dumps(near, separators=(",", ":"), ensure_ascii=False).encode())
    assert 1_900_000 < size < 2_000_000
    assert put(client, film, near, 0).json() == {"ok": True, "rev": 1}
    over = {"items": {"t%d" % i: text() for i in range(136)}}   # past 2 MB
    refused = put(client, film, over, 1)
    assert refused.status_code == 413
    kept = get(client, film).json()
    assert kept["rev"] == 1 and len(kept["data"]["items"]) == 130   # what was kept stays
