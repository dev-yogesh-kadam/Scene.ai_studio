"""Inside a module nothing is personal (31 Dec 2026, the user's rule): everyone let into a project uses every file of a
module by their role, whoever made it (a fork of a teammate's chat goes on with their files); a Viewer only looks; never
across modules or organizations. And the guard that keeps a refused file from being tried again and again."""

import asyncio

import pytest

from scene import kit, media, memory, sharing
from scene.api import workspace
from scene.db import as_everyone
from orgs_help import put_in_org, user_id
from test_api import ADMIN, after
from test_org_credits import CAT, DAN, EVE, grant, team
from test_sharing import BOB, as_
from test_schema import scratch  # noqa: F401 (a fixture)
from test_plans import studio  # noqa: F401 (a fixture)

pytestmark = pytest.mark.unfunded


def made_by(client, who, project, name="Dialogue", kind="audio", filename="dialogue.wav"):
    """A library item `who` made in `project`, with its file in their own folder."""
    db = client.app.state.db
    maker = user_id(client, who["email"])
    folder = client.app.state.outputs.folder(maker)
    folder.mkdir(parents=True, exist_ok=True)
    source = (["-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1"] if kind == "image"
              else ["-f", "lavfi", "-i", "sine=frequency=300:duration=3"])
    asyncio.run(media._ffmpeg("-loglevel", "error", *source, folder / filename))
    with as_everyone():
        return db.run("INSERT INTO generations (user_id, project_id, workflow, kind, name, filename, settings, context, created) "
                      "VALUES (?, ?, 'upload/file', ?, ?, ?, '{}', '{}', 1)", (maker, project, kind, name, filename))


@pytest.fixture
def north(client):
    """North Films (Ada its Owner, Bob a Manager, Cat a Creator, Dan a Viewer), its project Film opened to it as creator,
    with Bob's dialogue track in it."""
    north_ref, south_ref, film = team(client)
    grant(client, north_ref, 1000)
    put_in_org(client, north_ref, DAN, role="viewer")
    dialogue = made_by(client, BOB, film)
    return {"north": north_ref, "south": south_ref, "film": film, "dialogue": dialogue}


def test_a_creator_uses_a_teammates_file_and_what_they_make_is_theirs(client, north):
    as_(client, CAT)
    answer = client.post("/api/edit/film", json={"op": "slice", "audio": north["dialogue"], "f_in": 0, "f_out": 24,
                                                  "project_id": north["film"]})
    assert answer.status_code == 200, answer.text
    job = after(client, answer.json()["job"])
    assert job["status"] == "done", job["error"]
    with as_everyone():
        made = client.app.state.db.one("SELECT user_id, project_id FROM generations WHERE job_id = ?", (job["id"],))
    assert made["user_id"] == user_id(client, CAT["email"]) and made["project_id"] == north["film"]


def test_the_module_rule_by_role(client, north):
    db, item = client.app.state.db, north["dialogue"]
    cat, dan, eve = (user_id(client, who["email"]) for who in (CAT, DAN, EVE))
    assert sharing.module_item(db, cat, item)["id"] == item                       # a Creator uses it
    assert sharing.module_item(db, dan, item) is None                             # a Viewer may not use it...
    assert sharing.module_item(db, dan, item, need="viewer")["id"] == item        # ...but looks at it
    assert sharing.module_item(db, eve, item, need="viewer") is None              # someone outside: nothing
    assert sharing.module_item(db, cat, item, ("video",)) is None                 # the kind asked for
    assert kit.item_in_module(db, cat, north["film"], item)["id"] == item         # the agent of the module reads it
    assert sharing.item_file(client.app.state.outputs, sharing.module_item(db, cat, item)).is_file()   # in Bob's folder


def test_a_viewer_and_an_outsider_are_refused_by_the_film_tool(client, north):
    for who in (DAN, EVE):
        as_(client, who)
        answer = client.post("/api/edit/film", json={"op": "audio_check", "audio": north["dialogue"], "project_id": north["film"]})
        assert answer.status_code in (403, 404), (who["email"], answer.text)


