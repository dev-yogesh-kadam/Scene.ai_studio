"""Shared video links (migration 0038): the /v/<public id> page's data, poster and file for the people who may watch
(watch.py, api/watch.py), an old /api/m link opened as a page, the public link (/s/<token>) and its choices, the
download switch, and asking to watch one video (access.py)."""

import json
import time

import psycopg

from scene import schema
from scene.db import as_everyone
from test_access import register_dan
from test_api import ADMIN
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, as_, setup

VIDEO = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 8   # not a real video: the routes only send its bytes
DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}   # made straight in the database


def item(client, owner, project_id, name, workflow="video/minimax_h3", kind="video", data=VIDEO, **settings):
    """A finished item put straight in the table, with its file. Returns its id."""
    db = client.app.state.db
    filename = "{}.mp4".format(name.replace(" ", "_").lower())
    folder = client.app.state.outputs.folder(owner)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_bytes(data)
    settings = {"prompt": "a fox in snow, " + name, "workflow_title": "MiniMax H3", **settings}
    with as_everyone():
        return db.run(
            "INSERT INTO generations (user_id, job_id, project_id, workflow, kind, name, filename, summary, settings, context, "
            "seconds, size, created) VALUES (?, NULL, ?, ?, ?, ?, ?, '', ?, ?, 5, ?, ?)",
            (owner, project_id, workflow, kind, name, filename, json.dumps(settings),
             json.dumps({"width": 720, "height": 1280, "duration": 6}), len(data), time.time()))


def public_id(client, item_id):
    from scene import core
    return core.public_ids(client.app.state.db, "generations", [item_id])[item_id]


def user_id(client, who):
    with as_everyone():
        return client.app.state.db.one("SELECT id FROM users WHERE email = ?", (who["email"],))["id"]


