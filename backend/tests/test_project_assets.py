"""A project's Assets (Task 30 Release A, 27-project-assets.md; migration 0046): one place of its own under each project,
apart from its modules. Opening it never shows a module's canvas, Module 1 never shows an asset not used there, the
modules of old projects keep their numbers and names, it is made once whatever happens at once, video work is refused
there by the server, rights are the project's, and a module takes a linked copy of an asset (never a second one)."""

from orgs_help import delete_for_good  # Task 55: a deleted project goes to Recently deleted first
import csv
import io
import threading
import time

import psycopg
import pytest
from fastapi import HTTPException

from orgs_help import org_balance, put_in_org, user_id
from scene import module_limits, project_assets, refs, schema
from scene.api import director
from scene.db import as_everyone
from test_api import ADMIN, console, register
from test_module_limits import DAN, as_, module
from test_org_credits import EVE, db_of, grant, team
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def upload(client, place, name, type_="character", data=None):
    """An asset uploaded into the place (POST /api/kit with the place's id, as the Assets page does)."""
    found = client.post("/api/kit", files={"file": (name + ".png", data or PNG + name.encode(), "image/png")},
                        data={"name": name, "type": type_, "project_id": str(place)})
    assert found.status_code == 200, found.text
    return found.json()


def place_of(client, project):
    made = client.post("/api/projects/{}/assets/place".format(project))
    assert made.status_code == 200, made.text
    return made.json()


def kit_of(client, project):
    return client.get("/api/kit?project={}".format(project)).json()["entries"]


def item(client, owner_id, name, project):
    """A library item with a real file, filed in `project`."""
    folder = client.app.state.outputs.folder(owner_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (name + ".png")).write_bytes(PNG + name.encode())
    with as_everyone():
        return db_of(client).run(
            "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, about, project_id) "
            "VALUES (?, 'upload/file', 'image', ?, ?, '{}', '{}', ?, 'A woman in a mustard raincoat.', ?)",
            (owner_id, name, name + ".png", time.time(), project))


def film_with_two_modules(client):
    north, south, film = team(client)
    ep2 = module(client, film, "Module 2")
    as_(client, ADMIN)
    return north, south, film, ep2


# ---------------------------------------------------------------- a place of its own


def test_assets_is_made_once_with_two_requests_at_once_and_is_never_a_module(client):
    _, _, film, ep2 = film_with_two_modules(client)
    db = db_of(client)
    made, errors = [], []

    def open_it():
        try:
            made.append(project_assets.ensure(db, film)["id"])
        except Exception as error:   # noqa: BLE001 (any failure fails the test below)
            errors.append(error)
    threads = [threading.Thread(target=open_it) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(set(made)) == 1
    assert place_of(client, film)["id"] == made[0] == place_of(client, ep2)["id"]   # from a module too: the project's one
    with as_everyone():
        rows = db.all("SELECT id, kind, name, ref, credit_limit FROM projects WHERE parent_id = ? AND kind = 'assets'", (film,))
    assert len(rows) == 1 and rows[0]["name"] == "Assets" and refs.looks_like(rows[0]["ref"], refs.MODULE)
    # never listed, counted or numbered as a module
    listed = client.get("/api/projects").json()["projects"]
    assert made[0] not in [p["id"] for p in listed]
    assert next(p for p in listed if p["id"] == film)["modules"] == 1
    page = client.get("/api/projects/{}".format(film)).json()
    assert [m["name"] for m in page["modules"]] == ["Module 1", "Module 2"]
    # its link names it as Assets, which the studio opens as its own page (never a canvas)
    found = client.get("/api/refs/{}".format(rows[0]["ref"])).json()
    assert found["kind"] == "assets" and found["id"] == made[0]
    assert "kind" not in client.get("/api/refs/{}".format(page["project"]["ref"])).json()   # old links: Module 1, as before
    # its own name and life: not renamed, not deleted alone, never a module of a module
    assert client.put("/api/projects/{}".format(made[0]), json={"name": "Module 3"}).status_code == 400
    assert client.delete("/api/projects/{}".format(made[0])).status_code == 400
    assert client.post("/api/projects", json={"name": "Inner", "parent_id": made[0]}).status_code == 400


def test_the_page_shows_assets_by_type_and_module_1_never_shows_an_asset_not_used_there(client):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    upload(client, place, "Pune rooftop", "location")
    voice = client.post("/api/kit", json={"text": "Warm, low, unhurried.", "name": "Narrator", "type": "voice", "project_id": place})
    assert voice.status_code == 200, voice.text
    found = client.get("/api/projects/{}/assets".format(film)).json()
    assert found["place"]["id"] == place and found["may_add"]
    assert found["counts"] == {"character": 1, "background": 1, "voice": 1}
    assert [g["label"] for g in found["groups"]][:7] == ["Characters", "Locations", "Props", "Outfits", "Styles", "Voices and sound",
                                                        "Scripts and documents"]
    assert [m["name"] for m in found["modules"]] == ["Module 1", "Module 2"] and [m["number"] for m in found["modules"]] == [1, 2]
    assert kit_of(client, film) == [] and kit_of(client, ep2) == []   # nothing lands in Module 1, nor any module
    with as_everyone():   # nor among Module 1's work
        assert db_of(client).one("SELECT COUNT(*) AS n FROM generations WHERE project_id = ?", (film,))["n"] == 0
    used = client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]})
    assert used.status_code == 200, used.text
    assert kit_of(client, film) == []   # Module 1 still has none: it was used in Module 2 only
    copy = kit_of(client, ep2)
    assert [(e["name"], e["type"], e["source"]) for e in copy] == [("Asha", "character", asha["id"])]
    assert client.get("/api/projects/{}/assets?module={}".format(film, ep2)).json()["entries"][0]["in_module"] == copy[0]["id"]
    assert client.get("/api/projects/{}/assets".format(film)).json()["entries"][0]["used_in"] == [ep2]


