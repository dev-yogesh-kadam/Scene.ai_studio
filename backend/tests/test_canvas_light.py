"""Task 46B: the canvas loads light. GET /api/library?all=1&project=...&view=canvas gives every item the full list gives,
with only what places it on the canvas (no prompt, chosen in the database); the same people see the same items; the
whole item comes on demand (GET /api/library/{id}); a poster asked for with its version (?v=) is kept by the browser."""

import json
import time



from scene import media
from scene.db import as_everyone
from orgs_help import user_id
from test_api import ADMIN, register
from test_sharing import BOB, CAT, as_, setup

PROMPT = "a secret prompt about a red kite"
DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}

SETTINGS = [
    {"prompt": PROMPT, "values": {"text": PROMPT}, "shot_number": 3, "board": "Characters", "parent": 7,
     "refs": {"a": {"name": "ref", "asset_id": 4}}, "options": {"size": "big"}, "model_name": "Seedance"},
    {"prompt": PROMPT, "clips": [{"id": 11, "start": 0, "end": 2, "fade": 0.5, "note": PROMPT}, 12, PROMPT, {"item": 13}],
     "parent": None},
    {"prompt": PROMPT, "clips": 3, "inputs": [{"name": PROMPT, "item": 21}, {"name": "b", "item": 22}], "board": "Final video"},
    {"values": {"text": PROMPT}, "parent": "job:abc", "shot_number": "4", "board": {"name": PROMPT}},
    {},
]
CONTEXT = [
    {"width": 1280, "height": 720, "duration": 5.0, "audio": True, "seed": 42, "resolution": "720p", "notes": [PROMPT]},
    {"width": 1080, "height": 1920, "seed": None},
    {"duration": 12.5, "audio": False, "orientation": PROMPT},
    {"width": "1280", "seed": "x"},
    {},
]


def fill(client, owner_id, project):
    """Items made straight in the table, one of each settings shape, in `project`. Returns their ids, newest first."""
    db = client.app.state.db
    now = time.time()
    with as_everyone():
        ids = [db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, created, "
                      "project_id, size, rating) VALUES (?, 'image/x', 'image', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (owner_id, "Frame {}".format(n), "f{}.png".format(n), PROMPT, json.dumps(s), json.dumps(c), now + n,
                       project, 1000 + n, (n % 3) - 1))
               for n, (s, c) in enumerate(zip(SETTINGS, CONTEXT))]
    return ids[::-1]


def light(client, project):
    return client.get("/api/library?all=1&project={}&view=canvas".format(project))


def full(client, project):
    return client.get("/api/library?all=1&project={}".format(project))


def test_the_light_list_has_every_item_and_only_what_places_it(client):
    ada, film = setup(client)
    fill(client, ada["id"], film)
    whole, thin = full(client, film), light(client, film)
    assert whole.status_code == thin.status_code == 200
    assert [i["id"] for i in thin.json()["items"]] == [i["id"] for i in whole.json()["items"]]   # same ids, same order
    text = thin.text
    assert PROMPT not in text and "secret" not in text and "Seedance" not in text and "summary" not in text
    assert set(thin.json()) == {"items"}
    by_name = {i["name"]: i for i in thin.json()["items"]}
    for item in thin.json()["items"]:
        assert set(item) <= {"id", "name", "kind", "workflow", "filename", "job_id", "project_id", "created", "rating", "size",
                             "mine", "made_by", "light", "settings", "context", "approval", "approval_note", "approval_at",
                             "has_preview"}   # Task 48: whether the clip has its small preview (true or false only)
        assert item["has_preview"] is False
        assert item["light"] is True and item["mine"] is True and "made_by" not in item and item["project_id"] == film
    assert by_name["Frame 0"]["settings"] == {"shot_number": 3, "board": "Characters", "parent": 7}
    assert by_name["Frame 0"]["context"] == {"width": 1280, "height": 720, "duration": 5.0, "audio": True, "seed": 42}
    assert by_name["Frame 0"]["size"] == 1000 and by_name["Frame 0"]["rating"] == -1
    # clips and inputs as ids, in order (a number, {id}, {item}); a chain count stays a number
    assert by_name["Frame 1"]["settings"] == {"clips": [{"id": 11}, 12, {"item": 13}]}
    assert by_name["Frame 1"]["context"] == {"width": 1080, "height": 1920}
    assert by_name["Frame 2"]["settings"] == {"clips": 3, "inputs": [{"item": 21}, {"item": 22}], "board": "Final video"}
    assert by_name["Frame 3"]["settings"] == {"parent": "job:abc"}   # a shot number in words and a board object: not kept
    assert by_name["Frame 3"]["context"] == {}
    assert by_name["Frame 4"]["settings"] == {} and by_name["Frame 4"]["context"] == {}
    # the same places as the full list gives: what the canvas reads of each item agrees
    for item in whole.json()["items"]:
        mine = {i["id"]: i for i in thin.json()["items"]}[item["id"]]
        for key in ("name", "kind", "workflow", "filename", "job_id", "project_id", "created", "rating", "approval",
                    "approval_note", "approval_at"):
            assert mine[key] == item[key]


