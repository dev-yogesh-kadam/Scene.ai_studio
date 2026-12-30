"""Canvas placement (placement.py): numbered shots, boards made by name on first use, stacks of re-renders on a board;
and the resolutions an admin switches off for a kind or a workflow (credits.allowed_resolutions, fit_resolution)."""

from orgs_help import delete_for_good  # Task 55: a deleted project goes to Recently deleted first
import asyncio
import json

import pytest
from fastapi import HTTPException

from scene import db as database, placement
from scene.api import studio
from scene.comfy import workflows
from test_api import JOB, console, post_job, register

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def project(client, name="Film"):
    return client.post("/api/projects", json={"name": name}).json()["id"]


def finish(client, tmp_path, user_id, project_id, name, workflow="image/z", made_kind="image", size=None, **settings):
    """A job that has just finished, recorded as jobs.py records one. Returns the id of the library item it made.
    made_kind: what it made ("video", "audio"); size: its frame (width, height), as an edit's context has it."""
    target = tmp_path / (name + ".png")
    target.write_bytes(PNG)
    job = {"id": name, "user_id": user_id, "workflow": workflow, "name": name, "summary": "", "started": 0,
           "project_id": project_id, "settings": dict(settings)}
    client.app.state.db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, project_id) "
                            "VALUES (?, ?, ?, ?, 'image', '{}', 'running', 0, ?) ON CONFLICT (id) DO NOTHING",
                            (name, user_id, name, workflow, project_id))   # a result is always its job's
    client.app.state.jobs._record(job, made_kind, target, {"width": size[0], "height": size[1]} if size else {})
    return client.app.state.db.one("SELECT id FROM generations WHERE job_id = ?", (name,))["id"]


def test_the_settings_of_a_placement_are_cleaned():
    assert placement.clean_shot_number(3) == 3 and placement.clean_shot_number(" 12 ") == 12
    assert placement.clean_shot_number(0) is None and placement.clean_shot_number(True) is None
    assert placement.clean_shot_number(1000) is None and placement.clean_shot_number("two") is None
    assert placement.clean_board("  characters ") == "Characters"   # the usual names keep their spelling
    assert placement.clean_board("Mood   board") == "Mood board" and placement.clean_board("<b>") == "b"
    assert placement.clean_board("") is None and placement.clean_board(5) is None
    assert len(placement.clean_board("x" * 90)) == placement.MAX_NAME
    assert placement.clean_group("step 3!") == "step3" and placement.clean_group(None) is None
    # What a result is a version of: its group, else its shot, else its place in the state, else its number.
    assert placement.group_of({"placement_group": "final", "shot": {"id": "s1"}}, 9) == "final"
    assert placement.group_of({"shot": {"id": "s1", "take": 2}, "shot_number": 4}, 9) == "shot:s1"
    assert placement.group_of({"save_to_state": "/videos/3"}, 9) == "state:/videos/3"
    assert placement.group_of({"shot_number": 4}, 9) == "number:4"
    assert placement.group_of({}, 9) == "item:9"


def test_a_board_is_made_on_first_use_and_a_re_render_stacks_on_it(client, tmp_path):
    me = register(client)
    film = project(client)
    hero = finish(client, tmp_path, me["id"], film, "hero", board="characters", placement_group="maya")
    assert client.get("/api/library/placement?project=%d" % film).json()["boards"][0]["name"] == "Characters"
    final = finish(client, tmp_path, me["id"], film, "cut1", board="Outputs", shot={"id": "s1", "take": 1}, shot_number=1)
    again = finish(client, tmp_path, me["id"], film, "cut2", board="Outputs", shot={"id": "s1", "take": 2}, shot_number=1)
    other = finish(client, tmp_path, me["id"], film, "cut3", board="Outputs", shot={"id": "s2", "take": 1}, shot_number=2)
    plain = finish(client, tmp_path, me["id"], film, "plain")   # names no board: the canvas puts it in a shot row
    mood = finish(client, tmp_path, me["id"], film, "mood", board="Mood board")

    shown = client.get("/api/library/placement?project=%d" % film).json()
    assert shown["names"] == list(placement.BOARDS)
    boards = {b["name"]: b["stacks"] for b in shown["boards"]}
    assert list(boards) == ["Characters", "Outputs", "Mood board"]   # in the order they were first used
    assert boards["Characters"] == [{"group": "maya", "items": [hero]}]
    # The re-render of shot s1 is on top of the first; shot s2 is a card of its own.
    assert [(s["group"], s["items"], s["shot_number"]) for s in boards["Outputs"]] == [("shot:s1", [again, final], 1), ("shot:s2", [other], 2)]
    assert boards["Mood board"] == [{"group": "item:%d" % mood, "items": [mood]}]
    assert all(plain not in s["items"] for stacks in boards.values() for s in stacks)

    # A deleted take leaves its stack; the stack that is left empty goes, the board stays.
    client.delete("/api/library/%d" % again)
    client.delete("/api/library/%d" % mood)
    boards = {b["name"]: b["stacks"] for b in client.get("/api/library/placement?project=%d" % film).json()["boards"]}
    assert boards["Outputs"][0]["items"] == [final] and boards["Mood board"] == []