def test_never_across_modules_nor_organizations(client, north):
    db = client.app.state.db
    cat = user_id(client, CAT["email"])
    as_(client, ADMIN)
    other = client.post("/api/projects", json={"name": "Other", "org": north["north"]}).json()["id"]
    with as_everyone():
        db.run("UPDATE projects SET org_open = 'creator' WHERE id = ?", (other,))
    assert sharing.module_item(db, cat, north["dialogue"], module=other) is None   # strictly its own module
    assert kit.item_in_module(db, cat, other, north["dialogue"]) is None
    assert kit.refusal(db, cat, north["dialogue"], "no") == kit.ELSEWHERE
    as_(client, EVE)   # South's file is never a source of North's work
    south_film = client.post("/api/projects", json={"name": "South film", "org": north["south"]}).json()["id"]
    south_item = made_by(client, EVE, south_film, name="South", filename="south.wav")
    put_in_org(client, north["south"], CAT, role="member")
    with as_everyone():
        db.run("UPDATE projects SET org_open = 'creator' WHERE id = ?", (south_film,))
    row = sharing.module_item(db, cat, south_item)
    assert row is not None and not sharing.source_fits(db, cat, row, north["film"])


def test_neuralcore_lists_and_reads_a_teammates_files(client, north):
    db = client.app.state.db
    cat = user_id(client, CAT["email"])
    made_by(client, BOB, north["film"], name="Bellini", kind="image", filename="bellini.png")
    rows = memory._project_items(db, cat, north["film"], 10)
    assert "Bellini" in [r["name"] for r in rows]
    entry = memory._item_entry(next(r for r in rows if r["name"] == "Bellini"), set())
    assert entry["_owner"] == user_id(client, BOB["email"])
    assert memory._project_items(db, user_id(client, EVE["email"]), north["film"], 10) == []   # outside: nothing
    assert [r["id"] for r in workspace._run_items(db, cat, north["film"], "")][:1]


def test_a_refused_file_is_found_in_any_part_of_a_call():
    assert workspace._item_ids({"op": "audio_check", "settings": {"audio": 1381}}) == [1381]
    assert workspace._item_ids({"inputs": [{"name": "a.mp4", "item": 1383}], "argv": ["-i", "a.mp4"]}) == [1383]
    assert workspace._item_ids({"steps": [{"uses": [{"item": 7, "slot": "1:audio"}]}]}) == []   # a plan, not a file use
    for words in ("The sound is not in your library.", "The clip is not here: it is in another module or project, or you "
                  "may only look at it here.", "It could not be looked at (the model cannot see it, or the file is gone)."):
        assert workspace.REFUSED_FILE.search(words)
    assert not workspace.REFUSED_FILE.search("The prompt is too long.")


def test_a_turn_blocked_by_refused_files_stops_and_is_not_asked_again(client, north, monkeypatch):
    told, results = [], []

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, thread=None, model=None, **kwargs):
        told.append(message)
        for _ in range(3):   # the same file the module doesn't hold, tried again and again
            results.append(str(await tools["film"]({"op": "audio_check", "settings": {"audio": 999999}})))
        return {"thought": "", "reply": "I couldn't open the dialogue.", "steps": [], "go_ahead": True,
                "tokens": {"prompt": 10, "answer": 5}, "model": await client.app.state.agent.pick_model(model)}
    monkeypatch.setattr(client.app.state.agent, "ask_with_tools", ask_with_tools)
    as_(client, CAT)
    answer = client.post("/api/agent/plan", json={"instruction": "Add the captions", "run": "tab1", "project_id": north["film"]})
    assert answer.status_code == 200, answer.text
    assert len(told) == 1                              # blocked: not asked again although it "went ahead"
    assert "Refused again" not in results[0] and "Refused again" in results[1] and "stop trying item 999999" in results[1]
    assert answer.json().get("continues") is False    # nor does a run go on by itself
