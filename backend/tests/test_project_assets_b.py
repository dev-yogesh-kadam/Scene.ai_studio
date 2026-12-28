"""A project's Assets, Release B (Task 30, 27-project-assets.md): making assets inside Assets with the agent, "Newer
version" and Update in the modules, the module agent knowing the project's asset names, and the Scene Director looking
in the project's assets first. Fake and scripted models only: nothing paid is called."""

import asyncio
import json
import time

import pytest
from fastapi import HTTPException

from conftest import a_job
from orgs_help import org_balance, user_id
from scene import project_assets
from scene.api import director
from scene.db import as_everyone
from test_api import ADMIN
from test_module_limits import DAN, as_
from test_org_credits import EVE, db_of, grant
from test_project_assets import PNG, film_with_two_modules, kit_of, place_of, upload
from test_sharing import CAT


def told(monkeypatch, client, answer, seen):
    """The agent's model, scripted: it answers `answer` (a dict, or a function of the tools it is given) and keeps the
    messages it was sent in `seen`."""
    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, **kwargs):
        seen.append(message)
        return dict(await answer(tools) if callable(answer) else answer)
    monkeypatch.setattr(client.app.state.agent, "ask_with_tools", ask_with_tools)


def plan(client, project, text):
    found = client.post("/api/agent/plan", json={"instruction": text, "project_id": project})
    assert found.status_code == 200, found.text
    return found.json()


def made(client, place_or_module, user, name, kind="image", keep=None, variation=None, data=None):
    """A job's result recorded where it was made (Jobs._record), as a finished render records it."""
    job_id = "job-{}-{}".format(name.replace(" ", "-"), time.monotonic_ns())
    target = client.app.state.outputs.folder(user) / "{}.{}".format(job_id, {"image": "png", "audio": "mp3", "text": "txt"}[kind])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data or (PNG + job_id.encode()))
    settings = {"prompt": name, **({"keep": keep} if keep else {}), **({"variation": variation} if variation else {})}
    job = {"id": job_id, "user_id": user, "workflow": kind + "/x", "name": name, "summary": "", "started": 0,
           "project_id": place_or_module, "settings": settings}
    with as_everyone():
        a_job(db_of(client), job_id, user, kind + "/x")
    client.app.state.jobs._record(job, kind, target, {})


def assets_of(client, project, module=0):
    return client.get("/api/projects/{}/assets".format(project) + ("?module={}".format(module) if module else "")).json()


# ---------------------------------------------------------------- 1. the Assets agent


def test_the_assets_agent_is_told_where_it_is_and_offers_module_links_for_a_video(client, monkeypatch):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    upload(client, place, "Asha")
    seen = []
    told(monkeypatch, client, {"reply": "Videos are made in a module. Asha is ready for it.\n\n[[module:{}]] [[module:new]] [[module:99999]]".format(film),
                               "steps": []}, seen)
    found = plan(client, place, "now make a 15 s teaser of Asha on the rooftop")
    assert "Where you are: this project's Assets" in seen[0] and "Module 1 (id {})".format(film) in seen[0]
    assert "Project assets (" not in seen[0]   # in Assets the assets are its NeuralCore, not a list of names
    film_ref = client.get("/api/projects/{}".format(film)).json()["project"]["ref"]
    assert found["chips"]["module:{}".format(film)] == {"name": "Open Module 1", "kind": "module", "link": "/canvas/{}".format(film_ref)}
    assert found["chips"]["module:new"]["kind"] == "module-new" and found["chips"]["module:new"]["count"] == 2
    assert "module:99999" not in found["chips"] and "[[module:99999]]" not in found["reply"]   # not a module of this project
    # the model plans the video anyway: the server refuses every step, says why, and offers the module links itself
    seen.clear()
    told(monkeypatch, client, {"reply": "On it.", "steps": [
        {"tool": "generate", "workflow": "video/@seedance_2_5", "name": "Teaser", "prompt": "Asha on the rooftop.", "keep": {"as": "", "name": ""}},
        {"tool": "assemble", "name": "Final cut", "uses": [{"item": 1, "asset": 0, "slot": "clip"}]}]}, seen)
    refused = plan(client, place, "make the teaser and its final cut")
    assert refused["steps"] == [] and len(seen) == 1   # not asked again: video is refused here, not forgotten
    assert refused["reply"].startswith(project_assets.VIDEO_HERE) and "[[module:{}]] [[module:new]]".format(film) in refused["reply"]
    assert {"module:{}".format(film), "module:new"} <= set(refused["chips"])
    # nothing was queued, and the server refuses it whoever asks (Jobs.add, the plan runner)
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM jobs WHERE project_id = ?", (place,))["n"] == 0
    approve = client.post("/api/agent/plans", json={"steps": [{"name": "Teaser", "kind": "video", "settings": {"workflow": "video/x"}}],
                                                    "project_id": place})
    assert approve.status_code == 409 and "made in a module" in approve.json()["detail"]
    # in a module: no links to modules (they are taken out), and the agent is not told it is in Assets
    told(monkeypatch, client, {"reply": "Here. [[module:{}]]".format(ep2), "steps": []}, seen)
    there = plan(client, ep2, "hello")
    assert there["reply"] == "Here." and not any(k.startswith("module:") for k in there["chips"])
    assert "Where you are: this project's Assets" not in seen[-1]