def test_old_projects_keep_their_module_numbers_names_and_counts(client):
    north, _, film, ep2 = film_with_two_modules(client)
    ep3 = module(client, film, "Episode 3")
    as_(client, ADMIN)

    def seen():
        page = client.get("/api/projects/{}".format(film)).json()["modules"]
        listed = [(p["name"], p.get("modules"), p.get("parent_id")) for p in client.get("/api/projects").json()["projects"]]
        analytics = client.get("/api/projects/{}/analytics".format(film)).json()
        numbered = sorted((r["number"], r["name"]) for r in analytics["modules"] if not r.get("assets"))
        children = director.children(db_of(client), user_id(client, ADMIN["email"]), film)
        return [(m["id"], m["name"]) for m in page], sorted(listed, key=str), numbered, children, analytics["active_modules"]
    before = seen()
    assert before[0] == [(film, "Module 1"), (ep2, "Module 2"), (ep3, "Episode 3")]
    upload(client, place_of(client, film)["id"], "Asha")
    assert seen() == before
    assert len(before[3]) == 2   # the Director's modules: Module 2 and Episode 3, never Assets
    # the console counts modules only, and names Assets as its own
    admin = console(client).get("/api/admin/projects").json()["projects"]
    assert next(p for p in admin if p["id"] == film)["modules"] == 2
    detail = console(client).get("/api/admin/projects/{}".format(film)).json()
    assert [m["kind"] for m in detail["modules"]] == ["module", "module", "assets"]


# ---------------------------------------------------------------- Assets makes assets only


def test_a_video_job_plan_or_export_in_assets_is_refused_by_the_server(client):
    _, _, film, _ = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    jobs = client.app.state.jobs
    ada = user_id(client, ADMIN["email"])
    for workflow in ("video/@seedance_2_5", "edit/film", "edit/assemble", "edit/timeline", "motion/x", "upscaler/x", "edit/premiere"):
        with pytest.raises(HTTPException) as refused:
            jobs.add(ada, "Teaser", workflow, {}, "", 10, project_id=place)
        assert refused.value.status_code == 409 and "made in a module" in refused.value.detail
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM jobs WHERE project_id = ?", (place,))["n"] == 0
    for workflow in ("image/x", "audio/voice", "text/x", "edit/reference", "edit/logo"):   # pictures, voices, words
        assert project_assets.job_problem(db_of(client), place, workflow) is None
    assert project_assets.job_problem(db_of(client), film, "video/x") is None   # a module makes videos as before
    # through the studio's own route too
    from test_api import post_job
    refused = post_job(client, project_id=place)
    assert refused.status_code == 409, refused.text
    # a timeline export (film_ops) of a clip of Module 1, asked into Assets: refused by the route's own queueing
    folder = client.app.state.outputs.folder(ada)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "walk.mp4").write_bytes(b"not a real clip: refused before it is read")
    with as_everyone():
        walk = db_of(client).run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
                                 "VALUES (?, 'video/x', 'video', 'Walk', 'walk.mp4', '{}', '{}', 1, ?)", (ada, film))
    export = client.post("/api/timeline/export", json={"clips": [{"id": walk}], "project_id": place})
    assert export.status_code == 409 and "made in a module" in export.json()["detail"], export.text
    # a plan with a shot, a cut or motion is refused before anything is priced or checked
    for step in ({"name": "Shot", "kind": "video", "settings": {"workflow": "video/x"}},
                 {"name": "Cut", "kind": "video", "assemble": {"shots": []}},
                 {"name": "Title", "kind": "video", "motion": {"scenes": []}}):
        made = client.post("/api/agent/plans", json={"steps": [step], "project_id": place})
        assert made.status_code == 409 and "made in a module" in made.json()["detail"]
    assert project_assets.step_problem({"name": "Look", "kind": "image", "settings": {"workflow": "image/x"}}) is None