def film_with_videos(client):
    """Ada owns "Film" (Bob is a viewer in it) with two videos; Cat and Dan have accounts and are in nothing. Ada is
    signed in. Returns (ada's id, the project's id, the first video's id, the second's)."""
    ada, film = setup(client)
    register_dan(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    one = item(client, ada["id"], film, "Fox run")
    two = item(client, ada["id"], film, "Owl flight")
    return ada["id"], film, one, two


def ask_to_watch(client, pid, note=""):
    return client.post("/api/access-requests", json={"item": pid, "note": note})


def approve(client, film, to="item"):
    found = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"]
    request = found[0]
    return client.post("/api/projects/{}/access-requests/{}".format(film, request["id"]),
                       json={"decision": "approve", "to": to})


# ---------------------------------------------------------------- who may watch, and the same answer for the rest


def test_wrong_deleted_and_private_items_get_the_same_answer_on_data_poster_and_file(client):
    ada, film, one, _ = film_with_videos(client)
    gone = item(client, ada, film, "Deleted one")
    gone_id = public_id(client, gone)
    private = public_id(client, one)
    assert client.delete("/api/library/{}".format(gone)).json() == {"ok": True}
    as_(client, CAT)   # in nothing
    for tail in ("", "/poster", "/file", "/file?download=1"):
        answers = [client.get("/api/v/{}{}".format(ref, tail)) for ref in ("000000000000", gone_id, private, "not-an-id")]
        assert {a.status_code for a in answers} == {404}, tail
        assert len({a.content for a in answers}) == 1, tail
        assert b"Fox" not in answers[2].content
    client.post("/api/auth/logout")
    assert client.get("/api/v/" + private).status_code == 401   # signed out: the page asks to sign in first


def test_what_each_person_is_told_and_the_prompt_and_project_reach_only_the_project(client):
    ada, film, one, _ = film_with_videos(client)
    pid = public_id(client, one)
    mine = client.get("/api/v/" + pid)
    assert mine.status_code == 200 and "no-store" in mine.headers["cache-control"]
    mine = mine.json()
    assert mine["insider"] and mine["prompt"] == "a fox in snow, Fox run" and mine["models"] == ["MiniMax H3"]
    assert mine["project"]["name"] == "Film" and mine["shared_by"] == "Ada" and mine["download"]
    as_(client, BOB)   # a viewer in the project sees it all too
    seen = client.get("/api/v/" + pid).json()
    assert seen["insider"] and seen["prompt"] and seen["project"]["name"] == "Film"
    # Dan is given this one video: the short details, nothing of the project
    as_(client, DAN)
    assert ask_to_watch(client, pid).json() == {"sent": True}
    as_(client, ADMIN)
    assert approve(client, film).status_code == 200
    as_(client, DAN)
    answer = client.get("/api/v/" + pid)
    told = answer.json()
    assert answer.status_code == 200 and told["name"] == "Fox run" and told["shared_by"] == "Ada" and not told["insider"]
    for secret in ("prompt", "models", "project", "module", "item_id", "role"):
        assert secret not in told, secret
    assert b"a fox in snow" not in answer.content and b"Film" not in answer.content
    assert b"ada@example.com" not in answer.content   # a name, never an email


def test_the_file_answers_ranges_with_206_for_seeking(client):
    _, _, one, _ = film_with_videos(client)
    pid = public_id(client, one)
    part = client.get("/api/v/{}/file".format(pid), headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == VIDEO[:10]
    assert part.headers["content-range"] == "bytes 0-9/{}".format(len(VIDEO))
    whole = client.get("/api/v/{}/file".format(pid))
    assert whole.status_code == 200 and whole.content == VIDEO and whole.headers["accept-ranges"] == "bytes"
    assert "attachment" in client.get("/api/v/{}/file?download=1".format(pid)).headers["content-disposition"]


def test_a_missing_file_is_said_as_such_to_someone_who_may_watch(client):
    ada, film, one, _ = film_with_videos(client)
    with as_everyone():
        name = client.app.state.db.one("SELECT filename FROM generations WHERE id = ?", (one,))["filename"]
    (client.app.state.outputs.folder(ada) / name).unlink()
    answer = client.get("/api/v/{}/file".format(public_id(client, one)))
    assert answer.status_code == 404 and "missing" in answer.json()["detail"]


# ---------------------------------------------------------------- the old link


def test_an_old_link_opened_as_a_page_goes_to_the_video_page_and_a_video_request_gets_the_file(client):
    _, _, one, _ = film_with_videos(client)
    pid = public_id(client, one)
    page = {"Sec-Fetch-Dest": "document"}
    moved = client.get("/api/m/" + pid, headers=page, follow_redirects=False)
    assert moved.status_code == 302 and moved.headers["location"] == "/v/" + pid
    assert moved.headers["cache-control"] == "no-store" and "Sec-Fetch-Dest" in moved.headers["vary"]
    assert client.get("/api/m/{}.mp4".format(pid), headers=page, follow_redirects=False).headers["location"] == "/v/" + pid
    made_up = client.get("/api/m/abcdefabcdef", headers=page, follow_redirects=False)
    assert made_up.status_code == 302 and made_up.headers["location"] == "/v/abcdefabcdef"   # it says nothing
    as_video = client.get("/api/m/" + pid, headers={"Sec-Fetch-Dest": "video"})
    assert as_video.status_code == 200 and as_video.content == VIDEO and "Sec-Fetch-Dest" in as_video.headers["vary"]
    download = client.get("/api/m/{}?download=1".format(pid), headers=page, follow_redirects=False)
    assert download.status_code == 200 and "attachment" in download.headers["content-disposition"]
    client.post("/api/auth/logout")   # signed out: the page too, before any sign-in
    assert client.get("/api/m/" + pid, headers=page, follow_redirects=False).headers["location"] == "/v/" + pid
    assert client.get("/api/m/" + pid).status_code == 401   # the file itself still asks
    assert client.get("/v/" + pid).status_code in (200, 503)   # the studio's page (503 when the web app is not built)


# ---------------------------------------------------------------- public links


def make_public(client, item_id, **choices):
    answer = client.post("/api/library/{}/share".format(item_id), json=choices)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_public_link_opens_without_an_account_until_it_ends_is_turned_off_or_replaced(client):
    ada, film, one, _ = film_with_videos(client)
    first = make_public(client, one)
    assert first["path"].startswith("/s/") and first["public"]["days"] == 30
    client.cookies.clear()
    page = client.get(first["path"])
    assert page.status_code == 200 and "<video" in page.text
    assert client.get(first["path"] + "/file").status_code == 200
    # New link ends the old one
    client.post("/api/auth/login", json=ADMIN)
    second = make_public(client, one)
    client.cookies.clear()
    assert client.get(first["path"]).status_code == 404 and client.get(second["path"]).status_code == 200
    assert "doesn't work any more" in client.get(first["path"]).text
    # ended: its time ran out
    with as_everyone():
        client.app.state.db.run("UPDATE shares SET expires = ?", (time.time() - 1,))
    assert client.get(second["path"]).status_code == 404 and client.get(second["path"] + "/file").status_code == 404
    # turned off: every link of the video, whoever made it (Bob, made creator, made one; Ada turns them all off)
    client.post("/api/auth/login", json=ADMIN)
    client.put("/api/projects/{}/members/{}".format(film, user_id(client, BOB)), json={"role": "creator"})
    third = make_public(client, one)
    as_(client, BOB)
    fourth = make_public(client, one)   # ends Ada's
    as_(client, ADMIN)
    assert client.delete("/api/library/{}/share".format(one)).json() == {"ok": True}
    client.cookies.clear()
    assert client.get(third["path"]).status_code == 404 and client.get(fourth["path"]).status_code == 404
    with as_everyone():
        actions = [r["action"] for r in client.app.state.db.all("SELECT action FROM audit_log ORDER BY id")]
    assert "Turned off the public links" in actions and actions.count("Shared a link") == 4


def test_only_a_creator_or_above_makes_changes_or_stops_a_public_link(client):
    _, film, one, _ = film_with_videos(client)
    make_public(client, one)
    as_(client, BOB)   # a viewer
    info = client.get("/api/library/{}/share".format(one)).json()
    assert info["watch"].startswith("/v/") and not info["may_change"]
    assert "public" not in info and "allow_download" not in info   # the controls are not even described to a viewer
    assert client.post("/api/library/{}/share".format(one)).status_code == 403
    assert client.put("/api/library/{}/share".format(one), json={"show_prompt": True}).status_code == 403
    assert client.put("/api/library/{}/share".format(one), json={"days": 7}).status_code == 403
    assert client.put("/api/library/{}/share".format(one), json={"allow_download": False}).status_code == 403
    assert client.delete("/api/library/{}/share".format(one)).status_code == 403
    as_(client, CAT)   # outside: no such item
    assert client.get("/api/library/{}/share".format(one)).status_code == 404


def test_the_public_page_sends_no_referrer_is_never_kept_or_indexed_and_names_nothing_in_its_title(client):
    _, _, one, _ = film_with_videos(client)
    link = make_public(client, one)["path"]
    client.cookies.clear()
    page = client.get(link)
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in page.headers["cache-control"]
    assert "noindex" in page.headers["x-robots-tag"] and '<meta name="robots" content="noindex, nofollow">' in page.text
    assert "<title>Shared video · Scene.ai</title>" in page.text and "Fox run" not in page.text.split("</head>")[0]
    assert "autoplay" not in page.text and "<script src=\"/s/player.js\"" in page.text
    assert "<style" not in page.text and " style=" not in page.text and "<script>" not in page.text
    assert page.headers["content-security-policy"].startswith("default-src 'self'; script-src 'self'; style-src 'self'")
    assert '/img/logo.svg' in page.text and "data-share" in page.text
    file = client.get(link + "/file")
    assert file.headers["referrer-policy"] == "no-referrer" and "no-store" in file.headers["cache-control"]
    assert "noindex" in file.headers["x-robots-tag"]
    ended = client.get("/s/not-a-real-token")
    assert ended.status_code == 404 and ended.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in ended.headers["cache-control"]
    script = client.get("/s/player.js")
    assert script.status_code == 200 and "javascript" in script.headers["content-type"]


def test_a_view_counts_when_the_video_first_plays_not_when_the_page_loads(client):
    _, _, one, _ = film_with_videos(client)
    link = make_public(client, one)["path"]
    token = link.split("/")[2]
    client.cookies.clear()
    for _ in range(3):
        client.get(link)   # a chat app's preview, a reload
    with as_everyone():
        assert client.app.state.db.one("SELECT views FROM shares")["views"] == 0
    assert client.post("/api/shared/{}/view".format(token)).status_code == 204
    assert client.post("/api/shared/made-up/view").status_code == 204   # the same answer
    with as_everyone():
        assert client.app.state.db.one("SELECT views FROM shares")["views"] == 1
    client.post("/api/auth/login", json=ADMIN)
    assert client.get("/api/library/{}/share".format(one)).json()["public"]["views"] == 1


def test_view_counting_is_limited_per_address(client):
    _, _, one, _ = film_with_videos(client)
    token = make_public(client, one)["path"].split("/")[2]
    client.cookies.clear()
    answers = [client.post("/api/shared/{}/view".format(token)).status_code for _ in range(31)]
    assert answers[:30] == [204] * 30 and answers[30] == 429


def test_each_end_date_and_none_other(client):
    _, _, one, _ = film_with_videos(client)
    for days in (7, 30, 90):
        made = make_public(client, one, days=days)
        assert made["public"]["days"] == days
        assert abs(made["expires"] - (time.time() + days * 86400)) < 60
    for wrong in (0, 45, 365, "30", True):
        assert client.post("/api/library/{}/share".format(one), json={"days": wrong}).status_code == 400
    client.app.state.settings.share_days = 0   # public links off on this studio
    assert client.post("/api/library/{}/share".format(one)).status_code == 403
    info = client.get("/api/library/{}/share".format(one)).json()
    assert info["public"] is None and info["public_links"] is False


def test_the_prompt_and_model_show_on_the_public_page_only_when_asked(client):
    _, _, one, _ = film_with_videos(client)
    link = make_public(client, one)["path"]
    client.cookies.clear()
    hidden = client.get(link).text
    assert "a fox in snow" not in hidden and "MiniMax" not in hidden and "Prompt" not in hidden
    assert "Fox run" in hidden and "Ada" in hidden   # the short details
    client.post("/api/auth/login", json=ADMIN)
    shown = make_public(client, one, show_prompt=True)["path"]
    client.cookies.clear()
    page = client.get(shown).text
    assert "a fox in snow, Fox run" in page and "MiniMax H3" in page and "video/minimax_h3" not in page
    assert "Film" not in page   # still nothing more: no project


def test_changing_a_live_link_keeps_its_address_and_counts_the_new_end_from_today(client):
    _, _, one, _ = film_with_videos(client)
    link = make_public(client, one, days=7)["path"]
    with as_everyone():
        client.app.state.db.run("UPDATE shares SET expires = ?", (time.time() + 86400,))   # one day left
    changed = client.put("/api/library/{}/share".format(one), json={"days": 90, "show_prompt": True}).json()
    assert changed["public"]["days"] == 90 and changed["public"]["show_prompt"]
    assert abs(changed["public"]["expires"] - (time.time() + 90 * 86400)) < 60
    client.cookies.clear()
    assert "a fox in snow" in client.get(link).text   # the same address, the new choice
    client.post("/api/auth/login", json=ADMIN)
    assert client.put("/api/library/{}/share".format(one), json={"days": 45}).status_code == 400
    client.delete("/api/library/{}/share".format(one))
    assert client.put("/api/library/{}/share".format(one), json={"show_prompt": False}).status_code == 409


def test_download_refused_to_people_outside_the_project_when_off(client):
    _, film, one, _ = film_with_videos(client)
    pid = public_id(client, one)
    link = make_public(client, one)["path"]
    assert client.put("/api/library/{}/share".format(one), json={"allow_download": False}).json()["allow_download"] is False
    assert client.get("/api/v/{}/file?download=1".format(pid)).status_code == 200   # the maker
    as_(client, BOB)   # in the project
    assert client.get("/api/v/{}/file?download=1".format(pid)).status_code == 200
    as_(client, DAN)
    ask_to_watch(client, pid)
    as_(client, ADMIN)
    approve(client, film)
    as_(client, DAN)   # given this one video
    assert client.get("/api/v/{}".format(pid)).json()["download"] is False
    assert client.get("/api/v/{}/file?download=1".format(pid)).status_code == 403
    assert client.get("/api/v/{}/file".format(pid)).status_code == 200   # watching still works
    client.cookies.clear()
    assert client.get(link + "/file?download=1").status_code == 403
    assert "Download" not in client.get(link).text.split("data-share")[1]
    assert client.get(link + "/file").status_code == 200


# ---------------------------------------------------------------- asking to watch one video


def test_approved_for_one_video_opens_that_video_only(client):
    ada, film, one, two = film_with_videos(client)
    pid, other = public_id(client, one), public_id(client, two)
    as_(client, CAT)
    assert client.get("/api/v/" + pid).status_code == 404
    assert ask_to_watch(client, pid, "I'm the client").json() == {"sent": True}
    as_(client, ADMIN)
    waiting = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"]
    assert waiting[0]["item_name"] == "Fox run" and waiting[0]["note"] == "I'm the client"
    decided = approve(client, film)
    assert decided.json()["added"] is True
    assert [m["email"] for m in decided.json()["members"]] == ["ada@example.com", "bob@example.com"]   # not in it
    info = client.get("/api/library/{}/share".format(one)).json()
    assert [p["email"] for p in info["people"]] == [CAT["email"]]
    as_(client, CAT)
    assert client.get("/api/v/" + pid).status_code == 200
    assert client.get("/api/v/{}/file".format(pid)).status_code == 200
    # nothing else: the other video, the project, its library, and every route that edits
    assert client.get("/api/v/" + other).status_code == 404
    assert client.get("/api/projects/{}".format(film)).status_code == 404
    assert client.get("/api/library?project={}".format(film)).status_code == 404
    for path in ("/api/library/{}", "/api/library/{}/file", "/api/library/{}/poster", "/api/library/{}/share",
                 "/api/library/{}/about"):
        assert client.get(path.format(one)).status_code == 404, path
    assert client.put("/api/library/{}".format(one), json={"name": "Mine now"}).status_code == 404
    assert client.delete("/api/library/{}".format(one)).status_code == 404
    assert client.post("/api/library/{}/share".format(one)).status_code == 404
    assert client.put("/api/library/{}/share".format(one), json={"allow_download": False}).status_code == 404
    assert client.post("/api/library/{}/reference".format(one)).status_code == 404
    assert client.get("/api/m/" + pid).status_code == 404   # the old file route is not widened either
    with as_everyone():
        assert client.app.state.db.one("SELECT name FROM generations WHERE id = ?", (one,))["name"] == "Fox run"


def test_approving_the_whole_project_makes_a_viewer_and_removing_one_video_access_ends_it(client):
    _, film, one, two = film_with_videos(client)
    pid = public_id(client, one)
    as_(client, CAT)
    ask_to_watch(client, pid)
    as_(client, ADMIN)
    done = approve(client, film, to="project").json()
    assert ("cat@example.com", "viewer") in [(m["email"], m["role"]) for m in done["members"]]
    as_(client, DAN)
    ask_to_watch(client, pid)
    as_(client, ADMIN)
    approve(client, film)
    dan = user_id(client, DAN)
    after = client.delete("/api/library/{}/access/{}".format(one, dan))
    assert after.status_code == 200 and after.json()["people"] == []
    assert client.delete("/api/library/{}/access/{}".format(one, dan)).status_code == 404
    as_(client, DAN)
    assert client.get("/api/v/" + pid).status_code == 404
    as_(client, BOB)   # a viewer can't take anyone's access away
    assert client.delete("/api/library/{}/access/{}".format(one, dan)).status_code == 403


def test_one_waiting_request_per_person_project_and_video_and_the_usual_rules(client):
    ada, film, one, two = film_with_videos(client)
    lone = item(client, ada, None, "In no project")
    film_ref = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}[film]["ref"]
    as_(client, CAT)
    answers = [ask_to_watch(client, public_id(client, one), "first"), ask_to_watch(client, public_id(client, one), "again"),
               ask_to_watch(client, public_id(client, two)), ask_to_watch(client, "000000000000"),
               ask_to_watch(client, public_id(client, lone)),
               client.post("/api/access-requests", json={"ref": film_ref, "note": "the project"})]
    assert {a.status_code for a in answers} == {200} and len({a.content for a in answers}) == 1
    with as_everyone():
        rows = client.app.state.db.all("SELECT item_id, note FROM access_requests WHERE status = 'pending' ORDER BY id")
    assert [(r["item_id"], r["note"]) for r in rows] == [(one, "again"), (two, ""), (None, "the project")]
    # declined: 7 quiet days for that video
    as_(client, ADMIN)
    first = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"][0]
    client.post("/api/projects/{}/access-requests/{}".format(film, first["id"]), json={"decision": "decline"})
    as_(client, CAT)
    ask_to_watch(client, public_id(client, one), "please")
    with as_everyone():
        assert client.app.state.db.one("SELECT COUNT(*) AS n FROM access_requests WHERE item_id = ? AND status = 'pending'",
                                       (one,))["n"] == 0
    # someone in the project already may watch: nothing to ask
    as_(client, BOB)
    ask_to_watch(client, public_id(client, one))
    with as_everyone():
        assert client.app.state.db.one("SELECT COUNT(*) AS n FROM access_requests WHERE user_id = ?",
                                       (user_id(client, BOB),))["n"] == 0


def test_a_video_in_no_project_says_only_you_can_open_it_and_still_has_a_public_link(client):
    ada, _, _, _ = film_with_videos(client)
    lone = item(client, ada, None, "In no project")
    info = client.get("/api/library/{}/share".format(lone)).json()
    assert info["in_project"] is False and info["may_change"] and "people" not in info
    assert make_public(client, lone)["path"].startswith("/s/")


def test_two_approvals_at_once_decide_once(client):
    import threading
    _, film, one, _ = film_with_videos(client)
    as_(client, CAT)
    ask_to_watch(client, public_id(client, one))
    as_(client, ADMIN)
    rid = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"][0]["id"]
    from scene import access, sharing
    db = client.app.state.db
    with as_everyone():
        ada = db.one("SELECT * FROM users WHERE email = ?", (ADMIN["email"],))
    here = sharing.require(db, ada, film, "manager")
    results = []

    def go():
        try:
            results.append(access.decide(db, here, ada, rid, True)[2])
        except Exception as error:   # noqa: BLE001 - the second is told it was decided
            results.append(getattr(error, "status_code", error))
    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results, key=str) == sorted(["item", 404, 404, 404], key=str)
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM item_access")["n"] == 1