def test_the_whole_film_goes_on_final_video_and_a_new_cut_stacks_on_it(client, tmp_path):
    me = register(client)
    film = project(client)
    first = finish(client, tmp_path, me["id"], film, "film1", workflow="edit/film", run="abcdefghijkl")
    again = finish(client, tmp_path, me["id"], film, "film2", workflow="edit/assemble", board="Outputs")   # Outputs: still its own board
    finish(client, tmp_path, me["id"], film, "trim1", workflow="edit/trim")   # a working file: on no board
    boards = client.get("/api/library/placement?project=%d" % film).json()["boards"]
    assert [b["name"] for b in boards] == ["Final video"]
    assert boards[0]["stacks"] == [{"group": "final", "items": [again, first]}]
    named = finish(client, tmp_path, me["id"], film, "film3", workflow="edit/film", board="Cuts")   # a board it names wins
    assert [b["name"] for b in client.get("/api/library/placement?project=%d" % film).json()["boards"]] == ["Final video", "Cuts"]
    assert named


def test_a_finished_cut_made_with_ffmpeg_stacks_on_final_video_and_is_listed(client, tmp_path):
    """Task 29 Fix 4.5: "Final Diwali cut v2", made by the agent's own ffmpeg command in a chat, reached neither the
    module's canvas nor its Final video board: it was filed as a working file of the chat's run. Only a finished cut
    (an edit that makes one: ffmpeg, film, assemble) that is a video stacks there, and a cut of another shape is a
    card of its own; a picture or a voiceover naming Final video is a card of its own too."""
    me = register(client)
    film = project(client)
    run = "abcdefghijkl"
    wide, tall = (1920, 1080), (1080, 1920)
    first = finish(client, tmp_path, me["id"], film, "cut1", workflow="edit/assemble", made_kind="video", size=wide, run=run)
    again = finish(client, tmp_path, me["id"], film, "cut2", workflow="edit/ffmpeg", made_kind="video", size=wide, run=run,
                   board="final video")
    trim = finish(client, tmp_path, me["id"], film, "trim2", workflow="edit/ffmpeg", made_kind="video", run=run)   # a working file
    reel = finish(client, tmp_path, me["id"], film, "reel1", workflow="edit/ffmpeg", made_kind="video", size=tall,
                  board="Final video")
    reel2 = finish(client, tmp_path, me["id"], film, "reel2", workflow="edit/ffmpeg", made_kind="video", size=(720, 1280),
                   board="Final video")
    still = finish(client, tmp_path, me["id"], film, "still1", workflow="edit/ffmpeg", made_kind="image", board="Final video")
    voice = finish(client, tmp_path, me["id"], film, "voice1", workflow="audio/speech", made_kind="audio", board="Final video")
    poster = finish(client, tmp_path, me["id"], film, "poster1", workflow="image/z", board="Final video")
    boards = client.get("/api/library/placement?project=%d" % film).json()["boards"]
    assert [b["name"] for b in boards] == ["Final video"]
    stacks = {s["group"]: s["items"] for s in boards[0]["stacks"]}
    assert stacks["final"] == [again, first]                 # v2 on top of the first cut
    assert stacks["final:9x16"] == [reel2, reel]             # a portrait cut is a card of its own, its versions on it
    for alone in (still, voice, poster):
        assert stacks["item:%d" % alone] == [alone]          # names Final video, but is no cut: never a take of one
    assert len(stacks) == 5
    listed = [i["id"] for i in client.get("/api/library", params={"project": film}).json()["items"]]
    assert again in listed and first in listed and reel in listed and trim not in listed
    assert placement.final_group(1080, 1080) == "final:1x1" and placement.final_group(None, 0) == "final"