def test_results_made_in_assets_land_as_assets_in_their_group_under_the_project_s_maker(client):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    ada, cat = user_id(client, ADMIN["email"]), user_id(client, CAT["email"])
    made(client, place, ada, "Ravi sheet", keep={"as": "character", "name": "Ravi"})
    made(client, place, cat, "Pune rooftop", keep={"as": "location", "name": "Pune rooftop"})   # a creator made it
    made(client, place, ada, "Narrator (Hindi)", kind="audio", data=b"ID3 voice")
    made(client, place, ada, "Launch script", kind="text", data=b"Scene 1. Rain.")
    made(client, place, ada, "Ravi sheet · v2", keep=None, variation={"n": 2, "of": 2})   # another take: not an asset
    made(client, ep2, ada, "A shot of a module")   # a module's result stays its library item only
    found = assets_of(client, film)
    assert sorted((e["name"], e["tag"]) for e in found["entries"]) == [
        ("Launch script", "script"), ("Narrator (Hindi)", "voice"), ("Pune rooftop", "background"), ("Ravi", "character")]
    with as_everyone():   # every one kept under the project's maker, whoever made it, as every asset is
        assert {r["user_id"] for r in db_of(client).all("SELECT user_id FROM assets WHERE project_id = ?", (place,))} == {ada}
    assert kit_of(client, ep2) == []
    # a retake under the same name is a newer version of the same asset; a look named "<asset> - <look>" is one too
    ravi = next(e for e in found["entries"] if e["name"] == "Ravi")
    assert ravi["version"] == 1
    made(client, place, ada, "Ravi again", keep={"as": "character", "name": "Ravi"})
    made(client, place, ada, "Ravi rain", keep={"as": "character", "name": "Ravi - rain-soaked"})
    again = next(e for e in assets_of(client, film)["entries"] if e["name"] == "Ravi")
    assert again["id"] == ravi["id"] and again["version"] == 3 and [l["variant"] for l in again["looks"]] == ["rain-soaked"]


# ---------------------------------------------------------------- 2. newer versions and Update