def test_looking_never_makes_the_place(client):
    _, _, film, ep2 = film_with_two_modules(client)

    def count():
        with as_everyone():
            return db_of(client).one("SELECT COUNT(*) AS n FROM projects WHERE parent_id = ? AND kind = 'assets'", (film,))["n"]
    assert client.get("/api/projects/{}".format(film)).status_code == 200   # the project page
    seen = client.get("/api/projects/{}/assets".format(film)).json()        # its Assets section, and from a module
    client.get("/api/projects/{}/assets?module={}".format(ep2, ep2))
    assert seen["place"] is None and seen["entries"] == [] and seen["may_add"] is True and count() == 0
    assert place_of(client, film)["id"] and count() == 1                     # the Assets page itself (a POST) makes it


def test_more_than_pictures_voice_and_words_is_refused_and_they_are_allowed(client):
    _, _, film, _ = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    db = db_of(client)
    ada = user_id(client, ADMIN["email"])
    picture = item(client, ada, "still", film)
    with as_everyone():
        clip = db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
                      "VALUES (?, 'video/x', 'video', 'clip', 'clip.mp4', '{}', '{}', 1, ?)", (ada, film))
    allowed = [("image/flux", None), ("image/upscale_image", None), ("audio/separate_voice", None), ("audio/transcribe", None),
               ("text/x", None), ("edit/reference", None), ("edit/logo", None), ("edit/proof", None), ("edit/speech", None),
               ("edit/capture", None), ("edit/keyframes", None), ("upscaler/utility_seedvr2_3b_int8_upscale_video", {"parent": picture})]
    refused = [("video/x", None), ("motion/x", None), ("edit/film", None), ("edit/assemble", None), ("edit/timeline", None),
               ("edit/sound", None), ("edit/trim", None), ("edit/gif", None), ("edit/ffmpeg", None), ("edit/premiere", None),
               ("upscaler/utility_relayvsr_video_upscale", {"parent": clip}), ("upscaler/utility_relayvsr_video_upscale", None)]
    for workflow, settings in allowed:
        assert project_assets.job_problem(db, place, workflow, settings) is None, workflow
    for workflow, settings in refused:
        assert project_assets.job_problem(db, place, workflow, settings) == project_assets.VIDEO_HERE, workflow
    assert project_assets.step_problem({"kind": "image", "settings": {"workflow": "edit/proof"}}) is None
    assert project_assets.step_problem({"kind": "video", "settings": {"workflow": "edit/trim"}}) == project_assets.VIDEO_HERE


def test_a_cut_a_sound_on_a_video_or_a_clip_is_refused_when_planned_in_assets(client, monkeypatch):
    _, _, film, _ = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    clips = [{"item": 1, "asset": 0, "slot": "clip"}]
    answer = {"reply": "On it.", "steps": [
        {"tool": "assemble", "name": "Final cut", "uses": clips, "scenes": [{"kind": "title", "heading": "Monsoon", "seconds": 3}]},
        {"tool": "sound", "name": "Music on it", "uses": clips},
        {"tool": "join", "name": "Joined", "uses": clips},
        {"tool": "motion", "name": "Title card", "words": "Monsoon"},
        {"tool": "generate", "workflow": "video/@seedance_2_5", "name": "Teaser", "prompt": "Rain on a rooftop."}]}

    async def fake_ask(system, message, workflow_ids, history=()):
        return dict(answer)
    monkeypatch.setattr(client.app.state.agent, "ask", fake_ask)
    plan = client.post("/api/agent/plan", json={"instruction": "make the teaser and its final cut", "project_id": place})
    assert plan.status_code == 200, plan.text
    found = plan.json()
    assert found["steps"] == []   # nothing of it planned in Assets; each said why
    assert "Videos are made in a module" in plan.text, sorted(found)
    # the same in a module plans as before (the cut is refused there only for want of shots, never for being a cut)
    assert project_assets.tool_problem({"tool": "assemble"}) == project_assets.VIDEO_HERE
    assert project_assets.tool_problem({"tool": "generate", "workflow": "image/x"}) is None


def test_a_module_s_own_entry_of_the_same_file_is_never_taken_over(client):
    _, _, film, ep2 = film_with_two_modules(client)
    own = client.post("/api/kit", files={"file": ("mine.png", PNG + b"same", "image/png")},
                      data={"name": "Meera", "type": "character", "project_id": str(ep2)}).json()
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha", data=PNG + b"same")   # the same file, an asset of its own name
    taken = client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]}).json()
    assert len(taken["added"]) == 1 and taken["added"][0] != own["id"]
    entries = {e["id"]: e for e in kit_of(client, ep2)}
    assert (entries[own["id"]]["name"], entries[own["id"]]["source"], entries[own["id"]]["type"]) == ("Meera", None, "character")
    assert (entries[taken["added"][0]]["name"], entries[taken["added"][0]]["source"]) == ("Asha", asha["id"])
    # the copy shares the file; taking it out of the module leaves the module's own entry and the asset their file
    assert client.delete("/api/kit/{}".format(taken["added"][0])).status_code == 200
    assert client.get("/api/kit/{}/file".format(own["id"])).status_code == 200
    assert client.get("/api/kit/{}/file".format(asha["id"])).status_code == 200