# ---------------------------------------------------------------- models, and Made from


def test_a_cut_film_shows_the_models_of_its_clips_and_none_when_none_is_known(client):
    ada, film, one, _ = film_with_videos(client)
    other = item(client, ada, film, "Kling shot", workflow="video/kling_v3", workflow_title="Kling 3")
    cut = item(client, ada, film, "Final cut", workflow="edit/film", workflow_title="Final cut",
               clips=[one, {"id": other}, one])
    assert client.get("/api/v/" + public_id(client, cut)).json()["models"] == ["MiniMax H3", "Kling 3"]
    upload = item(client, ada, film, "Uploaded", workflow="upload/file", workflow_title="")
    told = client.get("/api/v/" + public_id(client, upload)).json()
    assert told["models"] == [] and told["prompt"] == ""
    unknown = item(client, ada, film, "Unnamed", workflow="video/some_workflow_v2", workflow_title="")
    assert client.get("/api/v/" + public_id(client, unknown)).json()["models"] == []   # never the workflow's name


def test_made_from_leaves_out_what_the_person_may_not_open_or_is_gone(client):
    ada, film, one, two = film_with_videos(client)
    other = client.post("/api/projects", json={"name": "Private"}).json()["id"]
    hidden = item(client, ada, other, "Private shot")
    gone = item(client, ada, film, "Gone shot")
    cut = item(client, ada, film, "Cut", workflow="edit/film", workflow_title="Final cut", clips=[one, hidden, gone, two])
    client.delete("/api/library/{}".format(gone))
    mine = client.get("/api/library/{}/about".format(cut)).json()
    assert [s["name"] for s in mine["made_from"]] == ["Fox run", "Private shot", "Owl flight"]
    assert mine["made_by"] == "Ada"   # Bob is in the project too: more than one person
    as_(client, BOB)
    seen = client.get("/api/library/{}/about".format(cut)).json()
    assert [s["name"] for s in seen["made_from"]] == ["Fox run", "Owl flight"]
    as_(client, ADMIN)
    lone = item(client, ada, None, "Alone")
    assert client.get("/api/library/{}/about".format(lone)).json()["made_by"] == ""