def test_a_newer_version_is_offered_never_applied_and_update_copies_it_free(client, monkeypatch):
    north, _, film, ep2 = film_with_two_modules(client)
    grant(client, north, 5000)
    place = place_of(client, film)["id"]
    ada = user_id(client, ADMIN["email"])
    asha = upload(client, place, "Asha")
    client.put("/api/kit/{}".format(asha["id"]), json={"about": "Lead. Rust raincoat, short hair."})
    for module in (film, ep2):
        assert client.post("/api/projects/{}/assets/use".format(film), json={"module": module, "assets": [asha["id"]]}).status_code == 200
    copy_1, copy_2 = kit_of(client, film)[0], kit_of(client, ep2)[0]
    assert "newer" not in copy_1 and copy_1["source_version"] == 2
    # what does not make a newer version: its name, its type, the same words again
    client.put("/api/kit/{}".format(asha["id"]), json={"name": "Asha", "type": "character", "about": "Lead. Rust raincoat, short hair."})
    assert assets_of(client, film)["entries"][0]["version"] == 2 and "newer" not in kit_of(client, film)[0]
    # a new look and new words: a newer version, offered in both modules, applied in neither
    made(client, place, ada, "Asha look 3", keep={"as": "character", "name": "Asha - mustard raincoat"})
    with as_everyone():   # the look described already (as the studio describes a new picture: no newer version for it)
        db_of(client).run("UPDATE assets SET about = 'Mustard raincoat.' WHERE project_id = ? AND look_of = ?", (place, asha["id"]))
    client.put("/api/kit/{}".format(asha["id"]), json={"about": "Lead. Mustard raincoat, short black hair."})
    entry = assets_of(client, film)["entries"][0]
    assert entry["version"] == 4
    for module, copy in ((film, copy_1), (ep2, copy_2)):
        now = kit_of(client, module)
        assert [e["id"] for e in now] == [copy["id"]] and now[0]["about"] == "Lead. Rust raincoat, short hair."   # nothing changed
        assert now[0]["newer"]["here"] == 2 and now[0]["newer"]["there"] == 4 and now[0]["newer"]["asset"] == asha["id"]
    # the asset page lists where each copy is used, with its version
    assert [(c["module"], c["version"], c["newer"]) for c in entry["copies"]] == [(film, 2, True), (ep2, 2, True)]
    # Update in Module 2: the file and fields again, its looks, the new version; no credits, no model reads anything
    looked = []

    async def describe(*args, **kwargs):
        looked.append(args)
        raise AssertionError("a paid model read a picture again")
    monkeypatch.setattr(client.app.state.agent, "describe", describe)
    before = org_balance(client, north)
    with as_everyone():
        events = db_of(client).one("SELECT COUNT(*) AS n FROM credit_events")["n"]
    updated = client.post("/api/kit/{}/update-copy".format(copy_2["id"]))
    assert updated.status_code == 200, updated.text
    now = kit_of(client, ep2)
    base = next(e for e in now if not e["look_of"])
    assert base["id"] == copy_2["id"] and base["about"] == "Lead. Mustard raincoat, short black hair." and "newer" not in base
    assert base["source_version"] == 4 and [e["variant"] for e in now if e["look_of"] == base["id"]] == ["mustard raincoat"]
    assert client.get("/api/kit/{}/file".format(base["id"])).status_code == 200
    assert org_balance(client, north) == before and not looked
    with as_everyone():
        assert db_of(client).one("SELECT COUNT(*) AS n FROM credit_events")["n"] == events
    # Module 1 still has its own until someone updates it; the asset page says so
    assert kit_of(client, film)[0]["newer"]["here"] == 2
    copies = {c["module"]: c for c in assets_of(client, film)["entries"][0]["copies"]}
    assert (copies[film]["version"], copies[film]["newer"], copies[ep2]["version"], copies[ep2]["newer"]) == (2, True, 4, False)
    # Update twice is the same copy, no second look
    assert client.post("/api/kit/{}/update-copy".format(copy_2["id"])).status_code == 200
    assert len(kit_of(client, ep2)) == 2
    # "Keep this one" hides the notice until the next version, and keeps what the module has
    assert client.post("/api/kit/{}/keep-copy".format(copy_1["id"])).status_code == 200
    kept = kit_of(client, film)[0]
    assert "newer" not in kept and kept["about"] == "Lead. Rust raincoat, short hair." and kept["source_version"] == 2
    assert assets_of(client, film)["entries"][0]["copies"][0]["offered"] is False
    client.put("/api/kit/{}".format(asha["id"]), json={"about": "Lead. Mustard raincoat, silver hoops."})
    assert kit_of(client, film)[0]["newer"]["there"] == 5 and kit_of(client, ep2)[0]["newer"]["here"] == 4
    # a module's own entry and the asset itself are never "copies" to update
    own = client.post("/api/kit", files={"file": ("m.png", PNG + b"mine", "image/png")}, data={"name": "Meera", "project_id": str(ep2)}).json()
    assert client.post("/api/kit/{}/update-copy".format(own["id"])).status_code == 404
    assert client.post("/api/kit/{}/update-copy".format(asha["id"])).status_code == 404