def test_the_library_gives_assets_only_items_of_the_project_s_organization(client):
    north, south, film, _ = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    as_(client, EVE)
    elsewhere = client.post("/api/projects", json={"name": "Elsewhere", "org": south}).json()["id"]
    theirs = item(client, user_id(client, EVE["email"]), "south-still", elsewhere)
    with as_everyone():   # Eve is a creator in Film too: she may add, but not carry South's work into North
        db_of(client).run("INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, ?, 'member', now() FROM organizations "
                          "WHERE ref = ?", (user_id(client, EVE["email"]), north))
    refused = client.post("/api/kit", json={"item": theirs, "name": "South", "type": "character", "project_id": place})
    assert refused.status_code == 400 and "another organization" in refused.json()["detail"]
    as_(client, ADMIN)
    ours = item(client, user_id(client, ADMIN["email"]), "north-still", film)
    assert client.post("/api/kit", json={"item": ours, "name": "North", "type": "character", "project_id": place}).status_code == 200


def test_the_console_never_counts_or_finds_assets_as_a_module(client):
    _, _, film, _ = film_with_two_modules(client)
    upload(client, place_of(client, film)["id"], "Asha")
    ada = user_id(client, ADMIN["email"])
    desk = console(client)
    assert desk.get("/api/admin/users/{}".format(ada)).json()["projects"] == 2   # Film and Module 2
    names = [p["name"] for p in desk.get("/api/admin/library").json()["projects"]]
    assert "Assets" not in names and "Film › Assets" in names
    found = desk.get("/api/admin/search?q=assets").json()["projects"]
    assert all(p["name"] != "Assets" for p in found)


# ---------------------------------------------------------------- rights are the project's


def test_each_role_and_nobody_outside_the_project(client):
    north, south, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    with as_everyone():   # Dan, in no organization, is a guest in Film: a viewer at most
        db_of(client).run("INSERT INTO project_members (project_id, user_id, role, created) VALUES (?, ?, 'creator', ?)",
                          (film, user_id(client, DAN["email"]), time.time()))
    # Cat, a member Film is opened to as creator: adds and takes
    as_(client, CAT)
    assert client.get("/api/projects/{}/assets".format(film)).json()["may_add"] is True
    assert upload(client, place, "Ravi")["name"] == "Ravi"
    assert client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]}).status_code == 200
    # Dan, a guest (a viewer): looks, adds nothing, takes nothing
    as_(client, DAN)
    seen = client.get("/api/projects/{}/assets".format(film)).json()
    assert {e["name"] for e in seen["entries"]} == {"Asha", "Ravi"} and seen["may_add"] is False
    assert client.get("/api/kit/{}/file".format(asha["id"])).status_code == 200
    assert client.post("/api/projects/{}/assets/place".format(film)).status_code == 403
    assert client.post("/api/kit", files={"file": ("x.png", PNG + b"x", "image/png")}, data={"name": "X", "project_id": str(place)}).status_code == 403
    assert client.post("/api/projects/{}/assets/use".format(film), json={"module": film, "assets": [asha["id"]]}).status_code == 403
    assert client.put("/api/kit/{}".format(asha["id"]), json={"name": "Renamed"}).status_code in (403, 404)
    # Eve, of another organization, and the place's own id: the same 404 as for nothing
    as_(client, EVE)
    for path in ("/api/projects/{}/assets".format(film), "/api/projects/{}/assets".format(place), "/api/kit/{}/file".format(asha["id"]),
                 "/api/kit?project={}".format(place)):
        assert client.get(path).status_code == 404, path
    assert client.post("/api/projects/{}/assets/place".format(film)).status_code == 404
    # Eve's own project can't take Film's assets
    other = client.post("/api/projects", json={"name": "Elsewhere", "org": south}).json()["id"]
    assert client.post("/api/projects/{}/assets/use".format(other), json={"module": other, "assets": [asha["id"]]}).status_code == 404
    assert client.post("/api/projects/{}/assets/use".format(film), json={"module": other, "assets": [asha["id"]]}).status_code == 404
    # a module of another project is never a target, even for Film's owner
    as_(client, ADMIN)
    assert client.post("/api/projects/{}/assets/use".format(film), json={"module": other, "assets": [asha["id"]]}).status_code == 404
    assert client.post("/api/projects/{}/assets/use".format(film), json={"module": place, "assets": [asha["id"]]}).status_code == 404


# ---------------------------------------------------------------- copies, linked


