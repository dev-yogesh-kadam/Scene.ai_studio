"""Task 52B: which shots used a NeuralCore entry (scene/made_with.py): the lookup across modules, looks and copies; only
results a person may open count; a job keeps the entry's version and file it was made with; a replaced picture makes
the shots made with the old one "old" (known) or "before" (older results, by date); "Leave them" is kept for this
picture; deleting an entry leaves its shots. Measured on 20,000 results."""

import json
import time

from scene import kit, made_with
from scene.db import as_everyone
from test_agent_review import made
from test_core import add, module_of
from test_sharing import CAT, setup


def entry(client, owner_id, project, name, look_of=None, source=None):
    state = client.app.state
    with as_everyone():
        found = kit.add(state.db, state.assets_dir / str(owner_id), owner_id, project, b"\x89PNG" + name.encode() * 8,
                        name.lower().replace(" ", "_") + ".png", "image", name, "character")
        if look_of or source:
            state.db.run("UPDATE assets SET look_of = ?, source_asset_id = ? WHERE id = ?", (look_of, source, found))
    return found


def shot(client, owner_id, module, name, **settings):
    item = made(client, owner_id, name)
    with as_everyone():
        now = json.loads(client.app.state.db.one("SELECT settings FROM generations WHERE id = ?", (item,))["settings"])
        now.update(settings)
        client.app.state.db.run("UPDATE generations SET project_id = ?, settings = ?, created = to_timestamp(?) WHERE id = ?",
                                (module, json.dumps(now), time.time() + 1, item))   # made after the entry
    return item


def filename(client, asset):
    with as_everyone():
        return client.app.state.db.one("SELECT filename FROM assets WHERE id = ?", (asset,))["filename"]


def test_the_shots_made_with_an_entry_its_looks_and_its_copies_and_only_those_a_person_may_open(client):
    ada, film = setup(client)
    one, two = module_of(client, film), module_of(client, film, "Episode 2")
    other = client.post("/api/projects", json={"name": "Another film"}).json()["id"]
    maya = entry(client, ada["id"], one, "Maya")
    look = entry(client, ada["id"], one, "Maya rain", look_of=maya)
    copy = entry(client, ada["id"], two, "Maya", source=maya)
    first = shot(client, ada["id"], one, "Shot 1", review_refs=[{"asset": maya}])
    rain = shot(client, ada["id"], one, "Shot 2", review_refs=[{"id": 5}, {"asset": look}])
    there = shot(client, ada["id"], two, "Shot 3", asset_versions=[{"asset": copy, "version": 1, "file": filename(client, copy), "at": 1}])
    shot(client, ada["id"], one, "Not her", review_refs=[{"asset": 999999}])
    shot(client, ada["id"], other, "Elsewhere", review_refs=[{"asset": maya}])   # another project: never counted
    db = client.app.state.db
    # only the entry's own module counts (never across modules): Episode 2's copy and its shot are Episode 2's
    found = made_with.made_with(db, ada["id"], maya)
    assert found["used"] == 2 and {s["id"] for s in found["shots"]} == {first, rain} and found["old"] == 0
    assert there not in {s["id"] for s in found["shots"]}
    assert [s["id"] for s in made_with.made_with(db, ada["id"], copy)["shots"]] == [there]
    assert made_with.summary(db, ada["id"], one, [maya, look]) == {maya: {"used": 2, "old": 0}, look: {"used": 2, "old": 0}}
    # roles are the project's: Cat, added, sees them; Bob, in the organization but not in the project, sees none
    add(client, one, CAT, "viewer")
    with as_everyone():
        cat = db.one("SELECT id FROM users WHERE email = ?", (CAT["email"],))["id"]
    assert made_with.made_with(db, cat, maya)["used"] == 2 and made_with.made_with(db, bob_id(db), maya)["used"] == 0
    assert made_with.summary(db, bob_id(db), one, [maya]) == {}
    # never a sibling module's results, even one the person can open: Cat opens Episode 2 too, and Shot 3 is not Maya's
    assert there not in {s["id"] for s in made_with.made_with(db, cat, maya)["shots"]}
    # nor a deleted module's: Episode 2 in Recently deleted adds nothing to its copy's count, and Episode 1 deleted
    # counts nothing at all
    with as_everyone():
        db.run("UPDATE projects SET deleted = now() WHERE id = ?", (two,))
    assert made_with.made_with(db, ada["id"], copy)["used"] == 0 and made_with.summary(db, ada["id"], two, [copy]) == {}
    assert made_with.made_with(db, ada["id"], maya)["used"] == 2
    with as_everyone():
        db.run("UPDATE projects SET deleted = now() WHERE id = ?", (one,))
    assert made_with.made_with(db, ada["id"], maya)["used"] == 0 and made_with.summary(db, ada["id"], one, [maya]) == {}