def test_without_view_canvas_the_list_is_as_before(client):
    ada, film = setup(client)
    fill(client, ada["id"], film)
    items = full(client, film).json()["items"]
    assert all("light" not in i and "summary" in i for i in items)
    assert any(i["settings"].get("prompt") == PROMPT for i in items)
    other = client.get("/api/library?all=1&project={}&view=other".format(film)).json()["items"]
    assert other == items


def _same(client, film, who):
    """What `who` gets of the light list and the full list: the same answer, the same ids, never a prompt."""
    as_(client, who)
    whole, thin = full(client, film), light(client, film)
    assert thin.status_code == whole.status_code, who["name"]
    if whole.status_code == 200:
        assert [i["id"] for i in thin.json()["items"]] == [i["id"] for i in whole.json()["items"]], who["name"]
        assert PROMPT not in thin.text
    return whole, thin


def test_the_same_people_see_the_same_items(client):
    ada, film = setup(client)
    fill(client, ada["id"], film)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    whole, thin = _same(client, film, BOB)   # a viewer: every item, none of them his
    assert whole.status_code == 200 and len(thin.json()["items"]) == 6   # the upload of setup and five
    assert all(i["mine"] is False and i["made_by"] == ada["name"] for i in thin.json()["items"])
    whole, _ = _same(client, film, CAT)   # a Creator of the organization (role 'member') not added: what she gets today
    assert whole.status_code in (403, 404) or not whole.json()["items"]
    _same(client, film, ADMIN)   # the owner


def test_someone_from_outside_gets_what_they_get_today(client):
    ada, film = setup(client, members=False)   # Cat is not in Ada's organization
    fill(client, ada["id"], film)
    whole, _ = _same(client, film, CAT)
    assert whole.status_code in (403, 404)
    with as_everyone():   # one of Cat's own, in no project: her all-work list, light, is hers alone, as the full one
        client.app.state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
                                "VALUES (?, 'image/x', 'image', 'Cat 1', 'c.png', '{\"prompt\": \"p\"}', '{}', ?)",
                                (user_id(client, CAT["email"]), time.time()))
    mine_full = client.get("/api/library?all=1").json()["items"]
    mine_light = client.get("/api/library?all=1&view=canvas").json()["items"]
    assert [i["name"] for i in mine_light] == [i["name"] for i in mine_full] == ["Cat 1"]


def test_all_work_and_a_creator_not_added_keep_their_own_list(client):
    """Without a project (all work) the light list is the user's own, as the full one; a Creator of the organization who
    was not added to the project gets what they get today."""
    ada, film = setup(client)
    fill(client, ada["id"], film)
    as_(client, CAT)   # role 'member' in the organization, shown as Creator
    whole, thin = full(client, film), light(client, film)
    assert thin.status_code == whole.status_code
    if whole.status_code == 200:
        assert [i["id"] for i in thin.json()["items"]] == [i["id"] for i in whole.json()["items"]]
    mine_full = client.get("/api/library?all=1").json()["items"]
    mine_light = client.get("/api/library?all=1&view=canvas").json()["items"]
    assert [i["id"] for i in mine_light] == [i["id"] for i in mine_full]


def test_the_whole_item_on_demand_has_what_the_light_one_leaves_out(client):
    ada, film = setup(client)
    first = fill(client, ada["id"], film)[-1]   # "Frame 0", the oldest
    one = client.get("/api/library/{}".format(first)).json()
    assert one["settings"]["prompt"] == PROMPT and one["summary"] == PROMPT and "light" not in one
    assert one["context"]["resolution"] == "720p"
    as_(client, CAT)   # a Creator not added to the project: the one item is not theirs, as before
    assert client.get("/api/library/{}".format(first)).status_code == 404


def _poster(client, monkeypatch, tmp_path):
    me = register(client)
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "kite.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    made = tmp_path / "kite.png.jpg"
    made.write_bytes(b"\xff\xd8" + b"1" * 64)

    async def poster(path):
        return made
    monkeypatch.setattr(media, "poster", poster)
    return client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, size) "
        "VALUES (?, 'upload/file', 'image', 'kite', 'kite.png', '{}', '{}', 1, 40)", (me["id"],))


