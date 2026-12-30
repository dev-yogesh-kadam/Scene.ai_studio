"""The shot board: camera fields said in the prompt, a shot id on every generation, takes of a shot."""

import pytest
from orgs_help import into_quick
from scene import camera, memory
from test_agent_conversation import STEP, model
from test_api import register



# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

def test_camera_fields_become_prompt_words_once():
    cam = camera.clean({"shot_size": "CU", "angle": "low", "move": "push in", "end_state": "she ends kneeling", "x": 1})
    assert cam == {"shot_size": "CU", "angle": "low", "move": "push in", "end_state": "she ends kneeling"}
    said = camera.apply("A girl opens a door.", cam)
    assert "close-up shot" in said and "low angle looking up" in said and "slow push in" in said
    assert said.endswith("At the end: she ends kneeling.")
    # words the prompt already has are not added again
    again = camera.apply("A close-up of a girl, slow push in on her face.", dict(cam, end_state=""))
    assert again.count("close-up") == 1 and "push in" in again and "slow push in on" in again and "Camera: low angle" in again
    assert camera.clean({"shot_size": "nonsense"})["shot_size"] == ""
    assert camera.apply("A still.", {"shot_size": "WS", "move": "pan"}, "image") == "A still. Camera: wide shot."
    assert camera.apply("", cam) == ""


def test_camera_words_keep_to_a_prompt_laid_out_in_parts():
    cam = {"shot_size": "MS", "angle": "", "move": "push in", "end_state": "she sits"}
    parts = "ACTION: She walks in.\nCAMERA: handheld, 35mm.\nAUDIO: rain."
    said = camera.apply(parts, cam)
    assert "CAMERA: handheld, 35mm; medium shot, slow push in.\nAUDIO: rain." in said and said.endswith("\nAt the end: she sits.")
    beats = "GOAL\nShe sits.\n\nSHOTS\n[0-3s] wide shot → she sits → static\n\nEND STATE\nShe sits at the table."
    assert camera.apply(beats, cam) == beats   # the beats carry the camera, and the end has its own part


def test_a_planned_shot_has_an_id_and_the_camera_in_its_prompt(client, monkeypatch):
    register(client)
    model(monkeypatch, client, {"thought": "", "reply": "One shot.", "steps": [dict(STEP, shot_size="WS", angle="high", move="crane", end_state="the camera above the roofs")]})
    plan = client.post("/api/agent/plan", json={"instruction": "a wide shot of a town"}).json()
    step = plan["steps"][0]
    assert step["camera"]["shot_size"] == "WS" and step["camera"]["move"] == "crane"
    assert "wide shot" in step["prompt"] and "crane move" in step["prompt"] and "the camera above the roofs" in step["prompt"]
    assert step["shot_id"] and step["settings"]["shot"] == {"id": step["shot_id"], "take": 1}


def test_shot_clean_keeps_only_an_id_and_a_take():
    assert memory.clean_shot({"id": "AB12-cd!", "take": 2, "x": 1}) == {"id": "ab12-cd", "take": 2}
    assert memory.clean_shot({"id": "a", "take": 99}) == {"id": "a", "take": 1}
    assert memory.clean_shot({"id": ""}) is None and memory.clean_shot("x") is None