def test_a_runs_film_is_listed_and_its_working_files_are_not(client, tmp_path):
    me = register(client)
    film = project(client)
    run = "abcdefghijkl"
    whole = finish(client, tmp_path, me["id"], film, "film1", workflow="edit/film", run=run)
    placed = finish(client, tmp_path, me["id"], film, "subs1", workflow="edit/subtitles", run=run, board="Outputs")
    trim = finish(client, tmp_path, me["id"], film, "trim1", workflow="edit/trim", run=run)
    listed = lambda **params: [i["id"] for i in client.get("/api/library", params=params).json()["items"]]
    assert set(listed(project=film)) == {whole, placed}
    assert listed(run=run) == [trim]
    # a film made before this was filed under its run, and comes back when the studio starts
    client.app.state.db.run("UPDATE generations SET run = ? WHERE id = ?", (run, whole))
    assert whole not in listed(project=film)
    database._films_shown(client.app.state.db)
    assert whole in listed(project=film)


def test_placement_is_the_project_owners_and_goes_with_the_project(client, tmp_path):
    me = register(client)
    film, other = project(client), project(client, "Other")
    finish(client, tmp_path, me["id"], film, "a", board="Props")
    assert client.get("/api/library/placement?project=%d" % other).json()["boards"] == []
    assert client.get("/api/library/placement?project=999").status_code == 404
    row = client.app.state.db.one("SELECT user_id FROM boards WHERE kind = 'placement' AND project_id = ?", (film,))
    assert row["user_id"] == me["id"]
    delete_for_good(client, film)
    assert client.app.state.db.one("SELECT 1 FROM boards WHERE kind = 'placement' AND project_id = ?", (film,)) is None


def test_a_job_keeps_its_shot_number_and_board_cleaned(client):
    register(client)
    job_id = post_job(client, shot_number="4", board="  outputs ", placement_group="shot 4", shot={"id": "S4", "take": 2}).json()["id"]
    settings = next(j for j in client.get("/api/jobs").json()["jobs"] if j["id"] == job_id)["settings"]
    assert (settings["shot_number"], settings["board"], settings["placement_group"]) == (4, "Outputs", "shot4")
    assert settings["shot"] == {"id": "s4", "take": 2}
    job_id = post_job(client, shot_number=-1, board=12).json()["id"]
    settings = next(j for j in client.get("/api/jobs").json()["jobs"] if j["id"] == job_id)["settings"]
    assert settings["shot_number"] is None and settings["board"] is None


# ---------------------------------------------------------------- resolutions switched off

def test_switched_off_resolutions_step_down_or_up(client):
    credits = client.app.state.credits
    assert credits.allowed_resolutions("video/x") == [480, 720, 768, 1080]
    credits.set_resolutions_off("video", ["1080"])
    credits.set_resolutions_off("video/x", ["720", "nonsense"])
    assert credits.resolutions_off() == {"video": ["1080"], "video/x": ["720"]}
    assert credits.allowed_resolutions("video/x") == [480] and credits.allowed_resolutions("video/y") == [480, 720, 768]
    assert credits.allowed_resolutions("image/z") == [480, 720, 768, 1080]   # another kind is not touched
    assert credits.fit_resolution("video/y", 720) == (720, "")
    used, note = credits.fit_resolution("video/y", 1080)
    assert used == 768 and note == "1080p is switched off for this workflow, so it is made at 768p."
    assert credits.fit_resolution("video/y", 1080, [480, 720, 1080])[0] == 720
    assert credits.fit_resolution("video/x", 720)[0] == 480
    credits.set_resolutions_off("video/x", ["480", "720"])
    assert credits.fit_resolution("video/x", 1440, [480, 1080, 1440]) == (1440, "")   # a size with no tier is not switched
    credits.set_resolutions_off("video", [])
    assert credits.fit_resolution("video/x", 480)[0] == 1080   # nothing below: the smallest above
    credits.set_resolutions_off("video", ["1080"])
    with pytest.raises(ValueError):
        credits.fit_resolution("video/x", 480)
    credits.set_resolutions_off("video/x", [])
    assert credits.resolutions_off() == {"video": ["1080"]}