def test_the_same_asset_taken_twice_makes_no_second_copy_also_at_once(client):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    look = upload(client, place, "Asha - rain-soaked", data=PNG + b"rain")
    assets = client.get("/api/projects/{}/assets".format(film)).json()["entries"]
    assert [e["name"] for e in assets] == ["Asha"] and [l["variant"] for l in assets[0]["looks"]] == ["rain-soaked"]
    first = client.post("/api/projects/{}/assets/use".format(film), json={"module": film, "assets": [asha["id"]]}).json()
    again = client.post("/api/projects/{}/assets/use".format(film), json={"module": film, "assets": [asha["id"], look["id"]]}).json()
    assert len(first["added"]) == 1 and again["added"] == [] and again["already"] == first["added"]
    module_1 = kit_of(client, film)
    assert len(module_1) == 2   # the asset and its look, the look hanging on the copy (never on the asset)
    base = next(e for e in module_1 if not e["look_of"])
    assert next(e for e in module_1 if e["look_of"])["look_of"] == base["id"] and base["source"] == asha["id"]
    # many at once in Module 2: one copy
    db = db_of(client)
    ada = user_id(client, ADMIN["email"])
    errors = []

    def take():
        try:
            project_assets.use_in_module(db, client.app.state.assets_dir, ada, project_assets.place_of(db, film), ep2, [asha["id"]])
        except Exception as error:   # noqa: BLE001
            errors.append(error)
    threads = [threading.Thread(target=take) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM assets WHERE project_id = ? AND source_asset_id = ?", (ep2, asha["id"]))["n"] == 1
    # what it shows is copied: nothing is read again by a paid model
    client.put("/api/kit/{}".format(asha["id"]), json={"about": "Lead, mustard raincoat."})
    third = module(client, film, "Episode 3")
    as_(client, ADMIN)
    client.post("/api/projects/{}/assets/use".format(film), json={"module": third, "assets": [asha["id"]]})
    assert next(e for e in kit_of(client, third) if not e["look_of"])["about"] == "Lead, mustard raincoat."


def test_an_item_moved_or_deleted_and_an_asset_deleted_leave_the_assets_and_copies(client):
    north, south, film, ep2 = film_with_two_modules(client)
    ada = user_id(client, ADMIN["email"])
    shot = item(client, ada, "asha-shot", film)
    place = place_of(client, film)["id"]
    # from the library: an item of Module 1 becomes an asset (a copy; Module 1 keeps its item)
    added = client.post("/api/kit", json={"item": shot, "name": "Asha", "type": "character", "project_id": place})
    assert added.status_code == 200, added.text
    asha = added.json()
    client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]})
    # a library item is never moved into Assets
    assert client.put("/api/library/{}".format(shot), json={"project_id": place}).status_code == 409
    # the item moved to Module 2, then deleted: the asset and its copy stay, with their files
    assert client.put("/api/library/{}".format(shot), json={"project_id": ep2}).status_code == 200
    assert client.delete("/api/library/{}".format(shot)).status_code == 200
    assert client.get("/api/kit/{}/file".format(asha["id"])).status_code == 200
    copy = kit_of(client, ep2)[0]
    assert client.get("/api/kit/{}/file".format(copy["id"])).status_code == 200
    # the asset deleted: the module keeps its copy (and its file), no longer linked
    assert client.delete("/api/kit/{}".format(asha["id"])).status_code == 200
    kept = kit_of(client, ep2)
    assert [(e["id"], e["source"]) for e in kept] == [(copy["id"], None)]
    assert client.get("/api/kit/{}/file".format(copy["id"])).content.startswith(PNG)
    # a deleted module's copies go with it; the project's delete takes its Assets along
    again = upload(client, place, "Ravi")
    assert delete_for_good(client, ep2).status_code == 200
    assert client.get("/api/kit/{}/file".format(again["id"])).status_code == 200
    assert delete_for_good(client, film).status_code == 200
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM projects WHERE id = ?", (place,))["n"] == 0