def test_storyboard_then_animate_then_reroll(client, monkeypatch):
    me = register(client)
    shots = [dict(STEP, name="Shot %d" % n, shot_size="WS") for n in (1, 2)]
    model(monkeypatch, client, {"thought": "", "reply": "Two shots.", "steps": shots})
    plan = client.post("/api/agent/plan", json={"instruction": "a film"}).json()
    assert all(s["proposal"]["workflow"] == "video/@seedance_2_5" for s in plan["steps"])
    sent = [{"shot_id": s["shot_id"], "proposal": s["proposal"]} for s in plan["steps"]]
    board = client.post("/api/agent/storyboard", json={"shots": sent})
    assert board.status_code == 200, board.text
    stills = board.json()["steps"]
    assert len(stills) == 2 and all(s["stage"] == "still" and s["proposal"] for s in stills)
    assert [s["shot_id"] for s in stills] == [s["shot_id"] for s in plan["steps"]]
    assert stills[0]["name"].startswith("Still · Shot 1") and "wide shot" in stills[0]["prompt"]
    assert board.json()["total"] == sum(s["credits"] for s in stills)
    assert client.post("/api/agent/storyboard", json={"shots": []}).status_code == 400
    # animate: a still that is not the user's is left out, a real one starts its clip
    still = into_quick(client, client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, created) "
        "VALUES (?, 'image/@nano_banana_pro', 'image', 'Still · Shot 1', 'x.png', '', '{}', '{\"width\": 720, \"height\": 1280}', 1)", (me["id"],)))
    animated = client.post("/api/agent/animate", json={"shots": [
        {"shot_id": sent[0]["shot_id"], "item": still, "proposal": sent[0]["proposal"]},
        {"shot_id": sent[1]["shot_id"], "item": 99999, "proposal": sent[1]["proposal"]}]}).json()
    assert len(animated["steps"]) == 1 and animated["steps"][0]["start"]["id"] == still
    assert animated["steps"][0]["shot_id"] == sent[0]["shot_id"] and animated["dropped"][0][1] == "its still is not there"


def test_reroll_makes_take_two_of_the_same_shot(client, monkeypatch):
    import json
    me = register(client)
    model(monkeypatch, client, {"thought": "", "reply": "One.", "steps": [STEP]})
    step = client.post("/api/agent/plan", json={"instruction": "a dog"}).json()["steps"][0]
    made = into_quick(client, client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, created) "
        "VALUES (?, 'video/@seedance_2_5', 'video', 'Dog', 'x.mp4', '', ?, '{}', 1)", (me["id"], json.dumps(step["settings"]))))
    again = client.post("/api/agent/reroll", json={"item": made}).json()["retake"]
    assert again["settings"]["shot"] == {"id": step["shot_id"], "take": 2} and again["settings"]["seed_mode"] == "random"
    assert again["credits"] == step["credits"] and "dog" in again["prompt"].lower()
    assert client.post("/api/agent/reroll", json={"item": 99999}).status_code == 404


# ---------------------------------------------------------------- tool calling (hosted models)

def hosted(monkeypatch, client, *calls):
    """The agent's model is a hosted one that answers with these calls, in turn."""
    seen = []

    async def fake_chat(messages, answer_format, **kwargs):
        seen.append(messages)
        call = calls[min(len(seen), len(calls)) - 1]
        return dict({"tool": "finish", "query": "", "item": 0, "asset": 0, "text": "", "thought": "", "reply": "", "steps": [], "direction": ""}, **call)
    agent = client.app.state.agent
    monkeypatch.setattr(agent, "chat", fake_chat)
    monkeypatch.setattr(agent, "_service_of", lambda name: ({"name": "Test"}, name))
    return seen


def test_a_hosted_model_looks_checks_and_then_finishes(client, monkeypatch):
    me = register(client)
    into_quick(client, client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, created, about) "
        "VALUES (?, 'x/y', 'image', 'Meera', 'x.png', '', '{}', '{}', 1, 'A girl with a red scarf.')", (me["id"],)))
    seen = hosted(monkeypatch, client,
                  {"tool": "find_assets", "query": "meera"},
                  {"tool": "check_shots", "steps": [STEP, dict(STEP, workflow="video/nope", name="Bad")]},
                  {"tool": "finish", "reply": "One shot.", "steps": [dict(STEP, workflow="video/nope", name="Bad")], "direction": "a"},
                  {"tool": "finish", "reply": "One shot.", "steps": [STEP], "direction": "Film: dog"})
    plan = client.post("/api/agent/plan", json={"instruction": "a dog film"}).json()
    assert [s["name"] for s in plan["steps"]] == ["Dog in the park"] and plan["direction"] == "Film: dog"
    said = [e["text"] for e in plan["activity"] if e["type"] == "activity"]
    assert any(t.startswith("Looked in NeuralCore for “meera”: 1 found") for t in said)
    assert any(t.startswith("Checked 1 step, 1 left out") for t in said)
    assert any(t == "Fixing a step that could not run" for t in said)   # Task 38: plain words in Studio
    # the model was told what each tool found, and the hint when its finishing answer was wrong
    told = [m["content"] for m in seen[-1] if m["role"] == "user"]
    assert any("Meera" in t and "red scarf" in t for t in told)
    assert any("Left out “Bad”" in t for t in told)
    assert any("These steps cannot run" in t for t in told)
    assert len(seen) == 4