SEEDANCE = "video/@seedance_2_5"   # JOB's model: 480p, 720p and 1080p


def test_a_job_at_a_resolution_switched_off_is_made_at_the_next_and_says_so(client):
    register(client)   # the first account: the admin
    desk = console(client)
    desk.get("/api/admin/workflows")   # the console's Workflows section, as it opens
    assert desk.put("/api/admin/workflows/resolutions", json={"key": SEEDANCE, "off": ["1080"]}).json() == \
        {"key": SEEDANCE, "off": ["1080"]}
    assert desk.put("/api/admin/workflows/resolutions", json={"key": "video", "off": ["480", "720", "1080"]}).status_code == 400
    assert desk.put("/api/admin/workflows/resolutions", json={"key": "video/nope", "off": []}).status_code == 404
    assert desk.put("/api/admin/workflows/resolutions", json={"key": "video", "off": ["2160"]}).status_code == 400
    assert desk.get("/api/admin/workflows/resolutions").json()["off"] == {SEEDANCE: ["1080"]}
    report = desk.get("/api/admin/workflows").json()
    assert next(w for w in report["workflows"] if w["id"] == SEEDANCE)["resolutions_off"] == ["1080"]

    form = client.get("/api/workflows/video/@seedance_2_5").json()
    assert form["resolutions"] == [480, 720] and form["resolutions_off"] == [1080]
    asked = dict(JOB, options={**JOB["options"], "resolution": "1080p"})
    quote = client.post("/api/estimate", json=asked).json()
    assert quote["resolution_note"] == "1080p is switched off for this workflow, so it is made at 720p."
    reply = post_job(client, options=asked["options"]).json()
    assert reply["resolution_note"] == quote["resolution_note"]
    settings = next(j for j in client.get("/api/jobs").json()["jobs"] if j["id"] == reply["id"])["settings"]
    assert settings["options"]["resolution"] == "720p" and settings["resolution_note"] == reply["resolution_note"]
    assert post_job(client).json()["resolution_note"] == ""   # 720p, JOB's, is on


def test_a_models_resolutions_can_be_switched_off_on_a_studio_just_started(client):
    register(client)
    assert console(client).put("/api/admin/workflows/resolutions", json={"key": SEEDANCE, "off": ["1080"]}).status_code == 200


def test_a_models_resolution_steps_down_for_its_kind_too(client):
    state = client.app.state
    schema = workflows.describe(asyncio.run(state.catalog.load(SEEDANCE)))
    assert schema["resolution_option"]["id"] == "resolution"
    state.credits.set_resolutions_off("video", ["720"])
    settings = {"options": {"resolution": "720p"}}
    assert studio.fit_resolution(state, schema, settings) == "720p is switched off for this workflow, so it is made at 480p."
    assert settings["options"]["resolution"] == "480p" and settings["resolution_note"]
    settings = {"options": {"resolution": "1080p"}}
    assert studio.fit_resolution(state, schema, settings) == "" and settings["options"]["resolution"] == "1080p"
    assert "resolution_note" not in settings
    state.credits.set_resolutions_off("video", ["480", "720", "1080"])   # (the console refuses this; the studio says so)
    with pytest.raises(HTTPException):
        studio.fit_resolution(state, schema, {"options": {"resolution": "720p"}})
    speech = workflows.describe(asyncio.run(state.catalog.load("audio/@speech")))
    assert speech["resolutions"] == [] and studio.fit_resolution(state, speech, {}) == ""   # no resolution to change