def test_save_to_project_assets_and_choose_from_module_1_copy_and_leave_the_module_as_it_was(client):
    _, _, film, ep2 = film_with_two_modules(client)
    ada = user_id(client, ADMIN["email"])
    # an empty Assets offers Module 1's files: some are picked and copied, Module 1 doesn't change
    shots = [item(client, ada, "shot-{}".format(n), film) for n in range(3)]
    found = client.get("/api/projects/{}/assets".format(film)).json()
    assert found["entries"] == [] and found["module_one"]["items"] == 3
    holds = client.get("/api/projects/{}/assets/module".format(film)).json()
    assert holds["module"]["name"] == "Module 1" and {i["id"] for i in holds["items"]} == set(shots)
    taken = client.post("/api/projects/{}/assets/take".format(film), json={"items": shots[:2], "type": "character"})
    assert taken.status_code == 200, taken.text and len(taken.json()["added"]) == 2
    assert {e["type"] for e in client.get("/api/projects/{}/assets".format(film)).json()["entries"]} == {"character"}
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM generations WHERE project_id = ?", (film,))["n"] == 3
    assert kit_of(client, film) == []
    # "Save to project assets" on a module's NeuralCore entry: copied there, and the module's entry linked to it
    prop = client.post("/api/kit", files={"file": ("bottle.png", PNG + b"bottle", "image/png")},
                       data={"name": "Glass bottle", "type": "prop", "project_id": str(ep2)}).json()
    saved = client.post("/api/kit/{}/to-assets".format(prop["id"]))
    assert saved.status_code == 200, saved.text
    asset = saved.json()["asset"]
    assert kit_of(client, ep2)[0]["source"] == asset
    shown = client.get("/api/projects/{}/assets?module={}".format(film, ep2)).json()["entries"]
    assert next(e for e in shown if e["id"] == asset)["in_module"] == prop["id"]
    assert client.post("/api/kit/{}/to-assets".format(prop["id"])).json()["asset"] == asset   # twice: the same asset
    taking = client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asset]}).json()
    assert taking["added"] == [] and taking["already"] == [prop["id"]]
    # an Assets entry is not "saved to" Assets again
    assert client.post("/api/kit/{}/to-assets".format(asset)).status_code == 404


def test_duplicate_copies_assets_as_assets_with_the_modules_copies_linked_to_the_copy(client):
    _, _, film, ep2 = film_with_two_modules(client)
    asha = upload(client, place_of(client, film)["id"], "Asha")
    client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]})
    copy = client.post("/api/projects/{}/duplicate".format(film)).json()["id"]
    page = client.get("/api/projects/{}".format(copy)).json()["modules"]
    assert [m["name"] for m in page] == ["Module 1", "Module 2"]
    assets = client.get("/api/projects/{}/assets".format(copy)).json()
    assert [e["name"] for e in assets["entries"]] == ["Asha"]
    new_asha = assets["entries"][0]["id"]
    assert new_asha != asha["id"] and assets["entries"][0]["used_in"] == [page[1]["id"]]
    assert kit_of(client, page[1]["id"])[0]["source"] == new_asha


# ---------------------------------------------------------------- credits, limits and usage


def test_copying_costs_nothing_and_limits_treat_assets_on_purpose(client):
    north, _, film, ep2 = film_with_two_modules(client)
    grant(client, north, 5000)
    with as_everyone():   # new modules start with a limit; Assets never takes it
        db_of(client).run("UPDATE projects SET new_module_limit = 300 WHERE id = ?", (film,))
    before = org_balance(client, north)
    with as_everyone():
        events = db_of(client).one("SELECT COUNT(*) AS n FROM credit_events")["n"]
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]})
    client.post("/api/kit/{}/to-assets".format(kit_of(client, ep2)[0]["id"]))
    assert org_balance(client, north) == before
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM credit_events")["n"] == events
        assert db_of(client).one("SELECT credit_limit FROM projects WHERE id = ?", (place,))["credit_limit"] is None
    # Assets has its own limit row, in the project's total; work there is the project organization's
    shown = module_limits.overview(db_of(client), {"id": user_id(client, ADMIN["email"])}, film)
    assert str(place) in {str(k) for k in shown["modules"]}
    credits = client.app.state.credits
    payer = credits.payer_for({"id": user_id(client, CAT["email"])}, place)
    assert payer.org_id and payer.top_id == film
    assert credits.charge(payer, 40, "agent")
    assert module_limits.project_used(db_of(client), payer.org_id, film) == 40
    assert module_limits.module_used(db_of(client), payer.org_id, place) == 40
    with as_everyone():
        db_of(client).run("UPDATE projects SET credit_limit = 40 WHERE id = ?", (place,))
    from scene.credits import OverCap
    with pytest.raises(OverCap) as over:
        credits.charge(payer, 10, "agent")
    assert over.value.limit["project_id"] == place and "Assets" in over.value.detail


def test_analytics_show_assets_use_as_assets_outside_the_modules(client):
    north, _, film, ep2 = film_with_two_modules(client)
    grant(client, north, 5000)
    place = place_of(client, film)["id"]
    credits = client.app.state.credits
    credits.charge(credits.payer_for({"id": user_id(client, ADMIN["email"])}, place), 30, "agent")
    found = client.get("/api/projects/{}/analytics?period=today".format(film)).json()
    row = next(r for r in found["modules"] if r.get("assets"))
    assert (row["name"], row["number"], row["credits"], row["id"]) == ("Assets", None, 30, place)
    assert sorted(r["number"] for r in found["modules"] if not r["assets"]) == [1, 2]
    assert found["active_modules"] == 0 and found["spend"] == 30
    sheet = list(csv.reader(io.StringIO(client.get("/api/projects/{}/analytics.csv?period=today".format(film)).text)))
    assert "Assets" in [r[0] for r in sheet[1:]]


# ---------------------------------------------------------------- the migration