def test_a_replaced_picture_makes_old_shots_known_or_by_date_and_leave_them_is_kept_for_it(client):
    ada, film = setup(client, members=False)
    one = module_of(client, film)
    maya = entry(client, ada["id"], one, "Maya")
    file_then = filename(client, maya)
    known = shot(client, ada["id"], one, "Known", asset_versions=[{"asset": maya, "version": 1, "file": file_then, "at": 1}])
    older = shot(client, ada["id"], one, "Older", review_refs=[{"asset": maya}])
    db = client.app.state.db
    with as_everyone():
        db.run("UPDATE generations SET created = to_timestamp(?) WHERE id IN (?, ?)", (time.time() + 5, known, older))
    assert made_with.made_with(db, ada["id"], maya)["old"] == 0
    # the picture is replaced (as "Use as new reference" and a retake of an agent's entry do: a new file, created now)
    with as_everyone():
        db.run("UPDATE assets SET filename = 'maya_v2.png', created = to_timestamp(?) WHERE id = ?", (time.time() + 10, maya))
    found = made_with.made_with(db, ada["id"], maya)
    by = {s["id"]: s for s in found["shots"]}
    assert found["old"] == 2 and by[known]["old"] and not by[known]["before"] and by[older]["before"] and not by[older]["old"]
    new = shot(client, ada["id"], one, "New", asset_versions=[{"asset": maya, "version": 1, "file": "maya_v2.png", "at": 2}])
    assert not {s["id"]: s for s in made_with.made_with(db, ada["id"], maya)["shots"]}[new]["old"]
    # an updated copy keeps its `created`: its change time is marked
    with as_everyone():
        db.run("UPDATE generations SET created = to_timestamp(?) WHERE id = ?", (time.time() + 20, older))
    assert not {s["id"]: s for s in made_with.made_with(db, ada["id"], maya)["shots"]}[older]["before"]
    made_with.mark_file(db, maya)
    with as_everyone():
        db.run("UPDATE assets SET facts = jsonb_set(facts, '{_file_at}', to_jsonb(?::float)) WHERE id = ?", (time.time() + 30, maya))
    assert {s["id"]: s for s in made_with.made_with(db, ada["id"], maya)["shots"]}[older]["before"]
    # Leave them: not offered again for this picture, offered again for the next one
    assert made_with.leave(db, maya)
    assert made_with.made_with(db, ada["id"], maya)["left"] and made_with.summary(db, ada["id"], one, [maya])[maya]["old"] == 0
    with as_everyone():
        db.run("UPDATE assets SET filename = 'maya_v3.png' WHERE id = ?", (maya,))
    assert not made_with.made_with(db, ada["id"], maya)["left"] and made_with.summary(db, ada["id"], one, [maya])[maya]["old"] == 3


def test_the_routes_say_used_and_leave_and_deleting_an_entry_leaves_its_shots(client):
    ada, film = setup(client, members=False)
    one = module_of(client, film)
    maya = entry(client, ada["id"], one, "Maya")
    item = shot(client, ada["id"], one, "Shot 1", review_refs=[{"asset": maya}])
    listed = client.get("/api/kit", params={"project": one}).json()["entries"]
    assert next(e for e in listed if e["id"] == maya)["used"] == {"used": 1, "old": 0}
    found = client.get("/api/kit/{}/used".format(maya)).json()
    assert found["used"] == 1 and found["shots"][0]["id"] == item and found["may_leave"] is True
    assert client.post("/api/kit/{}/used/leave".format(maya)).json() == {"ok": True}
    assert client.get("/api/kit/999999/used").status_code == 404
    assert client.delete("/api/kit/{}".format(maya)).json() == {"ok": True}
    with as_everyone():
        assert client.app.state.db.one("SELECT id FROM generations WHERE id = ?", (item,)) is not None   # the shot stays


def test_a_job_keeps_the_version_and_file_of_each_entry_it_is_made_with(client):
    ada, film = setup(client, members=False)
    one = module_of(client, film)
    maya = entry(client, ada["id"], one, "Maya")
    sent = {"workflow": "video/@seedance_2_5", "values": {"2:value": "Maya walks home."}, "project_id": one,
            "refs": {"ref_1": {"asset_id": maya}}, "asset_versions": [{"asset": maya, "file": "made-up.png"}]}
    found = client.post("/api/jobs", data={"settings": json.dumps(sent)})
    assert found.status_code == 200, found.text
    with as_everyone():
        kept = client.app.state.db.one("SELECT settings FROM jobs WHERE id = ?", (found.json()["id"],))["settings"]
    kept = kept if isinstance(kept, dict) else json.loads(kept)
    [used] = kept["asset_versions"]   # written by the studio, never taken from the caller
    assert (used["asset"], used["version"], used["file"]) == (maya, 1, filename(client, maya))


def test_twenty_thousand_results_are_looked_up_quickly(client):
    ada, film = setup(client, members=False)
    one = module_of(client, film)
    maya = entry(client, ada["id"], one, "Maya")
    db = client.app.state.db
    with as_everyone():
        db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, seconds, size, created, project_id) "
               "SELECT ?, 'video/@x', 'video', 'Shot ' || n, 'f' || n || '.mp4', '', "
               "jsonb_build_object('prompt', 'a shot', 'review_refs', jsonb_build_array(jsonb_build_object('asset', "
               "CASE WHEN n % 100 = 0 THEN ? ELSE 999999 END))), '{}', 1, 1, now() + interval '1 minute', ? FROM generate_series(1, 20000) n",
               (ada["id"], maya, one))
    started = time.perf_counter()
    found = made_with.made_with(db, ada["id"], maya)
    one_entry = time.perf_counter() - started
    started = time.perf_counter()
    made_with.summary(db, ada["id"], one, [maya])
    listing = time.perf_counter() - started
    print("made_with on 20,000 results: {:.3f} s; summary: {:.3f} s".format(one_entry, listing))
    assert found["used"] == 200 and one_entry < 2 and listing < 2


def bob_id(db):
    with as_everyone():
        return db.one("SELECT id FROM users WHERE email = 'bob@example.com'")["id"]