def test_a_local_model_still_answers_once(client, monkeypatch):
    register(client)
    asked = model(monkeypatch, client, {"thought": "", "reply": "Hi.", "steps": []})
    plan = client.post("/api/agent/plan", json={"instruction": "hello"}).json()
    assert plan["reply"] == "Hi." and len(asked) == 1


# ---------------------------------------------------------------- the finished cut

def test_the_assemble_step_is_planned_after_the_shots_and_waits_for_them(client, monkeypatch):
    register(client)
    cut = {"tool": "assemble", "workflow": "video/@seedance_2_5", "name": "The film", "orientation": "portrait",
           "scenes": [{"kind": "title", "heading": "Rex", "text": "A dog's day", "items": [], "seconds": 3},
                      {"kind": "end", "heading": "The end", "text": "", "items": [], "seconds": 3}]}
    model(monkeypatch, client, {"thought": "", "reply": "Two shots and the cut.", "steps": [STEP, dict(STEP, name="Dog sleeps"), cut]})
    steps = client.post("/api/agent/plan", json={"instruction": "a film about a dog"}).json()["steps"]
    final = steps[-1]
    assert [s["name"] for s in steps] == ["Dog in the park", "Dog sleeps", "The film"]
    assert final["assemble"]["steps"] == [0, 1] and final["assemble"]["clips"] == [] and final["credits"] == 0
    assert final["assemble"]["title"]["heading"] == "Rex" and final["assemble"]["end"]["heading"] == "The end"
    assert final["assemble"]["shape"] == "portrait" and "2 shots · title card · ending: built-in card" == final["facts"]   # Task 59: the route is said
    # nothing to put together: left out with the reason
    model(monkeypatch, client, {"thought": "", "reply": "Cut.", "steps": [cut]})
    plan = client.post("/api/agent/plan", json={"instruction": "make the final cut"}).json()
    assert plan["steps"] == [] and any("no shots or selected videos" in e.get("text", "") for e in plan["activity"])


def test_the_final_cut_joins_the_shots_under_music(client):
    import asyncio
    from scene import media
    from test_api import made_by
    me = register(client)
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True)
    ids = []
    for i, colour in enumerate(("red", "blue")):
        asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color={}:s=64x64:r=24:d=1".format(colour), "-pix_fmt", "yuv420p", folder / ("c%d.mp4" % i)))
        ids.append(client.app.state.db.run(
            "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
            "VALUES (?, 'video/@seedance_2_5', 'video', ?, ?, '{}', '{}', 1)", (me["id"], "c%d" % i, "c%d.mp4" % i)))
    asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=330:duration=1", folder / "song.mp3"))
    song = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
        "VALUES (?, 'audio/x', 'audio', 'Song', 'song.mp3', '{}', '{}', 1)", (me["id"],))
    assert client.post("/api/edit/assemble", json={"clips": []}).status_code == 400
    assert client.post("/api/edit/assemble", json={"clips": [{"id": 999}]}).status_code == 404
    assert client.post("/api/edit/assemble", json={"clips": [{"id": ids[0]}], "music": 999}).status_code == 404
    item = made_by(client, client.post("/api/edit/assemble", json={"name": "The film", "music": song, "clips": [{"id": ids[0]}, {"id": ids[1]}]}))
    assert (item["name"], item["workflow"], item["context"]["duration"]) == ("The film", "edit/assemble", 2.0)
    assert asyncio.run(media.probe(folder / item["filename"]))["audio"]
    # a clip marked to fade overlaps the one before by media.FADE
    faded = made_by(client, client.post("/api/edit/assemble", json={"clips": [{"id": ids[0]}, {"id": ids[1], "fade": True}]}))
    assert abs(faded["context"]["duration"] - (2.0 - media.FADE)) < 0.01
    assert sorted(p.name for p in folder.iterdir() if "_joined" in p.name or "_mixed" in p.name) == []   # nothing left on the way