# ---------------------------------------------------------------- the migration


def test_0038_comes_and_goes(scratch):  # noqa: F811
    def shape():
        with psycopg.connect(scratch) as conn:
            tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
            columns = {(r[0], r[1]) for r in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'")}
            index = conn.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'access_requests_one_pending'").fetchone()[0]
        return tables, columns, index
    schema.upgrade(scratch, "0038")
    tables, columns, index = shape()
    assert "item_access" in tables and ("access_requests", "item_id") in columns and "COALESCE" in index
    assert {("shares", "days"), ("shares", "show_prompt"), ("generations", "allow_download")} <= columns
    with psycopg.connect(scratch, autocommit=True) as conn:   # rows of every kind 0038 knows, there when it goes down
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        ada = conn.execute("INSERT INTO users (email, name, password_hash, created) VALUES ('a@x.test', 'A', 'x', now()) "
                           "RETURNING id").fetchone()[0]
        bob = conn.execute("INSERT INTO users (email, name, password_hash, created) VALUES ('b@x.test', 'B', 'x', now()) "
                           "RETURNING id").fetchone()[0]
        film = conn.execute("INSERT INTO projects (user_id, name, created) VALUES (%s, 'Film', now()) RETURNING id",
                            (ada,)).fetchone()[0]
        item = conn.execute("INSERT INTO generations (user_id, project_id, workflow, kind, name, filename, settings, context, "
                            "created) VALUES (%s, %s, 'video/x', 'video', 'Fox', 'f.mp4', '{}', '{}', now()) RETURNING id",
                            (ada, film)).fetchone()[0]
        conn.execute("INSERT INTO item_access (item_id, user_id, given_by, created) VALUES (%s, %s, %s, now())", (item, bob, ada))
        conn.execute("INSERT INTO access_requests (project_id, user_id, item_id, created) VALUES (%s, %s, %s, now())",
                     (film, bob, item))
        conn.execute("INSERT INTO access_requests (project_id, user_id, created) VALUES (%s, %s, now())", (film, bob))
    schema.downgrade(scratch, "0037")
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT COUNT(*) FROM access_requests WHERE status = 'pending'").fetchone()[0] == 1   # the project's
    tables, columns, index = shape()
    assert "item_access" not in tables and ("access_requests", "item_id") not in columns and "COALESCE" not in index
    assert not {("shares", "days"), ("shares", "show_prompt"), ("generations", "allow_download")} & columns
    schema.upgrade(scratch, "0038")
    assert "item_access" in shape()[0]


def test_item_access_rows_go_with_the_item_and_the_person(client):
    ada, film, one, _ = film_with_videos(client)
    pid = public_id(client, one)
    as_(client, CAT)
    ask_to_watch(client, pid)
    as_(client, ADMIN)
    approve(client, film)
    db = client.app.state.db
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM item_access")["n"] == 1
    client.delete("/api/library/{}".format(one))
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM item_access")["n"] == 0


# ---------------------------------------------------------------- the review's fixes


def test_one_video_access_ends_when_the_video_leaves_its_project(client):
    ada, film, one, two = film_with_videos(client)
    other = client.post("/api/projects", json={"name": "Second film"}).json()["id"]
    module = client.post("/api/projects", json={"name": "Ep 1", "parent_id": film}).json()["id"]
    for video in (one, two):
        as_(client, CAT)
        ask_to_watch(client, public_id(client, video))
        as_(client, ADMIN)
        approve(client, film)
    as_(client, DAN)
    ask_to_watch(client, public_id(client, one))   # waiting
    as_(client, ADMIN)
    # within its project (into a module): the access stays
    assert client.put("/api/library/{}".format(one), json={"project_id": module}).status_code == 200
    as_(client, CAT)
    assert client.get("/api/v/" + public_id(client, one)).status_code == 200
    as_(client, ADMIN)
    # out of its organization (to no project): refused since 0039. To another project: it ends, with the waiting
    # request, in the audit log
    assert client.put("/api/library/{}".format(one), json={"project_id": None}).status_code == 400
    assert client.put("/api/library/{}".format(one), json={"project_id": other}).status_code == 200
    assert client.put("/api/library/{}".format(two), json={"project_id": other}).status_code == 200
    db = client.app.state.db
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM item_access")["n"] == 0
        assert db.one("SELECT COUNT(*) AS n FROM access_requests WHERE item_id IS NOT NULL AND status = 'pending'")["n"] == 0
        assert db.one("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'Ended access to a moved video'")["n"] == 2
    as_(client, CAT)
    assert client.get("/api/v/" + public_id(client, one)).status_code == 404
    assert client.get("/api/v/" + public_id(client, two)).status_code == 404


def test_a_row_left_behind_opens_nothing_once_the_video_is_in_no_project(client):
    from scene import watch
    ada, film, one, _ = film_with_videos(client)
    db = client.app.state.db
    cat = user_id(client, CAT)
    watch.give(db, one, cat, ada)
    with as_everyone():
        db.run("UPDATE generations SET project_id = NULL WHERE id = ?", (one,))   # as a deleted project leaves it
        row = db.one("SELECT * FROM generations WHERE id = ?", (one,))
        cat_row = db.one("SELECT * FROM users WHERE id = ?", (cat,))
    assert watch.may_watch(db, cat_row, row) is False


def test_a_request_for_a_video_moved_away_is_gone_when_decided(client):
    ada, film, one, _ = film_with_videos(client)
    other = client.post("/api/projects", json={"name": "Second film"}).json()["id"]
    as_(client, CAT)
    ask_to_watch(client, public_id(client, one))
    as_(client, ADMIN)
    rid = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"][0]["id"]
    db = client.app.state.db
    with as_everyone():   # moved straight in the table, so the request is still there when it is decided
        db.run("UPDATE generations SET project_id = ? WHERE id = ?", (other, one))
    answer = client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "approve"})
    assert answer.status_code == 404
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM item_access")["n"] == 0