def test_a_versioned_poster_is_kept_and_one_without_version_is_asked_about(client, monkeypatch, tmp_path):
    item = _poster(client, monkeypatch, tmp_path)
    kept = client.get("/api/library/%d/poster?v=40-1" % item)
    assert kept.status_code == 200 and kept.headers["cache-control"] == "private, max-age=2592000, immutable"
    again = client.get("/api/library/%d/poster?v=40-1" % item, headers={"If-None-Match": kept.headers["etag"]})
    assert again.status_code == 304 and again.headers["cache-control"] == "private, max-age=2592000, immutable"
    plain = client.get("/api/library/%d/poster" % item)
    assert plain.status_code == 200 and plain.headers["cache-control"] == "private, no-cache"
    assert client.get("/api/library/%d/poster?v=" % item).headers["cache-control"] == "private, no-cache"


def test_a_versioned_poster_still_checks_who_asks(client, monkeypatch, tmp_path):
    item = _poster(client, monkeypatch, tmp_path)
    client.post("/api/auth/logout")
    register(client, **DAN)
    assert client.get("/api/library/%d/poster?v=40-1" % item).status_code == 404
    client.post("/api/auth/logout")
    assert client.get("/api/library/%d/poster?v=40-1" % item).status_code in (401, 403)


def test_a_public_links_poster_keeps_its_own_rules():
    """The /v link's poster (watch.py) and the console's and NeuralCore's never pass `kept`: their caching is as before."""
    import inspect
    from scene.api import admin, kit, watch
    for module in (watch, admin, kit):
        source = inspect.getsource(module)
        assert "poster_response(" in source and "kept=" not in source


def test_only_numbers_and_keys_pass_as_parents_and_clips_never_free_text(client):
    """A parent or a clip given as text reaches every viewer of the canvas: only a library id (a number) or a key
    ("job:...", letters, digits, - and _, at most 64) passes; words, spaces and long text never do."""
    ada, film = setup(client)
    long_key = "job:" + "a" * 70
    shapes = [
        {"parent": "the secret plan"},
        {"parent": "job:a1-b_2"},
        {"parent": long_key},
        {"parent": "kite"},
        {"clips": [{"id": "job:x-1"}, {"id": "a secret clip"}, {"item": "x" * 80}, {"id": 5}],
         "inputs": [{"item": "no way; drop table"}, {"item": 9}]},
    ]
    with as_everyone():
        for n, s in enumerate(shapes):
            client.app.state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, "
                                    "project_id) VALUES (?, 'edit/x', 'video', ?, ?, ?, '{}', ?, ?)",
                                    (ada["id"], "K{}".format(n), "k{}.mp4".format(n), json.dumps(s), time.time() + n, film))
    items = {i["name"]: i["settings"] for i in light(client, film).json()["items"]}
    assert items["K0"] == {} and items["K2"] == {}
    assert items["K1"] == {"parent": "job:a1-b_2"} and items["K3"] == {"parent": "kite"}
    assert items["K4"] == {"clips": [{"id": "job:x-1"}, {}, {}, {"id": 5}], "inputs": [{}, {"item": 9}]}
    assert "secret" not in light(client, film).text and "drop" not in light(client, film).text


def test_items_made_at_the_same_moment_keep_one_order_in_both_lists(client):
    ada, film = setup(client)
    now = time.time()
    with as_everyone():
        for n in range(6):
            client.app.state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, "
                                    "project_id) VALUES (?, 'image/x', 'image', ?, ?, '{}', '{}', ?, ?)",
                                    (ada["id"], "Same {}".format(n), "s{}.png".format(n), now + 1000, film))
    ids = [i["id"] for i in light(client, film).json()["items"]]
    assert ids == [i["id"] for i in full(client, film).json()["items"]]
    same = [i for i in ids[:6]]
    assert same == sorted(same, reverse=True)   # newest first, then the higher id first


def test_the_light_list_keeps_what_shot_approval_reads(client):
    """Task 57 on the light canvas: arrange.ts puts the approved take on top of its stack by approval and approval_at,
    Frame.tsx marks the state and shows the note of Changes requested; the light list gives them as the full list does."""
    ada, film = setup(client)
    ids = fill(client, ada["id"], film)
    db = client.app.state.db
    with as_everyone():
        db.run("UPDATE generations SET approval = 'approved', approval_at = to_timestamp(?) WHERE id = ?", (1700000000.5, ids[0]))
        db.run("UPDATE generations SET approval = 'changes', approval_note = 'warmer light' WHERE id = ?", (ids[1],))
    thin = {i["id"]: i for i in light(client, film).json()["items"]}
    whole = {i["id"]: i for i in full(client, film).json()["items"]}
    assert thin[ids[0]]["approval"] == "approved" and thin[ids[0]]["approval_at"] == 1700000000.5
    assert thin[ids[1]]["approval"] == "changes" and thin[ids[1]]["approval_note"] == "warmer light"
    assert thin[ids[2]]["approval"] == "draft" and thin[ids[2]]["approval_note"] == "" and thin[ids[2]]["approval_at"] is None
    for item_id, item in whole.items():
        for key in ("approval", "approval_note", "approval_at"):
            assert thin[item_id][key] == item[key], (item_id, key)