def test_update_and_keep_by_role_and_never_from_outside(client):
    _, south, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]})
    copy = kit_of(client, ep2)[0]
    client.put("/api/kit/{}".format(asha["id"]), json={"about": "New words."})
    with as_everyone():   # Dan, in no organization, a guest viewer of Film
        db_of(client).run("INSERT INTO project_members (project_id, user_id, role, created) VALUES (?, ?, 'viewer', ?)",
                          (film, user_id(client, DAN["email"]), time.time()))
    as_(client, DAN)   # a viewer: sees the notice, can't update or keep
    assert kit_of(client, ep2)[0]["newer"]["there"] == 2
    assert client.post("/api/kit/{}/update-copy".format(copy["id"])).status_code == 403
    assert client.post("/api/kit/{}/keep-copy".format(copy["id"])).status_code == 403
    as_(client, EVE)   # another organization: nothing, the same 404 as for nothing
    assert client.post("/api/kit/{}/update-copy".format(copy["id"])).status_code == 404
    assert client.post("/api/kit/{}/keep-copy".format(copy["id"])).status_code == 404
    assert client.get("/api/kit?project={}".format(ep2)).status_code == 404
    as_(client, CAT)   # a creator of the project: updates
    assert client.post("/api/kit/{}/update-copy".format(copy["id"])).status_code == 200
    assert kit_of(client, ep2)[0]["about"] == "New words."


# ---------------------------------------------------------------- 3. the module agent knows the project's asset names


def test_the_module_agent_knows_the_asset_names_and_takes_one_as_the_picker_does(client, monkeypatch):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    upload(client, place, "Pune rooftop", "location")
    upload(client, place, "Asha - wet", data=PNG + b"wet")   # a look: not a name of its own
    seen, said = [], []

    async def take_asha(tools):
        said.append(json.loads(await tools["book_save"]({"text": "Asha", "op": "character", "from_assets": "asha"})))
        said.append(json.loads(await tools["book_save"]({"text": "Asha", "op": "character", "from_assets": "Asha"})))
        said.append(await tools["book_save"]({"text": "Nobody", "op": "character", "from_assets": "Nobody"}))
        return {"reply": "Asha is in this module now.", "steps": []}
    told(monkeypatch, client, take_asha, seen)
    plan(client, ep2, "use Asha from the project assets")
    part = next(p for p in seen[0].split("\n\n") if p.startswith("Project assets ("))
    assert "Asha (character); Pune rooftop (location)." in part and "wet" not in part
    assert said[0]["copied"] is True and said[1]["copied"] is False and said[1]["asset"] == said[0]["asset"]   # one copy
    assert "No project asset is called" in said[2] and "Asha, Pune rooftop" in said[2]
    module_2 = kit_of(client, ep2)
    assert {e["id"] for e in module_2 if not e["look_of"]} == {said[0]["asset"]} and module_2[0]["source"] == asha["id"]
    # the picker after the agent: the same copy, never a second
    again = client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]}).json()
    assert again["added"] == [] and again["already"] == [said[0]["asset"]]
    # the part is small: names only, capped, and none in a project without assets
    names = project_assets.names_part(db_of(client), user_id(client, ADMIN["email"]), ep2)
    assert names == part and len(names) < 400
    with as_everyone():   # many more (straight into the place: uploads are limited to 60 in ten minutes)
        for n in range(60):
            db_of(client).run("INSERT INTO assets (user_id, name, tag, kind, filename, size, created, project_id) "
                              "VALUES (?, ?, 'character', 'image', 'x.png', 1, ?, ?)",
                              (user_id(client, ADMIN["email"]), "Extra character number {:02d}".format(n), time.time(), place))
    long = project_assets.names_part(db_of(client), user_id(client, ADMIN["email"]), ep2)
    assert len(long) <= project_assets.NAMES_CHARS + 300 and long.count("(character)") <= project_assets.MOST_NAMES and "; and more" in long
    with as_everyone():
        db_of(client).run("DELETE FROM assets WHERE project_id = ?", (place,))
    assert project_assets.names_part(db_of(client), user_id(client, ADMIN["email"]), ep2) == ""
    told(monkeypatch, client, {"reply": "Hello.", "steps": []}, seen)
    plan(client, ep2, "hello")   # a project with no assets: the part is not sent at all
    assert "Project assets (" not in seen[-1]