def test_0046_comes_and_goes_on_a_copy_with_old_projects(scratch):  # noqa: F811
    def columns():
        with psycopg.connect(scratch) as conn:
            return {(r[0], r[1]) for r in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'")}
    schema.upgrade(scratch, "0044")
    with psycopg.connect(scratch, autocommit=True) as conn:   # an old project with two modules and a NeuralCore entry
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        ada = conn.execute("INSERT INTO users (email, name, password_hash, created, credits) VALUES ('a@x.test', 'A', 'x', now(), 0) "
                           "RETURNING id").fetchone()[0]
        top = conn.execute("INSERT INTO projects (user_id, name, created, ref, canvas_name) VALUES (%s, 'Film', now(), 'PRJabcdefghijklm', 'Module 1') "
                           "RETURNING id", (ada,)).fetchone()[0]
        mods = [conn.execute("INSERT INTO projects (user_id, name, created, ref, parent_id) VALUES (%s, %s, now(), %s, %s) RETURNING id",
                             (ada, name, ref, top)).fetchone()[0] for name, ref in (("Module 2", "MODabcdefghijkl1"), ("Ep 3", "MODabcdefghijkl2"))]
        conn.execute("INSERT INTO assets (user_id, name, tag, kind, filename, created, project_id) VALUES (%s, 'Maya', 'character', 'image', "
                     "'a_m.png', now(), %s)", (ada, mods[0]))
    schema.upgrade(scratch, "0046")
    assert {("projects", "kind"), ("assets", "source_asset_id"), ("assets", "source_version"), ("assets", "version")} <= columns()
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT DISTINCT kind FROM projects").fetchall() == [("module",)]   # every old row is a module
        assert conn.execute("SELECT version FROM assets").fetchall() == [(1,)]
        place = conn.execute("INSERT INTO projects (user_id, name, created, ref, parent_id, kind) VALUES (%s, 'Assets', now(), "
                             "'MODabcdefghijkl3', %s, 'assets') RETURNING id", (ada, top)).fetchone()[0]
        with pytest.raises(psycopg.errors.UniqueViolation):   # one a project
            conn.execute("INSERT INTO projects (user_id, name, created, ref, parent_id, kind) VALUES (%s, 'Assets', now(), "
                         "'MODabcdefghijkl4', %s, 'assets')", (ada, top))
        with pytest.raises(psycopg.errors.CheckViolation):   # always under a project
            conn.execute("INSERT INTO projects (user_id, name, created, ref, kind) VALUES (%s, 'A', now(), 'MODabcdefghijkl5', 'assets')", (ada,))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE projects SET kind = 'other' WHERE id = %s", (top,))
        asset = conn.execute("INSERT INTO assets (user_id, name, tag, kind, filename, created, project_id) VALUES (%s, 'Asha', 'character', "
                             "'image', 'b_a.png', now(), %s) RETURNING id", (ada, place)).fetchone()[0]
        conn.execute("INSERT INTO assets (user_id, name, tag, kind, filename, created, project_id, source_asset_id, source_version) "
                     "VALUES (%s, 'Asha', 'character', 'image', 'b_a.png', now(), %s, %s, 1)", (ada, mods[1], asset))
        with pytest.raises(psycopg.errors.UniqueViolation):   # one copy a module
            conn.execute("INSERT INTO assets (user_id, name, tag, kind, filename, created, project_id, source_asset_id) "
                         "VALUES (%s, 'Asha 2', 'character', 'image', 'b_a.png', now(), %s, %s)", (ada, mods[1], asset))
        conn.execute("INSERT INTO credit_events (user_id, amount, reason, created, project_id, top_id) VALUES (%s, -5, 'agent', now(), %s, %s)",
                     (ada, place, top))
    schema.downgrade(scratch, "0045")
    assert ("projects", "kind") not in columns() and ("assets", "source_asset_id") not in columns()
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT name FROM projects ORDER BY id").fetchall() == [("Film",), ("Module 2",), ("Ep 3",)]
        # what was kept or spent in Assets is back on the project's own canvas; nothing else moved
        assert sorted(conn.execute("SELECT name, project_id FROM assets").fetchall()) == sorted([("Asha", mods[1]), ("Asha", top), ("Maya", mods[0])])
        assert conn.execute("SELECT project_id FROM credit_events").fetchall() == [(top,)]
    schema.upgrade(scratch, "0046")
    assert ("projects", "kind") in columns()
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT COUNT(*) FROM projects WHERE kind = 'module'").fetchone()[0] == 3


def test_0046_downgrade_keeps_every_row_of_an_assets_place_on_module_1(scratch):  # noqa: F811
    """An agent tab, a conversation, a memory note, a board, a Director run, a limit request, a Claude session and an
    access request in Assets are all on Module 1 after the downgrade: a clash with Module 1's own is kept beside it under
    a name of its own (or closed when only one may be open), and nothing names a project that is gone."""
    schema.upgrade(scratch, "0046")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        q = lambda s, *a: conn.execute(s, a).fetchone()  # noqa: E731
        ada = q("INSERT INTO users (email, name, password_hash, created, credits) VALUES ('a@x.test', 'A', 'x', now(), 0) RETURNING id")[0]
        org = q("INSERT INTO organizations (ref, name, created, credits) VALUES ('ORGabcdefghijklm', 'N', now(), 10) RETURNING id")[0]
        top = q("INSERT INTO projects (user_id, name, created, ref, org_id) VALUES (%s, 'Film', now(), 'PRJabcdefghijklm', %s) RETURNING id", ada, org)[0]
        place = q("INSERT INTO projects (user_id, name, created, ref, parent_id, kind) VALUES (%s, 'Assets', now(), 'MODabcdefghijkl3', %s, 'assets') "
                  "RETURNING id", ada, top)[0]
        for where in (top, place):   # the same keys on Module 1 and in Assets: each a clash to keep
            conn.execute("INSERT INTO agent_turns (id, user_id, project_id, tab, started, state) VALUES (%s, %s, %s, 'tab1', now(), 'running')",
                         ("turn" + str(where).zfill(6), ada, where))
            conn.execute("INSERT INTO conversations (user_id, project_id, tab, updated) VALUES (%s, %s, 'tab1', now())", (ada, where))
            conn.execute("INSERT INTO user_memory (user_id, project_id, key, value, updated) VALUES (%s, %s, 'tone', %s, now())",
                         (ada, where, "warm" if where == place else "cool"))
            conn.execute("INSERT INTO run_state (user_id, run, path, value, updated) VALUES (%s, %s, 'plan', %s, now())",
                         (ada, "ep-{}".format(where), '"{}"'.format(where)))
            conn.execute("INSERT INTO boards (user_id, project_id, kind, data, updated) VALUES (%s, %s, 'canvas', %s, now())",
                         (ada, where, '{{"from": {}}}'.format(where)))
            conn.execute("INSERT INTO director_runs (id, user_id, project_id, created, status, data) VALUES (%s, %s, %s, 1, 'running', '{}')",
                         ("run" + str(where), ada, where))
            conn.execute("INSERT INTO limit_requests (org_id, user_id, project_id, period, amount, created, updated) "
                         "VALUES (%s, %s, %s, 'module', 5, now(), now())", (org, ada, where))
            conn.execute("INSERT INTO claude_sessions (ref, user_id, run, project_id, started, active) VALUES (%s, %s, 'r1', %s, now(), now())",
                         ("SES" + str(where).zfill(13), ada, where))
        conn.execute("INSERT INTO access_requests (project_id, module_id, user_id, created) VALUES (%s, %s, %s, now())", (top, place, ada))
    schema.downgrade(scratch, "0045")
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        rows = lambda s: sorted(conn.execute(s).fetchall())  # noqa: E731
        assert rows("SELECT id FROM projects") == [(top,)]
        assert rows("SELECT project_id, tab, state FROM agent_turns") == [(top, "tab1", "interrupted"), (top, "tab1", "running")]
        assert rows("SELECT project_id, tab FROM conversations") == [(top, "tab1"), (top, "tab1-assets")]
        assert rows("SELECT project_id, key, value FROM user_memory") == [(top, "assets/tone", "warm"), (top, "tone", "cool")]
        assert rows("SELECT run, path FROM run_state") == [("ep-{}".format(top), "assets/plan"), ("ep-{}".format(top), "plan")]
        assert rows("SELECT project_id, kind, data->>'from' FROM boards") == [(top, "assets-canvas", str(place)), (top, "canvas", str(top))]
        assert rows("SELECT project_id, status FROM director_runs") == [(top, "running"), (top, "stopped")]
        assert rows("SELECT project_id, state FROM limit_requests") == [(top, "waiting"), (top, "withdrawn")]
        assert rows("SELECT project_id, run FROM claude_sessions") == [(top, "r1"), (top, "r1-assets")]
        assert rows("SELECT project_id, module_id FROM access_requests") == [(top, top)]
        # nothing names a project that is gone, in any table (with or without a foreign key)
        for table, column in conn.execute("SELECT table_name, column_name FROM information_schema.columns c WHERE table_schema = 'public' "
                                          "AND column_name IN ('project_id', 'module_id', 'top_id') AND table_name IN (SELECT table_name "
                                          "FROM information_schema.tables WHERE table_type = 'BASE TABLE')").fetchall():
            assert conn.execute('SELECT COUNT(*) FROM "{0}" WHERE "{1}" IS NOT NULL AND "{1}" NOT IN (SELECT id FROM projects)'.format(
                table, column)).fetchone()[0] == 0, (table, column)
        assert rows("SELECT run FROM run_state WHERE run LIKE 'ep-%'") == [("ep-{}".format(top),)] * 2