def test_music_goes_down_under_speech_and_the_film_is_levelled(tmp_path):
    import asyncio
    import re
    from scene import media
    film, song = tmp_path / "film.mp4", tmp_path / "song.wav"
    # 2 s of picture, its own sound loud for the first second and silent for the second
    asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=gray:s=64x64:r=24:d=2", "-f", "lavfi",
                              "-i", "sine=frequency=200:duration=2,volume='if(lt(t,1),0.9,0)':eval=frame", "-shortest", "-pix_fmt", "yuv420p", film))
    asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=1000:duration=2", song))
    mixed, levelled = tmp_path / "mixed.mp4", tmp_path / "levelled.mp4"
    asyncio.run(media.add_sound(film, song, mixed))

    def music_level(path, start):   # the loudness of the 1 kHz music alone, a band away from the 200 Hz voice
        said = asyncio.run(media._ffmpeg("-ss", str(start), "-t", "0.5", "-i", path, "-af", "highpass=f=700,highpass=f=700,highpass=f=700,volumedetect", "-f", "null", "-", check=False))
        return float(re.search(r"mean_volume: (-?[\d.]+) dB", said).group(1))

    assert music_level(mixed, 0.3) < music_level(mixed, 1.3) - 6   # quieter while the voice is loud
    asyncio.run(media.level(mixed, levelled))
    said = asyncio.run(media._ffmpeg("-i", levelled, "-af", "ebur128", "-f", "null", "-", check=False))
    assert abs(float(re.findall(r"I:\s+(-?[\d.]+) LUFS", said)[-1]) + 14) < 3


def test_the_review_looks_close_at_the_sharpest_change(tmp_path):
    import asyncio
    from scene import media, review
    clip = tmp_path / "clip.mp4"
    # 2 s of black that turns white at 1 s: the strip is taken there
    asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=64x64:r=24:d=1", "-f", "lavfi",
                              "-i", "color=white:s=64x64:r=24:d=1", "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]",
                              "-pix_fmt", "yuv420p", clip))
    labels = [label for label, _ in asyncio.run(review.result_frames(clip, "video"))]
    assert len(labels) == review.CLIP_FRAMES + 3
    assert labels[-2] == "at the sharpest change, 1.00 s" and labels[-3].startswith("just before")
    still = tmp_path / "still.mp4"   # nothing changes: no strip
    asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=gray:s=64x64:r=24:d=2", "-pix_fmt", "yuv420p", still))
    assert len(asyncio.run(review.result_frames(still, "video"))) == review.CLIP_FRAMES


# ---------------------------------------------------------------- skills written by people

def test_a_skill_with_a_header_from_another_tool_is_read(tmp_path):
    from scene import skills
    (tmp_path / "pm.md").write_text(
        "id: pm\nowner: Scene.ai Studio\ntitle: pm\nversion: 1\nwords: \n---\n---\nname: pm\ncommand: true\ndescription: 'Use when the user says \"pocket motion v2\" or \"run pocket motion\".'\n---\n\n"
        "---\nname: pm\nlabel: Pocket Motion\nuser_description: Audio and script to a film\n---\n\n# Pocket\n\nStep one.\n", encoding="utf-8")
    (tmp_path / "plain.md").write_text("# A plain note\n\nDo it.\n", encoding="utf-8")
    found = {s["id"]: s for s in skills.load(tmp_path)}
    pm = found["pm"]
    assert pm["title"] == "Pocket Motion" and pm["desc"] == "Audio and script to a film" and pm["text"].startswith("# Pocket")
    assert pm["words"].search("please run Pocket   Motion V2 now") and not pm["words"].search("a film")
    assert "plain" not in found   # Task 37A: a file without the owner line is not a Studio skill
    # a skill longer than the model's room is never cut: it comes as its opening and a list of its parts
    long = dict(pm, text="Rules first.\n\n## 1 - Inputs\n" + "x" * 100 + "\n\n## 2 - Render\nCut it.")
    given = skills.guide([long], limit=60)
    assert "Rules first." in given and "1. 1 - Inputs (" in given and "2. 2 - Render" in given and "x" * 100 not in given
    assert skills.read_part(long, "2")[0].startswith("## 2 - Render") and skills.read_part(long, "inputs")[0].count("x") == 100