def test_who_is_told_the_asset_names_and_who_may_take_or_update(client):
    """Someone with no access to the project is told no names and takes nothing; a project Viewer is told the names but
    takes nothing and updates nothing. (Sharing one module alone does not exist yet: a module's people are its
    project's. names_part and take_by_name ask about the project's Assets itself, so such a guest would get nothing.)"""
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]})
    copy = kit_of(client, ep2)[0]
    client.put("/api/kit/{}".format(asha["id"]), json={"about": "New words."})
    db, folder = db_of(client), client.app.state.assets_dir
    eve, dan = user_id(client, EVE["email"]), user_id(client, DAN["email"])
    # no access (another organization's person): no names, and taking is the same 404 as for nothing
    assert project_assets.names_part(db, eve, ep2) == ""
    with pytest.raises(HTTPException) as refused:
        project_assets.take_by_name(db, folder, eve, ep2, "Asha")
    assert refused.value.status_code == 404
    # a project Viewer (Dan, a guest of Film): the names, but no take and no Update or Keep
    with as_everyone():
        db.run("INSERT INTO project_members (project_id, user_id, role, created) VALUES (?, ?, 'viewer', ?)", (film, dan, time.time()))
    assert "Asha (character)" in project_assets.names_part(db, dan, ep2)
    with pytest.raises(HTTPException) as refused:
        project_assets.take_by_name(db, folder, dan, ep2, "Asha")
    assert refused.value.status_code == 403
    as_(client, DAN)
    assert client.post("/api/kit/{}/update-copy".format(copy["id"])).status_code == 403
    assert client.post("/api/kit/{}/keep-copy".format(copy["id"])).status_code == 403
    assert client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]}).status_code == 403


# ---------------------------------------------------------------- review fixes: money, names, versions, edits


def test_a_retake_then_update_never_pays_to_read_the_copy_again(client, monkeypatch):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    ada = user_id(client, ADMIN["email"])
    made(client, place, ada, "Asha sheet", keep={"as": "character", "name": "Asha"})
    asha = assets_of(client, film)["entries"][0]
    with as_everyone():   # described, with facts noted of it
        db_of(client).run("UPDATE assets SET about = 'Rust raincoat.', facts = '{\"coat\": \"rust\"}' WHERE id = ?", (asha["id"],))
    client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha["id"]]})
    looked = []

    async def describe(picture, name, kind, **kwargs):
        looked.append(name)
        return "A woman in a raincoat."
    monkeypatch.setattr(client.app.state.agent, "describe", describe)
    made(client, place, ada, "Asha again", keep={"as": "character", "name": "Asha"})   # a retake: a new picture
    with as_everyone():
        row = db_of(client).one("SELECT about, facts, version FROM assets WHERE id = ?", (asha["id"],))
    assert row["about"] == "" and not row["facts"] and row["version"] == 2   # the old words and facts went with the old picture
    copy = kit_of(client, ep2)[0]
    assert client.post("/api/kit/{}/update-copy".format(copy["id"])).status_code == 200
    for _ in range(3):   # the module's NeuralCore looked at again and again: the copy is never read by a model
        assert client.get("/api/kit?project={}".format(ep2)).status_code == 200
        time.sleep(0.2)
    from scene import memory
    book = memory.book(db_of(client), ada, ep2)
    assert any(e.get("asset") == copy["id"] for e in book)
    assert asyncio.run(memory.describe_missing(client.app.state, ada, book)) == 0
    assert looked == []   # describe was never called for the copy (nor anything else of the module)
    with as_everyone():
        copied = db_of(client).one("SELECT about FROM assets WHERE id = ?", (copy["id"],))
    assert copied["about"] == ""   # nothing paid wrote words into the copy
    # once the asset is described, the copy shows its words (until an Update copies them)
    with as_everyone():
        db_of(client).run("UPDATE assets SET about = 'Mustard raincoat.' WHERE id = ?", (asha["id"],))
    assert kit_of(client, ep2)[0]["about"] == "Mustard raincoat." and looked == []


def test_results_without_keep_never_overwrite_each_other_and_a_named_one_is_a_new_version(client):
    _, _, film, _ = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    ada = user_id(client, ADMIN["email"])
    made(client, place, ada, "Portrait")
    made(client, place, ada, "Portrait")
    names = sorted(e["name"] for e in assets_of(client, film)["entries"])
    assert names == ["Portrait", "Portrait 2"]
    # an uploaded asset, then a result the agent named so: its newer version, never a second "Asha"
    asha = upload(client, place, "Asha")
    made(client, place, ada, "Asha sheet", keep={"as": "character", "name": "asha"})
    found = [e for e in assets_of(client, film)["entries"] if e["name"].lower() == "asha"]
    assert [(e["id"], e["version"]) for e in found] == [(asha["id"], 2)]
    with as_everyone():
        assert db_of(client).one("SELECT made_from FROM assets WHERE id = ?", (asha["id"],))["made_from"]
    # a name of another type is another asset
    made(client, place, ada, "Asha voice", kind="audio", keep={"as": "voice", "name": "Asha"}, data=b"ID3 v")
    assert sorted(e["tag"] for e in assets_of(client, film)["entries"] if e["name"] == "Asha") == ["character", "voice"]