def test_a_maker_who_is_a_creator_does_not_see_who_was_let_in(client):
    ada, film, one, _ = film_with_videos(client)
    client.put("/api/projects/{}/members/{}".format(film, user_id(client, BOB)), json={"role": "creator"})
    as_(client, BOB)
    mine = item(client, user_id(client, BOB), film, "Bob's cut")
    info = client.get("/api/library/{}/share".format(mine)).json()
    assert info["may_change"] and not info["may_manage"]
    assert "people" not in info and "project_id" not in info
    assert client.delete("/api/library/{}/access/{}".format(mine, user_id(client, CAT))).status_code == 403


def test_a_declined_request_for_a_video_is_not_audited_as_given(client):
    _, film, one, _ = film_with_videos(client)
    as_(client, CAT)
    ask_to_watch(client, public_id(client, one))
    as_(client, ADMIN)
    rid = client.get("/api/projects/{}/access-requests".format(film)).json()["requests"][0]["id"]
    client.post("/api/projects/{}/access-requests/{}".format(film, rid), json={"decision": "decline"})
    with as_everyone():
        said = client.app.state.db.one("SELECT detail FROM audit_log WHERE action = 'Declined an access request'")["detail"]
    assert "this video only" not in said and "a request to watch item" in said


def test_every_public_link_answer_is_never_kept_or_indexed_and_its_preview_is_the_logo(client):
    _, _, one, _ = film_with_videos(client)
    link = make_public(client, one)["path"]
    client.cookies.clear()
    page = client.get(link).text
    assert 'property="og:image" content="http://testserver/img/logo.svg"' in page
    assert 'name="twitter:image" content="http://testserver/img/logo.svg"' in page
    answers = [client.get(link) for _ in range(121)]   # past the limit of 120 a minute per address
    refused = answers[-1]
    assert refused.status_code == 429
    assert "no-store" in refused.headers["cache-control"] and refused.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in refused.headers["x-robots-tag"]


def test_a_share_days_past_a_year_is_taken_as_365(client):
    _, _, one, _ = film_with_videos(client)
    client.app.state.settings.share_days = 500
    made = make_public(client, one)
    assert made["public"]["days"] == 365 and made["default_days"] == 365


def test_only_a_public_id_under_v_is_the_studio_page(client):
    page = client.get("/v/3f9a1c2b7e44")
    assert page.status_code in (200, 503) and page.headers["content-type"].startswith("text/html")
    for wrong in ("/v/1/assets/js/console/main.js", "/v/1/assets/x.js", "/v/zzz", "/v/3F9A1C2B7E44",
                  "/v/3f9a1c2b7e445", "/v/3f9a1c2b7e44/extra", "/v/"):
        answer = client.get(wrong, follow_redirects=False)
        assert answer.status_code == 404, wrong
        assert not answer.headers.get("content-type", "").startswith("text/html"), wrong