def test_a_named_skill_is_checked_before_the_agent_plans(client, monkeypatch, tmp_path):
    from scene import skills
    register(client)
    (tmp_path / "pocket-motion-seedance-v2.md").write_text(
        "---\nname: pocket-motion-seedance-v2\nowner: Scene.ai Studio\nlabel: Pocket Motion\n---\n\nAudio and script are mandatory: ask for both first.\n", encoding="utf-8")
    shipped = skills.load
    monkeypatch.setattr(skills, "load", lambda folder=None: shipped(tmp_path))
    asked = model(monkeypatch, client, {"thought": "", "reply": "planned", "steps": [STEP]})
    sent = []

    async def fake_chat(messages, answer_format, **kwargs):
        sent.append(messages[-1]["content"])
        return {"ready": False, "missing": ["the episode audio", "the full script"], "unsupported": ["seedance_2_5"], "adaptation": "",
                "message": "I need the episode audio and the script. This studio has no Seedance model."}
    monkeypatch.setattr(client.app.state.agent, "chat", fake_chat)
    plan = client.post("/api/agent/plan", json={"instruction": "/pocket-motion-seedance-v2 make the film"}).json()
    assert plan["steps"] == [] and "episode audio" in plan["reply"] and asked == []
    assert "Workflows:" in sent[0] and "Pocket Motion" in sent[0] and "make the film" in sent[0]
    # Task 29 Fix 14: one short step; what is missing is said in the reply only
    assert "Pocket Motion needs more from you" in [e.get("text") for e in plan["activity"]]
    assert not any("episode audio" in e.get("text", "") for e in plan["activity"])
    # once the user has answered and the check passes, the agent plans, told what was agreed
    async def ready(messages, answer_format, **kwargs):
        return {"ready": True, "missing": [], "unsupported": [], "adaptation": "Make it with the studio's own video model.", "message": ""}
    monkeypatch.setattr(client.app.state.agent, "chat", ready)
    plan = client.post("/api/agent/plan", json={"instruction": "/pocket-motion-seedance-v2 go on with what you have"}).json()
    assert [s["name"] for s in plan["steps"]] == ["Dog in the park"] and "Agreed with the user about this skill: Make it with" in asked[0]


def test_a_skill_is_named_anywhere_in_the_message(client, monkeypatch, tmp_path):
    from scene import skills
    register(client)
    (tmp_path / "pocket-motion-seedance-v2.md").write_text(
        "---\nname: pocket-motion-seedance-v2\nowner: Scene.ai Studio\nlabel: Pocket Motion\n---\n\nAudio and script are mandatory.\n", encoding="utf-8")
    shipped = skills.load
    monkeypatch.setattr(skills, "load", lambda folder=None: shipped(tmp_path))
    sent = []

    async def check(messages, answer_format, **kwargs):
        sent.append(messages[-1]["content"])
        return {"ready": False, "missing": ["the script"], "unsupported": [], "adaptation": "", "message": "I need the script."}
    monkeypatch.setattr(client.app.state.agent, "chat", check)
    # after the files the user attached (they arrive as @1 @2), and at the end of a sentence
    for said in ("@1 @2 /pocket-motion-seedance-v2", "here is my episode /pocket-motion-seedance-v2", "@1/pocket-motion-seedance-v2"):
        plan = client.post("/api/agent/plan", json={"instruction": said}).json()
        assert plan["reply"] == "I need the script." and "Pocket Motion · you picked it" in [e.get("text") for e in plan["activity"]]
    assert "/pocket-motion" not in sent[-1].split("The user's new message:")[-1]   # the command is not shot text
    # a slash that is not a skill on its own is left alone
    asked = model(monkeypatch, client, {"thought": "", "reply": "ok", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "a rain and/or snow shot /not-a-skill"})
    assert "and/or snow shot /not-a-skill" in asked[-1]