def test_the_project_picture_is_the_one_changed_last(client):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    ada = user_id(client, ADMIN["email"])
    made(client, place, ada, "Asha sheet", keep={"as": "character", "name": "Asha"})
    asha = assets_of(client, film)["entries"][0]["id"]
    made(client, place, ada, "Asha wet", keep={"as": "character", "name": "Asha - wet"})
    look = assets_of(client, film)["entries"][0]["looks"][0]["id"]
    client.post("/api/projects/{}/assets/use".format(film), json={"module": ep2, "assets": [asha]})
    made(client, place, ada, "Asha look 3", keep={"as": "character", "name": "Asha - wet"})   # the look changed
    assert kit_of(client, ep2)[0]["newer"]["file_there"] == look
    made(client, place, ada, "Asha again", keep={"as": "character", "name": "Asha"})   # then the base itself
    assert kit_of(client, ep2)[0]["newer"]["file_there"] == asha


def test_update_asks_first_when_the_copy_was_changed_in_the_module(client):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    asha = upload(client, place, "Asha")
    for module in (film, ep2):
        client.post("/api/projects/{}/assets/use".format(film), json={"module": module, "assets": [asha["id"]]})
    plain, edited = kit_of(client, film)[0], kit_of(client, ep2)[0]
    client.put("/api/kit/{}".format(edited["id"]), json={"use_note": "Only in the night scenes."})   # changed in Module 2
    client.put("/api/kit/{}".format(asha["id"]), json={"about": "Lead. Mustard raincoat."})
    assert kit_of(client, film)[0]["newer"]["edited"] is False
    assert kit_of(client, ep2)[0]["newer"]["edited"] is True
    # an unchanged copy updates as before
    assert client.post("/api/kit/{}/update-copy".format(plain["id"])).status_code == 200
    # a changed one is not replaced until the person says so
    asked = client.post("/api/kit/{}/update-copy".format(edited["id"]))
    assert asked.status_code == 409 and asked.json()["detail"] == "Updating replaces the changes made here to Asha."
    assert kit_of(client, ep2)[0]["use_note"] == "Only in the night scenes."
    done = client.post("/api/kit/{}/update-copy".format(edited["id"]), json={"confirm": True})
    assert done.status_code == 200, done.text
    now = kit_of(client, ep2)[0]
    assert now["about"] == "Lead. Mustard raincoat." and now["use_note"] == "" and "newer" not in now
    # the fingerprint is the studio's own: never in what the agent reads of the copy
    from scene import memory
    assert all("_taken" not in json.dumps(e) for e in memory.book_for_model(memory.book(db_of(client), user_id(client, ADMIN["email"]), ep2)))


# ---------------------------------------------------------------- 4. the Scene Director looks in the assets first


def test_the_director_is_given_the_project_s_assets_and_told_to_look_there_first(client):
    _, _, film, ep2 = film_with_two_modules(client)
    place = place_of(client, film)["id"]
    upload(client, place, "Asha")
    client.put("/api/kit/{}".format(assets_of(client, film)["entries"][0]["id"]), json={"about": "Lead, mustard raincoat."})
    upload(client, place, "Pune rooftop", "location")
    catalogue = director.project_context(db_of(client), user_id(client, ADMIN["email"]), film, "make a teaser")
    assets = next(c for c in catalogue if c.get("assets"))
    assert assets["project_assets"] == [{"name": "Asha", "type": "character", "note": "Lead, mustard raincoat."},
                                        {"name": "Pune rooftop", "type": "location"}]
    assert all("project_assets" not in c for c in catalogue if not c.get("assets"))
    assert "Look there first" in director.SYSTEM and "project_assets" in director.SYSTEM
    assert place not in director.children(db_of(client), user_id(client, ADMIN["email"]), film)
